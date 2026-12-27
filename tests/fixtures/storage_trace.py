"""Opt-in phase detail in a disposable replay child. No patch survives the case."""

from contextlib import ExitStack, contextmanager
from pathlib import Path
import resource
import time
from unittest.mock import patch


def linux_counters():
    """Cumulative, overlapping diagnostics. Missing counters are distinct from zero."""
    def values(path, keys):
        try:
            lines = Path(path).read_text().splitlines()
            data = {k.rstrip(":"): int(n) for k, n in (s.split() for s in lines)}
        except (OSError, ValueError):
            data = {}
        return {key: data.get(key) for key in keys}

    try:
        queued = int(Path("/proc/thread-self/schedstat").read_text().split()[1])
    except (OSError, IndexError, ValueError):
        queued = None
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return dict(runqueue_ns=queued, voluntary=usage.ru_nvcsw, involuntary=usage.ru_nivcsw,
                major_faults=usage.ru_majflt, minor_faults=usage.ru_minflt,
                **values("/proc/self/io", ("read_bytes", "write_bytes", "rchar", "wchar")),
                **values("/sys/fs/cgroup/cpu.stat", ("nr_throttled", "throttled_usec")))


class GroupTrace:
    def __init__(self, run):
        self.run, self.timing = run, run.timing
        self.stack = ExitStack()
        self.groups = []
        self.rows = 0

    def __enter__(self):
        try:
            if not self.timing.summary:
                raise ValueError("diagnostic needs summary timing")
            self.stack.enter_context(self.timing.watch_stalls())
            self.install()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *exc):
        return self.stack.__exit__(*exc)

    def wrap(self, obj, method, phase):
        fn = getattr(obj, method)

        def measured(*args, **kwargs):
            with self.timing.span(phase):
                return fn(*args, **kwargs)

        self.stack.enter_context(patch.object(obj, method, measured))

    def install(self):
        from oeis_learn import qualification
        archive = self.run.archive
        view = archive.view
        for obj, method, phase in (
            (archive, "enqueue", "enqueue"), (archive.publisher, "publish", "publication"),
            (archive.publisher, "_link", "link"), (archive, "refresh", "length_refresh"),
            (archive.publisher, "advance_training", "changed_entries"),
            (view, "refresh", "materialize"), (view, "refresh_donors", "donors"),
            (self.run, "update_learner", "update"), (self.run, "save", "save"),
        ):
            self.wrap(obj, method, phase)

        original = qualification.track_bands

        @contextmanager
        def bands(*args):
            # Only time entry and exit. The publication body has its own spans.
            with ExitStack() as stack:
                with self.timing.span("band_before"):
                    stack.enter_context(original(*args))
                yield
                with self.timing.span("band_after"):
                    stack.close()

        self.stack.enter_context(patch.object(qualification, "track_bands", bands))
        index, trace = view._index, self

        class ObservedIndex:
            def __getattr__(self, name):
                return getattr(index, name)

            def refresh(self, *args):
                with trace.timing.span("native_projection"):
                    rows = index.refresh(*args)
                    trace.rows += len(rows)
                    return rows

        self.stack.enter_context(patch.object(view, "_index", ObservedIndex()))

    def counters(self):
        from fixtures.storage_replay import helper_clock
        workers = self.run.workers
        service = sum(p["service_ns"] for p in workers.occupancy()["pools"].values())
        return dict(linux_counters(), process_ns=time.process_time_ns(), worker_ns=helper_clock(workers.slots),
                    worker_service_ns=service, refreshed_rows=self.rows,
                    gc_ns=sum(v[0] for v in self.timing.gc_main.values()))

    def begin(self, index):
        self.index = index
        self.before = self.counters()
        t = self.timing
        t.switch(t.phase)
        self.totals = {k: tuple(v) for k, v in t.totals.items()}
        self.start, self.cpu = t.wall, t.cpu

    def end(self, index, start, trace, queued):
        t = self.timing
        t.switch(t.phase)
        wall, cpu = t.wall, t.cpu
        phases = {k: [v[i]-self.totals.get(k, (0, 0))[i] for i in (0, 1)] for k, v in t.totals.items()}
        delta = {k: v-self.before[k] if v is not None and self.before[k] is not None else None
                 for k, v in self.counters().items()}
        self.groups.append(dict(first=self.index, end=index, start_ns=self.start-round(start*1e9),
                                end_ns=wall-round(start*1e9), wall_ns=wall-self.start, owner_ns=cpu-self.cpu,
                                phases={k:v for k,v in phases.items() if any(v)}, counters=delta,
                                supports=len(self.run.archive.view.support), queue=queued,
                                checks=trace.points[-1][1], steps=trace.points[-1][2]))
