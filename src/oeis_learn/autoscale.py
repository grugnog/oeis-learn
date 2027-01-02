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


class ContinuingScaler:
    """Opt-in CPU study. Preserve the ordinary startup controller verbatim."""

    window_s = 5
    settled = False

    def __init__(self, cpu_capacity, checker_ceiling=16):
        import gc
        from collections import deque

        if checker_ceiling not in (16, 20, 24):
            raise ValueError("unexpected checker ceiling")
        self.startup = StartupScaler(cpu_capacity)
        self.budget = self.startup.budget
        self.ceilings = dict(solver=16, check=checker_ceiling)
        self.seen = self.cooldown = 0
        self.gc = gc.get_stats()[2]["collections"]
        self.streak = Counter()
        self.events = Counter()
        self.windows = deque(maxlen=90)
        self.pending = self.resources = self.disturbed = None

    @property
    def split(self):
        return self.startup.split

    def policy(self):
        return dict(policy="continuing/v1", budget=self.budget, ceiling=self.ceilings["check"])

    def restore(self, row):
        from .search_checkpoint import worker_split

        split = worker_split(row, self.policy())
        if split is not None:
            _, solver, check = split
            self.startup.sizes.update(solver=solver, check=check)
            if row["startup_done"]:
                self.startup.reason = "restored"
                self.cooldown = 1
            # No observation spans a restart. Keep an outstanding improvement
            # test, but do not inherit a partially accumulated streak.
            self.pending = row.get("reevaluate")
            self.events.update(row.get("events", {}))

    def report(self):
        return dict(self.policy(), split=list(self.split), startup_done=self.startup.settled,
                    startup=self.startup.report(), reevaluate=self.pending,
                    events=dict(self.events), windows=list(self.windows))

    def advance(self, pool, metrics, *, disturbed=None):
        import gc

        self.disturbed = self.disturbed or disturbed
        if self.resources is None:
            self.resources = WorkerResources()
        if metrics.window_index == self.seen:
            return
        if metrics.window_index != self.seen + 1:
            self.disturbed = "missing"
        self.seen = metrics.window_index
        collections = gc.get_stats()[2]["collections"]
        if collections != self.gc:
            self.disturbed = "gc"
        self.gc = collections
        self.resources.sample(pool.slots, force=True)
        available = self.resources.snapshot()
        self.resources = WorkerResources()
        rows = {r["pool"]: r for r in list(metrics.windows)[-3:] if r["window"] == self.seen - 1}
        self.observe(rows, available, pool.add_worker, pool.transfer_idle, disturbed=self.disturbed)
        self.disturbed = None

    def observe(self, rows, resources, add, move, *, disturbed=None):
        window = dict(split=list(self.split), resources=resources, requested=None)
        self.windows.append(window)

        def finish(reason):
            self.events[reason] += 1
            window.update(reason=reason, effective=list(self.split))
            if reason != "pressure":
                self.streak.clear()
                self.startup.streak.clear()

        if disturbed:
            return finish(disturbed)
        if resources.get("cpu_headroom") is None or (resources.get("minimum_available_bytes") or 0) < 1 << 30:
            return finish("resources")
        for lane in self.ceilings:
            row = rows.get(lane)
            if (not row or not 5 <= row["seconds"] <= 5.5 or row["busy"] is None
                    or not 0 <= row["busy"] <= 1 or row.get("completed", 0) and
                    (row["median_service_ms"] is None or row["p95_queue_ms"] is None)):
                return finish("missing")
            if row["failures"] or (row.get("p95_collection_ms") or 0) > 50 or row.get("handler_delay_s", 0) > .5:
                return finish("disturbed")
        if not self.startup.settled:
            self.startup.observe(rows, resources, add)
            window.update(reason="startup", effective=list(self.split))
            return
        if self.cooldown:
            self.cooldown -= 1
            return finish("cooldown")
        sizes = self.startup.sizes
        if self.pending is not None:
            lane, wait, completed = self.pending
            row = rows[lane]
            if (row["queue_end"] or row["busy"] > .5) and (
                (row["p95_queue_ms"] is None or row["p95_queue_ms"] >= wait)
                    and row["completed"] <= completed):
                return finish("no_improvement")
            self.pending = None
        grow = sum(self.split) < self.budget
        if grow and resources["cpu_headroom"] < 1:
            return finish("headroom")
        scores = {}
        for lane, donor in (("check", "solver"), ("solver", "check")):
            row, source = rows[lane], rows[donor]
            wait, service = row["p95_queue_ms"], row["median_service_ms"]
            if (sizes[lane] >= self.ceilings[lane] or row["busy"] < .75 or not row.get("completed")
                    or service is None or service <= 0 or wait is None or wait <= max(1., service)):
                continue
            if not grow and (sizes[donor] <= 1 or source["queue_end"] or source["busy"] > .5
                             or source["assigned_worker_s"] > (sizes[donor] - 1) * source["seconds"]):
                continue
            scores[lane] = (wait * row["busy"], donor)
        if not scores:
            return finish("stable")
        lane = max(scores, key=scores.get)
        donor = scores[lane][1]
        window["requested"] = lane
        self.streak[donor] = 0
        self.streak[lane] += 1
        if self.streak[lane] < 2:
            return finish("pressure")
        window["from_pool"] = None if grow else donor
        try:
            if grow:
                add(lane)
            elif not move(donor, lane):
                return finish("no_idle_owner")
        except (OSError, RuntimeError) as error:
            window["error"] = str(error)
            return finish("failed")
        sizes[lane] += 1
        if not grow:
            sizes[donor] -= 1
        row = rows[lane]
        self.pending = [lane, row["p95_queue_ms"], row["completed"]]
        self.cooldown = 1
        return finish("grow" if grow else "transfer")
