"""Continuous application screens measure releases on disposable source clones."""

import json
import os

import pytest

from assessment.short.application import run
from assessment.trial_replay import opening
from assessment.trial_workstation import ROUTES
from oeis_learn import _native, workers
from oeis_learn import run as owner

PLAN = dict(manager="python", runtime="reference", split=[1, 1, 1], warmup=3, pages=14)


@pytest.mark.parametrize(
    "change",
    [
        dict(manager="other"),
        dict(runtime="other"),
        dict(runtime="indexed"),
        dict(solver="cv100_z3"),
        dict(split=[1, 1]),
        dict(split=[True, 1, 1]),
        dict(warmup=0),
        dict(pages=-1),
    ],
)
def test_invalid_window_before_activation(change, tmp_path):
    with pytest.raises(ValueError, match="application"):
        run(tmp_path, tmp_path, PLAN | change, device="cpu")


def test_private_application_windows(trial_source, monkeypatch, capsys):
    original = workers.worker, owner.Workers, owner.RecoveryWorker
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")

    def unexpected(*args, **kwargs):
        pytest.fail("steady-state screen must not save, drain, or install handoff instrumentation")

    monkeypatch.setattr(owner.Run, "save", unexpected)
    monkeypatch.setattr(owner.Run, "drain", unexpected)

    from oeis_learn.handoffs import Handoffs

    monkeypatch.setattr(Handoffs, "__init__", unexpected)
    arms = [("python", "reference"), ("rust", "reference")]
    if hasattr(_native, "configure_indexed"):
        arms.extend([("python", "pooled"), ("rust", "pooled")])
    signatures = set()
    for manager, runtime in arms:
        state = trial_source.clone(f"{manager}-{runtime}")
        arm = PLAN | dict(manager=manager, runtime=runtime)
        result = run(state, trial_source.catalog, arm, device="cpu")
        assert all(result[k] == v for k, v in arm.items())
        assert result["end_ns"] - result["start_ns"] == result["ns"] > 0
        assert result["thread_ns"] > 0 and result["cpu_ns"] > 0
        assert result["relay_ns"] is None or result["relay_ns"] >= 0
        assert result["deferral_ns"] >= 0
        assert result["page_ns"][0] == arm["pages"]
        assert result["deferral_wait_ns"][0] == result["deferrals"]
        assert result["proposals"] > 0 and result["optimizer_steps"] > 0
        assert result["worker_failures"] == result["replacements"] == 0
        assert result["completed"] == sum(r["completed"] for r in result["stages"].values())
        assert result["completed"] > 0
        assert result["phase_ns"]["release_page"][0] > 0
        assert set(result["stages"]) == set(ROUTES)
        for stage, row in result["stages"].items():
            assert row["opening"] + row["entered"] == row["closing"] + row["exited"]
            assert row["exited"] == row["completed"]
            queued = result["queued"][stage]
            assert queued["peak"] >= max(queued["opening"], queued["closing"])
        assert result["stages"]["fast"]["entered"] >= result["proposals"]
        assert "A000001" not in json.dumps(result, allow_nan=False)
        signatures.add(result["opening"])
        assert opening(state) == opening(trial_source.state)
        assert (workers.worker, owner.Workers, owner.RecoveryWorker) == original
        assert os.environ["OEIS_HANDOFF_METRICS"] == os.environ["OEIS_PHASE_TIMING"] == "1"
    assert len(signatures) == 1
    progress = capsys.readouterr().out
    assert "warmup" in progress and "measured" in progress


def test_deferrals_do_not_advance_pages(monkeypatch):
    from types import SimpleNamespace

    from assessment.short import application

    sync = []
    app = SimpleNamespace(
        device=SimpleNamespace(type="cuda"),
        timing=SimpleNamespace(pages=91),
        workers=SimpleNamespace(queues={"solver": []}),
        proposal_deferrals=21,
        proposal_deferral_seconds=1.0,
    )
    releases = iter([False, False, True, False, True])

    def batch():
        if next(releases):
            app.timing.pages += 1
            app.workers.queues["solver"].append(0)
        else:
            app.proposal_deferrals += 1
            app.proposal_deferral_seconds += 0.001

    app.batch = batch
    monkeypatch.setattr(application.torch.cuda, "synchronize", sync.append)
    peak = {}
    pages, waits, _ = application._advance(app, "measured", 2, peak)
    assert len(pages) == 2 and waits == [1_000_000] * 3
    assert peak == {"solver": 2} and sync == [app.device]
