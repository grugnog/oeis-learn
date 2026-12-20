"""Use the live Python owner as a scheduler oracle on fixed events."""

from collections import deque
from types import SimpleNamespace
from queue import SimpleQueue

from oeis_learn.workers import Workers
from oeis_learn import _native


def test_native_decisions_at_the_release_gate():
    stages = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")
    lanes = ["fast", "solver", "check", "check"]
    native = _native.Scheduler()
    pool = Workers.__new__(Workers)
    pool.handler = object()
    pool.run_id = pool.timing = pool.index_path = None
    pool.ordinary_since_optional = 0
    pool.queues = {s: deque() for s in stages}
    pool.slots = [
        SimpleNamespace(
            lane=lane,
            active=deque(),
            requests=SimpleQueue(),
            stage="",
            incarnation="a",
            batch=0,
            process=SimpleNamespace(pid=42),
        )
        for lane in lanes
    ]
    for i in range(97):
        stage = stages[i % 6]
        pool.queues[stage].append(i)
        native.submit(stage, i)
    for tick in range(40):
        if tick == 3:
            lanes.append("check")
            pool.slots.append(
                SimpleNamespace(lane="check", active=deque(), requests=SimpleQueue(), stage="")
            )
        busy = [bool(s.active) for s in pool.slots]
        assignments = native.dispatch(lanes, busy, tick == 0)
        pool.dispatch(fast_only=tick == 0)
        assert assignments == [
            (i, s.stage, list(s.active)) for i, s in enumerate(pool.slots) if s.active and not busy[i]
        ]
        assert native.ordinary == pool.ordinary_since_optional
        for stage in stages:
            assert native.snapshot(stage) == list(pool.queues[stage])
        for slot in pool.slots:
            if slot.active:
                slot.active.popleft()
    assert not pool.depth()


def test_external_event_oracle_and_first_drift():
    from assessment.trial_workers import replay_events
    from assessment.trial_replay import compare
    from oeis_learn.native_workers import NativeWorkers

    expected = replay_events(Workers)
    actual = replay_events(NativeWorkers)
    assert compare(expected, actual) is None
    i = next(i for i, r in enumerate(actual) if len(r["callbacks"]) > 1)
    for replacement in (actual[i]["callbacks"][::-1], actual[i]["callbacks"] * 2):
        changed = actual.copy()
        changed[i] = dict(actual[i], callbacks=replacement)
        assert compare(expected, changed)["field"].startswith(f"[{i}].callbacks")


def test_stale_slot_with_reused_pid_has_no_credit():
    import pytest

    s = _native.Scheduler()
    i = s.open(101, "solver")
    s.submit_many("solver", [0, 1])
    s.assign(i, 101, "solver", [0, 1])
    assert s.take(i, 101, 1) == [0]
    s.retire(i, 101)
    assert s.open(102, "solver") == i
    with pytest.raises(ValueError):
        s.take(i, 101, 1)
    assert s.pending(["solver"]) == [("solver", 1)]
