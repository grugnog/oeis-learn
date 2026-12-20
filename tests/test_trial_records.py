import json

import pytest

from assessment.trial_records import Attempt, canonical, digest, freeze, reusable, validate_builds


@pytest.mark.parametrize("helper", ["assessment/replay_sampler.py", "assessment/sampler_validation.py"])
def test_sampler_helpers_are_part_of_the_reviewed_measurement(monkeypatch, helper):
    from pathlib import Path

    from assessment import trial_hip
    from assessment.trial_workstation import ROOT, schedule

    expected = schedule("screen")
    original = Path.read_bytes

    def changed(path):
        raw = original(path)
        return raw + b"\n# changed" if path == ROOT / helper else raw

    monkeypatch.setattr(Path, "read_bytes", changed)
    assert schedule("screen")["reader"] != expected["reader"]
    monkeypatch.setattr(trial_hip, "git", lambda *args: pytest.fail("stale plan reached Git checks"))
    with pytest.raises(ValueError):
        trial_hip.pins(expected)


@pytest.mark.parametrize("change", ["dependencies", "solver", "writer", "device", "binary", "flags"])
def test_preflight_and_guest_refuse_a_changed_build_at_the_pinned_revision(monkeypatch, change):
    from copy import deepcopy

    from test_trial_screen import simulated_builds

    from assessment import trial_builds as builds
    from assessment.trial_workstation import schedule

    plan = schedule("screen")
    frozen = simulated_builds(plan)
    record = frozen["records"]["K"]
    actual = {k: v for k, v in record.items() if k not in ("flags", "reader", "controller")}
    monkeypatch.setattr(builds, "installed", lambda: actual)
    builds.verify_installed(record, plan, "K")
    altered = deepcopy(record)
    if change == "solver":
        altered["solver"]["seconds"] = 31
    elif change == "dependencies":
        altered["dependencies"]["libraries"] = "7" * 64
    else:
        altered[change] = "7" * 64
    with pytest.raises(ValueError):
        builds.verify_installed(altered, plan, "K")
    frozen["records"]["K"] = altered
    if change != "binary":
        frozen["probe"] = digest(frozen["records"])
    with pytest.raises(ValueError):
        builds.check_records(plan, frozen)


def test_seal_types_and_factor_whitelist(tmp_path):
    import torch

    assert canonical({"x": 2**300, "a": True}) == canonical({"a": True, "x": 2**300})
    values = [
        0,
        False,
        0.0,
        -0.0,
        "0",
        b"0",
        [0],
        (0,),
        torch.tensor(0),
        torch.tensor([0]),
        torch.tensor([0], dtype=torch.int8),
    ]
    assert len({digest(v) for v in values}) == len(values)
    with pytest.raises(ValueError):
        canonical([float("nan")])
    build = dict(
        commit="a" * 40,
        binary="b" * 64,
        dependencies={"torch": "2"},
        flags=[],
        solver="z3",
        writer="reference",
        device="cpu",
        runtime="local",
        controller="c" * 40,
        reader="c" * 64,
    )
    validate_builds(build, dict(build, binary="c" * 64), {"binary"})
    for changed in (dict(solver="other"), dict(writer=None), dict(commit="a")):
        with pytest.raises(ValueError):
            validate_builds(build, dict(build, **changed), {"commit"})
    path = tmp_path / "manifest.json"
    freeze(path, dict(build=build, order=["r", "c"], contract=1))
    for change in (dict(contract=2), dict(order=["c", "r"]), dict(build={})):
        with pytest.raises(ValueError):
            freeze(path, dict(dict(build=build, order=["r", "c"], contract=1), **change))


def test_resume_binds_numbered_parent_and_all_outputs(tmp_path):
    key = digest("case")
    interrupted = Attempt(tmp_path, "control", key)
    assert not reusable(tmp_path, "control", key)
    a = Attempt(tmp_path, "control", key)
    a.stage("measure")
    (a.path / "data").write_text("numbers")
    receipt = a.finish("completed", {"guard": False})
    assert a.number == 2 and interrupted.path.exists()
    for _ in range(2):
        assert reusable(tmp_path, "control", key) == receipt
    assert not reusable(tmp_path, "control", digest("changed"))
    child = Attempt(tmp_path, "other", digest(receipt))
    child.finish("completed", {"outcome": "crash"})
    assert reusable(tmp_path, "other", digest(receipt))["result"]["outcome"] == "crash"
    (a.path / "data").write_text("changed")
    assert not reusable(tmp_path, "control", key)
    changed = dict(receipt, number=3)
    assert not reusable(tmp_path, "other", digest(changed))
    (child.path / "receipt.json").write_text(json.dumps(changed))
    assert not reusable(tmp_path, "other", digest(receipt))
