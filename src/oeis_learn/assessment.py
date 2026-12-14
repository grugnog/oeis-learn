"""Short, opt-in diagnostics shared by the owner and solver relays."""

import gc
import hashlib
import json
import os
import sys
import time
from collections import deque
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, RLock, Thread, get_ident
from uuid import uuid4

from z3 import get_full_version

from . import _native

ASSESSMENT_SECONDS = 30
ASSESSMENT_BYTES = 16 * 1024 * 1024
STATUS_BYTES = 8192
CASE_WRITE_SECONDS = 0.1


def encoded(record):
    return (json.dumps(record, separators=(",", ":")) + "\n").encode()


def before(deadline_ns):
    return max(0.0, (deadline_ns - time.monotonic_ns()) / 1e9)


def atomic_write(path, data, deadline_ns=None):
    temporary = path.with_suffix(path.suffix + ".pending")
    try:
        if deadline_ns is not None and not before(deadline_ns):
            return "time_limit"
        with temporary.open("xb") as stream:
            stream.write(data)
        if deadline_ns is not None and not before(deadline_ns):
            return "time_limit"
        temporary.replace(path)
        return "complete"
    except OSError:
        return "io_error"
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def append_record(path, data, deadline_ns):
    # Only one writer touches these files. Roll back an interrupted append.
    with path.open("ab") as stream:
        position = stream.tell()
        committed = False
        try:
            stream.write(data)
            stream.flush()
            committed = bool(before(deadline_ns))
            return committed
        finally:
            if not committed:
                stream.truncate(position)


def build_identity():
    with Path(_native.__file__).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(native_revision=_native.build_revision(), native_sha256=digest, z3_version=get_full_version())


class Capture:
    def __init__(self, path, run_id, source_revision, *, seconds=ASSESSMENT_SECONDS, limit=ASSESSMENT_BYTES):
        self.path = Path(path).absolute()
        self.labels = dict(run_id=run_id, capture_id=uuid4().hex)
        self.started_ns = time.monotonic_ns()
        self.deadline_ns = self.started_ns + int(seconds * 1e9)
        self.limit = limit
        self.used = 0
        self.lock = RLock()
        self.reason = None
        self.stopped_ns = None
        self.cases = {}
        self.recipient_probes_sampled = 0
        self.recipient_rows = deque()
        self.recipient_jobs = {}
        self.recipient_order = self.recipient_count = self.recipient_bytes = 0
        self.open_spans = {}
        self.spans_enqueued = 0
        self.spans_at_cutoff = []
        self.build = None
        self.ready = Event()
        self.records = SimpleQueue()
        self.writer = Thread(target=self.write, args=(source_revision,), daemon=True)
        self.costly_shapes = set()
        self.gc_pauses = []
        self.gc_started = None
        self.gc_generation = None
        self.owner = os.getpid(), get_ident()
        gc.callbacks.append(self.observe_gc)
        try:
            self.writer.start()
        except BaseException:
            gc.callbacks.remove(self.observe_gc)
            raise

    def observe_gc(self, phase, info):
        # Only coordinator collections intersecting this capture. Never perform I/O here.
        if (os.getpid(), get_ident()) != self.owner or self.reason is not None:
            return
        now = time.monotonic_ns()
        if phase == "start":
            self.gc_started = now
            self.gc_generation = info["generation"]
        elif self.gc_started is not None:
            self.finish_gc(min(now, self.deadline_ns), now > self.deadline_ns)

    def finish_gc(self, end, clipped):
        length = end - self.gc_started
        if length >= 1_000_000:
            self.gc_pauses.append(dict(start_ns=self.gc_started, ns=end, elapsed_ns=length,
                                       generation=self.gc_generation, clipped=clipped))
            self.gc_pauses.sort(key=lambda r: r["elapsed_ns"], reverse=True)
            del self.gc_pauses[8:]
        self.gc_started = None

    def active(self):
        with self.lock:
            if self.reason is None and not before(self.deadline_ns):
                self.stop("time_limit")
            return self.reason is None

    def reserve(self, size):
        # The same reservation covers the queued, staged and committed record.
        if not self.active():
            return self.reason
        if self.used + size > self.limit - STATUS_BYTES:
            self.stop("byte_limit")
            return "byte_limit"
        self.used += size
        return None

    def stop(self, reason):
        with self.lock:
            if self.reason is None:
                self.reason = reason
                gc.callbacks.remove(self.observe_gc)
                self.stopped_ns = min(time.monotonic_ns(), self.deadline_ns)
                if self.gc_started is not None:
                    self.finish_gc(self.stopped_ns, True)
                self.spans_at_cutoff = [
                    dict(span, ns=min(span.get("ns", self.stopped_ns), self.stopped_ns))
                    for span in self.open_spans.values() if span["start_ns"] <= self.stopped_ns
                ]
                self.records.put(None)

    def close(self):
        self.stop("search_stopped" if before(self.deadline_ns) else "time_limit")
        self.writer.join(timeout=1)
        if self.writer.is_alive():
            print(f"assessment status pending at {self.path} (diagnostic I/O stalled)", file=sys.stderr, flush=True)

    def write(self, source_revision):
        try:
            self.path.mkdir()
        except OSError as exc:
            self.stop("io_error")
            self.ready.set()
            print(f"assessment unavailable at {self.path}: {exc}", file=sys.stderr, flush=True)
            return
        try:
            self.build = dict(build_identity(), source_revision=source_revision)
            self.ready.set()
            self.write_records()
        except OSError:
            self.stop("io_error")
        finally:
            self.ready.set()
            with self.lock:
                cases = {name: {key: self.reason if value == "writing" else value
                                for key, value in case.items()} for name, case in self.cases.items()}
                data = encoded(dict(self.labels, started_ns=self.started_ns, deadline_ns=self.deadline_ns,
                                    stopped_ns=self.stopped_ns, reason=self.reason, bytes_reserved=self.used,
                                    gc_pauses=self.gc_pauses, costly_samples_enqueued=len(self.costly_shapes),
                                    recipient_rows=self.recipient_count, undispatched_rows=len(self.recipient_rows),
                                    cases=cases, recipient_probes_sampled=self.recipient_probes_sampled,
                                    coordinator_spans_enqueued=self.spans_enqueued,
                                    coordinator_spans_at_cutoff=self.spans_at_cutoff))
            if len(data) > STATUS_BYTES or atomic_write(self.path / "status.json", data) != "complete":
                print(f"assessment status unavailable at {self.path} ({self.reason})", file=sys.stderr, flush=True)

    def write_records(self):
        while (remaining := before(self.deadline_ns)):
            try:
                record = self.records.get(timeout=remaining)
            except Empty:
                break
            if record is None:
                return
            path, data, deadline_ns, done = record
            if done is None:
                if not append_record(path, data, self.deadline_ns):
                    break
            else:
                self.write_case_file(path, data, deadline_ns, done)
        self.stop("time_limit")

    def write_case_file(self, path, data, deadline_ns, done):
        if done.cancelled():
            return
        kind = "request" if path.name == "request.json" else "query"
        try:
            path.parent.mkdir(exist_ok=True, parents=True)
            outcome = atomic_write(path, data, deadline_ns)
        except OSError:
            outcome = "io_error"
        digest = hashlib.sha256(data).hexdigest() if kind == "query" and outcome == "complete" else None
        with self.lock:
            if not done.cancelled():
                if outcome == "time_limit" or (outcome == "complete" and not before(deadline_ns)):
                    outcome = self.case_cutoff()
                case = self.cases[path.parent.name]
                if kind == "query" and outcome == "complete":
                    case.update(query="original", query_file_sha256=digest)
                else:
                    case[kind] = outcome
                done.set_result(outcome)
                if outcome == "complete":
                    return
        # A rename can finish after its waiter has timed out. In that case
        # the file has no commitment in the capture receipt.
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def stream(self, name, record):
        data = encoded(dict(self.labels, **record))
        with self.lock:
            if self.reserve(len(data)):
                return False
            self.records.put((self.path / name, data, self.deadline_ns, None))
        return True

    def costly(self, stage, job, cause, fit_seconds, attempt=None):
        if self.build is None or not self.active() or len(self.costly_shapes) >= 4:
            return
        key = cause, job["structure"]
        if key in self.costly_shapes or sum(c == cause for c, _ in self.costly_shapes) >= 2:
            return
        if stage == "stateful":
            pairs, subset = [], []
            frozen = dict(indices=job["indices"], wasm_hex=job["wasm"].hex(), literals=job["literals"])
        else:
            terms = job["prompt"]["terms"]
            subset = job["subset"] if stage in ("fast", "solver") else list(range(len(terms)))
            pairs = [terms[i] for i in subset]
            frozen = dict(assignment=job["fit"]["assignment"]) if stage == "visible" else {}
        record = dict(case_id=f"costly-{len(self.costly_shapes) + 1}", build=self.build, attempt=attempt,
                      cursor=job["cursor"], entry=job.get("prompt", {}).get("entry", job["cursor"]),
                      source_stage=stage, observed_cause=cause, structure=job["structure"], visible_pairs=pairs,
                      subset=subset, subset_digest=hashlib.sha256(encoded(pairs)).hexdigest(),
                      fit_seconds=fit_seconds, fit_settings=dict(rlimit=_native.solver_work_limit()), **frozen)
        if self.stream("costly.jsonl", record):
            self.costly_shapes.add(key)

    def recording_recipients(self):
        return self.recipient_count < 128 and self.recipient_bytes < 1024 * 1024 and self.active()

    def recipients(self, row, jobs):
        # Keep a contiguous prefix in arrival order. A cutoff may leave an
        # undispatched suffix, which is counted but never priced as complete.
        self.recipient_count += 1
        self.recipient_bytes += len(encoded(row))
        row.update(arrival=self.recipient_order, opportunities=[], dispatch=[])
        self.recipient_rows.append((row, len(jobs)))
        for stage, cursor in jobs:
            self.recipient_jobs[stage, cursor] = row
        self.flush_recipients()

    def assigned(self, slot, batch, ordinary, ordinary_waiting):
        for job in batch:
            row = self.recipient_jobs.pop((slot.stage, job["cursor"]), None)
            if row is not None:
                row["opportunities"].append(slot.stage)
                row["dispatch"].append(dict(order=self.recipient_order, worker=slot.incarnation,
                                            cursor=job["cursor"], ordinary=ordinary, ordinary_waiting=ordinary_waiting))
                self.recipient_order += 1
        self.flush_recipients()

    def flush_recipients(self):
        while self.recipient_rows:
            row, expected = self.recipient_rows[0]
            if len(row["dispatch"]) != expected:
                break
            self.recipient_rows.popleft()
            self.stream("recipients.jsonl", row)

    def select_recipient_probe(self):
        with self.lock:
            if not self.active():
                return False
            self.recipient_probes_sampled += 1
            return True

    @contextmanager
    def span(self, activity):
        span = None
        with self.lock:
            if self.active():
                span = dict(event="coordinator", activity=activity, start_ns=time.monotonic_ns())
                self.open_spans[id(span)] = span
        try:
            yield
        finally:
            if span is not None:
                with self.lock:
                    span["ns"] = time.monotonic_ns()
                    if self.active() and self.stream("trace.jsonl", span):
                        self.spans_enqueued += 1
                    del self.open_spans[id(span)]

    def case_deadline(self, wait=CASE_WRITE_SECONDS):
        return min(self.deadline_ns, time.monotonic_ns() + int(wait * 1e9))

    def queue_case_file(self, case, name, data, deadline_ns):
        done = Future()
        path = self.path / "cases" / case / name
        self.records.put((path, data, deadline_ns, done))
        return done

    def case_cutoff(self):
        return "io_timeout" if before(self.deadline_ns) else "time_limit"

    def wait_case_file(self, case, kind, done, deadline_ns):
        try:
            return done.result(timeout=before(deadline_ns))
        except TimeoutError:
            with self.lock:
                if not done.cancel():
                    return done.result()
                cause = self.case_cutoff()
                self.cases[case][kind] = cause
                return cause

    def solver_cases_available(self):
        return self.reason is None and len(self.cases) < 4

    def enroll(self, job, attempt, fit_seconds):
        # Begin solver sampling once the writer has identified this build.
        if not self.solver_cases_available() or not self.ready.is_set() or self.build is None:
            return None
        with self.lock:
            if not self.solver_cases_available() or not self.active():
                return None
            try:
                prompt = job["prompt"]
                pairs = [prompt["terms"][i] for i in job["subset"]]
                entry, revision, structure = prompt["entry"], prompt["revision"], job["structure"]
            except (KeyError, IndexError, TypeError):
                return None
            subset_digest = hashlib.sha256(encoded(pairs)).hexdigest()
            case = f"{job['cursor']}-{subset_digest[:12]}-{len(self.cases) + 1}"
            request = dict(self.labels, capture_format=2, case_id=case, attempt=attempt, entry=entry,
                           catalog_revision=revision, build=self.build, structure=structure,
                           visible_pairs=pairs, subset=job["subset"], subset_digest=subset_digest,
                           fit_seconds=fit_seconds, stage="scheduled",
                           fit_settings=dict(rlimit=_native.solver_work_limit(), solver=True))
            data = encoded(request)
            if self.reserve(len(data)):
                return None
            self.cases[case] = dict(stage="scheduled", query="unobserved", request="writing")
            deadline_ns = self.case_deadline()
            done = self.queue_case_file(case, "request.json", data, deadline_ns)
        outcome = self.wait_case_file(case, "request", done, deadline_ns)
        if outcome != "complete":
            return None
        return case, hashlib.sha256(data).hexdigest()

    def query_budget(self, case, size):
        with self.lock:
            cause = self.reserve(size)
            self.cases[case]["query"] = cause or "writing"
            return cause

    def write_query(self, case, data, fit_deadline):
        # A diagnostic write gets a short wait within both the capture and fit budgets.
        wait = min(CASE_WRITE_SECONDS, max(0.0, fit_deadline - time.monotonic()) / 4)
        deadline_ns = self.case_deadline(wait)
        with self.lock:
            if not self.active():
                self.cases[case]["query"] = self.reason
                return self.reason
            done = self.queue_case_file(case, "query.smt2", data, deadline_ns)
        return self.wait_case_file(case, "query", done, deadline_ns)

    def observe(self, case, **record):
        with self.lock:
            self.cases[case].update(record)

    def finish_case(self, case, stage, cause):
        with self.lock:
            record = self.cases[case]
            if record["query"] in ("unobserved", "writing"):
                record["query"] = ("pre_query" if stage == "pre_query" and cause not in (
                    "worker_failure", "solver_wall_timeout") else "unobserved")
            record.update(stage=stage, cause=cause)
