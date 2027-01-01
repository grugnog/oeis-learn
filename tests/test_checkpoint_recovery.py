"""A controlled missing save must not weaken the ordinary restart check."""

from pathlib import Path
import json

import pytest

from fixtures.storage_oracle import inventory
from scripts import checkpoint_recovery as drill, swap_migrated_run as swap, verify_migrated_run as base


def test_relocate_and_save_from_each_survivor(stopped_publication, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from oeis_learn import migration

    old = stopped_publication
    before = inventory(old.state)
    seed = tmp_path/"seed"
    seed.mkdir()
    stage = tmp_path/"stage"
    args = old.state, old.catalog, seed/"state"
    preview = migration.migrate(*args, stage=stage, layout="parquet")
    migration.migrate(*args, preview["digest"], stage=stage)
    state = seed/"state"
    build = dict(image="sha256:"+"b"*64, build=dict(revision="a"*40))
    marker = Path(json.loads((state/"installation.json").read_bytes())["marker"])
    reviewed = base.digest(["a"*40, "b"*64, "hip", marker.stem[17:]])
    monkeypatch.setattr(swap.checkpoint_overlap, "receipt", lambda: dict(installation=reviewed))
    swap.review(state, build)
    with pytest.raises(ValueError, match="different installation"):
        swap.review(state, dict(build, image="c"*64))
    shard = next((state/"recovery").glob("*.0.parquet"))
    missing = shard.rename(tmp_path/"missing")
    with pytest.raises(FileNotFoundError):
        swap.review(state, build)
    missing.rename(shard)
    original = old.state.rename(tmp_path/"offline")
    stage.rename(tmp_path/"offline-stage")
    space = dict(image_bytes=1, after_copy=1, reserve_bytes=0, save_inodes=32)
    start = drill.seed(seed, old.catalog, "cpu", space, None)
    assert start["replay"]["rows"] and start["replay"]["generation"] == 1
    offline = seed.rename(tmp_path/"seed-offline")
    unchanged = inventory(offline)
    branches = []
    for generation in (3, 2):
        case = tmp_path / f"copy-{generation}"
        case.mkdir()
        damage = drill.relocate(offline, case, start, generation, space)
        assert damage["shards"] == start["inventory"]["shards"] > 0
        landing = case/"home/oeis-state"
        assert (landing/"migration.json").is_file()
        assert not (case/"state").exists()
        assert not (landing/"history").exists()
        assert not (landing/"current.sqlite").exists()
        if generation == 2:
            with pytest.raises(ValueError, match="missing expected"):
                base.open_run(case, old.catalog, "cpu", generation=2, state=landing)
        continued = drill.survive(case, old.catalog, "cpu", space, start, generation)
        assert continued["generation"] == 4 and continued["parent"][0] == generation
        reopened = drill.reopen(case, old.catalog, "cpu", start, continued)
        assert reopened["replay"] == start["replay"]
        assert reopened["checkpoint"]["generation"] == 4
        branches.append(reopened)
        assert inventory(offline) == unchanged
    drill.compare(branches)
    assert inventory(original) == before
    branches[-1]["checkpoint"]["weights"] = "0"*64
    with pytest.raises(ValueError, match="diverged"):
        drill.compare(branches)


def test_trial_containers_mount_only_selected_copy(tmp_path):
    script = Path(base.__file__).resolve()
    for action in ("seed", "survive", "reopen"):
        args = base.container(tmp_path, Path("/catalog"), "a"*40, "b"*64, script,
                              device="cpu", recovery=action)
        mounts = [args[i+1] for i, v in enumerate(args) if v == "--mount"]
        assert [m for m in mounts if ",readonly" not in m] == [f"type=bind,src={tmp_path},dst=/trial"]
        assert not any("/installed" in m for m in mounts)
        assert "--network=none" in args and "--timeout" not in args
        assert args[-1] == action
        if action != "seed":
            assert "HOME=/trial/home" in args
    with pytest.raises(ValueError):
        base.container(tmp_path, Path("/catalog"), "a"*40, "b"*64, script,
                       device="cpu", recovery="survive", installed=tmp_path)


def test_failed_check_cannot_release_a_success_report(tmp_path, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def protected(work, parent, *, exchanged):
        assert not exchanged
        yield ()
        raise ValueError("protected inputs changed")

    def successful_guests(out, result, approved):
        result.update(space={"reserve_bytes": 0}, phase="restart")

    monkeypatch.setattr(base, "protected", protected)
    monkeypatch.setattr(drill, "exercise", successful_guests)
    with pytest.raises(ValueError, match="protected inputs changed"):
        drill.verify(tmp_path/"work", tmp_path)
    report, = tmp_path.glob("oeis-recovery.*/recovery.json")
    result = json.loads(report.read_bytes())
    assert result["status"] == "failed" and result["phase"] == "recheck protected inputs"


def test_explicit_command_and_direction_are_required(tmp_path):
    for entry, args in ((swap.main, []), (swap.main, ["--to-default", str(tmp_path),
                                                        "--undo-before-training", str(tmp_path)]),
                        (drill.main, [str(tmp_path)]), (drill.main, ["--approved-copy", "relative"])):
        with pytest.raises(SystemExit) as error:
            entry(args)
        assert error.value.code == 2
    assert not list(tmp_path.iterdir())
