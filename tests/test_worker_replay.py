"""Regression cases for cursor ownership under queue pressure and slot reuse."""

from contextlib import closing

import pytest

from oeis_learn.workers import Workers
from oeis_learn import _native
from worker_fixture import handle


def test_mixed_queues_keep_cursors_and_prioritize_stateful(monkeypatch):
    stages = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")
    with closing(Workers(None, handler=handle, solver_workers=1, check_workers=2)) as pool:
        # Consume one job per assigned slot at each tick so a selection cannot
        # hide skipped, duplicated or reordered cursors behind a final drain.
        monkeypatch.setattr(pool, "_send", lambda *_: None)
        for i in range(97):
            pool.submit(stages[i % 6], dict(cursor=i, audit_id=i, block=False))
        expected = {k: list(range(i, 97, len(stages))) for i, k in enumerate(stages)}
        for tick in range(40):
            if tick == 3:
                pool.add_worker("check")
            pool.dispatch(fast_only=tick == 0)
            if tick == 0:
                assert [s.stage for s in pool.slots] == ["fast", "", "", ""]
            if tick == 1:
                assert [s.stage for s in pool.slots] == ["fast", "stateful", "admit", "cross_admit"]
            assert pool.pending_probes() == set(expected["stateful"])
            assert [j["cursor"] for _, j in pool.pending()] == sorted(
                i for stage in stages[:-1] for i in expected[stage]
            )
            for slot in pool.slots:
                assert len(slot.active) <= 8
                if slot.active:
                    queue = expected[slot.stage]
                    cursor = slot.active.popleft()["cursor"]
                    if slot.lane in ("fast", "solver"):
                        assert cursor == queue[0]
                    queue.remove(cursor)
        assert not any(expected.values())
        assert not pool.depth() and not pool.jobs


def test_stale_completion_cannot_pop_a_reassigned_slot():
    s = _native.Scheduler()
    i = s.open(101, "solver")
    s.submit("solver", 0)
    s.submit("solver", 1)
    s.assign(i, 101, "solver", [0, 1])
    assert s.complete(i, 101) == 0
    s.retire(i, 101)
    assert s.open(102, "solver") == i
    s.assign(i, 102, "solver", [1])
    with pytest.raises(ValueError):
        s.complete(i, 101)
    assert s.pending(["solver"]) == [("solver", 1)]
    assert s.complete(i, 102) == 1
