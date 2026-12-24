from contextlib import closing
import os
import signal
import time

import pytest

from oeis_learn.workers import Workers
from worker_fixture import handle, run_jobs


def test_native_child_and_replacement():
    with closing(
        Workers(None, handler=handle, fast_workers=1, solver_workers=1, check_workers=1)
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
        Workers(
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


def test_worker_recovery_and_continuation(stopped_publication):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    src = stopped_publication
    with Run(src.catalog, src.state, "cpu") as run:
        assert run.workers.pending()
        run.drain()
        run.batch()
        run.drain()
        version = run.writer.version
    assert saved_status(src.state)["save_generation"] == 3
    with closing(Run(src.catalog, src.state, "cpu")) as restored:
        assert restored.writer.version == version
        assert not restored.workers.pending()


@pytest.mark.parametrize("mode", ["0", "summary", "1"])
def test_one_private_execution_store_per_pool_across_replacements(catalog, monkeypatch, mode):
    import json

    from oeis_learn import _native
    from oeis_learn.timing import CoordinatorTiming

    monkeypatch.setenv("OEIS_PHASE_TIMING", mode)
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1" if mode == "1" else "0")
    timing = CoordinatorTiming(False if mode == "0" else mode)
    root = str(catalog({"A000001": [(i, i) for i in range(128)]}))
    identity = "(program (return $index))"
    request = dict(
        cursor=1,
        prompt=json.loads(_native.CatalogReader(root).prompt("A000001")),
        fit=dict(structure=identity, assignment=[]),
        executable=json.loads(_native.frozen_package(identity, [])),
    )
    published = []
    with closing(Workers(root, check_workers=1, on_verified=published.append, timing=timing)) as pool:
        path = pool.pages
        assert os.stat(path).st_mode & 0o777 == 0o600
        pool.submit("admit", request)
        assert run_jobs(pool)[0][3] is None
        assert pool.tested_metrics["shared.writes"] > 0
        hits = pool.tested_metrics["shared.hits"]
        pool.cancel(len(pool.slots) - 1)
        pool.submit("admit", dict(request, cursor=2))
        assert run_jobs(pool)[0][3] is None
        assert pool.tested_metrics["shared.hits"] >= hits + 128
        assert [p["qualification"]["matched"] for p in published] == [128, 128]
        assert not any(k.startswith(("indexed.", "wasm.", "profile.")) for k in pool.tested_metrics)
        if mode != "0":
            assert pool.flow["indexed.executions"] == pool.flow["indexed.shared_hits"] == 128
            assert "indexed.local_hits" in pool.flow and pool.flow["indexed.local_hits"] == 0
            assert pool.flow["shared.reads"] == 2
            assert pool.flow["shared.read_bytes"] == pool.flow["shared.write_bytes"] == 8192
        else:
            assert not pool.flow
        if mode == "1":
            # Each qualification also runs one unshared extension probe.
            assert all(p["qualification"]["possible_extension"]["index"] == "128" for p in published)
            assert pool.flow["wasm.executions"] == 130
            assert pool.flow["wasm.guest_instances"] == pool.flow["wasm.program_instances"] == 130
            assert pool.flow["wasm.execute_ns"] > pool.flow["wasm.instance_ns"] > 0
            assert pool.flow["wasm.compilations"] == 2
            assert pool.flow["wasm.compile_ns"] > 0
            assert pool.flow["wasm.warm_memory_reuses"] > 0
        else:
            assert "wasm.executions" not in pool.flow
        with closing(Workers(root, check_workers=1)) as independent:
            assert not os.path.samefile(path, independent.pages)
    assert not os.path.exists(path)


def test_backpressure_and_watchdog_do_not_share_a_deadline():
    with closing(Workers(None, handler=stalled, solver_fit_seconds=0.2, solver_workers=1)) as pool:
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
    for limit in [1e-12, 0.05, 1e300]:
        with closing(Workers(None, handler=stalled, solver_workers=1, solver_fit_seconds=limit)) as pool:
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
    with closing(Workers(None, handler=corrupt, fast_workers=1)) as pool:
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


def test_failed_replacement_preserves_prefix_and_indices(monkeypatch):
    with closing(Workers(None, handler=handle, fast_workers=1, solver_workers=1)) as pool:
        for i in range(4):
            pool.submit("fast", dict(cursor=i, block=False))
        with monkeypatch.context() as m:
            m.setattr(pool, "_send", lambda *args: None)
            pool.dispatch()
        slot = pool.slots[0]
        slot.process.buffer.extend([
            ("started", 0, 1), ("done", [0], 2), ("started", 1, 3)
        ])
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


_ADVANCE = ("visible", "work-9", "worker-4", 11, 3, 26)


def _advance(payload=b"abcdefghijklmnopqrstuvwxyz"):
    from oeis_learn import _native

    frames = []
    receipt = _native.advance_frames(*_ADVANCE, payload, frames.append, max_bytes=7)
    return frames, receipt


@pytest.mark.parametrize("payload", [b"", b"one", bytes(range(256))])
def test_advance_requires_end_and_durable_successor(payload):
    from oeis_learn import _native

    frames, receipt = _advance(payload)
    receiver = _native.AdvanceReceiver(*_ADVANCE, max_bytes=7)
    chunks, commits = [], []
    for frame in frames[:-1]:
        assert not receiver.push(frame, chunks.append)
    assert b"".join(chunks) == payload
    assert all(0 < len(chunk) <= 7 for chunk in chunks)
    assert receiver.push(frames[-1], chunks.append)
    assert tuple(receipt[:2]) == (len(chunks), len(payload))
    assert len(receipt[2]) == 32
    assert not commits

    def persist(*end):
        assert end == receipt
        commits.append(end)
        return b"durable successor"

    assert receiver.finish(persist) == b"durable successor"
    with pytest.raises(ValueError):
        receiver.finish(persist)
    assert commits == [receipt]


@pytest.mark.parametrize("fault", ["short", "body", "reorder", "duplicate", "lost", "trailing",
                                   "end", "wrong_end", "stale", "attempt", "cursor", "owner", "work"])
def test_advance_rejects_corruption_and_stale_leases(fault):
    from oeis_learn import _native

    frames, _ = _advance()
    context = list(_ADVANCE)
    if fault == "short":
        frames[0] = frames[0][:-1]
    elif fault == "body":
        frames[0] = frames[0][:-1] + bytes([frames[0][-1] ^ 1])
    elif fault == "reorder":
        frames[0], frames[1] = frames[1], frames[0]
    elif fault == "duplicate":
        frames.insert(1, frames[0])
    elif fault == "lost":
        del frames[1]
    elif fault == "trailing":
        frames[0] += b"x"
    elif fault == "end":
        frames.pop()
    elif fault == "wrong_end":
        frames[-1] = _advance(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ")[0][-1]
    else:
        slot = {"work": 1, "owner": 2, "stale": 3, "attempt": 4, "cursor": 5}[fault]
        context[slot] += 1 if slot > 2 else "-old"
    receiver = _native.AdvanceReceiver(*context, max_bytes=7)
    commits = []
    with pytest.raises(ValueError, match="work-9"):
        for frame in frames:
            receiver.push(frame, lambda chunk: None)
        receiver.finish(lambda *args: commits.append(args))
    with pytest.raises(ValueError):
        receiver.finish(lambda *args: commits.append(args))
    assert not commits


@pytest.mark.parametrize("failure", ["send", "stage", "persist", "receipt"])
def test_advance_propagates_callback_failure_and_backpressure(failure):
    import errno

    from oeis_learn import _native

    received = []

    def fail(*args):
        received.append(args)
        raise OSError(errno.ENOSPC, "no staging space")

    if failure == "send":
        with pytest.raises(OSError, match="no staging space") as exc:
            _native.advance_frames(*_ADVANCE, b"must stop at first failure", fail, max_bytes=7)
        assert len(received) == 1
    else:
        frames, _ = _advance()
        receiver = _native.AdvanceReceiver(*_ADVANCE, max_bytes=7)
        if failure == "stage":
            with pytest.raises(OSError, match="no staging space") as exc:
                receiver.push(frames[0], fail)
        else:
            for frame in frames:
                receiver.push(frame, lambda chunk: None)
            if failure == "persist":
                with pytest.raises(OSError, match="no staging space") as exc:
                    receiver.finish(fail)
            else:
                with pytest.raises(ValueError, match="receipt") as exc:
                    receiver.finish(lambda *args: b"")
        with pytest.raises(ValueError):
            receiver.finish(fail)
    if failure != "receipt":
        assert len(received) == 1
        notes = " ".join(exc.value.__notes__)
        assert all(part in notes for part in ("visible", "work-9", "worker-4", "11", "3", "26"))


def test_qualification_progress_failure_stops_guest_and_preserves_exception(catalog):
    from oeis_learn import _native

    root = catalog({"A000001": [(i, i) for i in range(1024)]})
    reader = _native.CatalogReader(str(root))
    package = _native.frozen_package("(program (return $index))", [])
    calls = []

    class ProgressLost(Exception):
        pass

    def report(source, projection, indices):
        calls.append(len(indices))
        raise ProgressLost("progress rejected")

    _native.configure_indexed(None)
    try:
        with pytest.raises(ProgressLost, match="progress rejected"):
            reader.qualify("A000001", reader.revision, package, _native.guest_bytes(), report)
        assert len(calls) == 1
        assert _native.indexed_work() == (0, calls[0])
    finally:
        _native.configure_indexed(None)
