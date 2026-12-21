"""Reusable CPU processes. The supervisor owns cursors until it receives a result."""

import hashlib
import json
import math
import os
import pickle
import signal
import sys
import time
from collections import Counter, deque
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field
from itertools import batched
from multiprocessing import get_context
from queue import Empty, SimpleQueue
from select import POLLIN, poll
from selectors import DefaultSelector, EVENT_READ
from socket import MSG_DONTWAIT, socketpair
from struct import Struct
from threading import Event, Lock, Thread
from uuid import uuid4

from . import (DEFAULT_CHECK_WORKERS, DEFAULT_FAST_WORKERS, DEFAULT_SOLVER_FIT_SECONDS,
               DEFAULT_SOLVER_WORKERS, _native, validate_solver_fit_seconds)
from .attribution import reference
from .timing import Substeps
from . import qualification

AUDIT_WALL_SECONDS = 300.0
TRANSPORT_SECONDS = 300.0  # Dispatch and reply watchdog, separate from native execution limits.


class SolverConnection:
    """Frame internal worker messages so the relay can time out a partial read."""

    length = Struct("!Q")

    def __init__(self, sock):
        self.socket = sock
        self.probe = False
        self.worker_side = False
        self.measurements = {}

    def fileno(self):
        return self.socket.fileno()

    def close(self):
        self.socket.close()

    def send(self, message, deadline=None):
        if self.probe:
            started = time.monotonic_ns()
            if self.worker_side:
                if message[0] == "started":
                    self.service_cpu = time.thread_time_ns()
                if message[0] == "done" and hasattr(self, "service_cpu"):
                    self.measurements["worker_cpu_ns"] = time.thread_time_ns() - self.service_cpu
                message = (*message, self.measurements)
                self.measurements = {}
        data = pickle.dumps(message, protocol=pickle.HIGHEST_PROTOCOL)
        frame = self.length.pack(len(data)) + data
        if self.probe:
            encoded = time.monotonic_ns()
        if deadline is None:
            self.socket.sendall(frame)
            if self.probe:
                # Encode and write costs piggyback on the next receipt.
                self.measurements.update(reply_encode_ns=encoded-started, reply_send_ns=time.monotonic_ns()-encoded)
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("audit dispatch expired")
        previous = self.socket.gettimeout()
        try:
            self.socket.settimeout(remaining)
            self.socket.sendall(frame)
        finally:
            self.socket.settimeout(previous)
        if self.probe:
            self.measurements.update(request_encode_ns=encoded-started, request_bytes=len(frame),
                                     request_send_ns=time.monotonic_ns()-encoded, request_frames=1)

    def read(self, size, deadline):
        data = bytearray()
        flags = MSG_DONTWAIT if deadline is not None else 0
        while len(data) < size:
            try:
                chunk = self.socket.recv(size - len(data), flags)
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("incomplete solver reply") from None
                ready = poll()
                ready.register(self.socket, POLLIN)
                ready.poll(math.ceil(min(remaining, 3600) * 1000))
                continue
            if not chunk:
                raise EOFError("worker closed the stream")
            data.extend(chunk)
        return data

    def recv(self, deadline=None):
        size, = self.length.unpack(self.read(self.length.size, deadline))
        data = self.read(size, deadline)
        if not self.probe:
            return pickle.loads(data)
        arrived = time.monotonic_ns()
        msg = pickle.loads(data)
        if self.worker_side:
            self.measurements.update(request_decode_ns=time.monotonic_ns()-arrived)
        else:
            self.measurements.update(reply_bytes=size+self.length.size, reply_frames=1,
                                     reply_decode_ns=time.monotonic_ns()-arrived)
            if len(msg) == 4:
                self.measurements.update(msg[-1])
                msg = msg[:3]
        return msg


def fit_inputs(items):
    return [(j["structure"], [j["prompt"]["terms"][i] for i in j["subset"]]) for j in items]


def scoped_fit_inputs(items):
    return [(source, selected, job["prompt"]["terms"], job["subset"])
            for (source, selected), job in zip(fit_inputs(items), items)]


def native_stage(reader, stage, items):
    if stage in ("fast", "solver"):
        return json.loads(_native.fit_batch(scoped_fit_inputs(items), stage == "solver"))
    if stage == "stateful":
        return [archived_witness(job, None) for job in items]
    if stage == "visible":
        if items and "index_path" in items[0]:
            return [json.loads(reader.indexed_visible(j["index_path"], j["prompt"]["entry"], j["fit"]["ground"],
                               j["prompt"]["terms"], j["cursor"], j["probe_serial"])) for j in items]
        return json.loads(
            _native.visible_batch(
                [(j["fit"]["ground"], j["prompt"]["terms"]) for j in items], perfect_only=True
            )
        )
    if stage not in ("admit", "cross_admit"):
        raise ValueError(f"unknown search stage {stage}")
    return [audit_job(reader, job) for job in items]


WITNESS_POLICY = "visible-loop/v2"


def checked_witness(cache, structure, assignment, package, guest, indices):
    def execute():
        return _native.stateful_witness(structure, assignment, indices, guest=guest,
                                        rules=json.dumps(package["rules"]))

    if cache is None:
        return execute()
    key = [WITNESS_POLICY, structure, assignment, indices, hashlib.sha256(guest).hexdigest(), package]
    record = cache.get("loop_witness", key)
    if record is None:
        record = cache.put("loop_witness", key, {"witness": execute()})
    return record["witness"]


def archived_witness(job, cache):
    _native.validate_frozen(job["structure"], job["assignment"], job["wasm"], job["literals"])
    package = dict(wasm=list(job["wasm"]), literals=job["literals"], rules=job["rules"])
    return checked_witness(cache, job["structure"], job["assignment"], package, job["guest"], job["indices"])


def audit_job(reader, job, report=None, selected=None, cache=None, detail=None):
    from .rewrite import review
    prompt, fit = job["prompt"], job["fit"]
    if reader.revision != prompt["revision"]:
        raise ValueError("incompatible catalog revision")
    structure, assignment = fit["structure"], fit["assignment"]
    executable = job["executable"]
    package = json.dumps(executable)
    try:
        ground = _native.validate_assignment(structure, assignment, fit.get("ground"), package)
    except ValueError:
        return None, {"invalid_source": 1}
    evidence = review(reader, prompt, structure, assignment, executable, _native.guest_bytes(),
                      report=report, selected=selected, cache=cache, interrupted=job.get("rewrite_fallback"),
                      validated_ground=ground, detail=detail)
    return finish_audit(evidence, prompt, cache, detail)


def finish_audit(evidence, prompt, cache, detail):
    if detail:
        detail.finish("evidence")
    if evidence["qualification"]["eligible"] and "(loop " in evidence["structure"]:
        indices = [index for index, _ in prompt["terms"]]
        selected_package = evidence["executable"]
        guest = _native.guest_bytes()
        try:
            evidence["loop_witness"] = checked_witness(cache, evidence["structure"], evidence["assignment"],
                                                        selected_package, guest, indices)
        except ValueError:
            pass  # Leave interrupted diagnostics retryable.
        else:
            evidence["loop_witness_policy"] = WITNESS_POLICY
        if detail:
            detail.finish("witness")
    failure = (evidence["qualification"]["first_failure"] or {}).get("error")
    return evidence, {failure: 1} if failure else {}


def interrupted_audit(job, stage, cause):
    job = dict(job, **job.get("audit_selected", {}))
    prompt, fit = job["prompt"], job["fit"]
    indices = job.get("confirmed_indices", [])
    q = qualification.interrupted(prompt["entry"], prompt["revision"], prompt["terms"], qualification.POLICY,
                                  indices, job.get("audit_source", ""), job.get("projection_receipt"), cause)
    rewrite = job.get("rewrite", job.get("rewrite_fallback"))
    return dict(entry=prompt["entry"], revision=prompt["revision"], prompt=prompt["terms"],
                structure=fit["structure"], assignment=fit["assignment"], executable=job["executable"],
                target=json.loads(_native.tokens(fit["structure"])), origin=job.get("origin"),
                attempt=dict(cursor=job["cursor"], stage=stage), qualification=q,
                **({"rewrite": rewrite} if rewrite is not None else {}))


def worker(pipe, catalog, handler):
    signal.signal(signal.SIGUSR1, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if isinstance(pipe, SolverConnection):
        pipe.worker_side = True
        pipe.probe = handler is not recovery_stage and os.environ.get("OEIS_HANDOFF_METRICS") == "1"
    reader = None
    cache = None
    previous = Counter()
    profile = os.environ.get("OEIS_PHASE_TIMING") in ("summary", "1")
    detailed = (os.environ.get("OEIS_PHASE_TIMING") == "1" and os.environ.get("OEIS_HANDOFF_METRICS") == "1")
    steps = Counter() if detailed else None
    if handler is native_stage:
        _native.clear_tested()
        _native.clear_indexed()

    def metrics():
        if handler is not native_stage:
            return
        current = Counter({f"{stage}.{name}": n for stage, values in json.loads(_native.tested_stats()).items()
                           for name, n in values.items()})
        if steps:
            current.update(steps)
        if cache is not None:
            current.update(cache.stats)
        if cache is not None and cache.observed is not None:
            current.update({"profile.cache." + k: v for k, v in cache.observed.items()})
        if reader is not None and profile:
            current.update({"profile.catalog." + k: v for k, v in json.loads(reader.profile_stats()).items()})
        delta = current - previous
        if delta:
            pipe.send(("tested_metrics", dict(delta), None))
        previous.update(delta)
    try:
        while True:
            message = pipe.recv()
            if message is None:
                return
            stage, jobs, *timed = message
            traced = bool(timed)
            if traced:
                pipe.send(("received", time.monotonic_ns(), None))
            if stage == "fast" and handler is native_stage:
                completed = 0
                def report(index, encoded):
                    nonlocal completed
                    if encoded is None:
                        pipe.send(("started", jobs[index]["cursor"], time.monotonic_ns()))
                    else:
                        finished_ns = time.monotonic_ns()
                        metrics()
                        pipe.send(("done", [json.loads(encoded)], finished_ns))
                        completed = index + 1
                try:
                    _native.fit_batch(scoped_fit_inputs(jobs), False, report)
                    continue
                except (ValueError, TypeError, KeyError, IndexError):
                    # A malformed batch argument can fail conversion before Rust
                    # starts it. Isolate remaining inputs and preserve healthy peers.
                    jobs = jobs[completed:]
            for job in jobs:
                started_ns = time.monotonic_ns()
                pipe.send(("started", job["cursor"], started_ns))
                try:
                    if stage != "stateful" and reader is None and catalog is not None:
                        reader = _native.CatalogReader(catalog)
                    indexed = traced and stage == "visible" and handler is native_stage and "index_path" in job
                    admission = traced and handler is native_stage and stage in ("admit", "cross_admit")
                    if admission:
                        before = _native.indexed_work()
                    if indexed:
                        evaluations_before = reader.visible_evaluations
                    if cache is None and job.get("tested_path") and handler is native_stage:
                        from .tested import TestedStore
                        cache = TestedStore(job["tested_path"])
                    if stage == "stateful" and handler is native_stage:
                        answer = archived_witness(job, cache)
                    elif stage in ("admit", "cross_admit") and handler is native_stage:
                        def progress(source, receipt, indices):
                            pipe.send(("audit_progress", (source, receipt, indices), None))
                        detail = Substeps(steps, "profile." + stage) if detailed else None
                        answer = audit_job(reader, job, progress, lambda chosen: pipe.send(("audit_selected", chosen, None)),
                                           cache, detail)
                    else:
                        answer, = handler(reader, stage, [job])
                    finished = time.monotonic_ns()
                    if admission:
                        finished = (finished, tuple(n - old for n, old in zip(_native.indexed_work(), before)))
                    if indexed:
                        finished = (finished, reader.visible_evaluations - evaluations_before)
                    metrics()
                    pipe.send(("done", [answer], finished))
                except Exception as exc:
                    detail = str(exc) or type(exc).__name__
                    pipe.send(("done", [None], (time.monotonic_ns(), detail)))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        pipe.close()


def completion_info(receipt):
    """Decode the finish time, failure and optional diagnostic payload for either consumer."""
    if isinstance(receipt, tuple):
        stamp, detail = receipt
        return (stamp, detail, None) if isinstance(detail, str) else (stamp, None, detail)
    return receipt, None, None


def solver_batch(pipe, jobs, publish, process, seconds, identity, kind="solver", measured=False):
    for member, job in enumerate(jobs):
        prompt = job.get("prompt", {})
        attempt = dict(identity, member=member, cursor=job["cursor"], entry=prompt.get("entry"),
                       catalog_revision=prompt.get("revision"), subset=job.get("subset"))
        request = (kind, [job], True) if measured else (kind, [job])
        sent = time.monotonic_ns()
        deadline = sent / 1e9 + TRANSPORT_SECONDS
        started = None
        stage = "solver_fit" if kind == "solver" else "stateful_witness"
        try:
            pipe.send(request, deadline)
            while True:
                event, data, error = pipe.recv(deadline)
                if event == "started":
                    started = error
                    deadline = started / 1e9 + seconds
                    publish(event, data, error)
                elif event in ("tested_metrics", "received"):
                    publish(event, data, None)
                elif event == "done":
                    publish(event, data, error)
                    break
        except TimeoutError:
            # Read all available bytes at the cutoff. An unfinished frame
            # cannot keep this incarnation or its queued peers occupied.
            cutoff = time.monotonic_ns()
            elapsed = (cutoff - (started or sent)) / 1e9
            if getattr(pipe, "profile_timeouts", False):
                # The transport and owner share this local object. Keep diagnostics
                # out of the timeout receipt, which may be checkpointed.
                try:
                    with open(f"/proc/{process.pid}/status") as status:
                        for line in status:
                            if line.startswith("VmHWM:"):
                                pipe.peak_bytes = int(line.split()[1])*1024
                                break
                except (OSError, ValueError, IndexError):
                    pass
            process.kill()
            cause = "solver_wall_timeout" if kind == "solver" else "stateful_wall_timeout"
            if started is None:
                cause = "transport_timeout"
            publish("timeout", dict(attempt=attempt, elapsed_seconds=elapsed, stage=stage, cause=cause), cutoff)
            return False
    return True


def relay(pipe, requests, replies, notify, process, seconds, expired):
    """One blocking transport per worker. Only the owner changes search state."""
    def publish(event, data, error, fast=False):
        if getattr(pipe, "probe", False):
            meta, pipe.measurements = pipe.measurements, {}
            meta["published"] = time.monotonic_ns()
            replies.put((event, data, error, meta))
        else:
            replies.put((event, data, error))
        # One producer per slot. A longer queue already has a wake or a drain
        # in progress. If the owner consumed this reply, it needs no wake.
        if not fast or replies.qsize() == 1:
            wake = notify()
            if wake:
                pipe.measurements.update(wake)
        elif getattr(pipe, "probe", False):
            pipe.measurements["suppressed"] = 1

    try:
        while (message := requests.get()) is not None:
            if getattr(pipe, "probe", False):
                pipe.measurements["dequeued"] = time.monotonic_ns()
            if message[0] in ("solver", "stateful"):
                kind, jobs, identity, measured = message
                if not solver_batch(pipe, jobs, publish, process, seconds, identity, kind, measured):
                    expired.set()
                    return
                continue
            if message[0] in ("admit", "cross_admit"):
                # Dispatch individually so each candidate has its own wall budget.
                for job in message[1]:
                    started = time.monotonic()
                    deadline = started + AUDIT_WALL_SECONDS
                    try:
                        pipe.send((message[0], [job], *message[2:]), deadline)
                        while True:
                            event, data, error = pipe.recv(deadline)
                            publish(event, data, error)
                            if event == "done":
                                break
                    except TimeoutError:
                        cutoff = time.monotonic_ns()
                        process.kill()
                        publish("timeout", dict(cause="audit_wall_timeout", stage=message[0],
                                attempt={"cursor": job["cursor"]}, elapsed_seconds=cutoff / 1e9 - started), cutoff)
                        expired.set()
                        return
                continue
            stage, jobs = message[:2]
            completed = 0
            started = time.monotonic()
            try:
                pipe.send(message, started + TRANSPORT_SECONDS)
                while completed < len(jobs):
                    event, data, error = pipe.recv(started + TRANSPORT_SECONDS)
                    if event == "done":
                        completed += len(data)
                        started = time.monotonic()
                    publish(event, data, error, fast=stage == "fast")
            except TimeoutError:
                cutoff = time.monotonic_ns()
                process.kill()
                publish("timeout", dict(cause="transport_timeout", stage=stage,
                        attempt={"cursor": jobs[completed]["cursor"]},
                        elapsed_seconds=cutoff / 1e9 - started), cutoff)
                expired.set()
                return
    except (OSError, EOFError):
        publish("closed", None, None)
    finally:
        pipe.close()


@dataclass
class Slot:
    lane: str
    process: object
    pipe: object
    requests: SimpleQueue
    replies: SimpleQueue
    transport: Thread
    expired: Event
    stage: str = ""
    active: deque = field(default_factory=deque)
    running: bool = False
    audit_source: str = ""
    projection_receipt: str | None = None
    audit_selected: dict | None = None
    matched_indices: list = field(default_factory=list)
    incarnation: str = field(default_factory=lambda: uuid4().hex)
    batch: int = 0
    timeout: dict | None = None
    measured: bool = False
    metric_batch: int = 0
    metric_dispatch: int = 0
    metric_start: int | None = None
    opened_ns: int = field(default_factory=time.monotonic_ns)
    assigned_at: int | None = None
    serving_at: int | None = None
    assigned_ns: int = 0
    service_ns: int = 0

    def finish_service(self, stamp):
        if self.serving_at is not None:
            self.service_ns += stamp - self.serving_at
            self.serving_at = None

    def account(self, totals, now):
        # Include partial batches and long-running calls without closing their
        # clocks. A later receipt supplies the worker's actual finish time.
        totals["capacity_ns"] += now - self.opened_ns
        totals["assigned_ns"] += self.assigned_ns + (now - self.assigned_at if self.assigned_at is not None else 0)
        totals["service_ns"] += self.service_ns + (now - self.serving_at if self.serving_at is not None else 0)


def start_slot(lane, catalog, handler, notify, seconds=DEFAULT_SOLVER_FIT_SECONDS):
    ctx = get_context("spawn")
    parent, child = map(SolverConnection, socketpair())
    process = ctx.Process(
        target=worker, args=(child, catalog, handler), daemon=True
    )
    requests, replies = SimpleQueue(), SimpleQueue()
    parent.probe = lane != "recovery" and os.environ.get("OEIS_HANDOFF_METRICS") == "1"
    expired = Event()
    transport = Thread(target=relay, args=(parent, requests, replies, notify, process, seconds, expired), daemon=True)
    try:
        process.start()
        transport.start()
    except BaseException:
        parent.close()
        if process.pid is not None:
            process.kill()
            process.join()
        process.close()
        raise
    finally:
        child.close()
    return Slot(lane, process, parent, requests, replies, transport, expired)


def stop_slot(slot):
    slot.requests.put(None)
    if slot.process.is_alive():
        slot.process.kill()
    slot.process.join()
    slot.transport.join()
    slot.process.close()


def validate_worker_count(option, count):
    if type(count) is not int or count < 1:
        raise ValueError(f"{option} must be a positive integer")
    return count


class Workers:
    _vacant = frozenset()

    def __init__(self, catalog, *, fast_workers=DEFAULT_FAST_WORKERS, solver_workers=DEFAULT_SOLVER_WORKERS,
                 check_workers=DEFAULT_CHECK_WORKERS, handler=native_stage, on_verified=None, on_failures=None,
                 index_path=None, solver_fit_seconds=DEFAULT_SOLVER_FIT_SECONDS, run_id=None, timing=None):
        validate_worker_count("--fast-workers", fast_workers)
        validate_worker_count("--solver-workers", solver_workers)
        validate_worker_count("--check-workers", check_workers)
        self.catalog = catalog
        self.handler = handler
        self.on_verified = on_verified
        self.on_failures = on_failures
        self.flow = Counter()
        self.tested_metrics = Counter()
        self.tested_path = None
        self.index_path = index_path
        self.timing = timing if timing is not None and timing.enabled else None
        if self.timing is not None:
            self.timing.counters.setdefault("empty_reply_queues", 0)
            self.timing.counters.setdefault("results_on_wakeup", 0)
        if self.timing is not None and os.environ.get("OEIS_HANDOFF_METRICS") == "1":
            from .handoffs import Handoffs
            self.timing.handoffs = Handoffs()
        self.run_id = run_id
        self.solver_fit_seconds = validate_solver_fit_seconds(solver_fit_seconds)
        self.ordinary_since_optional = 0
        self.last_wake_reason = None
        self.pending_audits = Counter()
        self.reserved_recipients = set()
        self.queues = {s: deque() for s in ("fast", "solver", "visible", "admit", "cross_admit", "stateful")}
        self.session_start_ns = time.monotonic_ns()
        self.retired_time = {lane: Counter() for lane in ("fast", "solver", "check")}
        self.slots = []
        self._resources = ExitStack()
        self._wake_lock = Lock()
        self._wake_pending = False
        try:
            self._selector = self._resources.enter_context(DefaultSelector())
            reader, writer = socketpair()
            self._wake_reader = self._resources.enter_context(reader)
            self._wake_writer = self._resources.enter_context(writer)
            self._selector.register(reader, EVENT_READ)
            for lane, count in (("fast", fast_workers), ("solver", solver_workers), ("check", check_workers)):
                for _ in range(count):
                    self.slots.append(self._start(lane))
        except BaseException:
            self.close()
            raise

    def _start(self, lane):
        slot = start_slot(lane, self.catalog, self.handler, self._notify, self.solver_fit_seconds)
        if lane == "solver" and self.timing and self.timing.enabled:
            slot.pipe.profile_timeouts = True
        try:
            self._selector.register(slot.process.sentinel, EVENT_READ, slot.process)
        except BaseException:
            stop_slot(slot)
            raise
        return slot

    def _restore_slots(self):
        # Native seats reuse the lowest vacant index. Preserve the original
        # slot order and surface a persistent launch failure to the caller.
        for index in sorted(self._vacant):
            self.slots[index] = self._start(self.slots[index].lane)
            self._vacant -= {index}

    def add_worker(self, lane):
        """Append only after the transport and process sentinel are registered."""
        if lane not in ("solver", "check"):
            raise ValueError("only solver and check pools can grow")
        if self._vacant:
            self._restore_slots()
        self.slots.append(self._start(lane))

    def _notify(self):
        # All relays share one outstanding byte. A burst of replies needs only
        # one wakeup, and an idle worker's exit wakes the same selector.
        probe = self.timing and self.timing.handoffs
        if probe:
            start = time.monotonic_ns()
        with self._wake_lock:
            if probe:
                locked, coalesced = time.monotonic_ns(), self._wake_pending
            if not self._wake_pending:
                self._wake_writer.send(b"x")
                self._wake_pending = True
        if probe:
            return dict(wake_lock_ns=locked-start, notify_ns=time.monotonic_ns()-locked,
                        coalesced=int(coalesced), notified=int(not coalesced))

    @staticmethod
    def audit_key(entry, fit):
        return entry, fit["structure"], tuple(fit["assignment"])

    def track_audit(self, stage, job, delta):
        if stage in ("admit", "cross_admit") and "fit" in job:
            key = self.audit_key(job["prompt"]["entry"], job["fit"])
            self.pending_audits[key] += delta
            if not self.pending_audits[key]:
                del self.pending_audits[key]
            if job.get("reserved"):
                recipient = job["prompt"]["entry"]
                if delta > 0:
                    self.reserved_recipients.add(recipient)
                else:
                    self.reserved_recipients.remove(recipient)

    def submit(self, stage, job):
        self.track_audit(stage, job, 1)
        self.queues[stage].append(job)
        if self.timing is not None:
            self.flow[stage + ".entered"] += 1
            if stage == "solver" and self.timing.enabled:
                self.timing.solver_arrivals[id(job)] = time.monotonic_ns()
            tags = job.get("origin") or {}
            self.flow["origin." + stage + "." + tags.get("operation", "unknown")] += 1
        if self.timing is not None and self.timing.handoffs:
            self.timing.handoffs.arrival(stage, job)
            self.timing.handoffs.transition(self)

    def dispatch(self, *, fast_only=False):
        if self._vacant:
            self._restore_slots()
        if self.timing is None:
            return self._dispatch(fast_only)
        with self.timing.span("worker_dispatch"):
            self.timing.counters["dispatch_slots"] += len(self.slots)
            return self._dispatch(fast_only)

    def next_stage(self, lane):
        if lane == "check":
            stages = (("cross_admit", "admit", "visible") if self.ordinary_since_optional >= 8
                      else ("admit", "visible", "cross_admit"))
        elif lane == "solver":
            stages = ("stateful", "solver")
        else:
            stages = (lane,)
        return next((s for s in stages if self.queues[s]), None)

    def _dispatch(self, fast_only):
        free = {}
        for slot in self.slots:
            if slot.active or (fast_only and slot.lane != "fast"):
                continue
            stage = self.next_stage(slot.lane)
            if stage is None:
                continue
            queue = self.queues[stage]
            if self.timing is not None:
                self.timing.counters["assignments"] += 1
            if slot.lane not in free:
                free[slot.lane] = sum(s.lane == slot.lane and not s.active for s in self.slots)
                if self.timing is not None:
                    self.timing.counters["lane_count_slots"] += len(self.slots)
            shared = free[slot.lane]
            free[slot.lane] -= 1
            count = min(8, (len(queue) + shared - 1) // shared)
            if stage == "cross_admit":
                count = 1 if self.queues["visible"] or self.queues["admit"] else count
                self.ordinary_since_optional = 0
            elif slot.lane == "check":
                if self.queues["cross_admit"]:
                    count = min(count, 8 - self.ordinary_since_optional)
                self.ordinary_since_optional = min(8, self.ordinary_since_optional + count)
            slot.stage = stage
            slot.assigned_at = time.monotonic_ns()
            slot.active.extend(queue.popleft() for _ in range(count))
            self._send(slot, stage)

    def _send(self, slot, stage):
        # Receipts, including milestone snapshots, stay with the owner throughout the job.
        batch = list(slot.active)
        if self.timing is not None:
            self.flow[stage + ".attempts"] += len(batch)
        handoffs = self.timing.handoffs if self.timing is not None else None
        slot.measured = bool(handoffs)
        if handoffs:
            handoffs.dispatched(slot, batch)
            handoffs.transition(self)
        if self.handler is native_stage:
            batch = [job.copy() for job in batch]
            for job in batch:
                job.pop("origin", None)
                if stage in ("admit", "cross_admit", "stateful") and self.tested_path:
                    job["tested_path"] = self.tested_path
        if stage == "visible" and self.index_path:
            batch = [dict(job, index_path=self.index_path) if "probe_serial" in job else job for job in batch]
        if handoffs:
            handoffs.observe(stage, "prepare_ns", time.monotonic_ns()-slot.metric_dispatch)
        if slot.lane == "solver":
            slot.batch += 1
            identity = dict(run_id=self.run_id, worker=slot.incarnation, pid=slot.process.pid, batch=slot.batch)
            slot.requests.put((stage, batch, identity, slot.measured))
        elif slot.measured:
            slot.requests.put((stage, batch, True))
        else:
            slot.requests.put((stage, batch))

    def publish_audit(self, stage, job, evidence):
        if self.timing is not None:
            self.flow[stage + ".published"] += 1
        if "origin" in job:
            evidence["origin"] = dict(job["origin"], reference=reference(
                evidence["entry"], evidence["structure"], evidence["assignment"]))
        if stage == "cross_admit" and "origin" in evidence:
            evidence["origin"]["audit_lane"] = "reserved" if job.get("reserved") else "general"
        if "proposal_source" in job:
            self.on_verified(evidence, source=job["proposal_source"])
        else:
            self.on_verified(evidence)

    def receive(self, slot, event, data, error):
        if event == "tested_metrics":
            for key, value in data.items():
                if key.startswith("profile."):
                    self.flow[key[8:]] += value
                else:
                    self.tested_metrics[key] += value
            return []
        if event in ("started", "done", "audit_selected", "audit_progress") and not slot.active:
            if self.timing is not None:
                self.flow[slot.lane + ".trailing"] += 1
            return []
        if event == "audit_selected":
            # Recovery checkpoints contain the original job. An in-flight
            # comparison or completed audit belongs only to this worker attempt.
            slot.audit_selected = data
            return []
        if event == "audit_progress":
            slot.audit_source, slot.projection_receipt, indices = data
            slot.matched_indices.extend(indices)
            return []
        handoffs = self.timing.handoffs if self.timing is not None else None
        stamp, failure, evaluations = completion_info(error) if event == "done" else (error, None, None)
        # The scaler may have finished while this measured batch was running.
        if evaluations is not None and slot.measured:
            if handoffs and slot.stage in ("admit", "cross_admit"):
                hits, executions = evaluations
                handoffs.counts[f"{slot.stage}.index_hits"] += hits
                handoffs.counts[f"{slot.stage}.index_executions"] += executions
            elif handoffs:
                handoffs.counts["indexed_probes_sampled"] += 1
                handoffs.counts["indexed_evaluations_sampled"] += evaluations
        if handoffs:
            handoffs.reply(slot, event, data, stamp)
            if failure:
                handoffs.counts[f"{slot.lane}.failure.handler_error"] += len(data)
        if event == "received":
            return []
        slot.running = event == "started"
        if slot.running:
            slot.serving_at = stamp
            if slot.stage in ("fast", "solver"):
                self.tested_metrics["fit.started." + slot.stage] += 1
            slot.audit_source = ""
            slot.projection_receipt = None
            slot.audit_selected = None
            slot.matched_indices.clear()
            if data != slot.active[0]["cursor"]:
                raise ValueError("worker cursor mismatch")
            return []
        results = []
        if self.timing is not None:
            self.flow[slot.stage + ".exited"] += len(data)
            self.flow[slot.stage + (".failed" if failure else ".completed")] += len(data)
            if slot.serving_at is not None:
                duration = stamp - slot.serving_at
                suffix = ".failed_service_ns" if failure else ".service_ns"
                self.flow[slot.stage + suffix] += duration
                if not failure and len(data) == 1:
                    source = slot.active[0].get("proposal_source", "unknown")
                    group = f"origin.{slot.stage}.{source}"
                    self.flow[group+".completed"] += 1
                    self.flow[group+".service_ns"] += duration
        slot.finish_service(stamp)
        error = failure
        for answer in data:
            self.track_audit(slot.stage, slot.active[0], -1)
            if slot.stage in ("admit", "cross_admit"):
                if answer is not None and self.handler is native_stage:
                    evidence, failures = answer
                    if failures and self.on_failures is not None:
                        self.on_failures(failures)
                    if evidence is not None and self.on_verified is not None:
                        self.publish_audit(slot.stage, slot.active[0], evidence)
                elif answer is not None and self.on_verified is not None:
                    self.on_verified(answer)
                answer = None
            job = slot.active.popleft()
            if slot.stage == "solver" and getattr(self.timing, "solver_arrivals", None):
                self.timing.solver_arrivals.pop(id(job), None)
            if error and slot.stage in ("admit", "cross_admit"):
                job = dict(job, audit_selected=slot.audit_selected or {}, confirmed_indices=list(slot.matched_indices),
                           audit_source=slot.audit_source, projection_receipt=slot.projection_receipt)
            slot.audit_selected = None
            results.append((slot.stage, job, answer, error))
        if not slot.active:
            if slot.assigned_at is not None:
                slot.assigned_ns += time.monotonic_ns() - slot.assigned_at
                slot.assigned_at = None
            if handoffs:
                handoffs.transition(self)
        return results

    def collect(self, slot):
        results = []
        closed = False
        saw_reply = False
        while True:
            try:
                event, data, error, *metadata = slot.replies.get_nowait()
            except Empty:
                if self.timing is not None and not saw_reply:
                    self.timing.counters["empty_reply_queues"] += 1
                return results, closed
            if self.timing is not None:
                saw_reply = True
                self.timing.counters["reply_messages"] += 1
            detail = self.timing.handoffs if self.timing else None
            if detail and metadata:
                detail.frame(slot, metadata[0])
            if event in ("closed", "timeout"):
                closed = True
                if event == "timeout":
                    slot.timeout = data
                    slot.cutoff_ns = error
                    # The watchdog stopped the job before the owner collected it.
                    slot.finish_service(error)
            else:
                if detail:
                    begin = time.monotonic_ns()
                results.extend(self.receive(slot, event, data, error))
                if detail:
                    detail.observe(slot.stage, "handler_ns", time.monotonic_ns()-begin)

    def _stop(self, slot):
        self._selector.unregister(slot.process.sentinel)
        stop_slot(slot)

    def retire(self, slot, *, stopping=False):
        self._stop(slot)
        # Joining the relay makes every complete reply available, including a
        # started notification for a native call interrupted by external kill.
        # Retain the published pending work unless a watchdog outcome needs
        # reconciliation with the earlier replies on that slot.
        results = []
        if not stopping or slot.expired.is_set():
            results, _ = self.collect(slot)
        slot.account(self.retired_time[slot.lane], time.monotonic_ns())
        if self.timing and self.timing.handoffs and (slot.timeout or not stopping):
            self.timing.handoffs.retired(slot, slot.timeout["cause"] if slot.timeout else "worker_loss")
        if (slot.running or slot.timeout) and slot.active and (slot.timeout or not stopping):
            if self.timing is not None:
                self.flow[slot.stage + ".exited"] += 1
                self.flow[slot.stage + (".timeout" if slot.timeout else ".lost")] += 1
                self.flow["unresolved_cache_deltas"] += 1
            self.track_audit(slot.stage, slot.active[0], -1)
            job = slot.active.popleft()
            if slot.stage == "solver" and self.timing and self.timing.enabled:
                arrival = self.timing.solver_arrivals.pop(id(job), None)
                if slot.timeout:
                    elapsed = round(slot.timeout["elapsed_seconds"]*1e9)
                    end = slot.cutoff_ns
                    sample = dict(start_ns=end-elapsed, end_ns=end, cause=slot.timeout["cause"],
                                  structure_bytes=len(job.get("structure", "").encode()),
                                  subset=len(job.get("subset", ())), terms=len(job.get("prompt", {}).get("terms", ())),
                                  work_limit=_native.solver_work_limit(), worker_peak_bytes=getattr(slot.pipe, "peak_bytes", None),
                                  member=slot.timeout.get("attempt", {}).get("member"))
                    if arrival is not None:
                        sample.update(age_ns=end-arrival, queue_ns=slot.assigned_at-arrival)
                    self.timing.timeouts.append(sample)
                    self.flow["solver.timeout_ns"] += elapsed
            if slot.running and slot.stage in ("admit", "cross_admit"):
                job = dict(job, audit_selected=slot.audit_selected or {}, confirmed_indices=slot.matched_indices,
                           audit_source=slot.audit_source, projection_receipt=slot.projection_receipt)
            results.append((slot.stage, job, None, slot.timeout or "worker_failure"))
        if slot.active:
            if self.timing is not None:
                self.flow[slot.stage + ".requeued"] += len(slot.active)
            self._requeue(slot)
        return results

    def _requeue(self, slot):
        self.queues[slot.stage].extendleft(reversed(slot.active))

    def cancel(self, index):
        start = time.monotonic_ns()
        if index in self._vacant:
            self._restore_slots()
            return []
        slot = self.slots[index]
        results = self.retire(slot)
        # Retire exactly once. Deliver the collected prefix and failure even
        # if resources for a replacement are temporarily unavailable.
        slot.active = deque()
        if self._vacant:
            self._vacant |= {index}
            return results
        try:
            self.slots[index] = self._start(slot.lane)
        except Exception:
            self._vacant = {index}
            if self.timing is not None:
                self.flow[slot.lane + ".replacement_failed"] += 1
            return results
        if (slot.stage == "solver" and slot.timeout and self.timing and self.timing.enabled
                and self.timing.timeouts and self.timing.timeouts[-1]["end_ns"] == slot.cutoff_ns):
            self.timing.timeouts[-1]["replacement_ns"] = time.monotonic_ns()-start
        if self.timing is not None and self.timing.handoffs:
            self.timing.handoffs.observe(slot.stage, "replacement_ns", time.monotonic_ns()-start)
            self.timing.handoffs.transition(self)
        return results

    def quiesce(self):
        # Stop the watchdogs before publishing any late timeout receipts.
        results = []
        for index, slot in enumerate(self.slots):
            if index not in self._vacant:
                results.extend(self.retire(slot, stopping=True))
        self.slots.clear()
        self._vacant = set()
        return results

    def poll(self, timeout=0):
        self.dispatch()
        if self.timing is None:
            events = self._selector.select(timeout or 0)
        else:
            with self.timing.span("worker_select"):
                events = self._selector.select(timeout or 0)
            metrics = self.timing.handoffs
            if metrics and time.monotonic_ns() - metrics.window_start >= metrics.window_ns:
                metrics.transition(self)
        ready = {key.data for key, _ in events}
        if self.timing is not None and timeout:
            reason = "reply" if None in ready else "process_exit" if ready else "timeout"
            self.last_wake_reason = reason
            self.timing.counters["blocking_poll_" + reason] += 1
        if None in ready:
            if self.timing is not None:
                self.timing.counters["wakeups"] += 1
            # Clear before draining queues so a reply arriving during the
            # drain leaves the next poll a wakeup of its own.
            with self._wake_lock:
                self._wake_reader.recv(1)
                self._wake_pending = False
        results = self.collect_ready(ready)
        if self.timing is not None and None in ready:
            self.timing.counters["results_on_wakeup"] += len(results)
        return results

    def collect_ready(self, ready=()):
        if self.timing is None:
            return self._collect_ready(ready)
        with self.timing.span("worker_drain"):
            self.timing.counters["drain_slots"] += len(self.slots)
            return self._collect_ready(ready)

    def _collect_ready(self, ready):
        results = []
        for i, slot in enumerate(self.slots):
            if i in self._vacant:
                continue
            done, closed = self.collect(slot)
            results.extend(done)
            if closed or slot.process in ready:
                results.extend(self.cancel(i))
        return results

    def occupancy(self):
        """Cumulative slot time per invocation, including resized and replaced workers."""
        now = time.monotonic_ns()
        totals = {lane: counts.copy() for lane, counts in self.retired_time.items()}
        for slot in self.slots:
            slot.account(totals[slot.lane], now)
        return dict(session_start_ns=self.session_start_ns, pools=totals)

    def activity(self):
        return [
            dict(pid=s.process.pid, stage=s.stage, cursor=s.active[0]["cursor"])
            for s in self.slots
            if s.active
        ]

    def depth(self, *stages):
        included = stages or self.queues
        return sum(len(self.queues[s]) for s in included) + sum(
            len(s.active) for s in self.slots if s.stage in included
        )

    def pending_probes(self):
        active = [job for s in self.slots if s.stage == "stateful" for job in s.active]
        return {job["audit_id"] for job in (*active, *self.queues["stateful"])}

    def pending(self):
        # Work in a private process has no durable side effects. Requeue active
        # items, including any unconsumed replies, at the same search cursor.
        # Loop probes have no search cursor and are bound separately to their winner.
        jobs = [(s.stage, j) for s in self.slots if s.stage != "stateful" for j in s.active]
        jobs.extend((s, j) for s, q in self.queues.items() if s != "stateful" for j in q)
        return sorted(jobs, key=lambda item: item[1]["cursor"])

    def close(self):
        while self.slots:
            slot = self.slots.pop()
            if len(self.slots) not in self._vacant:
                self._stop(slot)
        self._resources.close()


def replay_evidence(reader, entry, revision, wasm, literals, rules, guest, qualification, prompt):
    package = json.dumps(dict(wasm=list(wasm), literals=literals, rules=rules))
    result = json.loads(reader.qualify(entry, revision, package, guest, policy=qualification["policy"], prompt=prompt))
    if "possible_extension" in qualification and result["stop_reason"] == qualification["stop_reason"]:
        from .qualification import probe_extension
        result["possible_extension"] = probe_extension(reader, result, package, guest)
    compared = dict(result)
    if "projection_receipt" not in qualification:
        compared.pop("projection_receipt", None)  # Pre-convergence v1 evidence.
    if compared != qualification:
        operational = {"source_unavailable", "source_conflict", "worker_interrupted", "worker_failure"}
        if qualification["stop_reason"] in operational or result["stop_reason"] in operational:
            return dict(result, kind=result["band"], outcome="pass" if result["eligible"] else result["stop_reason"],
                        recorded=qualification, replay_changed=True)
        raise ValueError("replayed qualification differs from archived evidence")
    return dict(result, kind=result["band"], outcome="pass" if result["eligible"] else result["stop_reason"])


def recovery_stage(reader, stage, jobs):
    job, = jobs
    if stage == "recover_prompts":
        prompts = []
        for entry in job["entries"]:
            try:
                prompts.append(reader.prompt(entry))
            except Exception as exc:
                # Let the coordinator validate earlier parents before this error.
                return [(prompts, f"prompt for {entry}: {exc}")]
        return [(prompts, None)]
    if stage == "recover_prompt":
        return [reader.prompt(job["cursor"])]
    if stage == "replay_audit":
        return [replay_evidence(reader, job["cursor"], **job["evidence"])]
    raise ValueError(f"unknown recovery stage {stage}")


class RecoveryInterrupted(ValueError):
    """A recovery subprocess stopped before returning an evidence record."""


class RecoveryWorker:
    """Isolate catalog reads and replay with a wall deadline."""
    def __init__(self, catalog, stopped, *, timing=None):
        self.catalog = catalog
        self.stopped = stopped
        self.timing = timing
        self.slot = None
        self.next_report = 0

    def _open(self):
        return start_slot("recovery", self.catalog, recovery_stage, lambda: None)

    @staticmethod
    def _stop(slot):
        stop_slot(slot)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        with self.timing.span("recovery_worker_shutdown") if self.timing else nullcontext():
            if self.slot is not None:
                self._stop(self.slot)

    def check_stop(self):
        if self.slot is not None and self.stopped():
            raise InterruptedError("recovery interrupted before archive activation")

    def prompt(self, entry):
        return self.call("recover_prompt", entry)

    def prompts(self, entries):
        for group in batched(entries, 64):
            raw, error = self.call("recover_prompts", group[0], entries=group)
            for entry, prompt in zip(group, raw, strict=error is None):
                self.check_stop()
                yield entry, prompt
            if error is not None:
                raise ValueError(error)

    def call(self, stage, entry, *, wall_seconds=None, **payload):
        if wall_seconds is None:
            wall_seconds = AUDIT_WALL_SECONDS
        if self.slot is None:
            # Recovery waits on its own reply queue.
            self.slot = self._open()
        self.check_stop()
        slot = self.slot
        slot.requests.put((stage, [dict(payload, cursor=entry)]))
        deadline = time.monotonic() + wall_seconds
        def interrupted(message):
            self._stop(slot)
            self.slot = None
            return RecoveryInterrupted(message)

        while True:
            self.check_stop()
            if time.monotonic() >= deadline:
                raise interrupted(f"worker interrupted at {stage} for {entry}: wall deadline")
            if time.monotonic() >= self.next_report:
                print(json.dumps(dict(active_workers=[dict(pid=slot.process.pid, stage=stage, entry=entry)])),
                      file=sys.stderr, flush=True)
                self.next_report = time.monotonic() + 5
            try:
                event, answers, error = slot.replies.get(timeout=0.1)
            except Empty:
                if slot.process.is_alive():
                    continue
                event = "closed"
            if event == "closed":
                raise interrupted(f"interrupted recovery worker at {stage} for {entry}; restart to retry")
            if event == "done":
                _, error, _ = completion_info(error)
                if error is not None:
                    raise ValueError(f"{stage} for {entry}: {error}")
                return answers[0]
