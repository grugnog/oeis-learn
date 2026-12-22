"""Real growth, matched startup, ordinary publication and private restart."""

import runpy
from copy import deepcopy
from pathlib import Path

import pytest

from assessment.short import application, host, report
from assessment.trial_replay import opening
from oeis_learn import _native
from oeis_learn.autoscale import StartupScaler, WorkerResources


def test_finalist_is_two_live_windows_with_only_sizing_changed(tmp_path):
    cli = runpy.run_path("scripts/benchmark-007.py")
    args = cli["parse"](["finalist"])
    assert args.output == Path.home() / "oeis-007-finalist"
    u, i = report.schedule(args.mode)["arms"]
    assert u["split"] is None and i["split"] == [2, 12, 14]
    assert u | dict(name=i["name"], variant="I", split=i["split"]) == i
    assert (i["manager"], i["runtime"], i["solver"]) == ("rust", "pooled", "z3")
    assert i["coverage"] and i["pages"] == 12000 and i["warmup"] == 1200
    assert "cvc5==" not in host.recipe(Path("Dockerfile").read_text(), args.mode)
    for old, command in [
        (report.schedule("hip"), ["hip"]),
        (report.schedule("combined", compare_solvers=True), ["combined", "--compare-solvers"]),
    ]:
        with pytest.raises(SystemExit):
            cli["parse"](command)
        with pytest.raises(ValueError, match="historical"):
            host.run(tmp_path, tmp_path, old)


@pytest.mark.skipif(not hasattr(_native, "configure_indexed"), reason="trial worker runtime")
def test_rust_growth_and_disposable_restart(trial_source, monkeypatch):
    monkeypatch.setattr(WorkerResources, "cpu_capacity", staticmethod(lambda: 3))

    def pressure(self, pool, metrics):
        rows = {
            lane: dict(
                seconds=5,
                busy=0.85 if lane == "check" else 0.2,
                p95_queue_ms=45,
                median_service_ms=8,
                assigned_worker_s=0,
                queue_end=10,
                failures={},
            )
            for lane in ("solver", "check")
        }
        self.observe(rows, dict(cpu_headroom=2, minimum_available_bytes=2 << 30), pool.add_worker)

    monkeypatch.setattr(StartupScaler, "advance", pressure)
    plan = report.schedule("finalist", pages=16)
    u, i = plan["arms"]
    original = opening(trial_source.state)
    state = trial_source.clone("auto")
    m = application.run(state, trial_source.catalog, u, device="cpu")
    assert m["split"] == [2, 1, 2] and m["replacements"] == 0
    assert m["startup"]["scaling"]["reason"] == "budget"
    assert m["startup"]["pages"] == m["warmup"] >= u["warmup"]
    assert m["startup"]["end_ns"] <= m["start_ns"]
    assert m["stalls"]["longest"]["ns"] == m["page_ns"][-1]
    assert original == opening(trial_source.state)
    assert opening(state)["generation"] == original["generation"] + 1
    with pytest.raises(ValueError, match="checkpoint"):
        application.reopen(
            state, trial_source.catalog, u, m["checkpoint"] | dict(identity="a" * 64), device="cpu"
        )
    m["restart"] = application.reopen(state, trial_source.catalog, u, m["checkpoint"], device="cpu")
    assert m["checkpoint"]["continued_pages"] == m["restart"]["pages"] == 32
    data = {u["name"]: m}
    assert report.compare([u, i], data) == {}
    fixed = deepcopy(m)
    fixed["startup"]["scaling"] = None
    fixed["split"] = fixed["restart"]["split"] = i["split"]
    data[i["name"]] = fixed
    assert report.compare([u, i], data)["U/I"]["submissions_per_s_gain"] == [0.0]
    for path, value in [
        (["startup", "scaling", "settled"], False),
        (["startup", "scaling", "windows", 2, "add"], "solver"),
        (["startup", "pages"], 0),
        (["restart", "identity"], "b" * 64),
        (["restart", "pages"], 0),
        (["checkpoint", "continued_pages"], 0),
        (["checkpoint", "generation"], original["generation"]),
        (["stalls", "longest", "gc_ns"], -1),
        (["split"], [2, 2, 1]),
    ]:
        broken = deepcopy(data)
        d = broken[u["name"]]
        for key in path[:-1]:
            d = d[key]
        d[path[-1]] = value
        with pytest.raises(ValueError):
            report.compare([u, i], broken)


def test_only_owned_interrupted_restart_is_recovered(tmp_path, monkeypatch):
    from assessment import trial_hip

    cid = "d" * 64
    log = tmp_path / "attempts/app-1-I/0001/restart/guest.cid"
    log.parent.mkdir(parents=True)
    log.write_text(cid)
    calls = []
    monkeypatch.setattr(trial_hip.subprocess, "check_output", lambda *a, **k: "c" * 64)
    monkeypatch.setattr(trial_hip.subprocess, "run", lambda args, **kw: calls.append(args))
    with pytest.raises(trial_hip.Disrupted, match="ownership"):
        trial_hip.recover_guests(tmp_path)
    assert not calls
    monkeypatch.setattr(trial_hip.subprocess, "check_output", lambda *a, **k: cid)
    monkeypatch.setattr(trial_hip.hip, "check_containers", lambda paths, **kw: calls.append(paths))
    trial_hip.recover_guests(tmp_path)
    assert calls == [["podman", "stop", "--time", "20", cid], [log]]


def test_check_pressure_can_reach_fixed_allocation_without_forcing_it():
    scaler = StartupScaler(32)
    grown = []

    def observe(wait, headroom):
        rows = {
            lane: dict(
                seconds=5,
                busy=0.76 if lane == "check" else 0.37,
                p95_queue_ms=wait,
                median_service_ms=8,
                assigned_worker_s=52,
                queue_end=14,
                failures={},
            )
            for lane in ("check", "solver")
        }
        scaler.observe(
            rows, dict(cpu_headroom=headroom, minimum_available_bytes=4 << 30), grown.append
        )

    for _ in range(6):
        observe(55, 2.0)
    assert grown == ["check", "check"]
    for _ in range(4):
        observe(55, 0.5)
    assert scaler.split == (2, 12, 14) and scaler.reason == "headroom"
    for _ in range(6):
        observe(250, 3.0)
    assert scaler.split == (2, 12, 14)
