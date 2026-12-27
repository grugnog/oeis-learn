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


def test_logical_opening_survives_two_physical_rewrites(stopped_publication, tmp_path):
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
    preview = migration.migrate(old.state, old.catalog, state)
    migration.migrate(old.state, old.catalog, state, preview["digest"])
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
    assert all(inventory(state).get(p) == value for p, value in initial.items() if p.startswith("recovery/"))
