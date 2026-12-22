from contextlib import closing
import os
import signal
import time

import pytest

from oeis_learn.native_workers import NativeWorkers
from worker_fixture import handle


def run_jobs(pool):
    end = time.monotonic() + 20
    out = []
    while pool.depth() and time.monotonic() < end:
        out.extend(pool.poll(0.1))
    assert not pool.depth()
    return out


def test_native_child_and_replacement():
    with closing(
        NativeWorkers(None, handler=handle, fast_workers=1, solver_workers=1, check_workers=1)
    ) as pool:
        for i in range(25):
            pool.submit(("fast", "solver", "visible")[i % 3], dict(cursor=i, block=False))
        pool.add_worker("check")
        assert sorted(r[2] for r in run_jobs(pool)) == list(range(25))
        pid = pool.slots[0].process.pid
        os.kill(pid, signal.SIGKILL)
        for _ in range(100):
            pool.poll(0.05)
            if pool.slots[0].process.pid != pid:
                break
        assert pool.slots[0].process.pid != pid
    with pytest.raises(ChildProcessError):
        os.waitpid(pid, os.WNOHANG)


def stalled(reader, stage, jobs):
    if jobs[0].get("abrupt_exit"):
        os._exit(17)
    if jobs[0]["cursor"] == 1:
        time.sleep(4)
    return [j["cursor"] for j in jobs]


@pytest.mark.parametrize("stage", ["solver", "stateful"])
def test_watchdog_runs_through_owner_pause(stage):
    from oeis_learn.timing import CoordinatorTiming

    # Two batches in flight. One worker times out after starting its second
    # member. The other exits mid-job with no timeout or result frame.
    timer = CoordinatorTiming("summary")
    with closing(
        NativeWorkers(
            None, handler=stalled, fast_workers=1, check_workers=1,
            solver_workers=2, solver_fit_seconds=0.5, timing=timer,
        )
    ) as pool:
        children = [s.process for s in pool.slots if s.lane == "solver"]
        for i in range(6):
            pool.submit(stage, dict(cursor=i, abrupt_exit=i == 4))
        pool.dispatch()
        import gc

        gc.collect(2)
        # Keep the Python owner out of poll until both processes have exited.
        for child in children:
            child.join(10)
            assert not child.is_alive()
        rows = run_jobs(pool)
        # Prefix, failed member and retried peer stay ordered within a batch.
        cursors = [r[1]["cursor"] for r in rows]
        assert [i for i in cursors if i < 3] == [0, 1, 2]
        assert [i for i in cursors if i >= 3] == [3, 4, 5]
        rows.sort(key=lambda r: r[1]["cursor"])
        assert [r[2] for r in rows] == [0, None, 2, 3, None, 5]
        assert rows[1][3]["cause"] == stage + "_wall_timeout"
        assert rows[4][3] == "worker_failure"
        assert pool.flow[stage + ".lost"] == pool.flow[stage + ".timeout"] == 1
        assert pool.flow[stage + ".completed"] == 4
        assert pool.flow[stage + ".entered"] == pool.flow[stage + ".exited"] == 6
        assert pool.flow[stage + ".requeued"] == 2
        assert all(s.process not in children for s in pool.slots)
        assert not timer.solver_arrivals


def test_native_recovery_and_continuation(trial_source, monkeypatch):
    from oeis_learn import run
    from oeis_learn.native_workers import NativeRecoveryWorker
    from oeis_learn.state import saved_status

    clone = trial_source.clone("native")
    with monkeypatch.context() as m:
        m.setattr(run, "Workers", NativeWorkers)
        m.setattr(run, "RecoveryWorker", NativeRecoveryWorker)
        with run.Run(
            trial_source.catalog,
            clone,
            "cpu",
            archive_transfer=True,
            cross_target_matching=True,
        ) as learner:
            assert learner.workers.pending() and learner.decoded_pages
            learner.drain()
            learner.batch()
            learner.drain()
            version = learner.writer.version
    assert saved_status(clone)["save_generation"] == 3
    with closing(
        run.Run(
            trial_source.catalog,
            clone,
            "cpu",
            archive_transfer=True,
            cross_target_matching=True,
        )
    ) as restored:
        assert restored.writer.version == version and restored.decoded_pages


def partial(reader, stage, items):
    from socket import socket
    from oeis_learn.native_workers import HEADER

    if items[0]["cursor"] == 1:
        s = socket(fileno=0)
        s.sendall(HEADER.pack(1, 2, 1, time.monotonic_ns(), 4096) + b"unfinished")
        time.sleep(5)
    return [j["cursor"] for j in items]


def test_partial_body_and_peer_requeue():
    from oeis_learn.timing import CoordinatorTiming

    timer = CoordinatorTiming("summary")
    with closing(
        NativeWorkers(None, handler=partial, solver_fit_seconds=0.2, solver_workers=1, timing=timer)
    ) as pool:
        for i in range(1, 4):
            pool.submit("solver", dict(cursor=i, subset=[0], structure="private", prompt={"terms": [1]}))
        first, *peers = run_jobs(pool)
        assert first[3]["cause"] == "solver_wall_timeout"
        assert [r[2] for r in peers] == [2, 3]
        (outlier,) = timer.snapshot()["timeouts"]
        assert outlier["worker_peak_bytes"] > 0 and outlier["replacement_ns"] > 0
        assert "private" not in str(outlier)


def test_backpressure_and_watchdog_do_not_share_a_deadline(monkeypatch):
    with closing(NativeWorkers(None, handler=stalled, solver_fit_seconds=0.2, solver_workers=1)) as pool:
        fast = pool.slots[0]
        os.kill(fast.process.pid, signal.SIGSTOP)
        os.waitpid(fast.process.pid, os.WUNTRACED)
        pool.submit("fast", dict(cursor=0, payload=b"x" * 2**20))
        pool.submit("solver", dict(cursor=1))
        pool.dispatch()
        try:
            result = []
            end = time.monotonic() + 10
            while not result and time.monotonic() < end:
                result = pool.poll(0.02)
            assert result[0][3]["cause"] == "solver_wall_timeout"
        finally:
            os.kill(fast.process.pid, signal.SIGCONT)
        assert run_jobs(pool)[0][2] == 0


def test_native_loss_preserves_published_prefix(catalog, tmp_path, monkeypatch):
    from oeis_learn import run
    from worker_interrupt import exercise

    monkeypatch.setattr(run, "Workers", NativeWorkers)
    exercise(
        catalog({"A000001": [(i, i) for i in range(4)]}),
        tmp_path / "state",
        lambda pid: os.kill(pid, signal.SIGKILL),
    )


def test_stopped_large_intro_deadline_and_reaping():
    import sys
    from oeis_learn import _native

    io = _native.Supervisor()
    baseline = len(os.listdir("/proc/self/fd"))
    ident, pid = io.add(sys.executable, b"x" * 2**20)
    os.kill(pid, signal.SIGSTOP)
    os.waitpid(pid, os.WUNTRACED)
    start = time.monotonic()
    try:
        io.send(ident, [(b"job", 1, 40_000_000, 0)])
        while time.monotonic() - start < 1:
            if rows := io.collect(ident):
                break
            time.sleep(0.01)
        assert rows and rows[0][:2] == (1, 7)
        assert 0.03 < time.monotonic() - start < 1
    finally:
        io.stop(ident)
    with pytest.raises(ChildProcessError):
        os.waitpid(pid, os.WNOHANG)
    assert len(os.listdir("/proc/self/fd")) <= baseline


@pytest.mark.parametrize("stage", ["solver", "stateful"])
def test_extreme_finite_limits_keep_positive_fit_budget(stage):
    from oeis_learn.workers import Workers

    for cls in (Workers, NativeWorkers):
        for limit in [1e-12, 0.05, 1e300]:
            with closing(cls(None, handler=stalled, solver_workers=1, solver_fit_seconds=limit)) as pool:
                pool.submit(stage, dict(cursor=int(limit < 1)))
                (row,) = run_jobs(pool)
                if limit < 1:
                    assert row[3]["cause"] == stage + "_wall_timeout"
                else:
                    assert row[2:] == (0, None)


def corrupt(reader, stage, jobs):
    from socket import socket
    from oeis_learn.native_workers import HEADER, encode

    (job,) = jobs
    if job["cursor"] == 1:
        event = job["bad"]
        kind, body = {
            "start": (1, ("started", 1, time.monotonic_ns())),
            "double": (2, ("done", [1, 2], time.monotonic_ns())),
            "stale": (2, ("done", [1], time.monotonic_ns())),
            "progress": (6, ("audit_progress", (None,), None)),
        }[event]
        raw = encode(body)
        s = socket(fileno=0)
        s.sendall(HEADER.pack(1, kind, int(event != "stale"), body[2] or 0, len(raw)) + raw)
        s.detach()
        time.sleep(2)
    return [job["cursor"]]


@pytest.mark.parametrize("bad", ["start", "double", "stale", "progress"])
def test_malformed_member_keeps_prefix_and_siblings(bad):
    with closing(NativeWorkers(None, handler=corrupt, fast_workers=1)) as pool:
        for i in range(3):
            pool.submit("fast", dict(cursor=i, bad=bad))
        rows = run_jobs(pool)
        assert [(r[1]["cursor"], r[2], r[3]) for r in rows] == [
            (0, 0, None),
            (1, None, "worker_failure"),
            (2, 2, None),
        ]


def test_retire_with_inherited_socket_cannot_block_watchdog(tmp_path):
    from oeis_learn import _native
    import sys

    io = _native.Supervisor()
    peer_stub = tmp_path / "peer"
    ready = tmp_path / "ready"
    peer_stub.write_text(f"""#!{sys.executable}
import os, time
if not os.fork():
    open({str(ready)!r}, "w").close()
    time.sleep(1.5)
else:
    time.sleep(5)
""")
    peer_stub.chmod(0o700)
    a, pid = io.add(str(peer_stub), b"x" * 2**20)
    limit = time.monotonic() + 3
    while not ready.exists() and time.monotonic() < limit:
        time.sleep(0.01)
    assert ready.exists()
    b, peer = io.add(sys.executable, b"x" * 2**20)
    for child in (pid, peer):
        os.kill(child, signal.SIGSTOP)
        os.waitpid(child, os.WUNTRACED)
    # A descriptor held by a descendant should not require EOF on shutdown.
    io.send(b, [(b"job", 1, 40_000_000, 0)])
    begin = time.monotonic()
    io.stop(a)
    time.sleep(0.1)
    (receipt,) = io.collect(b)
    io.stop(b)
    assert receipt[1] == 7 and time.monotonic() - begin < 1


@pytest.mark.parametrize("native", [False, True])
def test_failed_replacement_preserves_prefix_and_indices(monkeypatch, native):
    from queue import SimpleQueue

    from oeis_learn.workers import Workers

    manager = NativeWorkers if native else Workers
    with closing(manager(None, handler=handle, fast_workers=1, solver_workers=1)) as pool:
        for i in range(4):
            pool.submit("fast", dict(cursor=i, block=False))
        with monkeypatch.context() as m:
            m.setattr(pool, "_send", lambda *args: None)
            pool.dispatch()
        slot = pool.slots[0]
        slot.replies = SimpleQueue()
        slot.replies.put(("started", 0, 1))
        slot.replies.put(("done", [0], 2))
        slot.replies.put(("started", 1, 3))
        peer = pool.slots[1]

        def failed(lane):
            raise OSError("injected replacement failure")

        with monkeypatch.context() as m:
            m.setattr(pool, "_start", failed)
            results = pool.cancel(0)
            assert [(j["cursor"], v, e) for _, j, v, e in results] == [
                (0, 0, None), (1, None, "worker_failure")
            ]
            assert pool.slots[1] is peer
            assert [j["cursor"] for _, j in pool.pending()] == [2, 3]
            with pytest.raises(OSError, match="replacement"):
                pool.dispatch()
        pool.submit("solver", dict(cursor=4, block=False))
        assert sorted(r[2] for r in run_jobs(pool)) == [2, 3, 4]
        assert pool.slots[1] is peer
        assert pool.slots[0].process.is_alive()


def test_real_worker_continuation_replays_prefix_loss_and_fresh_work(tmp_path, monkeypatch):
    import re

    from assessment.trial_replay import continuation
    from oeis_learn.run import Run
    from oeis_learn.workers import Workers

    # Observe the actual owner, independently of the replay's own event records.
    sessions = {}
    start = Run.start_workers
    accept = Run.accept_results

    def opening(run, *args):
        start(run, *args)
        run.observed = sessions[type(run.workers), run.archive.generation] = []

    def received(run, rows):
        run.observed.extend(
            (job["cursor"], job.get("proposal_source"), error)
            for stage, job, _, error in rows
            if stage == "fast"
        )
        accept(run, rows)

    monkeypatch.setattr(Run, "start_workers", opening)
    monkeypatch.setattr(Run, "accept_results", received)
    assert re.fullmatch("[0-9a-f]{64}", continuation(tmp_path))
    for manager in (Workers, NativeWorkers):
        live, resumed = sessions[manager, 0], sessions[manager, 1]
        assert [(cursor, error) for cursor, _, error in live[:3]] == [
            (1, None),
            (2, None),
            (3, "worker_failure"),
        ]
        assert live[3:] == resumed
        assert [cursor for cursor, _, _ in resumed if cursor <= 5] == [4, 5]
        assert {source for _, source, _ in resumed} >= {"model", "independent"}
        assert all(error is None for _, _, error in resumed)
