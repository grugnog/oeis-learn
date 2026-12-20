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
                SimpleNamespace(
                    lane="check", active=deque(), requests=SimpleQueue(), stage=""
                )
            )
        busy = [bool(s.active) for s in pool.slots]
        assignments = native.dispatch(lanes, busy, tick == 0)
        pool.dispatch(fast_only=tick == 0)
        assert assignments == [
            (i, s.stage, list(s.active))
            for i, s in enumerate(pool.slots)
            if s.active and not busy[i]
        ]
        assert native.ordinary == pool.ordinary_since_optional
        for stage in stages:
            assert native.snapshot(stage) == list(pool.queues[stage])
        for slot in pool.slots:
            if slot.active:
                slot.active.popleft()
    assert not pool.depth()
