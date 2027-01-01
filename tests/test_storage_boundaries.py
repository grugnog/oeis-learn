"""Portable recovery data and build-specific migration approvals have different lifetimes."""

from pathlib import Path

import pytest

from fixtures.storage_oracle import inventory, legacy
from oeis_learn import migration, recovery_inventory, state
from oeis_learn.evaluation import CurrentArchive


ENTRY = "A000001"


def test_stopped_reader_keeps_scoring_assets_and_ordered_extras(stopped_publication):
    root = stopped_publication.state
    before = inventory(root)
    with migration._read(root) as source:
        assert isinstance(source, migration.Source)
        assert source.assets == before
        assert source.receipt["scoring"] == {"1": "generation-00000001.pt", "2": "generation-00000002.pt"}
        # Read the normalized tables independently, including the raw occurrence payload.
        records = migration._legacy_records(source, pages=None, batch_size=2)
        for ((key, data, guest, revoked), extra), saved in zip(records, legacy(source), strict=True):
            assert (key, guest, revoked, extra) == (saved["key"], saved["guest"], False, saved["original"][0])
            assert data["binding"] == saved["binding"]
            assert data["history"] == saved["history"]
            check = saved["payload"]["qualification"]
            assert data["qualification"] == dict(check, checked_indices=tuple(check["checked_indices"]))
        migration._unchanged(source)
    assert inventory(root) == before


def test_only_the_producing_build_can_apply_but_readers_can_relocate(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    stage, destination = tmp_path / "stage", tmp_path / "installed"
    args = old.state, old.catalog, destination
    pytest.importorskip("pyarrow.parquet")
    source = inventory(old.state)
    preview = migration.migrate(*args, stage=stage, layout="parquet", rows=128, shard_groups=8)
    sealed = inventory(stage)
    digest = migration.matching._digest

    def changed_module(path):
        return "0" * 64 if path.name == "state.py" else digest(path)

    with monkeypatch.context() as patch:
        patch.setattr(migration.matching, "_digest", changed_module)
        with pytest.raises(ValueError, match="incompatible migration build"):
            migration.migrate(*args, preview["digest"], stage=stage)
    assert not destination.exists() and inventory(stage) == sealed
    assert inventory(old.state) == source
    for settings in (dict(layout="inline"), dict(layout="shared"), dict(layout="sqlite"), dict(rows=64),
                     dict(shard_groups=2)):
        with pytest.raises(ValueError, match="layout"):
            migration.migrate(*args, preview["digest"], stage=stage, **settings)
        assert inventory(old.state) == source and inventory(stage) == sealed and not destination.exists()
    applied = migration.migrate(*args, preview["digest"], stage=stage)
    assert applied["reconciled"] == preview["expected"]
    moved = destination.rename(tmp_path / "portable")
    stage.rename(tmp_path / "offline-stage")
    old.state.rename(tmp_path / "offline-source")
    before = inventory(moved)
    status = state.saved_status(moved, ENTRY)
    replay = state.replay(old.catalog, moved, ENTRY, generation=1)
    assert [row["membership"] for row in replay] == ["support", "active", "active", "active"]
    assert all(row["outcome"] == "pass" and row["generation"] == 1 for row in replay)
    assert [(row["audit_id"], row["recorded"]) for row in replay] == [
        (row["audit_id"], row["qualification"]) for row in status["qualifications"]]
    prior, = migration.history(moved)["retained"]
    with migration._read(Path(prior["path"])) as rollback:
        assert prior["scoring"] == rollback.receipt["scoring"]
        assert rollback.assets == preview["rollback"]["assets"]
    assert inventory(moved) == before


def test_cleanup_reports_an_incomplete_second_census(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as archive:
        archive.publish({}, {}, lambda: 0)
    unknown = path / "operator"
    unknown.write_bytes(b"keep")
    points = state.RecoveryPoints(path)
    inspected = points.cleanup_report()
    assert inspected["retained"] == ["unknown file ownership"]
    assert inspected["remaining_allocated_bytes"] == unknown.stat().st_blocks * 512
    census = recovery_inventory.census
    observations = []

    def interrupted(*args, **kwargs):
        observations.append(kwargs["verified"])
        if len(observations) == 2:
            raise OSError("lost accounting")
        return census(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(recovery_inventory, "census", interrupted)
        result = points.cleanup_report(apply=True)
    assert observations == [True, True]
    assert result["status"] == "deferred" and not result["inventory_complete"]
    assert result["reasons"] == ["Physical census incomplete (lost accounting)"]
    assert points.cleanup_report() == inspected
    assert unknown.read_bytes() == b"keep"


def test_relocated_rotations_continue_from_either_independent_save(stopped_publication, tmp_path):
    """A surviving save must train and publish again with its partner offline."""
    from contextlib import closing
    import shutil

    from fixtures.storage_replay import learner_proof
    from oeis_learn import evidence
    from oeis_learn.run import Run

    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    before = inventory(old.state)
    stage, installed = tmp_path/"stage", tmp_path/"installed"
    args = old.state, old.catalog, installed
    preview = migration.migrate(*args, stage=stage, layout="parquet")
    migration.migrate(*args, preview["digest"], stage=stage)
    source = old.state.rename(tmp_path/"offline-source")
    stage.rename(tmp_path/"offline-stage")
    moved = installed.rename(tmp_path/"relocated")
    original_score = evidence.score_model(moved, 1)
    replay = state.replay(old.catalog, moved, ENTRY, generation=1)
    assert replay and all(item["outcome"] == "pass" for item in replay)

    def train(path):
        return closing(Run(old.catalog, path, "cpu", fast_workers=1, solver_workers=1, check_workers=1))

    with train(moved) as run:
        points = run.archive.points
        first = run.archive.db.execute("SELECT step FROM learning_state").fetchone()[0]+1
        saves = {}
        for generation in range(2, 5):
            run.update_learner(8, 8)
            run.save(periodic=True)
            run.settle_checkpoint()
            assert points.head["generation"] == generation
            saves[generation] = points.work_path(points.head).relative_to(moved)
    assert saves[3] != saves[4]

    # From the fallback, repeat the interrupted update before doing the
    # same new work. Both branches should reach byte-equivalent learner state.
    proofs = []
    for surviving, missing in ((4, 3), (3, 4)):
        private = shutil.copytree(moved, tmp_path/f"surviving-{surviving}")
        (private/saves[missing]).unlink()
        with train(private) as run:
            assert run.archive.generation == surviving
            for _ in range(5-surviving):
                run.update_learner(8, 8)
            run.save()
            head = run.archive.points.head
            assert head["generation"] == 5 and head["parent"][0] == surviving
        with train(private) as resumed:
            assert resumed.archive.points.head == head
            proofs.append(learner_proof(resumed.learner, resumed.learning_rng, resumed.archive.view, first, first+3))
        # Retirement replaces the optimizer bundle with a weights-only file.
        # Score, canonical weight digest and all other model facts must agree.
        score = evidence.score_model(private, 1)
        assert score == dict(original_score, file=score["file"], sha256=score["sha256"])
        assert state.RecoveryPoints.digest(resumed.archive.points.root/score["file"]) == score["sha256"]
        assert state.replay(old.catalog, private, ENTRY, generation=1) == replay
    assert proofs[0] == proofs[1]
    rollback = (moved/"history"/"epoch-0").rename(tmp_path/"rollback")
    with migration._read(rollback) as prior:
        assert prior.assets == preview["rollback"]["assets"] == before
    assert inventory(source) == before
