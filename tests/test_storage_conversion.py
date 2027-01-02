"""Small stopped-cut checks. Keep activation distinct from a physical repack."""

import hashlib
from unittest.mock import patch

import pytest

from fixtures.admission import proposal
from fixtures.drivers import drain_run
from fixtures.publication import BRANCH
from fixtures.storage_oracle import capture, compare, inventory
from oeis_learn import migration_install
from oeis_learn import historical_audit, migration
from oeis_learn import migration_source
from oeis_learn.run import Run


def test_resume_sealed_import_is_idempotent(stopped_publication, tmp_path):
    old = stopped_publication
    args = old.state, old.catalog, tmp_path / "installed"
    stage = tmp_path / "stage"
    before = inventory(old.state)
    report = migration.migrate(*args, stage=stage)
    assert report["historical"]["classification"] == {"reusable": 5}
    sealed = inventory(stage)
    with patch.object(migration, "_prepare", side_effect=AssertionError("rebuilt approved stage")):
        with patch.object(migration_install, "_verify", side_effect=InterruptedError):
            with pytest.raises(InterruptedError):
                migration.migrate(*args, report["digest"], stage=stage)
        assert not args[-1].exists()
        with pytest.raises(ValueError, match="digest|approval"):
            migration.migrate(*args, "a"*64, stage=stage)
        projections = []
        for _ in range(2):
            result = migration.migrate(*args, report["digest"], stage=stage)
            assert result["reconciled"] == report["expected"]
            with migration_source.read(args[-1]) as installed:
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
        with migration_source.read(original) as source:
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


def test_logical_opening_survives_two_physical_rewrites(stopped_publication, tmp_path):
    """Change SQLite page layout on copies, without re-attesting a single occurrence."""
    import sqlite3
    from contextlib import closing
    from fixtures.storage_oracle import opening_digest
    from oeis_learn.repack import repack
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.state import RecoveryPoints

    old = stopped_publication
    state = tmp_path/"v1"
    stage = tmp_path/"preview"
    preview = migration.migrate(old.state, old.catalog, state, stage=stage)
    migration.migrate(old.state, old.catalog, state, preview["digest"], stage=stage)
    initial = inventory(state)
    with CurrentArchive(old.catalog, state) as session:
        earlier = opening_digest(session)
    with migration_source.read(state) as source:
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
        with migration_source.read(work) as source:
            after = capture(source)
            compare(expected, after)
            assert list(source.evidence.records())
            with migration_source.read(state) as pristine:
                assert list(migration._active_events(source)) == list(migration._active_events(pristine))
    assert all(inventory(state).get(p) == value for p, value in initial.items() if p.startswith("recovery/"))


def test_shared_live_origins_survive_two_compact_activations(catalog, tmp_path, monkeypatch):
    from oeis_learn import review
    from oeis_learn.migration_capacity import _sample

    monkeypatch.setattr(migration, "_READ_PAGE", 2)
    monkeypatch.setattr(review, "ENROLL_PAGE", 2)
    entries = {f"A{n:06d}": [(i, i) for i in range(32)] for n in range(1, 5)}
    initial = catalog({"A000001": entries["A000001"]})
    source_path = tmp_path/"source"
    # A qualifying, unrelated offer supplies an earlier owner with a free
    # route for the corruption case, before three new recipients appear.
    with Run(initial, source_path, "cpu", fast_workers=1, check_workers=1, solver_workers=1) as run:
        run.archive.enqueue([proposal(1, BRANCH, ["80", "1"])])
        run.advance_evaluation([])
        drain_run(run)
    target = catalog(entries, name="extended", revision="extended")
    installed = tmp_path/"installed"
    stage = tmp_path/"preview"
    args = source_path, target, installed
    first = migration.migrate(*args, stage=stage, previous_catalog=initial)
    migration.migrate(*args, first["digest"], stage=stage, previous_catalog=initial)
    with Run(target, installed, "cpu", fast_workers=1, check_workers=1, solver_workers=1) as run:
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
        with migration_source.read(installed) as source:
            events = list(migration._active_events(source))
            actual = [(k, d.get("comparison_owner")) for k, d, *_ in events]
            if not n:
                expected = actual
                generations = dict(source.db.execute("SELECT proposal,generation FROM origin_summary"))
                timeline = {key[0]: row["chronology"] for key, row, *_ in events if row["attempt"]["cursor"] != 1}
                for key, row, *_ in events:
                    if row["attempt"]["cursor"] != 1:
                        timing = timeline[key[0]]
                        assert timing["proposal"] == generations[row["attempt"]["id"]] == key[1]
                        assert timing["derived"] is True
                        assert (timing["withdrawal"] is not None) == bool(row["revoked"])
                live = [(k[2], d["attempt"]["cursor"]) for k, d, *_ in events if d["attempt"]["cursor"] != 1]
                assert all((entry, cursor) in live for entry in entries for cursor in (8, 129, 251))
            assert actual == expected
            sample = _sample(source)
            assert sample["events"] == len(actual)
            assert sample["live_origin_recipient_links"] == (0 if n else len(live))
            if n:
                assert source.evidence.report["events"] == len(expected)
                assert {key[0]: row["chronology"] for key, row, *_ in events if row["attempt"]["cursor"] != 1} == timeline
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
                    if data["attempt"]["cursor"] in (8, 129, 251):
                        assert status[key[0]] == ("unavailable" if key[2] == "A000001" else "reusable")
                for key, _, *_ in events:
                    raw, = source.db.execute("SELECT data FROM historical_audits WHERE id=?", key[:1]).fetchone()
                    # At most the recipient and its original comparison owner.
                    reader = source.evidence
                    with patch.object(reader, "_block", wraps=reader._block) as reads:
                        historical_audit.read(source.db, raw, identity=key[0], reader=reader)
                    assert 1 <= reads.call_count <= 2
                    assert all(len(call.kwargs["slots"]) == 1 for call in reads.call_args_list)
            if n == 2:
                break
        dest = tmp_path/f"activated-{n}"
        stage = tmp_path/f"stage-{n}"
        opts = dict(stage=stage, rows=2, shard_groups=1)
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
                migration.migrate(installed, target, dest, **opts, fault=stop)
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
                    migration.migrate(installed, target, dest, **opts)
            with closing(sqlite3.connect(image)) as db, db:
                db.execute("UPDATE audit_events SET owner=? WHERE ordinal=?", (first, row))
        report = migration.migrate(installed, target, dest, **opts)
        assert report["historical"]["events"] == 13
        assert report["historical"]["classification"] == {"reusable": 10, "quarantined": 3}
        migration.migrate(installed, target, dest, report["digest"], stage=stage)
        installed = dest


def test_repack_preserves_rollback_and_fails_closed(tmp_path, stopped_publication):
    from oeis_learn import state
    from oeis_learn.repack import repack

    old = stopped_publication
    src, stage, dest = tmp_path/"new", tmp_path/"stage", tmp_path/"repacked"
    preview = migration.migrate(old.state, old.catalog, src, stage=stage)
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
    approved = migration.migrate(*args, stage=stage)
    migration.migrate(*args, approved["digest"], stage=stage)
    with migration.CurrentArchive(old.catalog, src) as session:
        pinned = session.points.head["work"]
        # A qualification-only review correctly skips these reusable verdicts.
        # Include simplification so the pinned request has work after repacking.
        assert review.preview(src, old.catalog, "qualify")["stale"] == 0
        pending = review.preview(src, old.catalog, "both")
        assert pending["generation"] == 1 and pending["stale"] > 0
        job = review.command("start", src, catalog=old.catalog, operation="both")["id"]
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


def test_estimation_requires_an_explicit_stage_and_preserves_its_cut(stopped_publication, tmp_path):
    from contextlib import closing
    from oeis_learn import novelty
    from oeis_learn.evidence import score_model

    old = stopped_publication
    with Run(old.catalog, old.state, "cpu", fast_workers=1, solver_workers=1, check_workers=1) as run:
        for number in range(6):
            raw = f"(program (return (int {number})))"
            _, canonical = run.novelty.observe(["fixture", number], raw)
            run.novelty.record_template(hashlib.sha256(canonical.encode()).hexdigest())
        exact = run.novelty.snapshot()
        report_exact = run.novelty.report()
    previous = score_model(old.state, 2)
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
    with migration_source.read(args[-1]) as source:
        snapshot = source.bundle["random_proposals"]
        observer = novelty.Novelty.restore(snapshot, source.summary["random_proposals"])
        assert observer.report()["estimated_canonical_submissions"] == 6
        assert len(set(source.db.execute("SELECT digest,source_generation FROM template_history"))) == 6
        assert source.summary["historical"]["template_baseline"] == dict(
            count=6, period=exact["template_period"], digest=exact["template_digest"], report=report_exact)
        assert snapshot["template_period"] == exact["template_period"]
        assert snapshot["history"] == exact["history"] and snapshot["counts"] == exact["counts"]
    with closing(Run(old.catalog, args[-1], "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
        assert run.novelty.snapshot() == snapshot
    again = args[-1], old.catalog, tmp_path / "reactivated"
    stage = tmp_path / "again"
    second = migration.migrate(*again, stage=stage)
    assert second["reporting"]["source"] == "hll-v1"
    migration.migrate(*again, second["digest"], stage=stage)
    with migration_source.read(again[-1]) as source:
        assert source.bundle["random_proposals"] == snapshot
    # An approved reporting change cannot relabel the exact predecessor.
    for rollback in (old.state, args[-1]/"history/epoch-1"):
        assert score_model(rollback, 2) == previous
        with migration_source.read(rollback) as source:
            assert source.bundle["random_proposals"] == exact
            assert source.summary["random_proposals"] == report_exact
