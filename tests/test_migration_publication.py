"""Verify publication boundaries on the actual stopped and closed files."""
import os
from pathlib import Path

import pytest

from oeis_learn import migration, state
from fixtures.storage_oracle import inventory


@pytest.mark.parametrize("change", ["retained", "marker", "learner", "prompt", "stage", "shard", "lock", "journal"])
def test_cold_restore_handoff(stopped_publication, tmp_path, monkeypatch, change):
    old = stopped_publication
    stage, new = tmp_path/"a/b/stage", tmp_path/"c/d/new"
    args = old.state, old.catalog, new
    layout = "parquet" if change == "shard" else "sqlite"
    if layout == "parquet":
        pytest.importorskip("pyarrow")
    source = inventory(old.state)
    approved = migration.migrate(*args, stage=stage, layout=layout)
    verify = migration._verify

    def alter(catalog, partial, expected):
        answer = verify(catalog, partial, expected)
        if change == "journal":
            (old.state/"history/lineage.sqlite-wal").write_bytes(b"late")
        elif change == "lock":
            lock = old.state/"writer.lock"
            lock.rename(old.state/"first.lock")
            lock.touch()
        elif change == "marker":
            (partial/"migration.json").unlink()
        else:
            recovery = state.RecoveryPoints(partial)
            row = recovery._marker(recovery._records()[0])
            target = {"retained":partial/"history/epoch-0/archive.sqlite",
                      "prompt":partial/"prompts/projection.json", "stage":stage/"work.sqlite",
                      "learner":recovery.learner_path(row)}.get(change)
            if change == "shard":
                target = next((partial/"recovery").glob("*.parquet"))
            changed = bytearray(target.read_bytes())
            changed[-1] ^= 1
            target.write_bytes(changed)
        return answer

    monkeypatch.setattr(migration, "_verify", alter)
    with pytest.raises(ValueError, match="changed|migration|stopped|WAL"):
        migration.migrate(*args, approved["digest"], stage=stage)
    assert not new.exists()
    if change == "journal":
        (old.state/"history/lineage.sqlite-wal").unlink()
    if change == "lock":
        (old.state/"first.lock").replace(old.state/"writer.lock")
    assert inventory(old.state) == source


def test_missing_scratch_and_newer_watermark(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    new, stage = tmp_path/"new", tmp_path/"cut"
    args = old.state, old.catalog, new
    digest = migration.migrate(*args, stage=stage)["digest"]
    with monkeypatch.context() as m:
        m.setattr(migration, "_verify", lambda *_: (_ for _ in ()).throw(InterruptedError()))
        with pytest.raises(InterruptedError):
            migration.migrate(*args, digest, stage=stage)
    partial = tmp_path/".new.migrating"
    (partial/"current.sqlite").unlink()
    result = migration.migrate(*args, digest, stage=stage)
    assert result["expected"] == result["reconciled"] and (new/"current.sqlite").exists()
    (new/"recovery-generation").write_bytes(b"published/v1 0000000000000002\n")
    with pytest.raises(ValueError, match="advanced|watermark"):
        migration.migrate(*args, digest, stage=stage)


@pytest.mark.parametrize("damage", ["switch.pending", "archive.sqlite-journal", "archive.sqlite-wal", "writer.lock"])
def test_immutable_source_boundaries(stopped_publication, tmp_path, damage):
    old = stopped_publication
    path = old.state/damage
    if damage.endswith(".lock"):
        (tmp_path/"alias").hardlink_to(path)
    else:
        path.symlink_to(tmp_path/"absent")
    with pytest.raises(ValueError, match="stopped|pending|indirect|immutable"):
        migration.migrate(old.state, old.catalog, tmp_path/"dest", estimate=True)


def test_sync_tree_propagates_errors(tmp_path, monkeypatch):
    def walk(root, **kwargs):
        if kwargs.get("onerror"):
            kwargs["onerror"](PermissionError())
        return iter(())
    monkeypatch.setattr(os, "walk", walk)
    with pytest.raises(PermissionError):
        migration.migration_stage.sync_tree(tmp_path)


@pytest.mark.parametrize("stage", [False, True])
def test_default_estimate_prices_staged_sqlite(stopped_publication, tmp_path, stage):
    src = stopped_publication
    result = migration.migrate(src.state, src.catalog, tmp_path/"new",
                               stage=tmp_path/"cut" if stage else None, estimate=True)
    assert result["requested_storage"]["layout"] == "sqlite"
    assert "upper" in result["scenarios"] and not (tmp_path/"cut").exists()


def test_same_revision_uses_target_when_reference_is_inaccessible(stopped_publication, tmp_path):
    src = stopped_publication
    with migration._read(src.state) as source:
        source.summary["catalog_reference"] = "/missing/host/catalog"
        migration._predecessor(source, None, tmp_path/"new", catalog=src.catalog)
        assert source.previous_root == src.catalog
        assert source.receipt["predecessor_catalog"]["basis"] == "target_revision"


@pytest.mark.parametrize("options", [
    dict(estimate=True, resume=True), dict(resume=True, digest="0"*64),
    dict(estimate=True, digest="0"*64), dict(inspect_only=True),
    dict(rows=True), dict(shard_groups=9), dict(retire_loop_probes=1),
    dict(layout="expanded"), dict(inspect_only=True, resume=True),
])
def test_invalid_transition_never_opens_inputs(tmp_path, monkeypatch, options):
    monkeypatch.setattr(migration, "_read", lambda *a, **kw: pytest.fail("opened source"))
    with pytest.raises(ValueError):
        migration.migrate(tmp_path/"old", tmp_path/"cat", tmp_path/"new", stage=tmp_path/"s", **options)


def test_reserve_survives_lower_free_retry_and_grows_under_publication_lock(tmp_path, monkeypatch):
    from oeis_learn import migration_capacity as capacity, migration_io
    path = tmp_path/"reserve"
    roles = dict(work=tmp_path, temp=tmp_path)
    monkeypatch.setattr(capacity, "available", lambda _: 1000)
    first = capacity.Guard(roles, outstanding=1)
    first.bind(path, "test")
    with migration_io.locked_directory(tmp_path):
        first.protect(work=100)
    monkeypatch.setattr(capacity, "available", lambda _: 225)
    retry = capacity.Guard(roles, outstanding=1)
    retry.bind(path, "test", required=True)
    retry.check("test", dict(work=20, temp=5))
    with pytest.raises(ValueError, match="200 reserve"):
        retry.check("test", dict(work=20, temp=6))


def test_supplier_turnover_at_constant_credit():
    from oeis_learn.migration_impact import compare
    import io
    import json
    stream = io.BytesIO()
    fields = [("support", "A000001", "s", "[]", 26, 26)]
    for name, before, after in (("a", 1, 0), ("b", 0, 1)):
        fields.append(("supplier", "A000001", "s", json.dumps([[], name]), before, after))
    result = compare(fields, stream)
    assert result["membership"]["supplier"] == {"withheld": 1, "newly_eligible": 1}
    assert result["membership"]["credit"] == {"retained": 1}
    assert [json.loads(row)["supplier"] for row in stream.getvalue().splitlines()] == ["a", "b"]


def test_cli_uses_signed_same_revision_without_host_path(tmp_path, catalog, capsys):
    import json
    from fixtures.format6 import stopped
    from oeis_learn.cli import main

    def customize(db, bundle):
        bundle["best_visible"] = {"A000001": 10}
    old = stopped(catalog, tmp_path, customize=customize)
    assert main(["migrate", "--state", str(old.state), "--catalog", str(old.catalog), "--preview",
                 "--destination", str(tmp_path/"new"), "--stage", str(tmp_path/"stage")]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["pending"]["dropped_best"] == 0
    assert report["source"]["predecessor_catalog"]["basis"] == "target_revision"


def test_legacy_pending_visible_inputs_and_versions(tmp_path, catalog):
    import json
    from oeis_learn import _native, attribution, matching
    from fixtures.format6 import stopped

    entries = {entry: [(i, i) for i in range(32)] for entry in ("A000001", "A000002")}
    old = stopped(lambda _: catalog(entries), tmp_path)
    with migration._read(old.state) as source:
        queue = source.bundle["pending_search"]
        _, original = queue["jobs"][0]
        shape = original["structure"]
        fit = dict(outcome="fitted", structure=shape, assignment=[],
                   ground=_native.validate_assignment(shape, [], None, None))
        exe = json.loads(_native.frozen_package(shape, []))
        exe["rules"]["fuel"] = 10_000_000
        source.bundle["catalog_order_cursor"] = ("A000001", 0, 5)
        cross = dict(original["origin"], route=attribution.CROSS, source_entry="A000001", source_cursor=3)
        recipient = json.loads(_native.CatalogReader(str(old.catalog)).prompt("A000002"))
        queue["jobs"] = [("solver", dict(original, cursor=2)), ("visible", dict(original, cursor=3, fit=fit)),
                         ("fast", original), ("admit", dict(original, cursor=4, fit=fit, executable=exe)),
                         ("cross_admit", dict(original, cursor=5, fit=fit, executable=exe,
                                              origin=cross, prompt=recipient, reserved=True))]
        census = migration._pending_census(source, old.catalog)
        assert census["unknown_versions"] == 5 and census["converted"] == 3
        assert len(queue["jobs"]) == 5 and "model_version" not in original
        with migration.CurrentArchive(old.catalog, tmp_path/"test") as target:
            migration._pending(source, target)
            assert [job["cursor"] for _, job in queue["jobs"]] == [2,1]
            ready = queue["ready_fits"]
            assert [job["cursor"] for job in ready] == [3,4,5]
            assert all(job["origin"]["model_version_unknown"] for job in ready)
            assert ready[0]["origin"]["converted"]["subset"] == original["subset"]
            assert ready[2]["origin"]["source_cursor"] == 3
            assert not ready[2]["origin"]["converted"]["source_subset_known"]
            assert ready[1]["executable"]["rules"]["fuel"] == 10_000_000
            matching.validate_ready_fits(target.db, target.index, target.snapshot, ready, "fixture",
                                         5, {1,2}, source.summary["model_version"], "current")
            origin, version, _ = migration.provenance({}, target.index, "A000001", 2)
            assert origin["model_version_unknown"] and version == 2
            ready[2]["origin"]["source_cursor"] = 5
            with pytest.raises(ValueError, match="cross-target"):
                matching._validate_converted_fit(ready[2], target.index)
