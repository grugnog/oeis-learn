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

    names = ("publication_roots", "evidence_pair", "verify_imported", "verify_ledger",
             "verify_transition", "verify_publication", "verify_steps", "verify_training", "retire")
    phases = {name: [num+1, num] for num, name in enumerate(names)}
    assert profile_review.phases(dict(phases, private=[9, 0])) == phases
    assert set(phases) <= profile_review.STORAGE
    counters = {"verified_imported_events": 5, "verified_template_logical_bytes": 450,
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
        assert row["phases"]["verify_publication"]["decodes"]["bytes"] > 0
