from contextlib import closing
import os
import signal
import time

import pytest

from fixtures.drivers import drain_run, next_page
from oeis_learn.workers import Workers
from worker_fixture import handle, run_jobs


def test_native_child_and_replacement():
    with closing(
        Workers(None, handler=handle, fast_workers=1, solver_workers=1, check_workers=1)
    ) as pool:
        for i in range(25):
            pool.submit(("fast", "solver", "evaluation")[i % 3], dict(cursor=i, block=False))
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


@pytest.mark.serial  # Worker startup and the watchdog must fit within the same join deadline.
def test_watchdog_runs_through_owner_pause():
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
            pool.submit("solver", dict(cursor=i, abrupt_exit=i == 4))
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
        assert rows[1][3]["cause"] == "solver_wall_timeout"
        assert rows[4][3] == "worker_failure"
        assert pool.flow["solver.lost"] == pool.flow["solver.timeout"] == 1
        assert pool.flow["solver.completed"] == 4
        assert pool.flow["solver.entered"] == pool.flow["solver.exited"] == 6
        assert pool.flow["solver.requeued"] == 2
        assert all(s.process not in children for s in pool.slots)
        assert not timer.solver_arrivals


def test_worker_recovery_and_continuation(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(40)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", seed=5) as run:
        run.submit(next_page(run)[0], "(program (return $index))")
    with Run(root, state, "cpu") as run:
        assert run.workers.pending()
        drain_run(run)
        run.batch()
        drain_run(run)
        version = run.writer.version
    assert saved_status(state)["save_generation"] == 2
    with closing(Run(root, state, "cpu")) as restored:
        assert restored.writer.version == version
        assert not restored.workers.pending()


@pytest.mark.serial  # Time-bounded cold compilation before and after replacing a worker.
@pytest.mark.parametrize("mode", ["0", "summary", "1"])
def test_execution_pages_survive_worker_replacement(catalog, tmp_path, monkeypatch, mode):
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn.timing import CoordinatorTiming

    monkeypatch.setenv("OEIS_PHASE_TIMING", mode)
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1" if mode == "1" else "0")
    timing = CoordinatorTiming(False if mode == "0" else mode)
    root = catalog({"A000001": [(i, i) for i in range(128)]})
    with FittedReplay(root, tmp_path / "state", slice_limit=20) as session, closing(
        Workers(str(root), check_workers=1, timing=timing)
    ) as pool:
        session.enqueue([proposal()])
        session.dispatch(pool, 1)
        (_, job, result, error), = run_jobs(pool)
        session.complete(job, result, error)
        assert 0 < session.stats()["guest_calls"] < 128
        pool.cancel(len(pool.slots) - 1)
        while True:
            session.dispatch(pool, 1)
            if not pool.depth():
                break
            for _, job, result, error in run_jobs(pool):
                session.complete(job, result, error)
        assert session.publisher.training().entry_ids == ["A000001"]
        assert session.stats()["guest_calls"] == 128
        assert not any(k.startswith(("wasm.", "profile.")) for k in pool.tested_metrics)
        if mode == "0":
            assert not pool.flow
        else:
            assert pool.flow["evaluation.completed"] > 1
        if mode == "1":
            executions = pool.flow["wasm.executions"]
            assert executions == 128 + session.stats()["extension_calls"]
            assert pool.flow["wasm.guest_instances"] == pool.flow["wasm.program_instances"] == executions
            assert pool.flow["wasm.execute_ns"] > pool.flow["wasm.instance_ns"] > 0
            assert pool.flow["wasm.compilations"] == 2
            assert pool.flow["wasm.compile_ns"] > 0
            assert pool.flow["wasm.warm_memory_reuses"] > 0
        else:
            assert "wasm.executions" not in pool.flow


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


def test_extreme_finite_limits_keep_positive_fit_budget():
    for limit in [1e-12, 0.05, 1e300]:
        with closing(Workers(None, handler=stalled, solver_workers=1, solver_fit_seconds=limit)) as pool:
            pool.submit("solver", dict(cursor=int(limit < 1)))
            (row,) = run_jobs(pool)
            if limit < 1:
                assert row[3]["cause"] == "solver_wall_timeout"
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
            "unknown": (5, ("unknown", None, None)),
        }[event]
        raw = encode(body)
        s = socket(fileno=0)
        s.sendall(HEADER.pack(1, kind, int(event != "stale"), body[2] or 0, len(raw)) + raw)
        s.detach()
        time.sleep(2)
    return [job["cursor"]]


@pytest.mark.parametrize("bad", ["start", "double", "stale", "unknown"])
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
            # The retired fast worker has no replacement yet. Its cumulative
            # service, capacity and assignment clocks must remain frozen.
            retired = dict(pool.retired_time["fast"])
            assert pool.occupancy()["pools"]["fast"] == retired
            assert [j["cursor"] for _, j in pool.pending()] == [2, 3]
            with pytest.raises(OSError, match="replacement"):
                pool.dispatch()
            assert pool.occupancy()["pools"]["fast"] == retired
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


@pytest.mark.parametrize("fault", ["size", "count", "end", "reorder", "duplicate", "tag", "trailing", "stale"])
def test_native_advance_rejection_does_not_consume_the_following_member(fault):
    from oeis_learn import _native

    frames, receipt = _advance()
    context, limit = _ADVANCE, receipt[1]
    bad = frames.copy()
    if fault == "size":
        limit -= 1
    elif fault == "count":
        # An impossible count must be rejected before allocating any storage.
        bad[0] = bad[0][:-55] + bytes([255]) * 8 + bad[0][-47:]
    elif fault == "end":
        bad.pop()
    elif fault == "reorder":
        bad[0], bad[1] = bad[1], bad[0]
    elif fault == "duplicate":
        bad.append(bad[-1])
    elif fault == "tag":
        bad[0] = bad[0][:1] + bytes([5]) + bad[0][2:]
    elif fault == "trailing":
        bad[-1] += b"\x00"
    else:
        context = (*context[:2], "old-worker", *context[3:])
    with pytest.raises(ValueError):
        _native.collect_advance(context, bad, limit)
    assert _native.collect_advance(_ADVANCE, frames, receipt[1]) == (b"abcdefghijklmnopqrstuvwxyz", receipt[2])


def test_reject_spill_link_truncation_and_trailing_file_data(tmp_path):
    from oeis_learn import native_workers

    path = tmp_path / "issued"
    other = tmp_path / "other"
    frames, _ = _advance()
    raw = b"".join(len(frame).to_bytes(4, "big") + frame for frame in frames)
    other.write_bytes(raw)
    path.symlink_to(other)
    with pytest.raises((OSError, ValueError)):
        list(native_workers.read_frames(path))
    assert other.read_bytes() == raw
    path.unlink()
    for fault in (raw[:-1], raw + b"\0", b"\xff" * 4):
        path.write_bytes(fault)
        with pytest.raises(ValueError):
            list(native_workers.read_frames(path))
    path.write_bytes(raw)
    assert list(native_workers.read_frames(path)) == frames


def test_assignment_rejects_unknown_compressed_suffix_and_excess_expansion():
    import zlib
    from types import SimpleNamespace
    from oeis_learn import native_workers

    lease = SimpleNamespace(limit=1, results=(b"issued",))
    raw = zlib.compress(b'{"pressure":true}')
    assert native_workers.unpack_reply(raw, lease) == {"pressure": True}
    for fault in (raw[:-1], raw + raw, raw + b"\0"):
        with pytest.raises(ValueError):
            native_workers.unpack_reply(fault, lease)
    with pytest.raises(ValueError):
        native_workers.unpack_reply(raw, lease, max_bytes=5)


def marker_worker(pipe, catalog, handler):
    from oeis_learn.native_workers import HEADER, encode

    _, (job,), _ = pipe.recv()
    pipe.send(("started", job["cursor"], time.monotonic_ns()))
    stamp = time.monotonic_ns()
    fault = job["fault"]
    result = (stamp, "worker error") if fault == "error" else stamp + (fault == "stamp")
    raw = encode(("done", [None], result))
    if fault == "trailing":
        raw += b"x"
    if fault == "truncated":
        raw = raw[:-1]
    pipe.socket.sendall(HEADER.pack(1, 2, pipe.identity, stamp, len(raw)) + raw)


def next_event(ep):
    from queue import Empty

    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            return ep.get(.1)
        except Empty:
            continue
    pytest.fail("worker did not deliver a completion")


@pytest.mark.parametrize("fault", ["spill", "error", "trailing", "truncated", "stamp"])
def test_direct_markers_require_a_complete_envelope(fault):
    from types import SimpleNamespace
    from oeis_learn import _native, native_workers

    ep = native_workers.Endpoint(_native.Supervisor(), marker_worker, None, None)
    lease = SimpleNamespace(queue="fresh", work_id="check", owner="worker",
                            cursor=1, attempt=1, epoch=1, allowance=1)
    try:
        ep.send_checks([dict(lease=lease, cursor=1, fault=fault)], wall=30)
        assert next_event(ep)[:2] == ("started", 1)
        kind, data, stamp = next_event(ep)
        if fault in ("spill", "error"):
            assert kind == "done" and data == [None]
            assert native_workers.completion_info(stamp)[1] == ("worker error" if fault == "error" else None)
        else:
            assert kind == "closed" and ep.invalid
    finally:
        ep.stop()


def echo_assignment(reader, stage, jobs):
    from oeis_learn import native_workers

    (job,) = jobs
    assert stage == "evaluation"
    return [native_workers.frame_advance(job["lease"], bytes([job["cursor"]]) * job["size"])]


def test_direct_worker_checks_members_once_and_preserves_the_transport_prefix():
    from types import SimpleNamespace
    from oeis_learn import _native, native_workers
    from oeis_learn.workers import worker

    io = _native.Supervisor()
    ep = native_workers.Endpoint(io, worker, None, echo_assignment)
    try:
        jobs = [dict(lease=SimpleNamespace(queue="fresh", work_id=f"check-{i}", owner="worker",
                                          cursor=i, attempt=1, epoch=i + 1, allowance=1 << (i % 4)),
                     cursor=i, size=size)
                for i, size in enumerate((0, 1, 1200, 70_000, (1 << 20) + 3))]
        ep.send_checks(jobs, wall=30)
        for job in jobs:
            # A high-level poll may group the entire prefix. The endpoint
            # retains each original member even if all are already buffered.
            assert next_event(ep)[:2] == ("started", job["cursor"])
            done, (result,), _ = next_event(ep)
            assert done == "done"
            assert isinstance(result, _native.PreparedAdvance)
            captured = []
            native_workers.receive_advance(job["lease"], result, lambda data, digest: captured.append(data) or digest)
            assert captured == [bytes([job["cursor"]]) * job["size"]]
            with pytest.raises(ValueError, match="consumed"):
                native_workers.receive_advance(job["lease"], result, pytest.fail)
        assert not ep.requests and not ep.invalid
    finally:
        ep.stop()


def test_reject_oversized_advance_before_spill(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import native_workers

    lease = SimpleNamespace(queue="fresh", work_id="job", owner="worker", cursor=1, attempt=1, epoch=1)
    path = tmp_path / "staged"
    monkeypatch.setattr(native_workers, "MAX", 16)
    monkeypatch.setattr(native_workers, "_reply_limit", lambda lease: 6)
    with pytest.raises(ValueError, match="oversized Advance result"):
        native_workers.frame_advance(lease, bytes(7), staging=path)
    assert not path.exists()
