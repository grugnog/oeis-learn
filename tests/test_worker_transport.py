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
        NativeWorkers(
            None, handler=handle, fast_workers=1, solver_workers=1, check_workers=1
        )
    ) as pool:
        for i in range(25):
            pool.submit(
                ("fast", "solver", "visible")[i % 3], dict(cursor=i, block=False)
            )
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
    if jobs[0]["cursor"] == 1:
        time.sleep(4)
    return [j["cursor"] for j in jobs]


@pytest.mark.parametrize("stage", ["solver", "stateful"])
def test_watchdog_runs_through_owner_pause(stage):
    with closing(
        NativeWorkers(None, handler=stalled, solver_workers=1, solver_fit_seconds=0.15)
    ) as pool:
        for i in range(3):
            pool.submit(stage, dict(cursor=i))
        pool.dispatch()
        time.sleep(0.8)
        rows = run_jobs(pool)
        assert [r[2] for r in rows] == [0, None, 2]
        assert rows[1][3]["cause"] == stage + "_wall_timeout"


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


def partial(reader,stage,items):
    from socket import socket
    from oeis_learn.native_workers import HEADER
    if items[0]["cursor"]==1:
        s=socket(fileno=0)
        s.sendall(HEADER.pack(1,2,1,0,4096)+b"unfinished")
        time.sleep(5)
    return [j["cursor"] for j in items]


def test_partial_body_and_peer_requeue():
    from oeis_learn.timing import CoordinatorTiming
    timer=CoordinatorTiming("summary")
    with closing(NativeWorkers(None,handler=partial,solver_fit_seconds=.2,solver_workers=1,timing=timer)) as pool:
        for i in range(1,4):
            pool.submit("solver",dict(cursor=i,subset=[0],structure="private",prompt={"terms":[1]}))
        first,*peers=run_jobs(pool)
        assert first[3]["cause"]=="solver_wall_timeout"
        assert [r[2] for r in peers]==[2,3]
        outlier,=timer.snapshot()["timeouts"]
        assert outlier["worker_peak_bytes"]>0 and outlier["replacement_ns"]>0
        assert "private" not in str(outlier)


def test_backpressure_and_watchdog_do_not_share_a_deadline(monkeypatch):
    with closing(NativeWorkers(None,handler=stalled,solver_fit_seconds=.2,solver_workers=1)) as pool:
        fast=pool.slots[0]
        os.kill(fast.process.pid,signal.SIGSTOP)
        os.waitpid(fast.process.pid,os.WUNTRACED)
        pool.submit("fast",dict(cursor=0,payload=b"x"*2**20))
        pool.submit("solver",dict(cursor=1))
        pool.dispatch()
        try:
            result=[]
            end=time.monotonic()+10
            while not result and time.monotonic()<end:
                result=pool.poll(.02)
            assert result[0][3]["cause"]=="solver_wall_timeout"
        finally:
            os.kill(fast.process.pid,signal.SIGCONT)
        assert run_jobs(pool)[0][2]==0


def test_native_loss_preserves_published_prefix(catalog, tmp_path, monkeypatch):
    from oeis_learn import run
    from worker_interrupt import exercise
    monkeypatch.setattr(run, "Workers", NativeWorkers)
    exercise(catalog({"A000001": [(i,i) for i in range(4)]}),tmp_path/"state",
             lambda pid:os.kill(pid,signal.SIGKILL))
