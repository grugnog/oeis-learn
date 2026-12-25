"""Regression cases for cursor ownership under queue pressure and slot reuse."""

from contextlib import closing

import pytest

from oeis_learn.workers import Workers
from oeis_learn import _native
from worker_fixture import handle


def test_mixed_queues_keep_cursors_under_repeated_dispatch(monkeypatch):
    stages = ("fast", "solver", "evaluation")
    with closing(Workers(None, handler=handle, solver_workers=1, check_workers=2)) as pool:
        # Consume one job per assigned slot at each tick so a selection cannot
        # hide skipped, duplicated or reordered cursors behind a final drain.
        monkeypatch.setattr(pool, "_send", lambda *_: None)
        for i in range(97):
            pool.submit(stages[i % len(stages)], dict(cursor=i, block=False))
        expected = {k: list(range(i, 97, len(stages))) for i, k in enumerate(stages)}
        for tick in range(40):
            if tick == 3:
                pool.add_worker("check")
            pool.dispatch(fast_only=tick == 0)
            if tick == 0:
                assert [s.stage for s in pool.slots] == ["fast", "", "", ""]
            if tick == 1:
                assert [s.stage for s in pool.slots] == ["fast", "solver", "evaluation", "evaluation"]
            assert [j["cursor"] for _, j in pool.pending()] == sorted(
                i for stage in stages for i in expected[stage]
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


def test_evaluation_spool_crosses_socket_limit_and_lost_callback_can_retry(tmp_path):
    from types import SimpleNamespace
    from oeis_learn import native_workers

    lease = SimpleNamespace(queue="check", work_id="binding", owner="worker", epoch=3, attempt=1, cursor=6)
    path = tmp_path / "advance"
    payload = b"position" * (native_workers.MAX // 8 + 1)
    frames = native_workers.frame_advance(lease, payload)
    assert len(frames) > 2
    assert native_workers.frame_advance(lease, payload, staging=path) is None
    with pytest.raises(ValueError):
        native_workers.receive_advance(lease, [frames[1], frames[0], *frames[2:]], pytest.fail)
    frames.clear()
    def publish(data, checksum):
        assert data == payload
        raise OSError("publish interrupted")
    with pytest.raises(OSError, match="publish interrupted"):
        native_workers.receive_advance(lease, native_workers.read_frames(path), publish)
    assert native_workers.receive_advance(lease, native_workers.read_frames(path),
                                          lambda data, checksum: checksum if data == payload else None)
    with path.open("r+b") as f:
        f.truncate(path.stat().st_size - 1)
    with pytest.raises(ValueError, match="truncated"):
        native_workers.receive_advance(lease, native_workers.read_frames(path), pytest.fail)
