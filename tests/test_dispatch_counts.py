from collections import deque
from queue import SimpleQueue
from types import SimpleNamespace

import pytest

from oeis_learn.timing import CoordinatorTiming
from oeis_learn.workers import Workers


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
