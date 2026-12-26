"""Bounded, per-invocation growth. Only the supervisor changes the pool."""

from collections import Counter

from .timing import WorkerResources


class StartupScaler:
    window_s = 5
    deadline_s = 90

    def __init__(self, cpu_capacity):
        # Reserve two fast fitters. Round the combined 24/28 share once so
        # small quotas don't lose a process to rounding in both pools. Give
        # an odd slot to the solver, where one long fit can block a queue.
        self.budget = min(30, max(4, 2 + int(cpu_capacity)))
        initial = max(2, (self.budget - 2) * 6 // 7)
        self.sizes = dict(solver=(initial + 1) // 2, check=initial // 2)
        self.warming = True
        self.streak = Counter()
        self.quiet = 0
        self.elapsed = 0.
        self.reason = self.error = None
        self.windows = []
        self.observations = []
        self.resources = None
        self.seen = 0

    @property
    def split(self):
        return 2, self.sizes["solver"], self.sizes["check"]

    @property
    def settled(self):
        return self.reason is not None

    def report(self):
        # Late timestamps refine utilization for reporting. Never replay
        # a growth decision after the owner has acted on it.
        for window, rows in self.observations:
            for lane, fields in window["pools"].items():
                fields["busy"] = rows[lane]["busy"]
        return dict(budget=self.budget, split=list(self.split), elapsed_s=self.elapsed,
                    settled=self.settled, reason=self.reason, error=self.error,
                    windows=list(self.windows))

    def advance(self, pool, metrics):
        """Use only complete, consecutive observations. Never charge recovery."""
        if self.settled:
            return
        if self.resources is None:
            self.resources = WorkerResources()
        if metrics.window_index == self.seen:
            return
        if metrics.window_index > self.seen + 1:
            # A long save or pause must not join two unrelated bursts.
            self.streak.clear()
            self.elapsed = (metrics.window_start - metrics.started) / 1e9 - metrics.windows[-1]["seconds"]
        self.seen = metrics.window_index
        self.resources.sample(pool.slots, force=True)
        available = self.resources.snapshot()
        self.resources = WorkerResources()
        rows = {r["pool"]: r for r in list(metrics.windows)[-3:]}
        self.observe(rows, available, pool.add_worker)
        self.observations.append((self.windows[-1], rows))

    def observe(self, rows, resources, add):
        if self.settled:
            return
        self.elapsed += rows["solver"]["seconds"]
        window = dict(end_s=self.elapsed, split=list(self.split), warming=self.warming,
                      resources=resources, add=None, pools={})
        self.windows.append(window)
        scores = {}
        for lane, size in self.sizes.items():
            row = rows[lane]
            busy, wait, service = (row[k] for k in ("busy", "p95_queue_ms", "median_service_ms"))
            assigned = row["assigned_worker_s"] / (size * row["seconds"])
            window["pools"][lane] = dict(busy=busy, assigned=assigned, queue_ms=wait, service_ms=service,
                                         queued=row["queue_end"], failures=row["failures"])
            # Pre-dispatch wait excludes time spent behind peers in an
            # already assigned batch. Backpressure can keep depth flat.
            if self.warming or size >= 16 or None in (busy, wait, service):
                continue
            # Batches also pay for transport and result collection. Require
            # substantial native work even on a nearly fully assigned pool.
            occupied = busy >= .75 or (assigned >= .80 and busy >= .40 and wait >= 25.)
            if occupied and wait > max(1., service):
                scores[lane] = busy * wait
        if self.elapsed >= self.deadline_s:
            self.reason = "deadline"
        elif sum(self.split) >= self.budget:
            self.reason = "budget"
        elif self.warming:
            self.warming = False
        else:
            spare = ((resources["cpu_headroom"] or 0) >= 1
                     and (resources["minimum_available_bytes"] or 0) >= 1 << 30)
            for lane in self.sizes:
                self.streak[lane] = self.streak[lane] + 1 if lane in scores and spare else 0
            self.quiet = 0 if scores and spare else self.quiet + 1
            if self.quiet >= 3:
                self.reason = "headroom" if scores and not spare else "stable"
            ready = [lane for lane in scores if self.streak[lane] >= 2]
            if ready:
                lane = max(ready, key=scores.get)
                try:
                    add(lane)
                except (OSError, RuntimeError) as exc:
                    self.reason, self.error = "start_failed", str(exc)
                    return
                self.sizes[lane] += 1
                window["add"] = lane
                self.streak.clear()
                self.warming = True
