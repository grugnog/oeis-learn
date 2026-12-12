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


class CoordinatorTiming:
    def __init__(self, enabled=False):
        self.enabled = enabled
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
        pushed = self.push and os.environ.get("OEIS_ROCTX_WINDOW") != "0"
        if pushed:
            self.push(f"oeis.{phase} batch={self.batch} version={self.model_version}".encode())
        try:
            yield
        finally:
            if pushed:
                self.pop()
            self.switch(previous)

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
                    recent_gc=list(self.gc_events), archive_query_plan=self.archive_plan)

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
