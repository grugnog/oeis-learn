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


def budget_ns(seconds):
    # Positive durations must never collide with the disabled sentinel.
    n, d = seconds.as_integer_ratio()
    return min((n * 1_000_000_000 + d - 1) // d, (1 << 64) - 1)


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
        if kind == 2:
            stamp = w.completion_info(msg[2])[0]
        if self.probe:
            if kind == 1:
                self.service_cpu = time.thread_time_ns()
            elif kind == 2 and hasattr(self, "service_cpu"):
                self.measurements["worker_cpu_ns"] = time.thread_time_ns() - self.service_cpu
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
        self.invalid = False
        self.started = None
        self.selection = 0
        self.progress = []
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
        requests = {}
        batch = []
        for member, group in enumerate(([j] for j in jobs) if solver or audit else [jobs]):
            token = self.token + member + 1
            start = time.monotonic_ns()
            raw = encode((stage, group, True) if measured else (stage, group))
            requests[token] = (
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
                    budget_ns(wall),
                    budget_ns(self.seconds) if solver else 0,
                )
            )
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
                or not self.started <= w.completion_info(stamp)[0] <= at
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
            self.progress.extend(indices)
            if len(set(self.progress)) != len(self.progress):
                raise ValueError("repeated index")

    def _decode(self, events):
        for token, kind, at, elapsed, started, raw, sent, size, peak, stats in events:
            deadline, write_ns, reads, wake, header_stamp = stats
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
                self.timeout_observation = dict(deadline_ns=deadline, cutoff_ns=at, available_ns=None)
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
                        *terminal,
                    )
                )
                continue
            begin = time.monotonic_ns()
            msg = pickle.loads(raw)
            if msg[0] != KINDS[kind]:
                raise ValueError("worker event kind mismatch")
            if kind in (1, 2) and header_stamp != (
                msg[2] if kind == 1 else w.completion_info(msg[2])[0]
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
        self.owner.scheduler.submit_many(self.stage, [self.handle(j) for j in jobs])

    def rotate(self, n=1):
        if self:
            for _ in range(n % len(self)):
                self.owner.scheduler.requeue(self.stage, [self.owner.scheduler.pop(self.stage, False)])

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


class Assignment:
    """Owner view of the outstanding handles in one native incarnation."""

    def __init__(self, owner, index, token):
        self.scheduler, self.jobs = owner.scheduler, owner.jobs
        self.index, self.token = index, token

    def keys(self):
        return self.scheduler.active(self.index, self.token)

    def __len__(self):
        return self.scheduler.active_len(self.index, self.token)

    def __getitem__(self, index):
        return self.jobs[self.keys()[index]]

    def __iter__(self):
        return (self.jobs[k] for k in self.keys())

    def popleft(self):
        (key,) = self.scheduler.take(self.index, self.token, 1)
        return self.jobs.pop(key)


class NativeWorkers(w.Workers):
    early_checks = False

    def __init__(self, *args, **kwargs):
        self.io = _native.Supervisor()
        self.scheduler = _native.Scheduler()
        self.jobs, self.handles = {}, count()
        super().__init__(*args, **kwargs)
        self.queues = {stage: Queue(self, stage) for stage in self.queues}
        self._selector.unregister(self._wake_reader)
        self._selector.register(self.io, EVENT_READ)
        self._wake_reader = SimpleNamespace(recv=lambda _: os.read(self.io.fileno(), 4096))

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
            slot = ep.slot(lane)
            slot.active = Assignment(self, self.scheduler.open(ep.id, lane), ep.id)
            return slot
        except BaseException:
            ep.stop()
            raise

    def _stop(self, slot):
        self._selector.unregister(slot.process.sentinel)
        slot.process.stop()

    def dispatch_checks(self):
        if self.queues["admit"] or self.queues["visible"] or self.queues["cross_admit"]:
            self._dispatch_lane("check")

    def _dispatch(self, lane):
        assigned = self.scheduler.select(lane == "fast")
        if lane is not None and lane != "fast":
            # Selection previews slices independently per lane. Only assign()
            # commits queue ownership and advances the optional fairness count.
            assigned = [row for row in assigned if self.slots[row[0]].lane == lane]
        if self.timing is not None:
            self.timing.counters["assignments"] += len(assigned)
            self.timing.counters["lane_count_slots"] += len(self.slots) * len(
                {self.slots[i].lane for i, _, _ in assigned}
            )
        for i, stage, handles in assigned:
            slot = self.slots[i]
            self.scheduler.assign(i, slot.active.token, stage, handles)
            slot.stage = stage
            slot.assigned_at = time.monotonic_ns()
            token = slot.process.token
            try:
                self._send(slot, stage)
            except BaseException:
                if slot.process.token == token:
                    # No request crossed the process boundary.
                    self.scheduler.unsent(i, slot.active.token)
                    slot.stage, slot.assigned_at = "", None
                    if self.timing:
                        self.flow[stage + ".requeued"] += len(handles)
                else:
                    # A send may have reached the child. Leave assignment ownership
                    # intact until poll drains complete replies and retires the seat.
                    slot.process.buffer.append(("closed", None, None))
                    try:
                        slot.process.kill()
                    except ProcessLookupError:
                        pass
                raise

    def _requeue(self, slot):
        # Native retirement returns exactly the unconsumed suffix.
        pass

    def retire(self, slot, *, stopping=False):
        rows = super().retire(slot, stopping=stopping)
        self.scheduler.retire(slot.active.index, slot.active.token)
        return rows

    def _collect_ready(self, ready):
        order = self.scheduler.order()
        batches = self.io.collect_many([token for _, token in order])
        results = []
        for (i, token), batch in zip(order, batches, strict=True):
            slot = self.slots[i]
            if token != slot.process.id:
                raise RuntimeError("stale worker incarnation")
            slot.process.ingest(batch)
            done, closed = self.collect(slot)
            results.extend(done)
            if closed or slot.process in ready:
                results.extend(self.cancel(i))
        return results

    def pending(self):
        handles = self.scheduler.pending([s for s in self.queues if s != "stateful"])
        return sorted(((s, self.jobs[k]) for s, k in handles), key=lambda pair: pair[1]["cursor"])

    def pending_probes(self):
        return {self.jobs[k]["audit_id"] for _, k in self.scheduler.pending(["stateful"])}

    def close(self):
        super().close()
        for queue in self.queues.values():
            if isinstance(queue, Queue):
                queue.owner = None
        self._wake_reader = None
        self.io = None


class NativeRecoveryWorker(w.RecoveryWorker):
    def _open(self):
        return Endpoint(_native.Supervisor(), self.catalog, w.recovery_stage, 0, True).slot("recovery")

    @staticmethod
    def _stop(slot):
        slot.process.stop()


if __name__ == "__main__":
    child = Child(socket(fileno=0))
    sys.path[:], config = child.recv()
    entry, catalog, handler = pickle.loads(config)
    entry(child, catalog, handler)
