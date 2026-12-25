"""Wire format for the Rust supervisor and its isolated Python workers.

Only the owner unpacks replies and commits cursors. The supervisor checks
the fixed header and enforces deadlines without depending on the owner.
"""

from collections import deque
from queue import Empty
from select import select
from socket import socket
from struct import Struct
import os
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
    "audit_selected",
    "audit_progress",
)
MAX = 64 << 20


def budget_ns(seconds):
    # Positive durations must never collide with the disabled sentinel.
    n, d = seconds.as_integer_ratio()
    return min((n * 1_000_000_000 + d - 1) // d, (1 << 64) - 1)


def encode(value):
    data = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
    if len(data) > MAX:
        raise ValueError("oversized worker frame")
    return data


def completion_info(receipt):
    """Decode the finish time, failure and optional diagnostic payload for either consumer."""
    if isinstance(receipt, tuple):
        stamp, detail = receipt
        return (stamp, detail, None) if isinstance(detail, str) else (stamp, None, detail)
    return receipt, None, None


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

    def __init__(self, io, entry, catalog, handler, *, pages=None, probe=False):
        self.io = io
        self.probe = probe
        intro = encode((sys.path, encode((entry, catalog, handler)), pages, probe))
        self.id, self.pid = io.add(sys.executable, intro)
        try:
            self.sentinel = os.pidfd_open(self.pid)
        except BaseException:
            io.stop(self.id)
            raise
        self.token = 0
        self.invalid = False
        self.started = None
        self.selection = 0
        self.progress = set()
        self.requests = {}
        self.buffer = deque()
        self.expired = False
        self.peak_bytes = None

    def send(self, stage, jobs, *, wall, fit=0, identity=None, measured=False):
        single = stage in ("solver", "stateful", "admit", "cross_admit") or any("evaluation" in j for j in jobs)
        wall_ns, fit_ns = budget_ns(wall), budget_ns(fit)
        requests = {}
        batch = []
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
            batch.append((raw, len(group), wall_ns, fit_ns))
        # Only publish token ownership once all encodings succeeded.
        self.requests = requests
        self.token += len(batch)
        self.io.send(self.id, batch)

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

    def _validate(self, stage, group, msg, at):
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
            self.selection = 0
            self.progress.clear()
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
        elif stage not in ("admit", "cross_admit"):
            raise ValueError("unexpected audit")
        elif event == "audit_selected":
            order = 3 if "completed_audit" in data else 1 if data.get("comparing") else 2
            if order <= self.selection or (
                order < 3 and not {"fit", "executable", "rewrite"} <= data.keys()
            ):
                raise ValueError("invalid selection")
            self.selection = order
        else:
            source, receipt, indices = data
            if (
                self.selection in (1, 3)
                or not isinstance(indices, (list, tuple))
                or len(indices) + len(self.progress) > 10001
            ):
                raise ValueError("invalid progress")
            if self.progress and (source, receipt) != self.audit_identity:
                raise ValueError("changed progress source")
            self.audit_identity = source, receipt
            expected = len(self.progress) + len(indices)
            self.progress.update(indices)
            if len(self.progress) != expected:
                raise ValueError("repeated index")

    def _decode(self, events):
        for token, kind, at, elapsed, started, raw, sent, size, peak, stats in events:
            write_ns, reads, wake, header_stamp = stats
            wakeup = {}
            if self.probe and wake:
                ns, notified = wake
                wakeup = dict(notify_ns=ns, notified=int(notified), coalesced=int(not notified))
            terminal = (dict(wakeup, published=at),) if wakeup and kind in (7, 8) else ()
            if kind == 8:
                self.buffer.append(("closed", None, None, *terminal))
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
                if stage in ("solver", "stateful"):
                    if started:
                        cause = stage + "_wall_timeout"
                    prompt = job.get("prompt", {})
                    attempt.update(
                        identity,
                        member=member,
                        entry=prompt.get("entry"),
                        catalog_revision=prompt.get("revision"),
                        subset=job.get("subset"),
                    )
                    stage = "solver_fit" if stage == "solver" else "stateful_witness"
                elif stage in ("admit", "cross_admit"):
                    cause = "audit_wall_timeout"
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
            begin = time.monotonic_ns() if self.probe else 0
            msg = pickle.loads(raw)
            if msg[0] != KINDS[kind]:
                raise ValueError("worker event kind mismatch")
            if kind in (1, 2) and header_stamp != (
                msg[2] if kind == 1 else completion_info(msg[2])[0]
            ):
                raise ValueError("inconsistent worker stamp")
            self._validate(stage, group, msg, at)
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
    sys.path[:], config, pages, child.probe = child.recv()
    entry, catalog, handler = pickle.loads(config)
    if pages is not None:
        _native.configure_indexed(pages)
    entry(child, catalog, handler)


def advance_context(lease):
    return (lease.queue, lease.work_id, lease.owner, lease.epoch, lease.attempt, lease.cursor)


def frame_advance(lease, payload, *, staging=None):
    """Stream large messages to disk directly from the authenticated framer."""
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


def receive_advance(lease, frames, persist):
    receiver = _native.AdvanceReceiver(*advance_context(lease), max_bytes=1 << 20)
    if isinstance(frames, list):
        chunks = bytearray()
        for frame in frames:
            receiver.push(frame, chunks.extend)
        return receiver.finish(lambda count, size, checksum: persist(chunks, bytes(checksum)))

    import mmap
    import tempfile
    with tempfile.TemporaryFile() as data:
        for frame in frames:
            receiver.push(frame, data.write)
        def commit(count, size, checksum):
            data.flush()
            if not size:
                return persist(b"", bytes(checksum))
            with mmap.mmap(data.fileno(), 0, access=mmap.ACCESS_READ) as mapping, memoryview(mapping) as view:
                return persist(view, bytes(checksum))
        return receiver.finish(commit)


def read_frames(path):
    with open(path, "rb") as f:
        while header := f.read(4):
            size = int.from_bytes(header, "big")
            if len(header) != 4 or not 0 < size <= MAX:
                raise ValueError("invalid staged frame")
            chunk = f.read(size)
            if len(chunk) != size:
                raise ValueError("truncated staged frame")
            yield chunk
