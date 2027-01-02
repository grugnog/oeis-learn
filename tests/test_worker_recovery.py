"""Real worker interrupts, solver deadlines, partial replies and restart."""

import json

import pytest

from fixtures.drivers import drain_run, next_page
from fixtures.queues import take_job
from oeis_learn.run import Run


@pytest.mark.parametrize("lane", ["solver", "evaluation"])
def test_cpu_workers_survive_cancellation(tmp_path, lane):
    from worker_fixture import exercise_blocked

    exercise_blocked(tmp_path, lane)


@pytest.mark.parametrize("stop_at", ["before_query", "check", "extraction"])
def test_solver_deadline_runs_without_coordinator_and_resumes_peers(catalog, tmp_path, monkeypatch, stop_at):
    import time
    from functools import partial

    from oeis_learn.state import saved_status
    from oeis_learn.workers import Workers
    from worker_fixture import build_shim, solver_stall

    root = catalog({f"A{i:06}": [(n, i * i) for n in range(24)] for i in range(9, 13)})
    state = tmp_path / "state"
    source = "(program (return (mul (param.get p0) (param.get p0))))"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1, seed=2) as run:
        for cursor, prompt in enumerate(next_page(run), 1):
            run.submit(prompt, source, subset=[0])
            job = take_job(run.workers, "fast")
            job["stop_at"] = stop_at if cursor == 1 else None
            run.workers.submit("solver", job)
    with monkeypatch.context() as patch:
        ready = tmp_path / "started"
        if stop_at in ("check", "extraction"):
            patch.setenv("LD_PRELOAD", str(build_shim(tmp_path, stop_at)))
        patch.setenv("OEIS_TEST_READY", str(ready))
        patch.setattr("oeis_learn.run.Workers", partial(Workers, handler=solver_stall))
        with Run(root, state, "cpu", solver_workers=1, check_workers=1, solver_fit_seconds=1.5) as run:
            slot = next(s for s in run.workers.slots if s.lane == "solver")
            pid = slot.process.pid
            time.sleep(1.55)  # Queued before the acknowledgement, so the budget has not begun.
            assert slot.process.is_alive()
            run.workers.dispatch()
            deadline = time.monotonic() + 10
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert ready.exists(), run.workers.collect_ready()
            slot.process.join(timeout=5)  # Leave the owner busy through expiry.
            assert not slot.process.is_alive()
            run.accept_results(run.workers.collect_ready())
            report = run.progress()
            assert report["worker_failure_causes"]["solver_wall_timeout"] == 1
            receipt, = report["timeout_receipts"]
            assert receipt["attempt"]["cursor"] == 1 and receipt["attempt"]["pid"] == pid
            assert receipt["stage"] == "solver_fit" and receipt["cause"] == "solver_wall_timeout"
            assert 1.5 <= receipt["elapsed_seconds"] < 5 and report["worker_failures"] == 1
            assert next(s.process.pid for s in run.workers.slots if s.lane == "solver") != pid
            assert [job["cursor"] for _, job in run.workers.pending()] == [2, 3, 4]
    assert saved_status(state)["timeout_receipts"] == [receipt]
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        drain_run(run)
        assert run.worker_failures == 1 and not run.timeout_receipts
        assert run.archive.entry_ids == ["A000010", "A000011", "A000012"]
        run.submit(json.loads(run.reader.prompt("A000009")), source)
        drain_run(run)
        assert sorted(run.archive.entry_ids) == [f"A{i:06}" for i in range(9, 13)]
    assert saved_status(state)["save_generation"] == 3
    assert "timeout_receipts" not in saved_status(state)


def test_worker_exception_without_a_message_is_a_failed_solver_attempt(catalog, tmp_path, monkeypatch):
    from oeis_learn import workers
    from oeis_learn.state import saved_status
    from worker_fixture import solver_empty_error_worker

    root = catalog({f"A{i:06d}": [(n, i) for n in range(24)] for i in (9, 16)})
    dest = tmp_path / "state"
    monkeypatch.setattr(workers, "worker", solver_empty_error_worker)
    with Run(root, dest, "cpu", solver_workers=1, check_workers=1) as run:
        for prompt in next_page(run):
            run.submit(prompt, "(program (return (param.get p0)))", subset=[0])
            run.workers.submit("solver", take_job(run.workers, "fast"))
        drain_run(run)
        assert run.archive.entry_ids == ["A000016"]

    durable = saved_status(dest)
    assert durable["worker_failures"] == durable["execution_failures"]["worker_failure"] == 1
    assert durable["last_worker_failure"]["cursor"] == 1
    assert durable["last_worker_failure"]["detail"] == "MemoryError"
    assert durable["sequences_solved"] == 1


@pytest.mark.parametrize("profile", [False, True])
def test_solver_expires_during_a_partial_reply_and_requeues_its_peers(monkeypatch, profile):
    import time
    from oeis_learn import workers
    from worker_fixture import handle, stalled_transport

    monkeypatch.setattr(workers, "worker", stalled_transport)
    from oeis_learn.timing import CoordinatorTiming
    timer = CoordinatorTiming("summary") if profile else None
    pool = workers.Workers(None, solver_workers=1, check_workers=1, solver_fit_seconds=0.2,
                           handler=handle, timing=timer)
    try:
        pid = next(s.process.pid for s in pool.slots if s.lane == "solver")
        for cursor in range(1, 4):
            pool.submit("solver", dict(cursor=cursor, stall="partial" if cursor == 1 else None, structure="private",
                                       prompt={"terms":[1, 2]}, subset=[1]))
        done = []
        deadline = time.monotonic() + 10
        while pool.depth() and time.monotonic() < deadline:
            done.extend(pool.poll(0.05))
        assert [job["cursor"] for _, job, _, _ in done] == [1, 2, 3]
        receipt = done[0][3]
        assert receipt["attempt"]["pid"] == pid
        if profile:
            outlier, = timer.snapshot()["timeouts"]
            assert outlier["worker_peak_bytes"] > 0 and outlier["replacement_ns"] > 0
            assert outlier["queue_ns"] >= 0 and outlier["age_ns"] >= 200_000_000
            assert outlier["subset"] == 1 and outlier["terms"] == 2 and outlier["structure_bytes"] == 7
            assert "private" not in str(outlier) and "worker_peak_bytes" not in str(receipt)
            assert not timer.solver_arrivals
        assert receipt["cause"] == "solver_wall_timeout" and 0.2 <= receipt["elapsed_seconds"] < 2
        assert [row[2:] for row in done[1:]] == [(2, None), (3, None)]
        assert next(s.process.pid for s in pool.slots if s.lane == "solver") != pid
    finally:
        pool.close()


def test_one_worker_poll_recovers_idle_exits_and_watches_replacements():
    from concurrent.futures import ThreadPoolExecutor
    from multiprocessing.connection import wait
    from oeis_learn.native_workers import Endpoint
    from threading import Event
    from unittest.mock import patch
    import time

    from oeis_learn.workers import Workers
    from worker_fixture import handle

    pool = Workers(None, solver_workers=1, check_workers=1, handler=handle)
    try:
        with patch.object(Endpoint, "is_alive", side_effect=AssertionError("per-process poll")):
            for timeout in (0, 0.001):
                assert pool.poll(timeout) == []

        fast, solver, checker = pool.slots
        for slot in (fast, solver):
            slot.process.kill()
            assert wait([slot.process.sentinel], 10)
        with patch.object(pool._selector, "select", wraps=pool._selector.select) as select:
            assert pool.poll() == []
            select.assert_called_once_with(0)
        assert pool.slots[0] is not fast and pool.slots[1] is not solver and pool.slots[2] is checker

        # The supervisor can report socket closure before Linux signals the
        # pidfd, even for an idle worker. Isolate the replacement's pidfd for
        # this poll so the test observes the kernel exit notification directly.
        replacement = pool.slots[1]
        waiting = Event()
        select = pool._selector.select

        def observe_wait(timeout):
            waiting.set()
            events = select(timeout)
            assert replacement.process in [key.data for key, _ in events]
            return events

        def terminate():
            assert waiting.wait(10)
            replacement.process.kill()

        wake = pool._selector.unregister(pool.io)
        try:
            with ThreadPoolExecutor(1) as executor:
                killed = executor.submit(terminate)
                with patch.object(pool._selector, "select", observe_wait):
                    assert pool.poll(10) == []
                killed.result()
        finally:
            pool._selector.register(wake.fileobj, wake.events, wake.data)
        assert pool.slots[1] is not replacement and pool.slots[2] is checker
        pool.submit("solver", dict(cursor=7, block=False))
        done = []
        deadline = time.monotonic() + 10
        while not done and time.monotonic() < deadline:
            done.extend(pool.poll(0.1))
        assert [(job["cursor"], result, error) for _, job, result, error in done] == [(7, 7, None)]
    finally:
        pool.close()


def test_reply_arriving_after_its_queue_was_scanned_wakes_next_poll():
    from contextlib import closing
    import time
    from unittest.mock import patch

    from oeis_learn.workers import Workers
    from worker_fixture import handle

    with closing(Workers(None, solver_workers=1, check_workers=1, handler=handle)) as pool:
        def finish(stage, cursor, slot):
            pool.submit(stage, dict(cursor=cursor, block=False))
            pool.dispatch()
            # Collect into the endpoint without acknowledging the supervisor's
            # wake byte. The owner hasn't applied these replies yet.
            end = time.monotonic() + 10
            while not any(r[0] == "done" for r in slot.process.buffer):
                assert time.monotonic() < end
                slot.process.ingest(pool.io.collect(slot.process.id))
                time.sleep(0.001)
            assert pool._selector.select(1)

        finish("evaluation", 1, pool.slots[-1])
        collect = pool.collect

        def collect_with_late_reply(slot):
            result = collect(slot)
            if slot is pool.slots[-1]:
                finish("fast", 2, pool.slots[0])
            return result

        with patch.object(pool, "collect", collect_with_late_reply):
            first = pool.poll()
        assert pool._selector.select(0)
        second = pool.poll(10)
        assert [(s, j["cursor"], result, error) for s, j, result, error in first + second] == [
            ("evaluation", 1, 1, None), ("fast", 2, 2, None)]
        assert not pool.depth()


def test_partial_solver_pool_startup_reaps_children(monkeypatch):
    import os
    from oeis_learn import workers

    started = []
    pidfd_open = os.pidfd_open
    def limited(pid):
        started.append(pid)
        if len(started) == 4:
            raise OSError("descriptor limit reached")
        return pidfd_open(pid)

    monkeypatch.setattr(os, "pidfd_open", limited)
    with pytest.raises(OSError, match="descriptor limit"):
        workers.Workers(None, solver_workers=4)
    assert len(started) == 4
    for pid in started:
        with pytest.raises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)


@pytest.mark.serial  # Progress of a second process is measured against a rescue timer.
def test_blocked_transport_preserves_owner_and_pending_cursor(catalog, tmp_path):
    import os
    import signal
    import threading

    # A request larger than the default Unix socket send buffer.
    wide = "9" * 32766
    root = catalog({"A000001": [(i, wide + str(i)) for i in range(22)], "A000002": [(i, i) for i in range(24)]})
    dest = tmp_path / "large"
    identity = "(program (return $index))"
    with Run(root, dest, "cpu", seed=5) as run:
        slow, healthy = next_page(run)
        slot = next(s for s in run.workers.slots if s.lane == "solver")
        pid = slot.process.pid
        os.kill(pid, signal.SIGSTOP)
        os.waitpid(pid, os.WUNTRACED)
        run.submit(slow, "(program (return (param.get p0)))", subset=[0])
        run.workers.submit("solver", take_job(run.workers, "fast"))
        run.submit(healthy, identity)
        released = threading.Event()
        def rescue():
            released.set()
            os.kill(pid, signal.SIGCONT)
        watchdog = threading.Timer(10, rescue)
        watchdog.start()
        try:
            while not run.archive.entry_ids and not released.is_set():
                run.accept_results(run.workers.poll(0.1))
            assert not released.is_set() and run.archive.entry_ids == ["A000002"]
            assert dict(pid=pid, stage="solver", cursor=1) in run.workers.activity()
            run.save()
            assert run.archive.generation == 1
        finally:
            watchdog.cancel()
            watchdog.join()
    with Run(root, dest, "cpu") as run:
        assert [(s, j["cursor"]) for s, j in run.workers.pending()] == [("solver", 1)]
        slot = next(s for s in run.workers.slots if s.lane == "solver")
        os.kill(slot.process.pid, signal.SIGSTOP)
        os.waitpid(slot.process.pid, os.WUNTRACED)
        run.workers.dispatch()
        assert not run.workers.cancel(run.workers.slots.index(slot))
        assert [(s, j["cursor"]) for s, j in run.workers.pending()] == [("solver", 1)]


def test_worker_loss_replaces_only_the_interrupted_fast_cursor(catalog, tmp_path):
    import os
    import signal
    from worker_interrupt import exercise

    exercise(catalog({"A000001": [(i, i) for i in range(4)]}), tmp_path / "run",
             lambda pid: os.kill(pid, signal.SIGKILL))


# A worker may send only one unconsumed frame. Its final confirmation is
# separate from flow control, so death on either side of a commit is testable.
_ADVANCE_CHILD = """
import sys
from multiprocessing.connection import Connection
from oeis_learn import _native

with Connection(int(sys.argv[1])) as pipe:
    context, payload = pipe.recv()

    def send(frame):
        pipe.send_bytes(frame)
        assert pipe.recv_bytes() == b"next"

    receipt = _native.advance_frames(*context, payload, send, max_bytes=113)
    assert pipe.recv_bytes() == receipt[2]
    pipe.send_bytes(b"acknowledged")
    assert pipe.recv_bytes() == b"close"
"""


@pytest.mark.parametrize(("loss", "workers"), [
    ("staging", 1), ("before_commit", 3), ("before_ack", 1), ("after_ack", 3),
])
def test_advance_recovers_thousand_recipients_at_durable_boundary(tmp_path, loss, workers):
    from contextlib import ExitStack, closing, contextmanager
    from multiprocessing import Pipe
    import sqlite3
    import subprocess
    import sys

    from oeis_learn import _native

    ids = [f"A{i:06d}" for i in range(1, 1001)]
    path = tmp_path / "claims.sqlite"

    @contextmanager
    def launch(epoch, owner, entries):
        context = ("check", entries[0], owner, epoch, epoch, 0)
        parent, child = Pipe()
        with parent, child, subprocess.Popen(
            [sys.executable, "-c", _ADVANCE_CHILD, str(child.fileno())],
            pass_fds=(child.fileno(),),
        ) as process:
            child.close()
            try:
                parent.send((context, json.dumps(entries).encode()))
                yield process, parent, context, entries
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=15)

    def consume(db, job, stop=None):
        process, pipe, context, entries = job
        receiver = _native.AdvanceReceiver(*context, max_bytes=113)
        staged = bytearray()

        def persist(count, size, digest):
            assert count > 1 and size == len(staged)
            assert json.loads(staged) == entries
            with db:
                if db.execute("SELECT epoch FROM leases").fetchone() != (context[3],):
                    raise ValueError("stale lease")
                db.executemany("INSERT INTO done VALUES(?)", [(entry,) for entry in entries])
                db.execute("INSERT INTO receipts VALUES(?,?)", (context[1], digest))
            return digest

        while True:
            assert pipe.poll(15), process.poll()
            end = receiver.push(pipe.recv_bytes(), staged.extend)
            assert not pipe.poll(), "worker sent through staging backpressure"
            if stop == "staging":
                process.kill()
                with pytest.raises(ValueError, match="missing Advance end"):
                    receiver.finish(persist)
                return
            pipe.send_bytes(b"next")
            if end:
                break
        if stop == "before_commit":
            process.kill()
            with db:
                db.execute("UPDATE leases SET epoch=2")
            with pytest.raises(ValueError, match="stale lease"):
                receiver.finish(persist)
            return
        ack = receiver.finish(persist)
        if stop == "before_ack":
            process.kill()
            return
        pipe.send_bytes(ack)
        assert pipe.poll(15) and pipe.recv_bytes() == b"acknowledged"
        if stop == "after_ack":
            process.kill()
            return
        pipe.send_bytes(b"close")
        assert process.wait(timeout=15) == 0

    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE leases(epoch INTEGER);
            INSERT INTO leases VALUES(1);
            CREATE TABLE done(entry TEXT PRIMARY KEY);
            CREATE TABLE receipts(work TEXT PRIMARY KEY, digest BLOB);
        """)
        with launch(1, "original", ids[:400]) as child:
            consume(db, child, loss)

    # Reopen the publisher and repartition only uncommitted recipients.
    with closing(sqlite3.connect(path)) as db, ExitStack() as stack:
        completed = [row[0] for row in db.execute("SELECT entry FROM done ORDER BY entry")]
        assert completed == (ids[:400] if loss in {"before_ack", "after_ack"} else [])
        with db:
            db.execute("UPDATE leases SET epoch=2")
        pending = ids[len(completed):]
        jobs = [stack.enter_context(launch(2, f"restart-{i}", pending[i::workers]))
                for i in range(workers)]
        for job in jobs:
            consume(db, job)
        assert [row[0] for row in db.execute("SELECT entry FROM done ORDER BY entry")] == ids
        assert db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == workers + bool(completed)


def test_rejected_dispatch_does_not_publish_assignment_or_advance_token():
    from oeis_learn.native_workers import Endpoint

    class Rejected:
        def send(self, *_):
            raise BufferError("no seat available")

    ep = Endpoint.__new__(Endpoint)
    ep.io, ep.id, ep.token, ep.requests, ep.probe = Rejected(), 7, 41, {}, False
    with pytest.raises(BufferError):
        ep.send("evaluation", [dict(cursor=1), dict(cursor=2)], wall=300)
    assert ep.token == 41 and not ep.requests


def test_native_scheduler_limits_dispatch_before_removing_queued_members():
    from oeis_learn import _native

    queue = _native.Scheduler()
    slot = queue.open(44, "check")
    for member in range(10):
        queue.submit("evaluation", member)
    with pytest.raises(ValueError):
        queue.assign(slot, 44, "evaluation", list(range(9)))
    assert queue.snapshot("evaluation") == list(range(10))
    queue.assign(slot, 44, "evaluation", list(range(8)))
    assert [queue.complete(slot, 44) for _ in range(3)] == [0, 1, 2]
    queue.retire(slot, 44)
    assert queue.snapshot("evaluation") == list(range(3, 10))
    assert queue.open(45, "check") == slot
    with pytest.raises(ValueError):
        queue.complete(slot, 44)
    assert queue.snapshot("evaluation") == list(range(3, 10))


def test_live_idle_moves_reuse_the_endpoint_and_recover_under_the_new_lane():
    from contextlib import closing
    from worker_fixture import handle, run_jobs
    from oeis_learn.workers import Workers

    with closing(Workers(None, handler=handle, fast_workers=2, solver_workers=2, check_workers=1)) as pool:
        original = [slot.process.pid for slot in pool.slots]
        pool.submit("solver", {"cursor": 8, "block": False})
        assert not pool.transfer_idle("solver", "check")  # protected queued solver
        assert [row[2] for row in run_jobs(pool)] == [8]
        assert pool.transfer_idle("solver", "check")
        assert not pool.transfer_idle("solver", "check")
        assert original == [slot.process.pid for slot in pool.slots]
        transferred = next(i for i in (2, 3) if pool.slots[i].lane == "check")
        for i in range(9, 15):
            pool.submit("evaluation", {"cursor": i, "block": False})
        pool.dispatch()
        assert not pool.transfer_idle("check", "solver")  # both have uncollected work
        assert sorted(row[2] for row in run_jobs(pool)) == list(range(9, 15))
        assert not pool.cancel(transferred)
        assert pool.slots[transferred].lane == "check"
        assert pool.slots[transferred].process.pid != original[transferred]
        assert pool.transfer_idle("check", "solver")
        assert [slot.lane for slot in pool.slots].count("solver") == 2
        assert not pool.pending()
