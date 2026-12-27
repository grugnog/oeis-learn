"""Small stopped-cut checks. Keep activation distinct from a physical repack."""

import hashlib
from unittest.mock import patch

import pytest

from fixtures.admission import proposal
from fixtures.drivers import drain_run
from fixtures.storage_oracle import capture, compare
from oeis_learn import migration
from oeis_learn.run import Run


def inventory(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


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
    import json
    import shutil
    import sqlite3
    from contextlib import closing
    from fixtures.storage_oracle import opening_digest
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.state import RecoveryPoints

    old = stopped_publication
    state = tmp_path/"v1"
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    stage = tmp_path/"preview" if layout else None
    preview = migration.migrate(old.state, old.catalog, state, stage=stage, layout=layout)
    migration.migrate(old.state, old.catalog, state, preview["digest"], stage=stage)
    initial = inventory(state)
    with CurrentArchive(old.catalog, state) as session:
        earlier = opening_digest(session)
    with migration._read(state) as source:
        expected = capture(source)
    work = state
    for page_size in (8192, 16384):
        work = shutil.copytree(work, tmp_path/f"copy-{page_size}")
        points = RecoveryPoints(work)
        marker, = points._records()
        row = points._marker(marker)
        image = points.root / row["work"]
        with closing(sqlite3.connect(image)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute(f"PRAGMA page_size={page_size}")
            db.execute("VACUUM")
            assert db.execute("PRAGMA page_size").fetchone() == (page_size,)
        changed = points.digest(image)
        assert changed != row["work"]
        image.rename(points.root/changed)
        raw = json.dumps(dict(row, work=changed), sort_keys=True).encode()
        marker.write_bytes(raw)
        marker.rename(points.root / f'0000000000000001-{points.digest(marker)}.commit')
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
    moved = tmp_path/"moved"
    evidence_store.copy_verified(directory, moved, report["digest"])
    evidence_store.copy_verified(directory, moved, report["digest"])
    old.state.rename(tmp_path/"offline")
    directory.rename(tmp_path/"elsewhere")
    with evidence_store.Reader(moved, report["digest"]) as archive:
        assert [encode(r) for r in archive.records()] == expected
    part = next(moved.glob("*.parquet"), moved/"index.sqlite")
    part.write_bytes(part.read_bytes()[:-1])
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
