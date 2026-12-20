"""Isolated worker candidate. Native queues and watchdog, existing owner callbacks."""

from collections import deque
from itertools import count
from queue import Empty
from select import select
from selectors import EVENT_READ
from socket import socket
from struct import Struct
from threading import Event
from types import SimpleNamespace
import os
import pickle
import sys
import time

from . import _native
from . import workers as w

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


def encode(value):
    data = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
    if len(data) > MAX:
        raise ValueError("oversized worker frame")
    return data


class Child(w.SolverConnection):
    identity = -1

    def recv(self):
        version, kind, token, stamp, size = HEADER.unpack(self.read(HEADER.size, None))
        if (version, kind, token, stamp) != (
            1,
            0,
            self.identity + 1,
            0,
        ) or not 0 < size <= MAX:
            raise ValueError("invalid request")
        self.identity = token
        raw = self.read(size, None)
        start = time.monotonic_ns()
        result = pickle.loads(raw)
        if self.probe:
            self.measurements["request_decode_ns"] = time.monotonic_ns() - start
        return result

    def send(self, msg):
        start = time.monotonic_ns()
        kind = KINDS.index(msg[0])
        stamp = msg[2] if kind == 1 else 0
        if self.probe:
            if kind == 1:
                self.service_cpu = time.thread_time_ns()
            elif kind == 2 and hasattr(self, "service_cpu"):
                self.measurements["worker_cpu_ns"] = (
                    time.thread_time_ns() - self.service_cpu
                )
            msg = (*msg, self.measurements)
        raw = encode(msg)
        packed = time.monotonic_ns()
        self.socket.sendall(HEADER.pack(1, kind, self.identity, stamp, len(raw)) + raw)
        if self.probe:
            self.measurements = dict(
                reply_encode_ns=packed - start,
                reply_send_ns=time.monotonic_ns() - packed,
            )


class Endpoint:
    """Each slot incarnation has one private stream and one owner."""

    def __init__(self, io, catalog, handler, seconds, recovery=False):
        self.io, self.seconds = io, seconds
        intro = encode((sys.path, encode((w.worker, catalog, handler))))
        self.id, self.pid = io.add(sys.executable, intro)
        try:
            self.sentinel = os.pidfd_open(self.pid)
        except BaseException:
            io.stop(self.id)
            raise
        self.token = 0
        self.requests = {}
        self.buffer = deque()
        self.expired = Event()
        self.probe = not recovery and os.getenv("OEIS_HANDOFF_METRICS") == "1"

    def slot(self, lane):
        return w.Slot(lane, self, self, self, self, self, self.expired)

    def put(self, message):
        stage, jobs, *rest = message
        solver = stage in ("solver", "stateful")
        audit = stage in ("admit", "cross_admit")
        identity, measured = rest if solver else ({}, bool(rest))
        self.requests.clear()
        batch = []
        for member, group in enumerate(
            ([j] for j in jobs) if solver or audit else [jobs]
        ):
            self.token += 1
            start = time.monotonic_ns()
            raw = encode((stage, group, True) if measured else (stage, group))
            self.requests[self.token] = (
                stage,
                group,
                member,
                identity,
                time.monotonic_ns() - start,
            )
            wall = w.AUDIT_WALL_SECONDS if audit else w.TRANSPORT_SECONDS
            batch.append(
                (
                    raw,
                    len(group),
                    round(wall * 1e9),
                    round(self.seconds * 1e9) if solver else 0,
                )
            )
        self.io.send(self.id, batch)

    def ingest(self, events):
        for token, kind, at, elapsed, started, raw, sent, size, peak in events:
            if kind == 8:
                self.buffer.append(("closed", None, None))
                continue
            stage, group, member, identity, encode_ns = self.requests[token]
            if kind == 7:
                self.expired.set()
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
                    )
                )
                continue
            begin = time.monotonic_ns()
            msg = pickle.loads(raw)
            if msg[0] != KINDS[kind]:
                raise ValueError("worker event kind mismatch")
            if kind == 2:
                del group[: len(msg[1])]
            if self.probe:
                meta = dict(
                    msg[3],
                    published=at,
                    reply_frames=1,
                    reply_bytes=len(raw) + HEADER.size,
                    reply_decode_ns=time.monotonic_ns() - begin,
                )
                if size:
                    meta.update(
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
                self.id = None


class Queue:
    def __init__(self, owner, stage):
        self.owner, self.stage = owner, stage

    def handle(self, job):
        key = next(self.owner.handles)
        self.owner.jobs[key] = job
        return key

    def append(self, job):
        self.owner.scheduler.submit(self.stage, self.handle(job))

    def extend(self, jobs):
        for job in jobs:
            self.append(job)

    def rotate(self, n=1):
        if self:
            for _ in range(n % len(self)):
                self.owner.scheduler.requeue(self.stage,[self.owner.scheduler.pop(self.stage,False)])

    def extendleft(self, jobs):
        self.owner.scheduler.requeue(self.stage, [self.handle(j) for j in jobs][::-1])

    def pop(self):
        return self.owner.jobs.pop(self.owner.scheduler.pop(self.stage, False))

    def popleft(self):
        return self.owner.jobs.pop(self.owner.scheduler.pop(self.stage, True))

    def __len__(self):
        return self.owner.scheduler.depth(self.stage)

    def __iter__(self):
        return (self.owner.jobs[k] for k in self.owner.scheduler.snapshot(self.stage))

    def __getitem__(self, index):
        return self.owner.jobs[self.owner.scheduler.snapshot(self.stage)[index]]


class NativeWorkers(w.Workers):
    def __init__(self, *args, **kwargs):
        self.io = _native.Supervisor()
        self.scheduler = _native.Scheduler()
        self.jobs, self.handles = {}, count()
        super().__init__(*args, **kwargs)
        self.queues = {stage: Queue(self, stage) for stage in self.queues}
        self._selector.unregister(self._wake_reader)
        self._selector.register(self.io, EVENT_READ)
        self._wake_reader = SimpleNamespace(
            recv=lambda _: os.read(self.io.fileno(), 4096)
        )

    @property
    def ordinary_since_optional(self):
        return self.scheduler.ordinary

    @ordinary_since_optional.setter
    def ordinary_since_optional(self, value):
        self.scheduler.ordinary = value

    def _start(self, lane):
        ep = Endpoint(self.io, self.catalog, self.handler, self.solver_fit_seconds)
        try:
            self._selector.register(ep.sentinel, EVENT_READ, ep)
            return ep.slot(lane)
        except BaseException:
            ep.stop()
            raise

    def _stop(self, slot):
        self._selector.unregister(slot.process.sentinel)
        slot.process.stop()

    def _dispatch(self, fast_only):
        lanes = [s.lane for s in self.slots]
        ordinary = self.ordinary_since_optional
        assigned = self.scheduler.dispatch(
            lanes, [bool(s.active) for s in self.slots], fast_only
        )
        if self.timing is not None:
            self.timing.counters["assignments"] += len(assigned)
            self.timing.counters["lane_count_slots"] += len(lanes) * len(
                {lanes[i] for i, _, _ in assigned}
            )
        # The native pass selects an entire round. Handoffs observe queue
        # depth and eligibility after *each* assignment, including later
        # slots in the same round. Replay that prefix only in diagnostic mode.
        observe = self.timing is not None and self.timing.handoffs
        if observe:
            self._restore_dispatch(assigned, 0, ordinary)
        for index, (i, stage, handles) in enumerate(assigned):
            slot = self.slots[i]
            slot.stage = stage
            slot.assigned_at = time.monotonic_ns()
            if observe:
                for key in handles:
                    if self.scheduler.pop(stage, True) != key:
                        raise RuntimeError("native dispatch order changed")
                self.ordinary_since_optional = self._after_batch(
                    self.ordinary_since_optional, stage, len(handles)
                )
            slot.active.extend(self.jobs.pop(k) for k in handles)
            try:
                self._send(slot, stage)
            except BaseException:
                # The current batch belongs to the slot. Unsent siblings
                # must remain recoverable even if the first write failed.
                if not observe:
                    self._restore_dispatch(assigned, index + 1, ordinary)
                raise

    @staticmethod
    def _after_batch(ordinary, stage, count):
        if stage == "cross_admit":
            return 0
        if stage in ("visible", "admit"):
            return min(8, ordinary + count)
        return ordinary

    def _restore_dispatch(self, assigned, sent, ordinary):
        for _, stage, handles in reversed(assigned[sent:]):
            self.scheduler.requeue(stage, handles)
        for _, stage, handles in assigned[:sent]:
            ordinary = self._after_batch(ordinary, stage, len(handles))
        self.ordinary_since_optional = ordinary

    def close(self):
        super().close()
        for queue in self.queues.values():
            if isinstance(queue, Queue):
                queue.owner = None
        self._wake_reader = None
        self.io = None


class NativeRecoveryWorker(w.RecoveryWorker):
    def _open(self):
        return Endpoint(
            _native.Supervisor(), self.catalog, w.recovery_stage, 0, True
        ).slot("recovery")

    @staticmethod
    def _stop(slot):
        slot.process.stop()


if __name__ == "__main__":
    child = Child(socket(fileno=0))
    sys.path[:], config = child.recv()
    entry, catalog, handler = pickle.loads(config)
    entry(child, catalog, handler)
