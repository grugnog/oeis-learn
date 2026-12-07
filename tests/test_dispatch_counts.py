from collections import deque
from queue import SimpleQueue
from contextlib import closing
import time
from types import SimpleNamespace

import pytest

from oeis_learn.timing import CoordinatorTiming
from oeis_learn.workers import Workers
from worker_fixture import handle


@pytest.mark.parametrize("fast_only", [False, True])
def test_dispatch_counts_and_order(fast_only):
    pool = Workers.__new__(Workers)
    pool.timing = CoordinatorTiming(True)
    pool.fast_enqueued = {}
    pool.capture = pool.index_path = None
    pool.handler = object()
    pool.ordinary_since_optional = 8
    pool.queues = {s: deque() for s in ("fast", "visible", "admit", "cross_admit")}
    pool.slots = [SimpleNamespace(lane=lane, active=deque(), requests=SimpleQueue())
                  for lane in ("fast", "check", "fast", "check", "fast")]
    pool.dispatch(fast_only=fast_only)
    assert pool.timing.counters["lane_count_slots"] == 0
    pool.slots[2].active.append({"cursor": -1})
    for stage, n in (("fast", 7), ("visible", 6), ("cross_admit", 3)):
        pool.queues[stage].extend({"cursor": i} for i in range(n))
    pool.dispatch(fast_only=fast_only)
    assert [[j["cursor"] for j in s.active] for s in pool.slots] == [
        [0, 1, 2, 3], [] if fast_only else [0], [-1],
        [] if fast_only else list(range(6)), [4, 5, 6]]
    if not fast_only:
        assert [pool.slots[i].stage for i in (1, 3)] == ["cross_admit", "visible"]
    assert pool.timing.counters["lane_count_slots"] == len(pool.slots) * (1 if fast_only else 2)


def test_sampled_worker_handoffs_preserve_results_and_solver_deadline(monkeypatch):
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(Workers(None, fast_workers=1, solver_workers=1, check_workers=1,
                         handler=handle, timing=timing)) as pool:
        stages = ("fast", "solver", "visible")
        for i, stage in enumerate(stages):
            pool.submit(stage, dict(cursor=i, block=False))
        results = []
        deadline = time.monotonic() + 30
        while pool.depth() and time.monotonic() < deadline:
            results.extend(pool.poll(.05))
        assert sorted((s, j["cursor"], a, e) for s, j, a, e in results) == sorted(
            (s, i, i, None) for i, s in enumerate(stages))
        report = timing.handoffs.snapshot(pool)
        assert set(r["stage"] for r in report["recent"]) == set(stages)
        for stage in stages:
            assert report["counts"][stage + ".completed"] == 1
            assert report["counts"][stage + ".busy_slot_ns"] > 0
            for metric in ("native_ns", "queue_ns", "delivery_ns", "collection_ns", "ready_refill_ns"):
                assert sum(report["histograms"][stage + "." + metric].values()) == 1


@pytest.mark.parametrize("drain_each", [False, True])
def test_fast_relay_wakes_for_an_empty_queue_and_preserves_replies_before_exit(drain_each):
    from oeis_learn.workers import relay

    requests, replies = SimpleQueue(), SimpleQueue()
    requests.put(("fast", [{"cursor": 1}, {"cursor": 2}]))
    frames = [("started", 1, None), ("done", ["first"], None), ("started", 2, None)]
    stream = iter(frames)
    observed, wakes = [], []

    def drain():
        while not replies.empty():
            observed.append(replies.get_nowait())

    def recv():
        if drain_each:
            drain()
        try:
            return next(stream)
        except StopIteration:
            raise EOFError from None

    pipe = SimpleNamespace(send=lambda msg: None, recv=recv, close=lambda: None)
    relay(pipe, requests, replies, lambda: wakes.append(True), None, 30, None)
    drain()
    assert observed == [*frames, ("closed", None, None)]
    assert len(wakes) == (4 if drain_each else 2)
