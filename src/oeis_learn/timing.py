"""Recovery and coordinator timings."""

import ctypes
import faulthandler
import gc
import os
import sys
import time
from collections import Counter, deque
from contextlib import contextmanager, nullcontext
from threading import get_native_id


def interval_union_ns(intervals):
    """Length covered by half-open monotonic intervals, including nested stages once."""
    total = end = 0
    for start, stop in sorted(intervals):
        total += max(0, stop - max(start, end))
        end = max(end, stop)
    return total


class RecoveryStudy:
    """Bounded, opt-in copy diagnostics. No per-row or per-batch trace."""

    STARTUP = {"recovery", "bundle_checks", "bundle_load", "read_bundle", "membership_checks",
               "membership_joins", "learner_restore", "archive_activation", "activate_compact",
               "novelty_attach", "pending_dispatch", "verify_training_snapshot", "decode_training_snapshot",
               "deserialize_bundle", "unpack_parents", "restore_visible", "restore_loops", "recovery_worker_shutdown"}
    FIRST = {"training_draw", "prepare_input", "upload_input", "forward_loss", "backward",
             "optimizer", "worker_dispatch", "catalog_read", "donor_parent", "stateful_input"}
    SAVE = {"capture_training_snapshot", "seal_training_snapshot", "capture_state", "capture_loops",
            "publish", "bundle_write", "bundle_serialize", "pack_parents", "serialize_bundle", "bundle_fsync",
            "bundle_directory_fsync", "bundle_hash", "compact_weights", "lineage_flush",
            "commit_generation", "publication", "export_model", "export_serialize", "export_fsync"}

    def __init__(self, launch_ns, synchronize=None):
        self.launch = launch_ns
        self.synchronize = synchronize
        self.startup = []
        self.activation_seconds = {}
        self.first_use = {}
        self.first_update = self.last_update = self.draw = None
        self.saves = deque(maxlen=16)
        self.save_count = 0
        self.stages = None

    def recovery(self, phase, start, end):
        if os.environ.get("OEIS_RECOVERY_PROGRESS") == "1" and end - start >= 1_000_000_000:
            print(f"Recovery finished {phase} in {(end-start)/1e9:.1f}s", file=sys.stderr, flush=True)
        self.startup.append(dict(phase=phase, start_ns=start, end_ns=end))

    def observe(self, phase, start, end):
        if phase == "recovery":
            self.recovery("launch_to_recovery", self.launch, start)
        if phase in self.STARTUP:
            self.recovery(phase, start, end)
        if phase in self.FIRST and phase not in self.first_use:
            self.first_use[phase] = dict(start_ns=start, end_ns=end)
        if phase == "training_draw":
            self.draw = start
        if self.stages is not None and phase in self.SAVE:
            self.stages.append(dict(phase=phase, start_ns=start, end_ns=end))

    @contextmanager
    def saving(self, generation):
        self.stages = []
        start = time.monotonic_ns()
        completed = False
        try:
            yield
            completed = True
        finally:
            self.save_count += 1
            self.saves.append(dict(generation=generation, completed=completed, start_ns=start,
                                   end_ns=time.monotonic_ns(), stages=self.stages,
                                   previous_update_ns=self.last_update, next_draw_ns=None,
                                   next_update_ns=None, pause_ns=None))
            self.stages = None

    def optimizer_completed(self):
        # A HIP optimizer can return with outstanding work. Only fence study runs.
        if self.synchronize is not None:
            self.synchronize()
        now = time.monotonic_ns()
        if self.first_update is None:
            self.first_update = now
        self.last_update = now
        for save in reversed(self.saves):
            if save["next_update_ns"] is not None:
                break
            if self.draw is not None and self.draw >= save["end_ns"]:
                save.update(next_draw_ns=self.draw, next_update_ns=now)
                if save["previous_update_ns"] is not None:
                    save["pause_ns"] = self.draw - save["previous_update_ns"]
        self.draw = None

    def snapshot(self):
        saves = [s.copy() for s in self.saves]
        pauses = [(s["previous_update_ns"], s["next_draw_ns"]) for s in saves if s["pause_ns"] is not None]
        startup = [(s["start_ns"], s["end_ns"]) for s in self.startup]
        first_use = [(s["start_ns"], s["end_ns"]) for s in self.first_use.values()]
        saving = [(s["start_ns"], s["end_ns"]) for s in saves]
        return dict(launch_ns=self.launch, first_update_ns=self.first_update,
                    launch_to_update_ns=None if self.first_update is None else self.first_update - self.launch,
                    startup=list(self.startup), activation_seconds=self.activation_seconds.copy(),
                    startup_union_ns=interval_union_ns(startup),
                    stage_union_ns=interval_union_ns(startup + first_use + saving),
                    first_use=self.first_use.copy(), device_fence=self.synchronize is not None,
                    saves=saves, saves_omitted=self.save_count - len(saves),
                    save_union_ns=interval_union_ns(saving),
                    pause_union_ns=interval_union_ns(pauses) if pauses else None)


class RecoveryTimer:
    """Accumulate consecutive wall-clock intervals without retaining per-row samples."""

    def __init__(self, phases=(), record=None):
        self.record = record
        self.nanoseconds = dict.fromkeys(phases, 0)
        self.previous = time.monotonic_ns()

    def finish(self, phase):
        now = time.monotonic_ns()
        self.nanoseconds[phase] = self.nanoseconds.get(phase, 0) + (now - self.previous)
        if self.record:
            self.record(phase, self.previous, now)
        self.previous = now

    def seconds(self):
        return {phase: ns / 1_000_000_000 for phase, ns in self.nanoseconds.items()}


class CoordinatorTiming:
    def __init__(self, enabled=False):
        self.enabled = enabled
        self.study = None
        self.idle_context = nullcontext()
        self.phase = "other"
        self.started = self.wall = time.monotonic_ns()
        self.cpu = time.thread_time_ns()
        self.totals = {}
        self.counters = Counter()
        self.gap_totals = {}
        self.gap_phases = None
        self.gap_start = None
        self.gaps = 0
        self.longest_gap = None
        self.slow = deque(maxlen=8)
        self.full_gc = dict(collections=0, wall_ns=0, cpu_ns=0, collected=0, uncollectable=0)
        self.gc_generations = {i: [0, 0] for i in range(3)}
        self.gc_events = deque(maxlen=16)
        self.archive_plan = None
        self.handoffs = None
        self.last_heartbeat_ns = None
        self.batch = 0
        self.model_version = None
        self.shapes = {}
        self.push = self.pop = None
        self.watchdog = False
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

    def span(self, phase):
        return self._span(phase) if self.enabled else self.idle_context

    @contextmanager
    def _span(self, phase):
        previous = self.phase
        self.switch(phase)
        start = self.wall
        pushed = self.push and os.environ.get("OEIS_ROCTX_WINDOW") != "0"
        if pushed:
            self.push(f"oeis.{phase} batch={self.batch} version={self.model_version}".encode())
        try:
            yield
        finally:
            if pushed:
                self.pop()
            self.switch(previous)
            if self.study:
                self.study.observe(phase, start, self.wall)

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

    def elapsed_sample(self, counter, start):
        end = time.monotonic_ns()
        self.counters[counter] += end - start
        return end

    def optimizer_returned(self):
        if self.study:
            self.study.optimizer_completed()
        if self.enabled:
            self.switch(self.phase)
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

        return dict(session_start_ns=self.started, monotonic_ns=self.wall, phase_ns=counts(self.totals), counters=dict(self.counters),
                    input_gaps=self.gaps, input_gap_phase_ns=counts(self.gap_totals),
                    longest_input_gap=largest, slow=list(self.slow), full_gc=self.full_gc.copy(),
                    phase=self.phase, heartbeat_ns=self.last_heartbeat_ns, batch=self.batch, model_version=self.model_version,
                    sampled_shapes=self.shapes.copy(), gc_generation_ns=counts(self.gc_generations),
                    recent_gc=list(self.gc_events), archive_query_plan=self.archive_plan,
                    **({"recovery_study": self.study.snapshot()} if self.study else {}))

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
                self.counters[f"gc_generation_{generation}_collections"] += 1
                if len(self.gc_events) == self.gc_events.maxlen:
                    self.counters["gc_events_overwritten"] += 1
                self.gc_events.append(dict(generation=generation, phase=phase, start_ns=start,
                                           end_ns=end, thread_cpu_ns=used, native_tid=get_native_id()))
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
        self.watchdog = True
        try:
            self.heartbeat()
            yield
        finally:
            self.watchdog = False
            faulthandler.cancel_dump_traceback_later()
            gc.callbacks.remove(observe_gc)

    def heartbeat(self):
        if self.watchdog:
            self.last_heartbeat_ns = time.monotonic_ns()
            # The interpreter watchdog can report a blocked thread even while it holds the GIL.
            faulthandler.dump_traceback_later(10)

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
        try:
            with open("/proc/meminfo") as stream:
                free = next(int(line.split()[1]) * 1024 for line in stream if line.startswith("MemAvailable:"))
            with open("/sys/fs/cgroup/memory.max") as stream:
                limit = stream.read().strip()
            if limit != "max":
                with open("/sys/fs/cgroup/memory.current") as stream:
                    free = min(free, max(0, int(limit) - int(stream.read())))
            self.available = free if self.available is None else min(self.available, free)
        except (OSError, StopIteration, ValueError):
            pass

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
