"""Checkpoints on installed, immutable history. No timing thresholds."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest

from oeis_learn import _native
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.publication import Publisher


def test_profile_carries_the_new_image_verification_costs(profile_cli):
    import profile_review

    names = ("publication_roots", "publication_inputs", "publication_expand", "publication_membership",
             "verify_references", "evidence_pair", "verify_imported", "verify_ledger",
             "verify_transition", "verify_publication", "verify_steps", "verify_training", "retire")
    phases = {name: [num+1, num] for num, name in enumerate(names)}
    assert profile_review.phases(dict(phases, private=[9, 0])) == phases
    assert set(phases) <= profile_review.STORAGE
    counters = {"verified_integrity_ns": 9, "publication_reuses": 2, "verified_imported_events": 5, "verified_template_logical_bytes": 450,
                "reused_verified_file_bytes": 17, "evidence_written_bytes": 90, "new_work_image_bytes": 80}
    assert profile_review.counters(dict(counters, verified_private=1, evidence_name=2)) == counters


def test_private_verification_cannot_commit_after_the_writer_advances(tmp_path, catalog):
    """A good, independently read snapshot cannot revive its old freeze ticket."""
    source = catalog({"A000001": [(i, i) for i in range(32)]})
    image = tmp_path / "snapshot.sqlite"
    opened, mutated = Event(), Event()

    def verify():
        with closing(_native.Store(image, readonly=True, immutable=True)) as frozen:
            opened.set()
            assert mutated.wait(15)
            frozen.verify_ledger()
            snapshot, epoch = frozen.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
            assert frozen.execute("SELECT n FROM evaluation_counts WHERE key='later'").fetchone() is None
            return Publisher(frozen, snapshot, epoch).verify()

    dest = tmp_path / "state"
    with CurrentArchive(source, dest) as run, ThreadPoolExecutor(max_workers=1) as pool:
        run.publish({"item": 1}, {}, lambda: 0)
        run.publish({"item": 2}, {}, lambda: 0)
        previous = run.points.head
        ticket = run.db.freeze(3, None, defer_integrity=True)
        run.db.backup_to(image, ticket)
        result = pool.submit(verify)
        try:
            assert opened.wait(15)
            run.db.thaw(ticket)
            run.db.execute("INSERT INTO evaluation_counts VALUES('later', 1)")
        finally:
            mutated.set()
        assert result.result() == previous["inputs"]["roots"]
        with pytest.raises(RuntimeError, match="not frozen"):
            run.db.prepare_marker(ticket, tmp_path / "marker", b"{}")
        new = run.db.freeze(3, None)
        try:
            with pytest.raises(RuntimeError, match="stale frozen"):
                run.db.prepare_marker(ticket, tmp_path / "marker", b"{}")
        finally:
            run.db.thaw(new)
        assert len(run.points._records()) == 2
        assert not (tmp_path / "marker").exists()
    with CurrentArchive(source, dest) as restored:
        assert restored.generation == 2
        assert restored.db.execute("SELECT n FROM evaluation_counts WHERE key='later'").fetchone() is None


def test_checkpoint_increasing_history_exercises_real_saves(tmp_path):
    pytest.importorskip("pyarrow.parquet")
    from scripts.checkpoint_scale import trial

    result = trial(tmp_path, "repeated", 128, 2)
    assert result["counts"]["audit_events"] == 128
    assert result["counts"]["template_keys"] == 6
    assert result["resumed"] == 3
    assert result["steps"] == 2
    for row in result["saves"]:
        assert row["counters"]["verified_imported_events"] == 128
        assert row["counters"]["verified_template_keys"] == 6
        assert row["work_bytes"] > 0
        assert row["examples"] == 16
        assert sum(p["counters"].get("verified_file_bytes", 0) for p in row["phases"].values()) == (
            row["counters"]["verified_file_bytes"])
        assert row["phases"]["evidence_pair"]["counters"].get("evidence_written_bytes", 0) == (
            row["counters"].get("evidence_written_bytes", 0))
        assert "verify_publication" in row["phases"]
        assert "verify_imported" in row["phases"]
        assert "publication_roots" in row["phases"]
        assert 0 < row["frozen_ns"] <= row["wall_ns"]
        assert 0 < row["counters"]["verified_integrity_ns"] <= row["phases"]["verify_ledger"]["wall_ns"]
        assert row["counters"]["publication_reuses"] >= 1
        if row["generation"] == 2:
            assert row["counters"]["publication_expansions"] == row["counters"]["publication_rebuilds"] == 1
            assert row["counters"]["evidence_written_bytes"] > 0
        else:
            assert row["counters"]["publication_rebuild_reuses"] == 1
            assert row["counters"].get("publication_expansions", 0) == 0
            assert row["counters"]["evidence_reused_bytes"] == result["saves"][0]["counters"]["evidence_written_bytes"]


def test_compact_checkpoint_witness_rejects_changes_without_row_growth(catalog, tmp_path):
    from fixtures.publication import SHORT, evaluated
    from oeis_learn import compact, publication
    from oeis_learn.timing import CoordinatorTiming

    snapshot, evaluate = evaluated(catalog, tmp_path)
    timing = CoordinatorTiming(True)
    cache = publication.CheckpointSeals(timing)
    with closing(_native.Store(":memory:")) as db:
        owner = Publisher(db, snapshot)
        db.execute("BEGIN IMMEDIATE")
        _native.create_evidence_store(db)
        db.execute("CREATE TABLE selection_history(proposal TEXT PRIMARY KEY,history TEXT)")
        compact.enable_active(db)
        _native.install_occurrences(db)
        db.execute("COMMIT")
        ids = owner.publish(publication.prepare(*evaluate()))
        expected = owner.verify()
        for _ in range(2):
            assert owner.roots(seals=cache) == owner.verify(seals=cache) == expected
        assert timing.counters["publication_expansions"] == 1
        assert timing.counters["publication_rebuilds"] == 1
        db.execute("UPDATE learning_state SET step=step+1")
        assert owner.verify(seals=cache) == owner.verify() != expected
        assert timing.counters["publication_rebuilds"] == 1
        for sql in ("UPDATE evidence_objects SET payload=zeroblob(length(payload)) WHERE kind='wasm'",
                    "UPDATE proposal_profiles SET data='{}'",
                    "DELETE FROM current_examples WHERE entry='"+SHORT+"'"):
            db.execute("SAVEPOINT fault")
            key = _native.training_seal(db, scope="publication_inputs")
            assert db.execute(sql).rowcount
            if not sql.startswith("DELETE"):
                assert _native.training_seal(db, scope="publication_inputs") != key
            with pytest.raises(ValueError):
                owner.verify(seals=cache)
            db.execute("ROLLBACK TO fault")
            db.execute("RELEASE fault")
            assert owner.verify(seals=cache) == owner.verify()
        owner.publish(withdraw=[ids[SHORT]])
        withdrawn = owner.verify()
        assert owner.roots(seals=cache) == owner.verify(seals=cache) == withdrawn
        assert withdrawn["membership"] != expected["membership"]
        db.execute("CREATE TABLE IF NOT EXISTS extension_observations(verdict TEXT PRIMARY KEY, observation TEXT)")
        db.execute("INSERT INTO extension_observations VALUES(?,?)", (ids[SHORT], "same"))
        before = owner.roots(seals=cache)
        db.execute("UPDATE extension_observations SET observation=?", (b"same",))
        assert owner.verify(seals=cache) == owner.verify() != before


def test_partial_ledger_check_misses_damage_outside_work_tables(tmp_path):
    """A locally consistent work queue cannot attest to the whole backup."""
    path = tmp_path/"work.sqlite"
    with closing(_native.Store(path)) as db:
        db.execute("CREATE TABLE audit_sample(n TEXT UNIQUE)")
        db.execute("INSERT INTO audit_sample VALUES('control-point')")
        db.execute("CREATE TABLE queued_sample(n INTEGER)")
    # Keep the table and its index individually readable, but disagreeing.
    raw = path.read_bytes()
    assert raw.count(b"control-point") == 2
    path.write_bytes(raw.replace(b"control-point", b"altered-point", 1))
    with closing(_native.Store(path, readonly=True, immutable=True)) as frozen:
        assert frozen.execute("PRAGMA integrity_check(queued_sample)").fetchone() == ("ok",)
        assert frozen.execute("PRAGMA quick_check").fetchone() == ("ok",)
        with pytest.raises(ValueError, match="SQLite integrity"):
            frozen.verify_ledger()


def test_warm_save_rechecks_physical_copy_and_retry(stopped_publication, tmp_path, monkeypatch):
    from oeis_learn import migration, review

    old = stopped_publication
    path, stage = tmp_path/"installed", tmp_path/"stage"
    args = old.state, old.catalog, path
    preview = migration.migrate(*args, stage=stage, layout="sqlite")
    migration.migrate(*args, preview["digest"], stage=stage)
    with CurrentArchive(old.catalog, path) as run:
        points = run.points
        review.checkpoint(run)
        head = points.head
        install = points._install

        def alter(path, **fields):
            if fields["field"] == "work":
                # Corrupt the copy before its file digest is taken. A later
                # stamp check alone cannot distinguish this from a valid save.
                with closing(_native.Store(path)) as db:
                    assert db.execute("UPDATE recipient_sources SET source=source||' '").rowcount
            return install(path, **fields)

        with monkeypatch.context() as patch:
            patch.setattr(points, "_install", alter)
            with pytest.raises(ValueError, match="changed membership"):
                review.checkpoint(run)
        assert points.head == head and len(points._records()) == 2
        review.checkpoint(run)
        assert points.head["generation"] == 3
        assert points.head["inputs"]["roots"] == run.publisher.verify()
    with CurrentArchive(old.catalog, path) as cold:
        assert cold.generation == 3 and not cold.rejected
        assert cold.publisher.verify() == cold.points.head["inputs"]["roots"]
