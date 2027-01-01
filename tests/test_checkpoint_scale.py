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

    names = ("prefetch_work", "publication_roots", "publication_inputs", "publication_expand", "publication_membership",
             "verify_references", "evidence_pair", "verify_imported", "verify_ledger",
             "verify_transition", "verify_publication", "verify_steps", "verify_training", "verify_projection", "retire")
    phases = {name: [num+1, num] for num, name in enumerate(names)}
    assert profile_review.phases(dict(phases, private=[9, 0])) == phases
    assert set(phases) <= profile_review.STORAGE
    counters = {"verified_integrity_ns": 9, "publication_reuses": 2, "verified_imported_events": 5, "verified_template_logical_bytes": 450,
                "reused_verified_file_bytes": 17, "evidence_written_bytes": 90, "new_work_image_bytes": 80,
                "publication_offer_hits": 19, "publication_offer_misses": 2, "settle_recheck_ns": 51,
                "range_index_bytes": 456, "range_changed_bytes": 93, "range_frames": 6,
                "checkpoint_expand_in_blocks": 8, "checkpoint_prefetch_cpu_ns": 5,
                "background_prefetch_work_ns": 9, "checkpoint_prefetch_bytes": 2,
                "checkpoint_references_cpu_ns": 8, "checkpoint_pack_out_blocks": 4, "checkpoint_wait_ns": 4, "checkpoint_queued_bytes": 5, "background_verify_ledger_ns": 9,
                "evidence_digest_hits": 32, "evidence_bounds_ns": 4, "checkpoint_deferred_bytes": 6}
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


def test_checkpoint_increasing_history_exercises_real_saves(tmp_path, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "scripts.evidence_pilot", None)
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
        for key in ("evidence_files", "evidence_inventory_ns", "evidence_bounds_ns", "evidence_paths_ns"):
            assert row["counters"][key] > 0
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
            key = db.publication_inputs()
            assert db.execute(sql).rowcount
            if not sql.startswith("DELETE"):
                assert db.publication_inputs() != key
            with pytest.raises(ValueError):
                owner.verify(seals=cache)
            db.execute("ROLLBACK TO fault")
            db.execute("RELEASE fault")
            assert owner.verify(seals=cache) == owner.verify()
        before_parts = timing.counters["publication_parts_reused"]
        owner.publish(withdraw=[ids[SHORT]])
        withdrawn = owner.verify()
        assert owner.roots(seals=cache) == owner.verify(seals=cache) == withdrawn
        assert withdrawn["membership"] != expected["membership"]
        assert timing.counters["publication_parts_reused"] == before_parts + 3
        # Proofs and offers can change independently of the binding.
        for kind in ("wasm", "offer", "proof"):
            db.execute("SAVEPOINT dictionary")
            changed = db.execute("UPDATE evidence_objects SET payload=zeroblob(length(payload)) WHERE kind=?", (kind,))
            if changed.rowcount:
                with pytest.raises(ValueError):
                    owner.verify(seals=cache)
            db.execute("ROLLBACK TO dictionary")
            db.execute("RELEASE dictionary")
            assert owner.verify(seals=cache) == withdrawn
        db.execute("CREATE TABLE IF NOT EXISTS extension_observations(verdict TEXT PRIMARY KEY, observation TEXT)")
        db.execute("INSERT INTO extension_observations VALUES(?,?)", (ids[SHORT], "same"))
        before = owner.roots(seals=cache)
        db.execute("UPDATE extension_observations SET observation=?", (b"same",))
        assert owner.verify(seals=cache) == owner.verify() != before

        # A second offer for an existing binding must invalidate its own
        # leaf, even when the original executable stays byte-for-byte equal.
        hits = timing.counters["publication_offer_hits"]
        misses = timing.counters["publication_offer_misses"]
        assert misses > 0
        prior = db.publication_inputs()
        owner.publish(publication.prepare(*evaluate(2)))
        updated = db.publication_inputs()
        assert updated[0] == prior[0] and updated[1] != prior[1]
        assert owner.roots(seals=cache) == owner.verify(seals=cache) == owner.verify()
        assert timing.counters["publication_offer_hits"] > hits
        assert timing.counters["publication_offer_misses"] > misses
        # The same proposal key cannot vouch for a changed projection.
        db.execute("SAVEPOINT projection")
        db.execute("UPDATE proposal_profiles SET data=json_set(data,'$.solver','other')")
        with pytest.raises(ValueError):
            owner.roots(seals=cache)
        db.execute("ROLLBACK TO projection")
        db.execute("RELEASE projection")
        assert owner.verify(seals=cache) == owner.verify()


def test_read_ahead_only_advises_existing_bytes_when_memory_is_available(tmp_path, monkeypatch):
    import os

    from oeis_learn import checkpoint_pages as pages

    path = tmp_path/"work"
    size = (2 << 20) + 7
    path.write_bytes(bytes(size))
    calls = []
    monkeypatch.setattr(os, "POSIX_FADV_WILLNEED", 3, raising=False)
    monkeypatch.setattr(os, "posix_fadvise", lambda fd, start, length, hint:
                        calls.append((start, length, hint)), raising=False)
    for available in (None, size-1):
        monkeypatch.setattr(pages, "available_memory", lambda: available)
        assert pages.prefetch(path) == 0
        assert calls == []
    monkeypatch.setattr(pages, "available_memory", lambda: size*2)
    assert pages.prefetch(path) == size
    assert calls == [(0, 1 << 20, 3), (1 << 20, 1 << 20, 3), (2 << 20, 7, 3)]
    monkeypatch.delattr(os, "posix_fadvise")
    assert pages.prefetch(path) == 0


def test_partial_ledger_check_misses_damage_outside_work_tables(tmp_path, monkeypatch):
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
    from oeis_learn import checkpoint_pages

    def refused(*args):
        raise OSError("unsupported hint")

    monkeypatch.setattr(checkpoint_pages, "available_memory", lambda: len(raw)*2)
    monkeypatch.setattr(checkpoint_pages.os, "posix_fadvise", refused, raising=False)
    assert checkpoint_pages.prefetch(path) == 0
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

        def truncate_ordinals(path, **fields):
            if fields["field"] == "work":
                with closing(_native.Store(path)) as db:
                    db.execute("PRAGMA foreign_keys=OFF")
                    assert db.execute("DELETE FROM audit_events WHERE ordinal=1").rowcount == 1
            return install(path, **fields)

        with monkeypatch.context() as patch:
            patch.setattr(points, "_install", truncate_ordinals)
            with pytest.raises(ValueError, match="sealed evidence boundary"):
                review.checkpoint(run)
        assert points.head == head and len(points._records()) == 2
        review.checkpoint(run)
        assert points.head["generation"] == 3
        assert points.head["inputs"]["roots"] == run.publisher.verify()
    with CurrentArchive(old.catalog, path) as cold:
        assert cold.generation == 3 and not cold.rejected
        assert cold.publisher.verify() == cold.points.head["inputs"]["roots"]


def test_replica_measurement_discriminates_reuse_damage_and_repair(tmp_path):
    import hashlib
    from oeis_learn import evidence_snapshots as replicas, state
    from oeis_learn.timing import CoordinatorTiming

    original = tmp_path/"block.parquet"
    original.write_bytes(b"payload")
    key = hashlib.sha256(original.read_bytes()).hexdigest()
    report = {"files": {original.name: [7, key]}}
    paths = replicas._paths(tmp_path, report, 0)
    target = paths[original.name]
    timer = CoordinatorTiming("summary")
    cache = {}

    def pair():
        with state.verified_files(timing=timer, previous=cache):
            return replicas._copy(tmp_path, paths, report, tmp_path, timing=timer)

    assert pair() == (7, 0)
    assert pair() == pair() == (0, 7)
    assert timer.counters["evidence_digest_hits"] == timer.counters["evidence_digest_misses"] == 1
    assert timer.counters["evidence_files"] == 3
    target.write_bytes(b"damaged")
    assert pair() == (7, 0)
    assert timer.counters["evidence_repairs"] == 1
    assert target.read_bytes() == original.read_bytes()
    replacement = tmp_path/"independent"
    replacement.write_bytes(b"corrupt")
    replacement.replace(target)
    with pytest.raises(ValueError, match="unowned"):
        pair()
    assert target.read_bytes() == b"corrupt"


def test_checkpoint_overlap_preserves_learning_work_and_shutdown(tmp_path):
    pytest.importorskip("pyarrow.parquet")
    from scripts.checkpoint_scale import trial

    runs = []
    for periodic in (True, False):
        root = tmp_path/str(periodic)
        root.mkdir()
        result = trial(root, "repeated", 64, 2, overlap_updates=2, periodic=periodic)
        assert result["resumed"] == 4 and result["steps"] == 5
        assert result["window"]["peak_sample_bytes"] > 0
        assert result["window"]["shutdown_ns"] > 0
        assert result["window"]["completed"]["fast.completed"] == 2
        for row in result["saves"]:
            assert row["outcome"] == "complete"
            assert row["examples"] == 32
            assert row["counters"]["verified_imported_events"] == 64
            if periodic:
                assert row["counters"]["checkpoint_queued_bytes"] > 0
                assert 0 < row["counters"]["checkpoint_background_ns"] <= row["counters"]["checkpoint_verification_lag_ns"]
                assert row["settle_ns"] > 0
        runs.append(result["proof"])
    assert runs[0] == runs[1]


def test_export_hash_reuse_is_inode_and_content_bound(tmp_path):
    from oeis_learn.state import RecoveryPoints, _observed, verified_files
    from oeis_learn.timing import CoordinatorTiming
    from scripts.checkpoint_scale import learner_costs

    cold, warm = learner_costs(tmp_path, 1, 1)
    assert cold["reads"] == 1 and cold["read_bytes"] == warm["bundle_bytes"]
    assert warm["reads"] == warm["read_bytes"] == 0
    learner = tmp_path/"learner"
    timer = CoordinatorTiming(True)
    proof = {_observed(learner): RecoveryPoints.digest(learner)}
    original, = proof.values()
    other = tmp_path/"other"
    other.write_bytes(learner.read_bytes())
    other.replace(learner)
    with verified_files(timing=timer, previous=proof):
        assert RecoveryPoints.digest(learner) == original
    assert timer.counters["verified_files"] == 1
    learner.write_bytes(b"x"*warm["bundle_bytes"])
    with verified_files(timing=timer, previous=proof):
        assert RecoveryPoints.digest(learner) != original
    assert timer.counters["verified_files"] == 2


@pytest.mark.parametrize("fault", [None, "backup", "intent", "sealed"])
def test_periodic_evidence_binds_the_original_cut(stopped_publication, tmp_path, monkeypatch, fault):
    """Intervening live work is legal. A modified copy or private file isn't."""
    import json

    from oeis_learn import migration, state
    from oeis_learn.run import Run

    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    path, stage = tmp_path/"installed", tmp_path/"stage"
    args = old.state, old.catalog, path
    preview = migration.migrate(*args, stage=stage, layout="parquet")
    migration.migrate(*args, preview["digest"], stage=stage)
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    with closing(Run(old.catalog, path, "cpu")) as run:
        points = run.archive.points
        expected = run.archive.publisher.roots()
        parent = points.head
        install = points._install

        def alter(path, **fields):
            if fields["field"] == "work":
                with closing(_native.Store(path)) as db:
                    assert db.execute("UPDATE recipient_sources SET source=source||' '").rowcount
            return install(path, **fields)

        if fault == "backup":
            monkeypatch.setattr(points, "_install", alter)
        run.save(periodic=True)
        pending = points.pending
        assert pending is not None
        assert points.head == parent and run.archive.generation == 1
        assert json.loads(pending.raw)["inputs"]["roots"]["evidence"] == {
            "publication_inputs": list(run.archive.db.publication_inputs())}
        assert not run.timing.counters["publication_expansions"]
        if fault == "backup":
            with pytest.raises(ValueError, match="publication inputs"):
                run.settle_checkpoint()
        else:
            result = pending.future.result(timeout=30)
            assert result.counters["background_prefetch_work_ns"] > 0
            assert "checkpoint_prefetch_bytes" in result.counters
            for phase in ("prefetch", "expand"):
                assert result.counters[f"checkpoint_{phase}_cpu_ns"] > 0
                assert f"checkpoint_{phase}_in_blocks" in result.counters
                assert f"checkpoint_{phase}_out_blocks" in result.counters
            assert result.counters["background_publication_expand_ns"] > 0
            assert result.counters["background_verify_projection_ns"] > 0
            assert result.counters["publication_offer_misses"] > 0
            assert result.counters["checkpoint_references_cpu_ns"] > 0
            assert result.counters["checkpoint_ledger_cpu_ns"] > 0
            assert "checkpoint_references_in_blocks" in result.counters
            # The frozen root is independent of later changes to the live writer.
            run.archive.db.execute("UPDATE recipient_sources SET source=source||' '")
            assert run.archive.publisher.roots() != expected
            if fault == "intent":
                pending.marker.write_bytes(b"{}")
            elif fault == "sealed":
                def change(phase):
                    if phase == "before_marker":
                        (pending.marker.parent/"sealed").write_bytes(b"{}")
                monkeypatch.setattr(points, "range_fault", change)
            if fault:
                with pytest.raises(ValueError, match="private checkpoint"):
                    run.settle_checkpoint()
            else:
                run.settle_checkpoint()
                assert points.head["inputs"]["roots"] == expected
                assert points.head["verified_metadata"] == state.metadata_seal(points.head)
                assert points.seals.receipts.capacity()[0] > 0
        if fault:
            assert points._failed and points.head == parent
        assert not pending.marker.exists()
    with closing(Run(old.catalog, path, "cpu")) as run:
        assert run.archive.generation == (1 if fault else 2)
        assert not run.archive.rejected
