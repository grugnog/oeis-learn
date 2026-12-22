"""The opt-in worker changes only general solver jobs in the benchmark."""

import json
import os
from contextlib import closing
from copy import deepcopy
from functools import partial
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from assessment.short import application, live_solver
from assessment.solver import challenger
from oeis_learn import _native, workers
from oeis_learn.native_workers import NativeWorkers

SOURCE = "(program (return (mul (param.get p0) (param.get p0))))"


def job(cursor=1):
    # Only the second visible term was selected on this retry.
    return dict(
        structure=SOURCE,
        prompt=dict(terms=[["-1", "10"], ["0", "9"]]),
        subset=[1],
        cursor=cursor,
    )


def require_trial():
    pytest.importorskip("cvc5")
    if not hasattr(_native, "trial_fit"):
        pytest.skip("trial extension required")


def test_wrong_binding_stops_before_publication(monkeypatch):
    if not hasattr(_native, "trial_fit"):
        pytest.skip("trial extension required")
    monkeypatch.setattr(
        challenger,
        "solve",
        lambda *a, **kw: dict(outcome="fitted", engine_calls=1, assignment=["2"]),
    )
    with pytest.raises(ValueError, match="binding"):
        live_solver.fit(job())


def test_cvc5_timeout_falls_back_and_preserves_the_retry(monkeypatch):
    if not hasattr(_native, "trial_fit"):
        pytest.skip("trial extension required")

    def timed_out(problem, seconds, *, units):
        assert 0 < seconds <= 0.1 and units == 1_000_000
        return dict(outcome="timeout", engine_calls=1, assignment=[])

    monkeypatch.setattr(challenger, "solve", timed_out)
    fit, counts = live_solver.fit(job())
    assert fit["outcome"] == "fitted" and abs(int(fit["assignment"][0])) == 3
    assert counts["cvc5_calls"] == counts["z3_calls"] == 1
    assert counts["fallbacks"] == counts["rescued"] == 1


def test_native_worker_replacement_and_fast_path():
    require_trial()
    entry = partial(live_solver.worker, indexed=(32, True, True))
    activity = live_solver.Activity()

    def submit(pool, stage, cursor):
        pool.submit(stage, job(cursor))
        end = monotonic() + 20
        replies = []
        while pool.depth() and monotonic() < end:
            replies.extend(pool.poll(0.1))
        [(s, request, answer, error)] = replies
        assert (s, request["cursor"], error) == (stage, cursor, None)
        assert set(answer) == {"structure", "assignment", "ground", "outcome"}
        return answer

    with (
        patch.object(workers, "worker", entry),
        closing(NativeWorkers(None, fast_workers=1, solver_workers=1, check_workers=1)) as pool,
        activity.observe(pool),
    ):
        assert submit(pool, "fast", 1)["outcome"] == "needs_solver"
        assert submit(pool, "solver", 2)["outcome"] == "fitted"
        activity.begin()
        slot = next(s for s in pool.slots if s.lane == "solver")
        pid = slot.process.pid
        os.kill(pid, 9)
        for _ in range(100):
            pool.poll(0.05)
            if slot not in pool.slots:
                break
        assert next(s for s in pool.slots if s.lane == "solver").process.pid != pid
        assert submit(pool, "solver", 3)["outcome"] == "fitted"
        counts = activity.results()
        assert counts["completed"] == counts["cvc5_calls"] == 1
        assert counts["outcomes"] == {"fitted": 1}


def test_missing_policy_receipt_or_worker_exception_cannot_count_as_a_solve():
    slot = SimpleNamespace(stage="solver", active=[job()])
    pool = SimpleNamespace(receive=lambda *a: None)
    with live_solver.Activity().observe(pool):
        for answer in [None, dict(outcome="fitted")]:
            with pytest.raises(ValueError, match="solver"):
                pool.receive(slot, "done", [answer], (42, "failed"))


def test_validate_activity_rejects_unsubstantiated_counts():
    counts = dict(
        completed=2,
        cvc5_calls=1,
        fallbacks=1,
        z3_calls=1,
        rescued=1,
        cvc5_overruns=0,
        outcomes={"fitted": 1, "unsupported": 1},
    )
    row = dict(
        solver="cv100_z3",
        stages={"solver": {"completed": 2, "failed": 0}},
        solver_activity=counts,
    )
    live_solver.validate_activity(row)
    for key, value in (
        ("completed", 1),
        ("cvc5_calls", 3),
        ("cvc5_calls", True),
        ("fallbacks", 0),
        ("rescued", 2),
        ("z3_calls", -1),
        ("outcomes", {"unknown": 2}),
        ("outcomes", {}),
    ):
        with pytest.raises(ValueError):
            live_solver.validate_activity(dict(row, solver_activity=dict(counts, **{key: value})))
    with pytest.raises(ValueError):
        live_solver.validate_activity(dict(row, solver="z3"))
    with pytest.raises(ValueError):
        live_solver.validate_activity(dict(solver="cv100_z3"))
    live_solver.validate_activity(dict(solver="z3"))


def test_candidate_application_on_private_state(trial_source):
    require_trial()
    arm = dict(
        manager="rust",
        runtime="pooled",
        split=[1, 2, 2],
        warmup=6,
        pages=40,
        solver="cv100_z3",
        coverage=True,
    )
    before = deepcopy(arm)
    original = workers.worker
    metrics = application.run(trial_source.clone("live"), trial_source.catalog, arm, device="cpu")
    assert before == arm and workers.worker is original
    assert metrics["solver"] == "cv100_z3"
    live_solver.validate_activity(metrics)
    activity = metrics["solver_activity"]
    assert activity["completed"] == metrics["stages"]["solver"]["completed"] > 0
    assert "param.get" not in json.dumps(activity)
    arm["solver"] = "z3"
    control = application.run(
        trial_source.clone("reference"), trial_source.catalog, arm, device="cpu"
    )
    assert control["solver"] == "z3" and "solver_activity" not in control


def test_wrong_arm_rejected_before_opening():
    arm = dict(
        manager="rust",
        runtime="pooled",
        split=[1, 2, 2],
        warmup=1,
        pages=1,
        solver="cv100_z3",
        coverage=True,
    )
    for edits in (dict(solver="cvc5"), dict(runtime="indexed"), dict(manager="python")):
        with pytest.raises(ValueError, match="configuration"):
            application.run(None, None, dict(arm, **edits), device="cpu")
