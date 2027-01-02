"""Wire format for the Rust supervisor and its isolated Python workers.

Only the owner unpacks replies and commits cursors. The supervisor checks
the fixed header and enforces deadlines without depending on the owner.
"""

from collections import deque
from queue import Empty
from select import select
from socket import socket
from struct import Struct
import json
import os
import stat
import pickle
import sys
import time

from . import _native

HEADER = Struct("!BBQQI")
KINDS = (
    "request",
    "started",
    "done",
    "tested_metrics",
    "received",
)
MAX = 64 << 20


def budget_ns(seconds):
    # Positive durations must never collide with the disabled sentinel.
    n, d = seconds.as_integer_ratio()
    return min((n * 1_000_000_000 + d - 1) // d, (1 << 64) - 1)


def encode(value):
    # The native reader validates the exact protocol-5 completion envelope.
    data = pickle.dumps(value, protocol=5)
    if len(data) > MAX:
        raise ValueError("oversized worker frame")
    return data


def completion_info(receipt):
    """Decode the worker's finish time and optional failure."""
    if isinstance(receipt, tuple):
        stamp, error = receipt
        if not isinstance(error, str) or not error:
            raise ValueError("invalid worker error")
        return stamp, error
    return receipt, None


class Child:
    def __init__(self, sock):
        self.socket = sock
        self.identity = -1
        self.probe = False
        self.measurements = {}

    def close(self):
        self.socket.close()

    def read(self, size):
        data = bytearray()
        while len(data) < size:
            chunk = self.socket.recv(size - len(data))
            if not chunk:
                raise EOFError("worker stream closed")
            data.extend(chunk)
        return data

    def recv(self):
        version, kind, token, stamp, size = HEADER.unpack(self.read(HEADER.size))
        if (version, kind, token, stamp) != (
            1,
            0,
            self.identity + 1,
            0,
        ) or not 0 < size <= MAX:
            raise ValueError("invalid request")
        self.identity = token
        raw = self.read(size)
        start = time.monotonic_ns() if self.probe else 0
        result = pickle.loads(raw)
        if self.probe:
            self.measurements["request_decode_ns"] = time.monotonic_ns() - start
        return result

    def send(self, msg):
        start = time.monotonic_ns() if self.probe else 0
        kind = KINDS.index(msg[0])
        stamp = msg[2] if kind == 1 else 0
        if kind == 2:
            stamp = completion_info(msg[2])[0]
        if self.probe:
            if kind == 1:
                self.service_cpu = time.thread_time_ns()
            elif kind == 2 and hasattr(self, "service_cpu"):
                self.measurements["worker_cpu_ns"] = time.thread_time_ns() - self.service_cpu
            msg = (*msg, self.measurements)
        raw = encode(msg)
        packed = time.monotonic_ns() if self.probe else 0
        self.socket.sendall(HEADER.pack(1, kind, self.identity, stamp, len(raw)) + raw)
        if self.probe:
            self.measurements = dict(
                reply_encode_ns=packed - start,
                reply_send_ns=time.monotonic_ns() - packed,
            )


class Endpoint:
    """Each slot incarnation has one private stream and one owner."""

    def __init__(self, io, entry, catalog, handler, *, probe=False):
        self.io = io
        self.probe = probe
        intro = encode((sys.path, encode((entry, catalog, handler)), probe))
        self.id, self.pid = io.add(sys.executable, intro)
        try:
            self.sentinel = os.pidfd_open(self.pid)
        except BaseException:
            io.stop(self.id)
            raise
        self.token = 0
        self.invalid = False
        self.started = None
        self.requests = {}
        self.buffer = deque()
        self.expired = False
        self.peak_bytes = None

    def send_checks(self, jobs, *, wall, measured=False):
        # A diagnostic reply includes timestamps or extra counters. Only
        # ordinary evaluations carry the native Advance envelope.
        if self.probe or any("lease" not in job or job.get("sent_ns") is not None for job in jobs):
            return self.send("evaluation", jobs, wall=wall, measured=measured)
        contexts = []
        for job in jobs:
            lease = job["lease"]
            contexts.append((advance_context(lease), _reply_limit(lease)))
        self._send("evaluation", jobs, wall, 0, None, measured, contexts)

    def send(self, stage, jobs, *, wall, fit=0, identity=None, measured=False):
        self._send(stage, jobs, wall, fit, identity, measured, ())

    def _send(self, stage, jobs, wall, fit, identity, measured, contexts):
        single = stage in ("solver", "evaluation")
        wall_ns, fit_ns = budget_ns(wall), budget_ns(fit)
        requests = {}
        batch = []
        if self.requests:
            raise BufferError("worker seat already occupied")
        if not 1 <= len(jobs) <= 8:
            raise ValueError("invalid worker batch size")
        for member, group in enumerate(([j] for j in jobs) if single else [jobs]):
            token = self.token + member + 1
            start = time.monotonic_ns() if self.probe else 0
            raw = encode((stage, group, measured))
            requests[token] = (
                stage,
                group,
                member,
                identity,
                time.monotonic_ns() - start if self.probe else 0,
            )
            deadline = wall_ns
            if stage == "evaluation" and "lease" in group[0]:
                deadline = _native.evaluation_watchdog_ns(wall_ns, group[0]["lease"].allowance)
                if deadline is None:
                    raise ValueError("invalid evaluation watchdog envelope")
            batch.append((raw, len(group), deadline, fit_ns))
        # Rejected requests never cross the transport boundary. A disconnect
        # can instead leave an uncertain send, requiring process retirement.
        try:
            if contexts:
                self.io.send_checks(self.id, self.token + 1, batch, contexts)
            else:
                self.io.send(self.id, batch)
        except OSError as exc:
            import errno
            if exc.errno != errno.EINVAL:
                self.requests = requests
                self.token += len(batch)
            raise
        self.requests = requests
        self.token += len(batch)

    def ingest(self, events):
        if self.invalid:
            return
        try:
            self._decode(events)
        except (
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
            EOFError,
            pickle.PickleError,
        ):
            # Never discard a completed prefix or publish the malformed suffix.
            self.invalid = True
            self.buffer.append(("closed", None, None))

    def _validate(self, group, msg, at):
        event, data, stamp = msg[:3]
        if len(msg) != 3 + int(self.probe) or (self.probe and not isinstance(msg[3], dict)):
            raise ValueError("invalid reply envelope")
        if event == "received":
            if self.started is not None or type(data) is not int or data > at:
                raise ValueError("invalid receipt")
        elif event == "started":
            if self.started is not None or data != group[0]["cursor"] or not 0 < stamp <= at:
                raise ValueError("wrong start")
            self.started = stamp
        elif self.started is None:
            raise ValueError("unassigned event")
        elif event == "done":
            if (
                not isinstance(data, list)
                or len(data) != 1
                or not self.started <= completion_info(stamp)[0] <= at
            ):
                raise ValueError("invalid completion")
            del group[0]
            self.started = None
        elif event == "tested_metrics":
            if not isinstance(data, dict) or any(
                not isinstance(k, str) or type(v) is not int or v < 0 for k, v in data.items()
            ):
                raise ValueError("invalid metrics")
        else:
            raise ValueError("unexpected worker reply")

    def _decode(self, events):
        for token, kind, at, elapsed, started, raw, sent, size, peak, stats in events:
            write_ns, reads, wake, header_stamp = stats
            wakeup = {}
            if self.probe and wake:
                ns, notified = wake
                wakeup = dict(notify_ns=ns, notified=int(notified), coalesced=int(not notified))
            terminal = (dict(wakeup, published=at),) if wakeup and kind in (7, 8) else ()
            if kind == 8:
                self.buffer.append(("closed", None, at, *terminal))
                continue
            if token != next(iter(self.requests), None):
                raise ValueError("unexpected assignment")
            stage, group, member, identity, encode_ns = self.requests[token]
            if kind == 7:
                self.expired = True
                self.peak_bytes = peak
                job = group[0]
                cause = "transport_timeout"
                attempt = dict(cursor=job["cursor"])
                if stage == "solver":
                    if started:
                        cause = "solver_wall_timeout"
                    prompt = job.get("prompt", {})
                    attempt.update(
                        identity,
                        member=member,
                        entry=prompt.get("entry"),
                        catalog_revision=prompt.get("revision"),
                        subset=job.get("subset"),
                    )
                    stage = "solver_fit"
                self.buffer.append(
                    (
                        "timeout",
                        dict(
                            attempt=attempt,
                            cause=cause,
                            stage=stage,
                            elapsed_seconds=elapsed / 1e9,
                        ),
                        at,
                        *terminal,
                    )
                )
                continue
            if kind == 9:
                raise ValueError("invalid evaluation frame")
            begin = time.monotonic_ns() if self.probe else 0
            if isinstance(raw, _native.PreparedAdvance):
                if stage != "evaluation" or kind != 2 or self.probe:
                    raise ValueError("unexpected evaluation receipt")
                msg = ("done", [raw], header_stamp)
            else:
                msg = pickle.loads(raw)
            if msg[0] != KINDS[kind]:
                raise ValueError("worker event kind mismatch")
            if kind in (1, 2) and header_stamp != (
                msg[2] if kind == 1 else completion_info(msg[2])[0]
            ):
                raise ValueError("inconsistent worker stamp")
            self._validate(group, msg, at)
            if not group:
                del self.requests[token]
            if self.probe:
                meta = dict(
                    msg[3],
                    published=at,
                    socket_reads=reads,
                    reply_frames=1,
                    reply_bytes=len(raw) + HEADER.size,
                    reply_decode_ns=time.monotonic_ns() - begin,
                )
                meta.update(wakeup)
                if size:
                    meta.update(
                        request_send_ns=write_ns,
                        request_bytes=size,
                        request_frames=1,
                        request_encode_ns=encode_ns,
                        dequeued=sent,
                    )
                msg = (*msg[:3], meta)
            self.buffer.append(msg)

    def idle_for_move(self):
        # Keep trailing notifications on the ordinary collection path.
        # An outstanding token stays owned until its last batch member.
        if self.id is None or self.invalid or self.expired:
            return False
        self.ingest(self.io.collect(self.id))
        return not self.buffer and not self.requests and self.started is None and self.is_alive()

    def get_nowait(self):
        if not self.buffer and self.id is not None:
            self.ingest(self.io.collect(self.id))
        if not self.buffer:
            raise Empty
        return self.buffer.popleft()

    def get(self, timeout):
        try:
            return self.get_nowait()
        except Empty:
            if select([self.io], [], [], timeout)[0]:
                os.read(self.io.fileno(), 4096)
            return self.get_nowait()

    def is_alive(self):
        return self.id is not None and not select([self.sentinel], [], [], 0)[0]

    def join(self, timeout=None):
        if self.id is not None:
            select([self.sentinel], [], [], timeout)

    def kill(self):
        os.kill(self.pid, 9)

    def stop(self):
        if self.id is not None:
            try:
                self.ingest(self.io.stop(self.id))
            finally:
                os.close(self.sentinel)
                self.id = self.io = None


if __name__ == "__main__":
    child = Child(socket(fileno=0))
    sys.path[:], config, child.probe = child.recv()
    entry, catalog, handler = pickle.loads(config)
    entry(child, catalog, handler)


def advance_context(lease):
    return (lease.queue, lease.work_id, lease.owner, lease.epoch, lease.attempt, lease.cursor)


def frame_advance(lease, payload, *, staging=None):
    """Stream large messages to disk directly from the authenticated framer."""
    if len(payload) > _reply_limit(lease):
        raise ValueError("oversized Advance result")
    if staging is not None and len(payload) >= MAX // 4:
        with open(staging, "xb") as out:
            def emit(frame):
                out.write(len(frame).to_bytes(4, "big"))
                out.write(frame)
            _native.advance_frames(*advance_context(lease), payload, emit, max_bytes=1 << 20)
        return None
    frames = []
    _native.advance_frames(*advance_context(lease), payload, frames.append, max_bytes=1 << 20)
    return frames


def _reply_limit(lease):
    # A page can be much larger than its remaining ledger reservation.
    pinned = sum(map(len, getattr(lease, "results", ())))
    units = getattr(lease, "limit", 256)
    return min(512 << 20, (64 << 20) + 4 * pinned + (units << 20))


def unpack_reply(payload, lease, *, max_bytes=None):
    limit = _reply_limit(lease)
    if max_bytes is not None:
        limit = min(limit, max_bytes)
    if not isinstance(payload, bytes):
        payload = bytes(payload)
    reply = json.loads(_native.expand_reply(payload, limit))
    if not isinstance(reply, dict):
        raise ValueError("invalid evaluation reply")
    if "pressure" in reply:
        if len(reply) != 1 or reply["pressure"] is not True:
            raise ValueError("invalid pressure reply")
    elif "status" in reply:
        if reply["status"] not in ("ready", "parked", "finished") or (
                (reply["status"] == "finished") != (reply.get("progress") is None)):
            raise ValueError("inconsistent evaluation completion")
    return reply


def receive_advance(lease, frames, persist):
    # Measured replies and replies received under preparation pressure
    # arrive inline. The native collector bounds the entire envelope.
    if isinstance(frames, (list, _native.PreparedAdvance)):
        if isinstance(frames, list):
            data, checksum = _native.collect_advance(advance_context(lease), frames, _reply_limit(lease))
        else:
            data, checksum = frames.take(advance_context(lease))
        receipt = persist(data, checksum)
        if not isinstance(receipt, bytes) or not receipt:
            raise ValueError("missing durable successor receipt")
        return receipt
    receiver = _native.AdvanceReceiver(*advance_context(lease), max_bytes=1 << 20)
    import mmap
    import tempfile
    with tempfile.TemporaryFile() as data:
        limit = _reply_limit(lease)
        for frame in frames:
            receiver.push(frame, data.write)
            if data.tell() > limit:
                raise ValueError("oversized Advance result")
        def commit(count, size, checksum):
            data.flush()
            if not size:
                return persist(b"", bytes(checksum))
            with mmap.mmap(data.fileno(), 0, access=mmap.ACCESS_READ) as mapping, memoryview(mapping) as view:
                return persist(view, bytes(checksum))
        return receiver.finish(commit)


def read_frames(path):
    # Never follow a worker-created link or block on a FIFO. Only the
    # coordinator issues paths. Check file size again as bytes are read.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        remaining = info.st_size
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or remaining > 513 << 20:
            raise ValueError("invalid staged file")
        while header := f.read(4):
            size = int.from_bytes(header, "big")
            if len(header) != 4 or not 0 < size <= min(MAX, (1 << 20) + 4096):
                raise ValueError("invalid staged frame")
            remaining -= size + 4
            if remaining < 0:
                raise ValueError("truncated staged frame")
            chunk = f.read(size)
            if len(chunk) != size:
                raise ValueError("truncated staged frame")
            yield chunk
        if remaining:
            raise ValueError("truncated staged file")
