"""Reusable CPU processes. Only the coordinator can complete a search cursor."""

import hashlib
import json
import os
import signal
import sys
import time
from collections import Counter
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field
from itertools import batched, count
from queue import Empty
from selectors import DefaultSelector, EVENT_READ
from uuid import uuid4

from . import (DEFAULT_CHECK_WORKERS, DEFAULT_FAST_WORKERS, DEFAULT_SOLVER_FIT_SECONDS,
               DEFAULT_SOLVER_WORKERS, _native, validate_solver_fit_seconds)
from .attribution import reference
from .native_workers import Endpoint, completion_info
from .timing import Substeps
from . import qualification

AUDIT_WALL_SECONDS = 300.0
TRANSPORT_SECONDS = 300.0  # Dispatch and reply watchdog, separate from native execution limits.


def fit_inputs(items):
    inputs = []
    for job in items:
        terms, subset = job["prompt"]["terms"], job["subset"]
        inputs.append((job["structure"], [terms[i] for i in subset], terms, subset))
    return inputs


def native_stage(reader, stage, items):
    if stage in ("fast", "solver"):
        return json.loads(_native.fit_batch(fit_inputs(items), stage == "solver"))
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
                      validated_ground=ground, compare=job.get("compare_rewrites", False), detail=detail)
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
    native = handler is native_stage
    reader = None
    evaluator = None
    cache = None
    previous = Counter()
    profile = os.environ.get("OEIS_PHASE_TIMING") in ("summary", "1")
    detailed = (os.environ.get("OEIS_PHASE_TIMING") == "1" and os.environ.get("OEIS_HANDOFF_METRICS") == "1")
    steps = Counter() if detailed else None
    if native:
        _native.clear_tested()
        _native.clear_indexed()

    def metrics():
        if not native:
            return
        current = Counter({f"{stage}.{name}": n for stage, values in json.loads(_native.tested_stats()).items()
                           for name, n in values.items()})
        if steps:
            current.update(steps)
        if cache is not None:
            current.update(cache.stats)
            if cache.observed is not None:
                current.update({"profile.cache." + k: v for k, v in cache.observed.items()})
        if profile and evaluator is not None:
            # Evaluation owns a verifier-only reader and a separate TestedStore.
            # Translate versioned stage names to the portable metric families.
            from .rewrite import FULL_COMPARISON

            def family(name):
                return name.replace(FULL_COMPARISON + ".", "comparison.").replace("successor/v1.", "extension.")
            for key, n in evaluator.store.stats.items():
                current[family(key)] += n
            for key, n in (evaluator.store.observed or {}).items():
                current["profile.cache." + family(key)] += n
            current.update({"profile.catalog." + k: v
                            for k, v in json.loads(evaluator.verifier.reader.profile_stats()).items()})
        if reader is not None and profile:
            current.update({"profile.catalog." + k: v for k, v in json.loads(reader.profile_stats()).items()})
        delta = current - previous
        if delta:
            pipe.send(("tested_metrics", dict(delta), None))
        previous.update(delta)
    try:
        while True:
            stage, jobs, traced = pipe.recv()
            if traced:
                pipe.send(("received", time.monotonic_ns(), None))
            if stage == "fast" and native:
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
                    _native.fit_batch(fit_inputs(jobs), False, report)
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
                    indexed = traced and stage == "visible" and native and "index_path" in job
                    admission = traced and native and stage in ("admit", "cross_admit")
                    if admission:
                        before = _native.indexed_work()
                    if indexed:
                        evaluations_before = reader.visible_evaluations
                    if cache is None and job.get("tested_path") and native:
                        from .tested import TestedStore
                        cache = TestedStore(job["tested_path"])
                    if "evaluation" in job and native:
                        from .evaluation import EvaluationWorker, worker_slice
                        if evaluator is None:
                            evaluator = EvaluationWorker(*job["evaluation"])
                        answer = worker_slice(evaluator, job)
                    elif stage == "stateful" and native:
                        answer = archived_witness(job, cache)
                    elif stage in ("admit", "cross_admit") and native:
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
                    if "evaluation" in job:
                        import traceback
                        detail = traceback.format_exc()
                    pipe.send(("done", [None], (time.monotonic_ns(), detail)))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        if evaluator is not None:
            evaluator.close()
        pipe.close()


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
        key = self.scheduler.complete(self.index, self.token)
        return self.jobs.pop(key)


@dataclass
class Slot:
    lane: str
    process: Endpoint
    active: Assignment | tuple = ()
    stage: str = ""
    running: bool = False
    audit_source: str = ""
    projection_receipt: str | None = None
    audit_selected: dict | None = None
    matched_indices: list = field(default_factory=list)
    incarnation: str = field(default_factory=lambda: uuid4().hex)
    batch: int = 0
    timeout: dict | None = None
    cutoff_ns: int | None = None
    received_ns: int | None = None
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


def validate_worker_count(option, count):
    if type(count) is not int or count < 1:
        raise ValueError(f"{option} must be a positive integer")
    return count


class Workers:
    stages = ("fast", "solver", "evaluation", "visible", "admit", "cross_admit", "stateful")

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
            if handler is native_stage and os.environ.get("OEIS_PHASE_TIMING") in ("1", "summary"):
                # Zero deltas do not travel over the wire. Mark enabled counters
                # so an idle window remains distinguishable from a missing pass.
                self.flow.update(dict.fromkeys((
                    "indexed.local_hits", "indexed.shared_hits", "indexed.executions",
                    "shared.reads", "shared.read_bytes", "shared.write_bytes",
                    "catalog.group_hits", "catalog.group_reads",
                ), 0))
                if self.timing.details:
                    self.flow.update(dict.fromkeys((
                        "wasm.compilations", "wasm.compile_ns", "wasm.module_hits", "wasm.prepared_hits",
                        "wasm.executions", "wasm.execute_ns", "wasm.guest_instances", "wasm.program_instances",
                        "wasm.instance_ns", "wasm.warm_memory_reuses", "cache.read_offcpu_ns", "cache.write_offcpu_ns",
                    ), 0))
        # Startup sizing uses handoff counts too. Keep per-message profiling
        # restricted to the requested profile, including on replacement workers.
        self.profile_transport = self.timing is not None and os.environ.get("OEIS_HANDOFF_METRICS") == "1"
        if self.profile_transport:
            from .handoffs import Handoffs
            self.timing.handoffs = Handoffs(detailed=True)
        self.run_id = run_id
        self.solver_fit_seconds = validate_solver_fit_seconds(solver_fit_seconds)
        self.last_wake_reason = None
        self.pending_audits = Counter()
        self.reserved_recipients = set()
        self.scheduler = _native.Scheduler()
        self.jobs, self.handles = {}, count()
        self.session_start_ns = time.monotonic_ns()
        self.retired_time = {lane: Counter() for lane in ("fast", "solver", "check")}
        self.slots = []
        self._resources = ExitStack()
        self._vacant = set()
        self.pages = None
        try:
            if handler is native_stage:
                # Share only among workers in this run, including replacements.
                # Anonymous RAM pages disappear even if the owner is killed.
                fd = os.memfd_create("oeis-indexed")
                self._resources.callback(os.close, fd)
                os.fchmod(fd, 0o600)
                self.pages = f"/proc/{os.getpid()}/fd/{fd}"
            self.io = _native.Supervisor(measured=self.profile_transport)
            self._selector = self._resources.enter_context(DefaultSelector())
            self._selector.register(self.io, EVENT_READ)
            for lane, size in (("fast", fast_workers), ("solver", solver_workers), ("check", check_workers)):
                for _ in range(size):
                    self.slots.append(self._start(lane))
        except BaseException:
            self.close()
            raise

    @property
    def ordinary_since_optional(self):
        return self.scheduler.ordinary

    @ordinary_since_optional.setter
    def ordinary_since_optional(self, value):
        self.scheduler.ordinary = value

    def _start(self, lane):
        ep = Endpoint(self.io, worker, self.catalog, self.handler, pages=self.pages,
                      probe=self.profile_transport)
        try:
            self._selector.register(ep.sentinel, EVENT_READ, ep)
            index = self.scheduler.open(ep.id, lane)
            return Slot(lane, ep, Assignment(self, index, ep.id))
        except BaseException:
            ep.stop()
            raise

    def _restore_slots(self):
        # Native seats reuse the lowest vacant index. Preserve the original
        # slot order and surface a persistent launch failure to the caller.
        for index in sorted(self._vacant):
            self.slots[index] = self._start(self.slots[index].lane)
            self._vacant.remove(index)

    def add_worker(self, lane):
        """Append only after the transport and process sentinel are registered."""
        if lane not in ("solver", "check"):
            raise ValueError("only solver and check pools can grow")
        if self._vacant:
            self._restore_slots()
        self.slots.append(self._start(lane))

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
            if self.timing is not None and self.timing.enabled and stage == "cross_admit":
                self.timing.qualifications.capacity(delta, len(self.reserved_recipients))

    def submit(self, stage, job):
        self.track_audit(stage, job, 1)
        key = next(self.handles)
        self.scheduler.submit(stage, key)
        self.jobs[key] = job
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
        return self._dispatch_lane("fast" if fast_only else None)

    def _dispatch_lane(self, lane):
        if self._vacant:
            self._restore_slots()
        if self.timing is None:
            return self._dispatch(lane)
        with self.timing.span("worker_dispatch"):
            self.timing.counters["dispatch_slots"] += len(self.slots)
            return self._dispatch(lane)

    def next_stage(self, lane):
        return self.scheduler.next_stage(lane)

    def dispatch_checks(self):
        if self.next_stage("check") is not None:
            self._dispatch_lane("check")

    def _dispatch(self, lane):
        assigned = self.scheduler.select(lane)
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

    def _send(self, slot, stage):
        # Receipts, including milestone snapshots, stay with the owner throughout the job.
        batch = list(slot.active)
        if self.timing is not None:
            self.flow[stage + ".attempts"] += len(batch)
        handoffs = self.timing.handoffs if self.timing is not None else None
        measured = handoffs is not None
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
            slot.process.send(stage, batch, wall=TRANSPORT_SECONDS, fit=self.solver_fit_seconds,
                              identity=identity, measured=measured)
        else:
            wall = AUDIT_WALL_SECONDS if stage in ("admit", "cross_admit") else TRANSPORT_SECONDS
            slot.process.send(stage, batch, wall=wall, measured=measured)

    def publish_audit(self, stage, job, evidence):
        if self.timing is not None:
            self.flow[stage + ".published"] += 1
        if "origin" in job:
            evidence["origin"] = dict(job["origin"], reference=reference(
                evidence["entry"], evidence["structure"], evidence["assignment"]))
        if stage == "cross_admit" and "origin" in evidence:
            evidence["origin"]["audit_lane"] = "reserved" if job.get("reserved") else "general"
        if "proposal_source" in job:
            first = self.on_verified(evidence, source=job["proposal_source"])
        else:
            first = self.on_verified(evidence)
        if self.timing is not None and self.timing.enabled:
            self.timing.solver.published(job.get("cursor"), stage, evidence["qualification"]["eligible"], first)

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
        if handoffs and evaluations is not None:
            if slot.stage in ("admit", "cross_admit"):
                hits, executions = evaluations
                handoffs.counts[f"{slot.stage}.index_hits"] += hits
                handoffs.counts[f"{slot.stage}.index_executions"] += executions
            else:
                handoffs.counts["indexed_probes_sampled"] += 1
                handoffs.counts["indexed_evaluations_sampled"] += evaluations
        if handoffs:
            handoffs.reply(slot, event, data, stamp)
            if failure:
                handoffs.counts[f"{slot.lane}.failure.handler_error"] += 1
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
        # Every completion belongs to the head of the current assignment.
        # Matching a single started frame keeps an interrupted suffix pending.
        answer, = data
        job = slot.active[0]
        if self.timing is not None:
            self.flow[slot.stage + ".exited"] += 1
            self.flow[slot.stage + (".failed" if failure else ".completed")] += 1
            if slot.serving_at is not None:
                duration = stamp - slot.serving_at
                suffix = ".failed_service_ns" if failure else ".service_ns"
                self.flow[slot.stage + suffix] += duration
                if not failure:
                    if slot.stage == "solver" and self.timing.enabled and self.handler is native_stage:
                        self.timing.solver.complete(job["cursor"], duration, answer["outcome"])
                    source = job.get("proposal_source", "unknown")
                    group = f"origin.{slot.stage}.{source}"
                    self.flow[group+".completed"] += 1
                    self.flow[group+".service_ns"] += duration
        slot.finish_service(stamp)
        self.track_audit(slot.stage, job, -1)
        if slot.stage in ("admit", "cross_admit"):
            if answer is not None and self.handler is native_stage:
                evidence, failures = answer
                if failures and self.on_failures is not None:
                    self.on_failures(failures)
                if evidence is not None and self.on_verified is not None:
                    self.publish_audit(slot.stage, job, evidence)
                elif self.timing is not None and self.timing.enabled:
                    self.timing.solver.pending.pop(job["cursor"], None)
            elif answer is not None and self.on_verified is not None:
                self.on_verified(answer)
            answer = None
            if failure:
                job = dict(job, audit_selected=slot.audit_selected or {}, confirmed_indices=list(slot.matched_indices),
                           audit_source=slot.audit_source, projection_receipt=slot.projection_receipt)
        elif slot.stage == "solver" and self.timing is not None:
            self.timing.solver_arrivals.pop(id(job), None)
        slot.active.popleft()
        slot.audit_selected = None
        if not slot.active:
            if slot.assigned_at is not None:
                slot.assigned_ns += time.monotonic_ns() - slot.assigned_at
                slot.assigned_at = None
            if handoffs:
                handoffs.transition(self)
        return [(slot.stage, job, answer, failure)]

    def collect(self, slot):
        results = []
        closed = False
        saw_reply = False
        while True:
            try:
                event, data, error, *metadata = slot.process.get_nowait()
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
        slot.process.stop()

    def retire(self, slot, *, stopping=False):
        self._stop(slot)
        # Stopping the endpoint makes every complete reply available, including a
        # started notification for a native call interrupted by external kill.
        # Retain the published pending work unless a watchdog outcome needs
        # reconciliation with the earlier replies on that slot.
        results = []
        if not stopping or slot.process.expired:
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
                                  work_limit=_native.solver_work_limit(), worker_peak_bytes=slot.process.peak_bytes,
                                  member=slot.timeout.get("attempt", {}).get("member"))
                    if arrival is not None:
                        sample.update(age_ns=end-arrival, queue_ns=slot.assigned_at-arrival)
                    self.timing.timeouts.append(sample)
                    self.flow["solver.timeout_ns"] += elapsed
                    if sample["cause"] == "solver_wall_timeout":
                        self.flow["solver.wall_timeouts"] += 1
            if slot.running and slot.stage in ("admit", "cross_admit"):
                job = dict(job, audit_selected=slot.audit_selected or {}, confirmed_indices=slot.matched_indices,
                           audit_source=slot.audit_source, projection_receipt=slot.projection_receipt)
            results.append((slot.stage, job, None, slot.timeout or "worker_failure"))
        if slot.active and self.timing is not None:
            self.flow[slot.stage + ".requeued"] += len(slot.active)
        # Retirement requeues exactly the unconsumed suffix of this batch.
        self.scheduler.retire(slot.active.index, slot.active.token)
        slot.active = ()
        return results

    def cancel(self, index):
        start = time.monotonic_ns()
        if index in self._vacant:
            self._restore_slots()
            return []
        slot = self.slots[index]
        results = self.retire(slot)
        # Retire exactly once. Deliver the collected prefix and failure even
        # if resources for a replacement are temporarily unavailable.
        if self._vacant:
            self._vacant.add(index)
            return results
        try:
            self.slots[index] = self._start(slot.lane)
        except Exception:
            self._vacant.add(index)
            if self.timing is not None:
                self.flow[slot.lane + ".replacement_failed"] += 1
            return results
        if self.timing and self.timing.enabled:
            elapsed = time.monotonic_ns() - start
            self.flow[slot.lane + ".replacements"] += 1
            self.flow[slot.lane + ".replacement_ns"] += elapsed
            if (slot.stage == "solver" and slot.timeout and self.timing.timeouts
                    and self.timing.timeouts[-1]["end_ns"] == slot.cutoff_ns):
                self.timing.timeouts[-1]["replacement_ns"] = elapsed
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
        self._vacant.clear()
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
            os.read(self.io.fileno(), 4096)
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

    def queue_depths(self):
        return {stage: self.scheduler.depth(stage) for stage in self.stages}

    def depth(self, *stages):
        """Count waiting and assigned jobs, including uncollected replies."""
        included = stages or self.stages
        return sum(self.scheduler.depth(s) for s in included) + sum(
            len(s.active) for s in self.slots if s.stage in included
        )

    def pending(self):
        handles = self.scheduler.pending([s for s in self.stages if s != "stateful"])
        return sorted(((s, self.jobs[k]) for s, k in handles), key=lambda pair: pair[1]["cursor"])

    def pending_probes(self):
        return {self.jobs[k]["audit_id"] for _, k in self.scheduler.pending(["stateful"])}

    def close(self):
        while self.slots:
            slot = self.slots.pop()
            if len(self.slots) not in self._vacant:
                self._stop(slot)
        self._resources.close()
        self.io = None


def replay_evidence(reader, entry, revision, wasm, literals, rules, guest, qualification, prompt):
    package = json.dumps(dict(wasm=list(wasm), literals=literals, rules=rules))
    result = json.loads(reader.qualify(entry, revision, package, guest, policy=qualification["policy"], prompt=prompt))
    if "possible_extension" in qualification and result["stop_reason"] == qualification["stop_reason"]:
        from .qualification import probe_extension
        result["possible_extension"] = probe_extension(reader, result, package, guest)
    if result != qualification:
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

    def __enter__(self):
        return self

    def __exit__(self, *_):
        with self.timing.span("recovery_worker_shutdown") if self.timing else nullcontext():
            if self.slot is not None:
                self.slot.stop()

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
            self.slot = Endpoint(_native.Supervisor(), worker, self.catalog, recovery_stage)
        self.check_stop()
        slot = self.slot
        slot.send(stage, [dict(payload, cursor=entry)], wall=wall_seconds)
        deadline = time.monotonic() + wall_seconds
        def interrupted(message):
            slot.stop()
            self.slot = None
            return RecoveryInterrupted(message)

        while True:
            self.check_stop()
            if time.monotonic() >= deadline:
                raise interrupted(f"worker interrupted at {stage} for {entry}: wall deadline")
            if time.monotonic() >= self.next_report:
                print(json.dumps(dict(active_workers=[dict(pid=slot.pid, stage=stage, entry=entry)])),
                      file=sys.stderr, flush=True)
                self.next_report = time.monotonic() + 5
            try:
                event, answers, error = slot.get(timeout=0.1)
            except Empty:
                if slot.is_alive():
                    continue
                event = "closed"
            if event == "timeout":
                raise interrupted(f"worker interrupted at {stage} for {entry}: wall deadline")
            if event == "closed":
                raise interrupted(f"interrupted recovery worker at {stage} for {entry}; restart to retry")
            if event == "done":
                _, error, _ = completion_info(error)
                if error is not None:
                    raise ValueError(f"{stage} for {entry}: {error}")
                return answers[0]
