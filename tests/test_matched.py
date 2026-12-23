"""Phase 21 compares sealed builds, including a routine publication and restart."""

import runpy
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from assessment.short import application, guest, host, matched, report
from assessment.trial_records import CONTROL
from assessment.trial_replay import opening
from oeis_learn import _native


def test_matched_plan_and_reference_build():
    args = runpy.run_path("scripts/benchmark-007.py")["parse"](["matched"])
    plan = report.schedule(args.mode)
    assert [(a["block"], a["variant"]) for a in plan["arms"]] == [
        (1, "R"),
        (1, "C"),
        (2, "C"),
        (2, "R"),
        (3, "R"),
        (3, "C"),
    ]
    for arm in plan["arms"]:
        assert arm["split"] == [2, 12, 14]
        assert arm["seconds"] == 3900 and arm["warmup"] == 24000
        assert arm["manager"] == ("python" if arm["variant"] == "R" else "rust")
    assert CONTROL == "f44cd6b86818a9b5d16122113c5531be424a2a7a"
    original = Path("Dockerfile").read_text()
    control = host.recipe(original, "matched-control")
    candidate = host.recipe(original, "matched")
    assert control.split("FROM scratch")[0] == original.split("FROM scratch")[0]
    assert "cache-trial" not in control and "cache-trial" in candidate
    for data in (control, candidate):
        assert data.index("COPY --from=wheels") < data.index("--no-index /wheels/*.whl")
        assert "RUN --mount=type=bind,from=wheels" not in data


@pytest.mark.parametrize("control", [True, False])
def test_installed_wheel_checks_revision_features_and_solver(control, monkeypatch):
    revision = CONTROL if control else "a" * 40
    wheel = SimpleNamespace(build_revision=lambda: revision, solver_work_limit=lambda: 1_000_000)
    if not control:
        wheel.trial_fit = wheel.configure_indexed = object()
        wheel.ParentPool = wheel.LoopPool = wheel.shared_work = object()
    monkeypatch.setattr("oeis_learn._native", wheel)
    guest.check_wheel(revision, control=control)
    with pytest.raises(ValueError, match="reference"):
        guest.check_wheel("b" * 40, control=True)
    for key, replacement in (
        ("build_revision", lambda: None),
        ("solver_work_limit", lambda: 42),
        ("trial_fit", object()),
        ("configure_indexed", object()),
        ("ParentPool", object()),
        ("LoopPool", object()),
        ("shared_work", object()),
    ):
        with monkeypatch.context() as change:
            if not control and key not in ("build_revision", "solver_work_limit"):
                change.delattr(wheel, key)
            else:
                change.setattr(wheel, key, replacement, raising=False)
            with pytest.raises(ValueError, match=key) as error:
                guest.check_wheel(revision, control=control)
            assert revision in str(error.value)


def test_cached_reference_probed_by_digest_before_copy(tmp_path, monkeypatch):
    image = "sha256:" + "e" * 64
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[1:3] == ["image", "exists"]:
            return host.subprocess.CompletedProcess(cmd, 0)
        return host.subprocess.CompletedProcess(cmd, 1, stdout="wrong wheel details")

    monkeypatch.setattr(host.subprocess, "run", run)
    monkeypatch.setattr(host, "inspect_image", lambda tag, runtime: image)
    with pytest.raises(RuntimeError, match="wrong wheel details"):
        host.build(tmp_path, "a" * 40, "matched-control")
    _, probe = calls
    assert image in probe and CONTROL in probe
    assert "--network=none" in probe and "--device" not in probe and "--volume" not in probe


@pytest.mark.skipif(not hasattr(_native, "shared_work"), reason="trial wheel")
def test_matched_publication_and_exposure(trial_source, monkeypatch):
    plan = report.schedule("matched")
    proof = opening(trial_source.state)
    ref, candidate = plan["arms"][:2]
    # Compress the time and catalog gates only in this CPU fixture.
    arms = [dict(a, warmup=8, split=[2, 1, 2], seconds=1, min_warmup=0) for a in (ref, candidate)]
    original = application.owner.Run.maybe_save

    def periodic(app):
        if app.archive.generation == proof["generation"]:
            app.last_save -= 3600
        return original(app)

    monkeypatch.setattr(application.owner.Run, "maybe_save", periodic)
    data = {}
    for arm in arms:
        state = trial_source.clone(arm["variant"])
        m = application.run(state, trial_source.catalog, arm, device="cpu")
        m["restart"] = application.reopen(
            state, trial_source.catalog, arm, m["checkpoint"], device="cpu"
        )
        assert m["routine"][0]["generation"] == proof["generation"] + 1
        assert m["checkpoint"]["generation"] > m["routine"][0]["generation"]
        assert sum(m["value"]["fanout"]) == m["coverage"]["hit_probes"]
        assert opening(trial_source.state) == proof
        data[arm["name"]] = m
    assert len(report.compare(arms, data)["C/R"]["submissions_per_s_gain"]) == 1
    # The new plan is one observation. It cannot estimate control variation.
    single = [dict(a, **({"native_loops": True} if a["variant"] == "C" else {})) for a in arms]
    result = report.compare(single, data)["C/R"]
    assert result["single_gain"] == result["submissions_per_s_gain"][0]
    assert result["rate_screen"] == "unreplicated" and "reference_spread" not in result
    six = [dict(a, warmup=8, split=[2, 1, 2], seconds=1, min_warmup=0) for a in plan["arms"]]
    repeat = {a["name"]: deepcopy(data["app-1-" + a["variant"]]) for a in six}
    stats = report.compare(six, repeat)["C/R"]
    assert len(stats["submissions_per_s_gain"]) == 3
    assert stats["reference_spread"] == 0
    assert stats["median_gain"] == stats["submissions_per_s_gain"][0]
    exit_save = repeat["app-1-C"]["checkpoint"]
    exit_save.update(causes={"solver_wall_timeout": 1}, worker_failures=1)
    assert "unexpected_failure" not in report.compare(six, repeat)["C/R"]["review_flags"]
    exit_save["causes"] = {"transport_timeout": 1}
    assert "unexpected_failure" in report.compare(six, repeat)["C/R"]["review_flags"]
    repeat["app-1-C"]["samples"][-1][4] += 1
    with pytest.raises(ValueError, match="coordinates"):
        report.compare(six, repeat)
    for field, invalid in [
        ("routine", []),
        ("samples", []),
        ("causes", {"unknown": 1}),
        ("value", {}),
        ("active_s", 0.5),
        ("split", [2, 1, 1]),
        ("variant", "R"),
        ("opening", "0" * 64),
    ]:
        bad = deepcopy(data)
        bad[arms[1]["name"]][field] = invalid
        with pytest.raises(ValueError):
            report.compare(arms, bad)


def test_pause_sensitivity_excludes_entire_intervals_and_withholds_missing_data():
    # Four intervals. The second contains a routine save and the third GC.
    second = 10**9
    start = 100 * second
    m = {
        "active_s": 20.01,
        "start_ns": start,
        "ns": 20 * second,
        "proposals": 100,
        "samples": [
            [5 * i * second, 0, 0, 0, n, 0, 0, int(i >= 2)]
            for i, n in enumerate([0, 30, 40, 50, 100])
        ],
        "routine": [{"generation": 1, "ns": second}],
        "stalls": {
            "missing": 0,
            "collections": 1,
            "events": [{"start_ns": start + 12 * second, "end_ns": start + 13 * second}],
        },
    }
    clear = matched.between_pauses(m)
    assert clear == {"intervals": 2, "wall_s": 10, "submissions": 80, "proposals_per_second": 8}
    m["stalls"]["missing"] = 1
    assert matched.between_pauses(m) is None
