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
