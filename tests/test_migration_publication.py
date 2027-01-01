"""Verify publication boundaries on the actual stopped and closed files."""
import os

import pytest

from oeis_learn import migration_install
from oeis_learn import migration, state
from oeis_learn import migration_source, migration_stage
from fixtures.storage_oracle import inventory


@pytest.mark.parametrize("change", ["retained", "marker", "learner", "prompt", "stage", "shard", "lock", "journal"])
def test_cold_restore_handoff(stopped_publication, tmp_path, monkeypatch, change):
    old = stopped_publication
    stage, new = tmp_path/"a/b/stage", tmp_path/"c/d/new"
    args = old.state, old.catalog, new
    source = inventory(old.state)
    approved = migration.migrate(*args, stage=stage)
    verify = migration_install._verify

    def alter(catalog, partial, expected):
        answer = verify(catalog, partial, expected)
        if change == "journal":
            (old.state/"requests.sqlite-wal").write_bytes(b"late")
        elif change == "lock":
            lock = old.state/"publisher.lock"
            lock.rename(old.state/"first.lock")
            lock.touch()
        elif change == "marker":
            (partial/"migration.json").unlink()
        else:
            recovery = state.RecoveryPoints(partial)
            row = recovery._marker(recovery._records()[0])
            target = {"retained":partial/"history/epoch-1/prompts/projection.json",
                      "prompt":partial/"prompts/projection.json", "stage":stage/"work.sqlite",
                      "learner":recovery.learner_path(row)}.get(change)
            if change == "shard":
                target = next((partial/"recovery").glob("*.parquet"))
            changed = bytearray(target.read_bytes())
            changed[-1] ^= 1
            target.write_bytes(changed)
        return answer

    monkeypatch.setattr(migration_install, "_verify", alter)
    with pytest.raises(ValueError, match="changed|migration|stopped|WAL"):
        migration.migrate(*args, approved["digest"], stage=stage)
    assert not new.exists()
    if change == "journal":
        (old.state/"requests.sqlite-wal").unlink()
    if change == "lock":
        (old.state/"first.lock").replace(old.state/"publisher.lock")
    assert inventory(old.state) == source


def test_missing_scratch_and_newer_watermark(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    new, stage = tmp_path/"new", tmp_path/"cut"
    args = old.state, old.catalog, new
    digest = migration.migrate(*args, stage=stage)["digest"]
    with monkeypatch.context() as m:
        m.setattr(migration_install, "_verify", lambda *_: (_ for _ in ()).throw(InterruptedError()))
        with pytest.raises(InterruptedError):
            migration.migrate(*args, digest, stage=stage)
    partial = tmp_path/".new.migrating"
    (partial/"current.sqlite").unlink()
    result = migration.migrate(*args, digest, stage=stage)
    assert result["expected"] == result["reconciled"] and (new/"current.sqlite").exists()
    (new/"recovery-generation").write_bytes(b"published/v1 0000000000000002\n")
    with pytest.raises(ValueError, match="advanced|watermark"):
        migration.migrate(*args, digest, stage=stage)


@pytest.mark.parametrize("damage", ["switch.pending", "requests.sqlite-journal", "requests.sqlite-wal", "publisher.lock"])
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
        migration_stage.sync_tree(tmp_path)


@pytest.mark.parametrize("stage", [False, True])
def test_default_estimate_prices_staged_parquet(stopped_publication, tmp_path, stage):
    src = stopped_publication
    result = migration.migrate(src.state, src.catalog, tmp_path/"new",
                               stage=tmp_path/"cut" if stage else None, estimate=True)
    assert result["requested_storage"]["layout"] == "parquet"
    assert "upper" in result["scenarios"] and not (tmp_path/"cut").exists()


@pytest.mark.parametrize("options", [
    dict(estimate=True, resume=True), dict(resume=True, digest="0"*64),
    dict(estimate=True, digest="0"*64), dict(inspect_only=True),
    dict(rows=True), dict(shard_groups=9), dict(retire_loop_probes=1),
    dict(layout="expanded"), dict(inspect_only=True, resume=True),
])
def test_invalid_transition_never_opens_inputs(tmp_path, monkeypatch, options):
    monkeypatch.setattr(migration_source, "read", lambda *a, **kw: pytest.fail("opened source"))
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


def test_stopped_restore_shares_head_proof_only_with_identical_inventory(stopped_publication, tmp_path,
                                                                        monkeypatch):
    old = stopped_publication
    args = old.state, old.catalog, tmp_path/"installed"
    stage = tmp_path/"stage"
    report = migration.migrate(*args, stage=stage)
    migration.migrate(*args, report["digest"], stage=stage)
    verified = []
    check = state.RecoveryPoints._verify_image

    def record(self, db, row, *rest):
        verified.append(row["generation"])
        return check(self, db, row, *rest)

    monkeypatch.setattr(state.RecoveryPoints, "_verify_image", record)
    with migration_source.read(args[-1]) as source:
        assert verified == [1]
        migration_source.installed_assets(source, verify=False)
        migration_source.installed_assets(source, verify=True)
        assert verified == [1]
        source.restored_head = dict(source.restored_head, generation=2)
        with pytest.raises(ValueError, match="changed migration recovery head"):
            migration_source.installed_assets(source, verify=True)
    with migration_source.read(args[-1]):
        assert verified == [1, 1]
