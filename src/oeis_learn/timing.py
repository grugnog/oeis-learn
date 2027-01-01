"""Recovery and coordinator timings."""

import ctypes
import faulthandler
import gc
import os
import resource
import sys
import time
from collections import Counter, deque
from contextlib import contextmanager, nullcontext, suppress
from threading import get_native_id

from .attribution import SolverProfile


class RecoveryTimer:
    """Accumulate consecutive wall-clock intervals without retaining per-row samples."""

    def __init__(self, phases=()):
        self.nanoseconds = dict.fromkeys(phases, 0)
        self.previous = time.monotonic_ns()

    def finish(self, phase):
        now = time.monotonic_ns()
        self.nanoseconds[phase] = self.nanoseconds.get(phase, 0) + (now - self.previous)
        self.previous = now

    def seconds(self):
        return {phase: ns / 1_000_000_000 for phase, ns in self.nanoseconds.items()}


class Substeps:
    """Consecutive diagnostic costs within a phase. Never change the outer clock."""

    def __init__(self, totals, prefix):
        self.totals = totals
        self.prefix = prefix + "."
        self.start = time.monotonic_ns(), time.thread_time_ns()

    def finish(self, name):
        wall, cpu = time.monotonic_ns(), time.thread_time_ns()
        key = self.prefix + name
        self.totals[key + ".wall_ns"] += wall - self.start[0]
        self.totals[key + ".cpu_ns"] += cpu - self.start[1]
        self.totals[key + ".calls"] += 1
        self.start = wall, cpu


class CoordinatorTiming:
    def __init__(self, enabled=False):
        self.summary = enabled == "summary"
        self.enabled = bool(enabled)
        self.details = self.enabled and not self.summary and os.environ.get("OEIS_HANDOFF_METRICS") == "1"
        self.solver_arrivals = {}
        self.timeouts = deque(maxlen=32)
        self.owner = get_native_id()
        self.gc_main = {}
        self.calls = {}
        self.publications = deque(maxlen=16)
        self.updates = deque(maxlen=64)
        self.proposals = deque(maxlen=32)
        self.pages = 0
        self.first_update = None
        self.last_update = None
        self.update_gate = getattr(type(self), "training_gate", None)
        self.idle_context = nullcontext()
        self.phase = "other"
        self.started = self.wall = time.monotonic_ns()
        self.cpu = time.thread_time_ns()
        self.totals = {}
        self.counters = Counter()
        self.solver = SolverProfile() if self.enabled else None
        self.gap_totals = {}
        self.gap_phases = None
        self.gap_start = None
        self.gaps = 0
        self.longest_gap = None
        self.slow = deque(maxlen=8)
        self.full_gc = dict(collections=0, wall_ns=0, cpu_ns=0, collected=0, uncollectable=0)
        self.gc_generations = {i: [0, 0] for i in range(3)}
        self.gc_events = deque(maxlen=16)
        self.full_events = deque(maxlen=16)
        self.archive_plan = None
        self.handoffs = None
        self.last_heartbeat_ns = None
        self.batch = 0
        self.model_version = None
        self.shapes = {}
        self.push = self.pop = None
        self.trace = None
        self.watchdog = False
        self._checkpoint = None
        self.mark = None
        if enabled and os.environ.get("OEIS_TIMING_MARKERS") == "1":
            try:
                api = ctypes.CDLL("librocprofiler-sdk-roctx.so.1")
                self.push, self.pop, self.mark = api.roctxRangePushA, api.roctxRangePop, api.roctxMarkA
                self.push.argtypes, self.pop.argtypes = [ctypes.c_char_p], []
                self.mark.argtypes = [ctypes.c_char_p]
                self.mark.restype = None
            except (AttributeError, OSError) as error:
                print(f"Coordinator ROCm markers unavailable: {error}", file=sys.stderr)

    @staticmethod
    def add(totals, phase, wall, cpu):
        entry = totals.setdefault(phase, [0, 0])
        entry[0] += wall
        entry[1] += cpu

    def switch(self, phase):
        wall, cpu = time.monotonic_ns(), time.thread_time_ns()
        elapsed, used = wall - self.wall, cpu - self.cpu
        self.add(self.totals, self.phase, elapsed, used)
        if self.gap_phases is not None:
            self.add(self.gap_phases, self.phase, elapsed, used)
        if elapsed >= 1_000_000_000:
            self.slow_span(dict(phase=self.phase, start_ns=self.wall, end_ns=wall, cpu_ns=used))
        self.wall, self.cpu, self.phase = wall, cpu, phase

    def duration(self, name, value):
        entry = self.calls.get(name)
        if entry is None:
            entry = self.calls[name] = dict(bins=[0]*64, total_ns=0, min_ns=value, max_ns=value)
        entry["bins"][min((max(value, 1)-1).bit_length(), 63)] += 1
        entry["total_ns"] += value
        entry["min_ns"] = min(entry["min_ns"], value)
        entry["max_ns"] = max(entry["max_ns"], value)

    @contextmanager
    def scan(self, name):
        """Attribute thread CPU and actual block I/O without sampling training workers."""
        if not self.enabled:
            yield
            return
        before = resource.getrusage(resource.RUSAGE_THREAD)
        start = time.thread_time_ns()
        try:
            yield
        finally:
            prefix = "checkpoint_" + name
            self.counters[prefix + "_cpu_ns"] += time.thread_time_ns() - start
            after = resource.getrusage(resource.RUSAGE_THREAD)
            self.counters[prefix + "_in_blocks"] += after.ru_inblock - before.ru_inblock
            self.counters[prefix + "_out_blocks"] += after.ru_oublock - before.ru_oublock

    def span(self, phase):
        return self._span(phase) if self.enabled else self.idle_context

    @contextmanager
    def _span(self, phase):
        if self._checkpoint is not None and phase in (
            "capture_loops", "publish", "lineage_flush", "capture_training_snapshot",
            "pack_parents", "serialize_bundle", "bundle_fsync", "bundle_hash", "bundle_replica", "compact_weights",
            "commit_generation", "seal_training_snapshot", "publication", "export_model",
        ):
            self._checkpoint_progress(phase)
        previous = self.phase
        self.switch(phase)
        start = self.wall
        self.counters["calls." + phase] += 1
        pushed = self.push and os.environ.get("OEIS_ROCTX_WINDOW") != "0"
        if pushed:
            self.push(f"oeis.{phase} batch={self.batch} version={self.model_version}".encode())
        try:
            with self.trace(phase) if self.trace else nullcontext():
                yield
        finally:
            if pushed:
                self.pop()
            self.switch(previous)
            self.duration(phase, self.wall-start)

    def begin_batch(self, version):
        self.batch += 1
        self.model_version = version

    def shape(self, name, tensor):
        # Tensor metadata is host-side even for HIP tensors.
        self.shapes[name] = dict(shape=list(tensor.shape), strides=list(tensor.stride()),
                                 dtype=str(tensor.dtype), batch=self.batch, version=self.model_version)

    def slow_span(self, record):
        self.counters["slow_spans"] += 1
        if len(self.slow) == self.slow.maxlen:
            self.counters["slow_spans_overwritten"] += 1
        self.slow.append(record)

    def optimizer_returned(self):
        if self.enabled:
            self.switch(self.phase)
            if self.gap_phases is not None:
                self.counters["censored_gaps"] += 1
            self.last_update = self.wall
            if self.first_update is None:
                self.first_update = self.wall
            for save in reversed(self.publications):
                if save["next_update_ns"] is not None:
                    break
                if save["outcome"] == "pending":
                    save["overlap_updates"] += 1
                elif save["outcome"] == "complete":
                    save["next_update_ns"] = self.wall
            self.gap_start = self.wall, self.cpu
            self.gap_phases = {}
            if self.mark:
                self.mark(b"oeis.optimizer_return")

    def first_input(self):
        if self.gap_phases is None:
            return
        self.switch(self.phase)
        if self.mark:
            self.mark(b"oeis.first_input")
        start, cpu = self.gap_start
        self.gaps += 1
        self.duration("update_to_input", self.wall-start)
        for phase, (wall_ns, cpu_ns) in self.gap_phases.items():
            self.add(self.gap_totals, phase, wall_ns, cpu_ns)
        if self.longest_gap is None or self.wall - start > self.longest_gap["wall_ns"]:
            self.longest_gap = dict(start_ns=start, end_ns=self.wall, wall_ns=self.wall - start,
                                    cpu_ns=self.cpu - cpu, phases=self.gap_phases)
        self.gap_phases = None

    def snapshot(self):
        self.switch(self.phase)
        largest, self.longest_gap = self.longest_gap, None

        def counts(totals):
            return {key: values.copy() for key, values in totals.items()}

        return dict(session_start_ns=self.started, monotonic_ns=self.wall,
                    process_cpu_ns=time.process_time_ns() if self.enabled and hasattr(time, "process_time_ns") else None,
                    phase_ns=counts(self.totals), counters=dict(self.counters),
                    calls={k: dict(v, bins=v["bins"].copy()) for k, v in self.calls.items()},
                    # Copying a list can trigger observe_gc and insert a new phase.
                    # Freeze the keys before copying the mutable per-phase totals.
                    gc_main_ns=counts(self.gc_main.copy()), gap_open=self.gap_phases is not None,
                    publications=[p.copy() for p in self.publications], first_update_ns=self.first_update,
                    proposals=list(self.proposals), pages=self.pages, updates=list(self.updates), input_gaps=self.gaps, input_gap_phase_ns=counts(self.gap_totals),
                    longest_input_gap=largest, slow=list(self.slow), full_gc=self.full_gc.copy(),
                    phase=self.phase, heartbeat_ns=self.last_heartbeat_ns, batch=self.batch, model_version=self.model_version,
                    sampled_shapes=self.shapes.copy(), gc_generation_ns=counts(self.gc_generations),
                    recent_gc=list(self.gc_events), recent_full_gc=list(self.full_events),
                    timeouts=list(self.timeouts), archive_query_plan=self.archive_plan)

    @contextmanager
    def watch_stalls(self):
        if not self.enabled:
            yield
            return
        collection = None

        def observe_gc(event, info):
            nonlocal collection
            if event == "start":
                # CPython runs one collection at a time, on whichever thread initiated it.
                collection = self.phase, time.monotonic_ns(), time.thread_time_ns()
            elif collection is not None:
                phase, start, cpu = collection
                collection = None
                end = time.monotonic_ns()
                elapsed = end - start
                used = time.thread_time_ns() - cpu
                generation = info["generation"]
                self.add(self.gc_generations, generation, elapsed, used)
                if get_native_id() == self.owner:
                    self.add(self.gc_main, phase, elapsed, used)
                self.counters[f"gc_generation_{generation}_collections"] += 1
                if len(self.gc_events) == self.gc_events.maxlen:
                    self.counters["gc_events_overwritten"] += 1
                record = dict(generation=generation, phase=phase, start_ns=start, end_ns=end,
                              thread_cpu_ns=used, native_tid=get_native_id(), owner=get_native_id() == self.owner,
                              collected=info["collected"], uncollectable=info["uncollectable"])
                self.gc_events.append(record)
                if generation == 2:
                    self.full_events.append(record)
                if info["generation"] != 2 and elapsed < 1_000_000_000:
                    return
                if info["generation"] == 2:
                    delta = dict(collections=1, wall_ns=elapsed, cpu_ns=used,
                                 collected=info["collected"], uncollectable=info["uncollectable"])
                    self.full_gc = {k: self.full_gc[k] + v for k, v in delta.items()}
                if elapsed >= 1_000_000_000:
                    self.slow_span(dict(phase="gc", during=phase, generation=info["generation"],
                                          start_ns=start, end_ns=end, cpu_ns=used, native_tid=get_native_id(),
                                          collected=info["collected"], uncollectable=info["uncollectable"]))

        gc.callbacks.append(observe_gc)
        self.watchdog = not self.summary
        try:
            self.heartbeat()
            yield
        finally:
            self.stop_watchdog()
            gc.callbacks.remove(observe_gc)

    def stop_watchdog(self):
        # Leave fatal-signal handling and GC accounting in place.
        if self.watchdog:
            self.watchdog = False
            faulthandler.cancel_dump_traceback_later()

    @contextmanager
    def checkpoint(self, generation, *, trigger="explicit"):
        if not self.enabled:
            yield
            return
        # Normal saves exceed the stall deadline. Avoid walking live Python
        # frames asynchronously during capture, serialization and publication.
        resume = self.watchdog
        self.stop_watchdog()
        self.switch(self.phase)
        initial = {k: v.copy() for k, v in self.totals.items()}
        before = self.counters["bundle_written_bytes"]
        exported = self.counters["export_written_bytes"]
        payload = {k: self.counters[k] for k in (
            "training_row_block_bytes", "parent_entries", "parent_block_bytes", "loop_records", "loop_text_bytes",
        )}
        self._checkpoint = generation, self.wall
        self._commit_ns = None
        self._export_base = exported
        self._cut_counts = self._checkpoint_counts()
        self.capture_pending = False
        outcome = "failed"
        try:
            self._checkpoint_progress("begin")
            yield
            outcome = "pending" if self.capture_pending else "complete"
        finally:
            self._checkpoint_progress(outcome)
            self.switch(self.phase)
            phases = {k: [a-b for a, b in zip(v, initial.get(k, (0, 0)))]
                      for k, v in self.totals.items() if initial.get(k) != v}
            self.publications.append(dict(generation=generation, start_ns=self._checkpoint[1],
                end_ns=self.wall, phases=phases, outcome=outcome, last_update_ns=self.last_update,
                trigger=trigger, overlap_updates=0, commit_ns=self._commit_ns,
                counters=self._checkpoint_changes(),
                next_update_ns=None, export_bytes=self.counters["export_written_bytes"]-exported,
                bundle_bytes=self.counters["bundle_written_bytes"] - before,
                **{k: self.counters[k] - n for k, n in payload.items()}))
            self._checkpoint = None
            if resume:
                self.watchdog = True
                self.heartbeat()

    def _checkpoint_counts(self):
        prefixes = ("verified_", "reused_verified_", "evidence_", "new_work_", "publication_",
                    "background_", "checkpoint_", "settle_", "export_", "bundle_", "range_")
        return Counter({k: n for k, n in self.counters.items() if k.startswith(prefixes)})

    def _checkpoint_changes(self):
        current = self._checkpoint_counts()
        return {k: n if k.startswith("checkpoint_outstanding_") else n - self._cut_counts[k]
                for k, n in current.items()}

    def committed(self, generation):
        if self.enabled:
            self._commit_ns = time.monotonic_ns()
            if self._checkpoint is None and self.publications and self.publications[-1]["generation"] == generation:
                self.publications[-1]["commit_ns"] = self._commit_ns

    def settled_checkpoint(self, outcome, started):
        row = self.publications[-1]
        now = time.monotonic_ns()
        row.update(outcome=outcome, settle_start_ns=started, settled_ns=now, settle_ns=now-started,
                   export_bytes=self.counters["export_written_bytes"]-self._export_base,
                   counters=self._checkpoint_changes())
        self._checkpoint_progress(outcome, (row["generation"], row["start_ns"]))

    def _checkpoint_progress(self, phase, checkpoint=None):
        # Keep the JSON progress stream clean even if stderr is unavailable.
        if sys.stderr is not None:
            generation, started = checkpoint or self._checkpoint
            elapsed = (time.monotonic_ns() - started) / 1e9
            with suppress(OSError, ValueError):
                print(f"checkpoint generation={generation} phase={phase} elapsed={elapsed:.3f}s",
                      file=sys.stderr, flush=True)

    def heartbeat(self):
        if self.watchdog:
            self.last_heartbeat_ns = time.monotonic_ns()
            # The interpreter watchdog can report a blocked thread even while it holds the GIL.
            faulthandler.dump_traceback_later(10)


def available_memory():
    """Best-effort spare bytes within both host and cgroup limits."""
    try:
        with open("/proc/meminfo") as stream:
            free = next(int(line.split()[1]) * 1024 for line in stream if line.startswith("MemAvailable:"))
        with open("/sys/fs/cgroup/memory.max") as stream:
            limit = stream.read().strip()
        if limit != "max":
            with open("/sys/fs/cgroup/memory.current") as stream:
                free = min(free, max(0, int(limit) - int(stream.read())))
        return free
    except (OSError, IndexError, StopIteration, ValueError):
        return None


class WorkerResources:
    """Linux cgroup headroom and sampled aggregate RSS, only for opt-in measurements."""

    def __init__(self):
        self.started = time.monotonic()
        self.initial = self.cpu_seconds()
        self.next_sample = self.started
        self.peak = self.available = None

    @staticmethod
    def cpu_seconds():
        try:
            with open("/sys/fs/cgroup/cpu.stat") as stream:
                return int(dict(line.split() for line in stream)["usage_usec"]) / 1e6
        except (OSError, KeyError, ValueError):
            return None

    def sample(self, slots, *, force=False):
        now = time.monotonic()
        if now < self.next_sample and not force:
            return
        self.next_sample = now + 1
        try:
            rss = 0
            for pid in [os.getpid(), *(s.process.pid for s in slots)]:
                with open(f"/proc/{pid}/statm") as stream:
                    rss += int(stream.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            self.peak = max(self.peak or 0, rss)
        except (OSError, IndexError, ValueError):
            pass
        free = available_memory()
        if free is not None:
            self.available = free if self.available is None else min(self.available, free)

    @staticmethod
    def cpu_capacity():
        cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
        try:
            with open("/sys/fs/cgroup/cpu.max") as stream:
                quota, period = stream.read().split()
            if quota != "max":
                cores = min(cores, int(quota) / int(period))
        except (OSError, ValueError, ZeroDivisionError):
            pass
        return cores

    def snapshot(self):
        cores = self.cpu_capacity()
        used = self.cpu_seconds()
        elapsed = time.monotonic() - self.started
        busy = (used - self.initial) / elapsed if used is not None and self.initial is not None and elapsed else None
        return dict(peak_rss=self.peak, minimum_available_bytes=self.available, cpu_capacity=cores,
                    cpu_headroom=max(0., cores - busy) if busy is not None and cores else None)


def record_sample(profile, stage, **measurements):
    """Fixed-cardinality distributions for an explicitly profiled session."""
    for name, value in measurements.items():
        if value is None:
            continue
        hist = profile.setdefault(f"{stage}.{name}", dict(count=0, total=0, max=0, bins={}))
        hist["count"] += 1
        hist["total"] += value
        hist["max"] = max(hist["max"], value)
        bucket = str(value.bit_length())
        hist["bins"][bucket] = hist["bins"].get(bucket, 0) + 1
