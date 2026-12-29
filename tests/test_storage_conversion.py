"""Small stopped-cut checks. Keep activation distinct from a physical repack."""

import hashlib
import shutil
from unittest.mock import patch

import pytest

from fixtures.admission import proposal
from fixtures.drivers import drain_run
from fixtures.storage_oracle import capture, compare, inventory
from oeis_learn import migration
from oeis_learn.run import Run


def test_resume_sealed_import_is_idempotent(stopped_publication, tmp_path):
    old = stopped_publication
    args = old.state, old.catalog, tmp_path / "installed"
    stage = tmp_path / "stage"
    before = inventory(old.state)
    report = migration.migrate(*args, stage=stage)
    assert report["historical"]["classification"] == {"pending": 1, "reusable": 4}
    sealed = inventory(stage)
    with patch.object(migration, "_prepare", side_effect=AssertionError("rebuilt approved stage")):
        with patch.object(migration, "_verify", side_effect=InterruptedError):
            with pytest.raises(InterruptedError):
                migration.migrate(*args, report["digest"], stage=stage)
        assert not args[-1].exists()
        with pytest.raises(ValueError, match="digest|approval"):
            migration.migrate(*args, "a"*64, stage=stage)
        projections = []
        for _ in range(2):
            result = migration.migrate(*args, report["digest"], stage=stage)
            assert result["reconciled"] == report["expected"]
            with migration._read(args[-1]) as installed:
                projections.append(capture(installed))
        compare(*projections)
    assert inventory(stage) == sealed and inventory(old.state) == before


@pytest.mark.parametrize("withdraw", [False, True])
def test_many_to_many_reactivation_preserves_every_origin_once(catalog, tmp_path, monkeypatch, withdraw):
    from oeis_learn import review

    monkeypatch.setattr(migration, "_READ_PAGE", 2)
    monkeypatch.setattr(review, "ENROLL_PAGE", 2)
    missing = "A000002" if withdraw else None
    root = catalog({f"A{i:06d}": [(j, j) for j in range(24)] for i in range(1, 5)})
    original = tmp_path / "live"
    cursors = [3, 8, 129]
    with Run(root, original, "cpu", fast_workers=1, check_workers=1, solver_workers=1) as run:
        for cursor in cursors:
            run.archive.enqueue([proposal(cursor)])
            run.advance_evaluation([])
            drain_run(run)
        run.update_learner(8, 8)
        if withdraw:
            verdict, = run.archive.db.execute(
                "SELECT verdict FROM current_support WHERE entry=?", (missing,)).fetchone()
            run.archive.publisher.publish(withdraw=[verdict])
            run.archive.refresh()
    expected = None
    for epoch in range(1, 4):
        with migration._read(original) as source:
            from oeis_learn.migration_capacity import _sample
            assert source.receipt["epoch"] == epoch
            sample = _sample(source)
            assert sample["events"] == 12
            assert sample["live_origin_recipient_links"] == (12 if epoch == 1 else 0)
            calls = []
            receipt = source.publisher.verified_receipt
            def inspect(key):
                calls.append(key)
                return receipt(key)
            with patch.object(source.publisher, "verified_receipt", inspect):
                events = migration._active_events(source)
                head = next(events)
                assert len(calls) == 1
                rows = [head, *events]
            assert len(calls) == len(set(calls)) == (3 if withdraw and epoch > 1 else 4)
            assert all(bool(revoked) == (key[2] == missing) for key, _, _, revoked in rows)
            keys = [(key[0], key[2], data["attempt"]["cursor"]) for key, data, *_ in rows]
            assert len({k for k, _, _ in keys}) == len(keys) == 12
            assert [n for _, _, n in keys] == cursors*4
            if expected:
                assert keys == expected
            expected = keys
            if epoch > 1:
                assert source.db.execute("SELECT count(*) FROM attested_links").fetchone() == (
                    9 if withdraw else 12,)
                # Each recipient has three equal-priority proposals. Review rotates
                # by entry, then advances to the next ID within each entry.
                entries = sorted({entry for _, entry, _ in keys})
                ordered = {e: sorted(k for k, entry, _ in keys if entry == e) for e in entries}
                assert list(review.sources(source.db, "both")) == [
                    (ordered[e][i], e, "unavailable" if e == missing else "reusable")
                    for i in range(3) for e in entries]
        if epoch < 3:
            args = original, root, tmp_path / f"activated-{epoch}"
            stage = tmp_path / f"stage-{epoch}"
            preview = migration.migrate(*args, stage=stage)
            assert preview["historical"]["events"] == len(expected)
            migration.migrate(*args, preview["digest"], stage=stage)
            original = args[-1]


def test_source_pages_stop_before_decoding_the_next_page(monkeypatch):
    from contextlib import closing
    from oeis_learn import _native

    monkeypatch.setattr(migration, "_READ_PAGE", 2)
    with closing(_native.Store("")) as db:
        db.execute("CREATE TABLE records(value TEXT)")
        for key in (-(1 << 63), -7, 3, (1 << 63) - 1):
            db.execute("INSERT INTO records(rowid,value) VALUES(?,?)", (key, str(key)))
        rows = migration._source_rows(db, """SELECT rowid,value FROM records
            WHERE rowid>=? ORDER BY rowid LIMIT ?""")
        assert next(rows) == (str(-(1 << 63)),)
        # This mutation is confined to the private test. A spooled query
        # would have already read the old value before returning row one.
        db.execute("UPDATE records SET value='later page' WHERE rowid=3")
        assert list(rows) == [("-7",), ("later page",), (str((1 << 63)-1),)]


@pytest.mark.parametrize("layout", [None, "sqlite", "parquet"])
def test_logical_opening_survives_two_physical_rewrites(stopped_publication, tmp_path, layout):
    """Change SQLite page layout on copies, without re-attesting a single occurrence."""
    import sqlite3
    from contextlib import closing
    from fixtures.storage_oracle import opening_digest
    from oeis_learn.repack import repack
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.state import RecoveryPoints

    old = stopped_publication
    state = tmp_path/"v1"
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    # Keep the expanded oracle as a repack-only control. Public activation
    # requires a compact stage and never dispatches this older writer.
    stage = tmp_path/"preview" if layout else None
    convert = migration.migrate if layout else migration._convert
    options = dict(stage=stage, layout=layout) if layout else {}
    preview = convert(old.state, old.catalog, state, **options)
    convert(old.state, old.catalog, state, preview["digest"], **options)
    initial = inventory(state)
    with CurrentArchive(old.catalog, state) as session:
        earlier = opening_digest(session)
    with migration._read(state) as source:
        expected = capture(source)
    work = state
    for page_size in (8192, 16384):
        previous, work = work, tmp_path/f"copy-{page_size}"
        before = inventory(previous)
        with patch.object(migration, "_prepare", side_effect=AssertionError("reassessed evidence")):
            repack(previous, work, page_size=page_size)
        assert before == inventory(previous)
        points = RecoveryPoints(work)
        row, _ = points.record()
        assert row["work"] != RecoveryPoints(previous).record()[0]["work"]
        image = points.root / row["work"]
        with closing(sqlite3.connect(f"{image.as_uri()}?immutable=1", uri=True)) as db:
            assert db.execute("PRAGMA page_size").fetchone() == (page_size,)
        with CurrentArchive(old.catalog, work) as session:
            assert opening_digest(session) == earlier
            session.db.execute("UPDATE learning_state SET step=step+1")
            assert opening_digest(session) != earlier
        with migration._read(work) as source:
            after = capture(source)
            compare(expected, after)
            if layout:
                assert list(source.evidence.records())
                with migration._read(state) as pristine:
                    assert list(migration._active_events(source)) == list(migration._active_events(pristine))
    assert all(inventory(state).get(p) == value for p, value in initial.items() if p.startswith("recovery/"))


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_direct_stage_restores_exact_decisions_without_reading_old_stage(stopped_publication, tmp_path, layout):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    from oeis_learn import evidence_store
    from oeis_learn.tested import encode
    from oeis_learn.migration_io import Progress
    from oeis_learn.migration_checks import ordered

    old = stopped_publication
    with migration._read(old.state) as source, migration.CurrentArchive(old.catalog, tmp_path/"oracle", epoch=1) as target:
        records = ordered(migration._tasks(source, target), source, target, target.worker.verifier.reader, 1, Progress())
        expected = [encode(r) for r in records]
    directory = tmp_path/"archive"
    def interrupt(point):
        if point == "committed":
            raise InterruptedError
    with pytest.raises(InterruptedError):
        evidence_store.prepare(old.state, old.catalog, directory, layout=layout, rows=2, shard_groups=2, fault=interrupt)
    with pytest.raises(ValueError, match="pins"):
        evidence_store.prepare(old.state, old.catalog, directory, layout=layout, rows=1, resume=True)
    checked = []
    from oeis_learn.migration_checks import Checker
    original = Checker.check
    def observe(self, task, timings):
        checked.append(task[0][0])
        return original(self, task, timings)
    with patch.object(Checker, "check", observe):
        report = evidence_store.prepare(old.state, old.catalog, directory, layout=layout, rows=2, shard_groups=2, resume=True)
    assert len(checked) == 1
    assert report["events"] == 5 and report["blocks"] == 3
    assert report["classification"] == {"reusable": 4, "pending": 1}
    with evidence_store.Reader(directory, report["digest"]) as archive:
        assert [encode(r) for r in archive.records()] == expected
        assert [encode(r) for r in archive.page([5, 2, 5, 1])] == [expected[i-1] for i in (5, 2, 5, 1)]
        with pytest.raises(ValueError, match="missing"):
            archive.page([6])
    moved = shutil.copytree(directory, tmp_path/"moved")
    old.state.rename(tmp_path/"offline")
    directory.rename(tmp_path/"elsewhere")
    with evidence_store.Reader(moved, report["digest"]) as archive:
        assert [encode(r) for r in archive.records()] == expected
    part = next(moved.glob("*.parquet"), moved/"index.sqlite")
    payload = part.read_bytes()
    part.unlink()
    with pytest.raises(ValueError, match="inventory"):
        with evidence_store.Reader(moved, report["digest"]):
            pytest.fail("opened incomplete store")
    part.write_bytes(payload[:-1])
    with pytest.raises(ValueError, match="inventory"):
        with evidence_store.Reader(moved, report["digest"]):
            pytest.fail("opened truncated store")


@pytest.mark.parametrize("point", ["before_sync", "synced", "renamed", "indexed"])
def test_uncommitted_external_chunk_is_never_adopted(stopped_publication, tmp_path, point):
    pytest.importorskip("pyarrow.parquet")
    from oeis_learn import evidence_store
    old = stopped_publication
    directory = tmp_path/"broken"
    def stop(event):
        if point == event:
            raise InterruptedError
    with pytest.raises(InterruptedError):
        evidence_store.prepare(old.state, old.catalog, directory, layout="parquet", fault=stop)
    report = evidence_store.prepare(old.state, old.catalog, directory, layout="parquet", resume=True)
    assert report["events"] == 5
    assert len(list(directory.glob("*.parquet"))) == 1
    with evidence_store.Reader(directory, report["digest"]) as reader:
        assert len(list(reader.records())) == 5


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_readonly_join_on_sealed_evidence(stopped_publication, tmp_path, layout):
    from oeis_learn import evidence_store
    from scripts.profile_storage import check_evidence_queries
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    directory = tmp_path/"indexed"
    report = evidence_store.prepare(old.state, old.catalog, directory, layout=layout, rows=2)
    result = check_evidence_queries(directory, report["digest"])
    if result["status"] == "unavailable":
        pytest.skip("optional DuckDB SQLite scanner unavailable")
    assert result["status"] == "matched" and result["occurrences"] == 5
    assert result["pending"] == 1
    if layout == "parquet":
        # A directory glob would silently count every one of these rows twice.
        from shutil import copyfile
        source = next(directory.glob("events-*.parquet"))
        copyfile(source, directory/"orphan.parquet")
        assert check_evidence_queries(directory, report["digest"]) == result
        source.write_bytes(b"changed")
        with pytest.raises(ValueError, match="inventory"):
            check_evidence_queries(directory, report["digest"])


@pytest.mark.parametrize("point", ["before_seal", "sealed"])
def test_direct_seal_has_no_partial_visibility(tmp_path, stopped_publication, point):
    from oeis_learn import evidence_store as store

    old = stopped_publication
    path = tmp_path/"sealed"

    def stop(event):
        if point == event:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        store.prepare(old.state, old.catalog, path, layout="sqlite", fault=stop)
    if point == "before_seal":
        assert not (path/store.SEAL).exists()
        digest = store.prepare(old.state, old.catalog, path, layout="sqlite", resume=True)["digest"]
    else:
        digest = hashlib.sha256((path/store.SEAL).read_bytes()).hexdigest()
        with pytest.raises(ValueError, match="unfinished"):
            store.prepare(old.state, old.catalog, path, layout="sqlite", resume=True)
    with store.Reader(path, digest) as reader:
        assert len(list(reader.records())) == 5


@pytest.mark.parametrize("damage", ["location", "digest", "length", "file"])
def test_committed_shard_must_authenticate_before_resume(stopped_publication, tmp_path, damage):
    pytest.importorskip("pyarrow.parquet")
    from contextlib import closing
    from oeis_learn import _native, evidence_store as store

    old = stopped_publication
    root = tmp_path/"private"

    def stop(point):
        if point == "committed":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        store.prepare(old.state, old.catalog, root, layout="parquet", rows=1, shard_groups=2, fault=stop)
    with pytest.raises(ValueError, match="pins"):
        store.prepare(old.state, old.catalog, root, layout="parquet", rows=1, shard_groups=1, resume=True)
    with closing(_native.Store(root/store.INDEX)) as db:
        assert db.execute("SELECT shard,group_no FROM evidence_blocks ORDER BY id").fetchall() == [(1, 0), (1, 1)]
        if damage == "location":
            db.execute("UPDATE evidence_blocks SET group_no=2 WHERE id=2")
        elif damage == "digest":
            db.execute("UPDATE evidence_blocks SET digest=zeroblob(32) WHERE id=2")
        elif damage == "length":
            db.execute("UPDATE evidence_blocks SET stored_bytes=1 WHERE id=2")
        else:
            path = next(root.glob("*.parquet"))
            path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError):
        store.prepare(old.state, old.catalog, root, layout="parquet", rows=1, shard_groups=2, resume=True)
    assert not (root/store.SEAL).exists()


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_evidence_snapshot_rotates_private_files_and_pins_readers(stopped_publication, tmp_path, layout):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    from oeis_learn import evidence_store as store, evidence_snapshots as snapshots

    old = stopped_publication
    root, saves = tmp_path/"stage", tmp_path/"saves"
    seal = store.prepare(old.state, old.catalog, root, layout=layout, rows=1, shard_groups=2)
    with store.Reader(root, seal["digest"]) as reader:
        records = list(reader.records())

    def save(**kwargs):
        return snapshots.save(root, saves, seal["digest"], **kwargs)

    def interrupt(at):
        def stop(point):
            if point == at:
                raise InterruptedError
        return stop

    for point in ("copied", "before_install"):
        with pytest.raises(InterruptedError):
            save(fault=interrupt(point))
        with pytest.raises(ValueError, match="usable"):
            with snapshots.restore(saves):
                pytest.fail("uncommitted save was selected")
    first = save()
    with snapshots.restore(saves) as (generation, reader):
        assert generation == 1 and list(reader.records()) == records
        with pytest.raises(BlockingIOError):
            save()
    second = save()
    assert first["slot"] != second["slot"] and second["reused"] == 0
    assert second["copied"] == sum(size for size, _ in seal["files"].values())
    with pytest.raises(InterruptedError):
        save(fault=interrupt("installed"))
    with snapshots.restore(saves) as (generation, reader):
        assert generation == 3 and reader.page([1, 5]) == [records[0], records[4]]
    again = save()
    assert again["generation"] == 4 and again["copied"] == 0 and again["reused"] == second["copied"]
    assert len(list(saves.glob("*.commit"))) == 2
    # Physically damage the newest slot and check that the next save
    # replaces it without overwriting the surviving replica.
    suffix = "parquet" if layout == "parquet" else "sqlite"
    part = next(saves.glob(f"*.{again['slot']}.{suffix}"))
    assert part.stat().st_nlink == 1
    part.write_bytes(part.read_bytes()[:-1])
    with snapshots.restore(saves) as (generation, reader):
        assert generation == 3 and list(reader.records()) == records
    repaired = save()
    assert repaired["generation"] == 5 and repaired["slot"] == again["slot"] and repaired["copied"] > 0
    root.rename(tmp_path/"offline")
    moved = saves.rename(tmp_path/"relocated")
    with snapshots.restore(moved) as (generation, reader):
        assert generation == 5 and list(reader.records()) == records
    (moved/snapshots.OWNER).unlink()  # Cleanup authority is not a shared restore dependency.
    newest = max(moved.glob("*.commit"))
    newest.write_bytes(b"{}")
    with snapshots.restore(moved) as (generation, reader):
        assert generation == 3 and reader.page([1])[0] == records[0]


def test_shared_live_origins_survive_two_compact_activations(catalog, tmp_path, monkeypatch):
    from fixtures.format6 import stopped
    from oeis_learn import review
    from oeis_learn.migration_capacity import _sample

    monkeypatch.setattr(migration, "_READ_PAGE", 2)
    monkeypatch.setattr(review, "ENROLL_PAGE", 2)
    entries = {f"A{n:06d}": [(i, i) for i in range(32)] for n in range(1, 5)}
    old = stopped(lambda rows: catalog(entries), tmp_path)
    installed = tmp_path/"installed"
    stage = tmp_path/"preview"
    first = migration.migrate(old.state, old.catalog, installed, stage=stage, layout="sqlite")
    migration.migrate(old.state, old.catalog, installed, first["digest"], stage=stage)
    with Run(old.catalog, installed, "cpu", fast_workers=1, check_workers=1, solver_workers=1) as run:
        for cursor in (8, 129, 251):
            run.archive.enqueue([proposal(cursor)])
            run.advance_evaluation([])
            drain_run(run)
        run.update_learner(8, 8)
        # The original recipient of an attempt can be the one that lost
        # support. Other recipients must still resolve its selection.
        verdict, = run.archive.db.execute("""SELECT v.id FROM recipient_verdicts v
            JOIN fitted_proposals p USING(evaluation) JOIN origin_summary a ON a.proposal=p.id
            WHERE v.entry='A000001' AND a.solver!='reattest'
            GROUP BY v.id ORDER BY count(*) DESC LIMIT 1""").fetchone()
        run.archive.publisher.publish(withdraw=[verdict])
        run.archive.refresh()
    expected = order = None
    for n in range(3):
        with migration._read(installed) as source:
            events = list(migration._active_events(source))
            actual = [(k, d.get("comparison_owner")) for k, d, *_ in events]
            if not n:
                expected = actual
                generations = dict(source.db.execute("SELECT proposal,generation FROM origin_summary"))
                timeline = {key[0]: row["chronology"] for key, row, *_ in events if "comparison_owner" in row}
                for key, row, *_ in events:
                    if "comparison_owner" in row:
                        timing = timeline[key[0]]
                        assert timing["proposal"] == generations[row["attempt"]["id"]] == key[1]
                        assert timing["derived"] is True
                        assert (timing["withdrawal"] is not None) == bool(row["revoked"])
                live = [(k[2], d["attempt"]["cursor"]) for k, d, *_ in events if "comparison_owner" in d]
                assert all((entry, cursor) in live for entry in entries for cursor in (8, 129, 251))
            assert actual == expected
            sample = _sample(source)
            assert sample["events"] == len(actual)
            assert sample["live_origin_recipient_links"] == (0 if n else len(live))
            if n:
                assert source.evidence.report["events"] == len(expected)
                assert {key[0]: row["chronology"] for key, row, *_ in events if "comparison_owner" in row} == timeline
                # A revoked original can precede the first reusable recipient.
                # Only recipients of a single offer share its selection owner.
                groups = source.db.execute("""SELECT owner,min(ordinal),count(*),count(DISTINCT entry)
                    FROM audit_events WHERE owner IS NOT NULL GROUP BY owner""").fetchall()
                assert any(count > 1 for _, _, count, _ in groups)
                assert all(owner == first and count == recipients for owner, first, count, recipients in groups)
                review_order = list(review.sources(source.db, "both"))
                if order is not None:
                    assert order == review_order
                order = review_order
                # Equal lengths and no cap in this cut. Independently rank
                # representatives, then IDs, and interleave the recipients.
                groups = {e: sorted(((-k[3], k[0]) for k, _ in actual if k[2] == e)) for e in entries}
                assert [(key, e) for key, e, _ in order] == [
                    (groups[e][i][1], e) for i in range(max(map(len, groups.values())))
                    for e in sorted(entries) if i < len(groups[e])]
                status = {key: s for key, _, s in order}
                for key, data, *_ in events:
                    if "comparison_owner" in data and data["attempt"]["cursor"] in (8, 129, 251):
                        assert status[key[0]] == ("unavailable" if key[2] == "A000001" else "reusable")
                for key, _, *_ in events:
                    raw, = source.db.execute("SELECT data FROM historical_audits WHERE id=?", key[:1]).fetchone()
                    # At most the recipient and its original comparison owner.
                    reader = source.evidence
                    with patch.object(reader, "_block", wraps=reader._block) as reads:
                        migration.audit_data(source.db, raw, identity=key[0], reader=reader)
                    assert 1 <= reads.call_count <= 2
                    assert all(len(call.kwargs["slots"]) == 1 for call in reads.call_args_list)
            if n == 2:
                break
        dest = tmp_path/f"activated-{n}"
        stage = tmp_path/f"stage-{n}"
        reference = migration._convert(installed, old.catalog, tmp_path/f"expanded-{n}")
        opts = dict(stage=stage, layout="sqlite", rows=2, shard_groups=1)
        if n == 0:
            from contextlib import closing
            import sqlite3
            from oeis_learn.migration_checks import Checker

            image = tmp_path/f".{stage.name}.preparing"/"work.sqlite"

            def stop(point):
                if point == "committed":
                    with closing(sqlite3.connect(image)) as db:
                        if db.execute("SELECT 1 FROM audit_events WHERE owner<ordinal LIMIT 1").fetchone():
                            raise InterruptedError

            with pytest.raises(InterruptedError):
                migration.migrate(installed, old.catalog, dest, **opts, fault=stop)
            with closing(sqlite3.connect(image)) as db, db:
                # Redirect to a real, earlier owner with a free route.
                # Merely checking FK and uniqueness must be insufficient.
                db.execute("PRAGMA foreign_keys=ON")
                row, first, other = db.execute("""SELECT o.ordinal,o.owner,k.owner
                    FROM audit_events o JOIN proposal_keys k ON k.owner<o.owner
                    WHERE o.owner<o.ordinal AND NOT EXISTS(
                       SELECT 1 FROM audit_events WHERE owner=k.owner AND entry=o.entry)
                    LIMIT 1""").fetchone()
                db.execute("UPDATE audit_events SET owner=? WHERE ordinal=?", (other, row))
                assert not db.execute("PRAGMA foreign_key_check").fetchall()
            opts["resume"] = True
            with patch.object(Checker, "check", side_effect=AssertionError("accepted changed selection")):
                with pytest.raises(ValueError, match="changed|invalid"):
                    migration.migrate(installed, old.catalog, dest, **opts)
            with closing(sqlite3.connect(image)) as db, db:
                db.execute("UPDATE audit_events SET owner=? WHERE ordinal=?", (first, row))
        report = migration.migrate(installed, old.catalog, dest, **opts)
        assert report["historical"] == reference["historical"]
        assert report["expected"] == reference["expected"]
        migration.migrate(installed, old.catalog, dest, report["digest"], stage=stage)
        installed = dest


def test_repack_preserves_rollback_and_fails_closed(tmp_path, stopped_publication):
    from oeis_learn import state
    from oeis_learn.repack import repack

    old = stopped_publication
    src, stage, dest = tmp_path/"new", tmp_path/"stage", tmp_path/"repacked"
    preview = migration.migrate(old.state, old.catalog, src, stage=stage, layout="sqlite")
    migration.migrate(old.state, old.catalog, src, preview["digest"], stage=stage)
    with migration.CurrentArchive(old.catalog, src) as session:
        for _ in range(2):
            summary = session.saved["summary"]
            session.publish(session.saved["bundle"], summary, lambda: summary["elapsed_seconds"])
    points = state.RecoveryPoints(src)
    history = state.replay(old.catalog, src, "A000001", generation=1)
    assert history
    before = inventory(src)
    for phase in ("image", "verified"):
        def interrupt(point):
            if point == phase:
                raise InterruptedError

        with pytest.raises(InterruptedError):
            repack(src, dest, fault=interrupt)
        assert not dest.exists() and inventory(src) == before
    with pytest.raises(ValueError, match="independent destination"):
        repack(src, src/"inside")
    with patch("oeis_learn.migration_capacity.available", return_value=1):
        with pytest.raises(ValueError, match="insufficient"):
            repack(src, dest)
    with patch("oeis_learn.repack._digest", side_effect=[b"original", b"changed"]):
        with pytest.raises(ValueError, match="cursor positions"):
            repack(src, dest)
    assert not dest.exists() and inventory(src) == before

    repack(src, dest, page_size=8192)
    final = tmp_path/"twice"
    repack(dest, final, page_size=4096)
    saved = state.RecoveryPoints(final)
    assert inventory(src) == before
    for generation in (1, 2, 3):
        initial, _ = points.record(generation, require_learner=generation > 1)
        after, _ = saved.record(generation, require_learner=generation > 1)
        # Repacking changes physical image and parent hashes. The metadata
        # proof must authenticate each copy's own layout independently.
        assert initial["verified_metadata"] == state.metadata_seal(initial)
        assert after["verified_metadata"] == state.metadata_seal(after)
        normalized = dict(after, work=initial["work"], parent=initial["parent"])
        normalized["verified_metadata"] = state.metadata_seal(normalized)
        assert normalized == initial
        assert saved.scoring_model(after)[1] == initial["compact_weights_sha256"]
    assert state.replay(old.catalog, final, "A000001", generation=1) == history
    (saved.root/after["work"]).write_bytes(b"broken")
    assert saved.record()[0]["generation"] == 2
    with pytest.raises(ValueError, match="valid recovery"):
        repack(final, tmp_path/"bad")
    assert not (tmp_path/"bad").exists()


def test_repack_preserves_a_review_pinned_to_older_work(stopped_publication, tmp_path):
    from oeis_learn import review, state
    from oeis_learn.repack import repack

    old = stopped_publication
    src, stage, dest = tmp_path/"installed", tmp_path/"stage", tmp_path/"repacked"
    args = old.state, old.catalog, src
    approved = migration.migrate(*args, stage=stage, layout="sqlite")
    migration.migrate(*args, approved["digest"], stage=stage)
    with migration.CurrentArchive(old.catalog, src) as session:
        pinned = session.points.head["work"]
        job = review.command("start", src, catalog=old.catalog, operation="qualify")["id"]
        # Outstanding requests block catalog changes, but remain usable after maintenance.
        summary = session.saved["summary"]
        session.publish(session.saved["bundle"], summary, lambda: summary["elapsed_seconds"])
        head = session.points.head["work"]
    repack(src, dest, page_size=8192)
    points = state.RecoveryPoints(dest)
    assert points.record(1)[0]["work"] == pinned and points.record(2)[0]["work"] != head
    assert (src/"requests.sqlite").read_bytes() == (dest/"requests.sqlite").read_bytes()
    with migration.CurrentArchive(old.catalog, dest) as session:
        service = review.Service(session)
        assert service.tick(only=job) > 0
        assert service.report(job)["state"] != "unavailable"

def test_estimation_requires_an_explicit_stage_and_preserves_its_cut(catalog, tmp_path):
    from contextlib import closing
    from fixtures.format6 import stopped
    from oeis_learn import novelty

    old = stopped(catalog, tmp_path, optional=True)
    args = old.state, old.catalog, tmp_path / "opt-in"
    stage = tmp_path / "approved"
    with pytest.raises(ValueError, match="--stage"):
        migration.migrate(*args, template_count="estimated")
    forecast = migration.migrate(*args, estimate=True, stage=stage, template_count="estimated")
    assert forecast["reporting"]["baseline_count"] == 6 and not stage.exists()
    report = migration.migrate(*args, stage=stage, template_count="estimated")
    assert report["reporting"] == forecast["reporting"]
    assert report["reporting"]["source"] == "exact"
    assert report["reporting"]["target"] == "hll-v1"
    with pytest.raises(ValueError, match="reporting"):
        migration.migrate(*args, report["digest"], stage=stage)
    installed = migration.migrate(*args, report["digest"], stage=stage, template_count="estimated")
    assert installed["reconciled"]["reporting"] == report["expected"]["reporting"]
    with migration._read(args[-1]) as source:
        snapshot = source.bundle["random_proposals"]
        observer = novelty.Novelty.restore(snapshot, source.summary["random_proposals"])
        assert observer.report()["estimated_canonical_submissions"] == 6
        assert len(set(source.db.execute("SELECT digest,source_generation FROM template_history"))) == 6
        assert source.summary["historical"]["template_baseline"]["count"] == 6
    with closing(Run(old.catalog, args[-1], "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
        assert run.novelty.snapshot() == snapshot
    again = args[-1], old.catalog, tmp_path / "reactivated"
    stage = tmp_path / "again"
    second = migration.migrate(*again, layout="sqlite", stage=stage)
    assert second["reporting"]["source"] == "hll-v1"
    migration.migrate(*again, second["digest"], stage=stage)
    with migration._read(again[-1]) as source:
        assert source.bundle["random_proposals"] == snapshot
    with migration._read(old.state) as source:
        assert source.bundle["random_proposals"]["template_count"] == 6
