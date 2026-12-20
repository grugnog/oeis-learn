"""Admission diagnostics. Keep job clocks private, export numeric burst summaries."""

from collections import deque

ROUTES = ("admit", "cross_admit")


class AuditOverlap:
    """Observe real assignments and execution intervals outside the timed replay."""

    def __init__(self, width, ordinary):
        self.width = width
        self.ordinary = ordinary
        self.queues = [deque(), deque()]
        self.jobs = {}
        self.starts = {}
        self.intervals = [[], []]
        self.releases = []
        self.rows = []

    def release(self, batch, reserved, general, direct_wait, cross_wait):
        # Attribute a refill and its eventual completions to the direct burst
        # that admitted it. Include any trailing cross drain in the last row.
        if not self.rows or self.width == 1 or any(s == "admit" for s, _ in batch):
            self.releases.append(None)
            self.rows.append(
                {
                    "direct": 0,
                    "cross": 0,
                    "carried": 0,
                    "reserved": 0,
                    "general": 0,
                    "overlap": 0,
                    "wait": [0, 0],
                    "deferred": [0, 0],
                    "bypass": [0, 0],
                }
            )
        row = self.rows[-1]
        row["reserved"] = max(row["reserved"], reserved)
        row["general"] = max(row["general"], general)
        row["deferred"][0] += direct_wait
        row["deferred"][1] += cross_wait
        for stage, job in batch:
            key, route = job["_trial"], ROUTES.index(stage)
            if key in self.jobs:
                raise ValueError("duplicate admission")
            self.queues[route].append(key)
            self.jobs[key] = len(self.rows) - 1, route

    def assign(self, stage, batch):
        # Replay the existing fairness counter from the end of warm-up.
        # A reservation-blocked offer has not joined either eligible FIFO.
        direct, cross = self.queues
        route = ROUTES.index(stage)
        bypass = self.rows[-1]["bypass"]
        if stage == "admit":
            if cross and self.ordinary + len(batch) > 8:
                bypass[1] += 1
            self.ordinary = min(8, self.ordinary + len(batch))
        else:
            if direct and (self.ordinary < 8 or len(batch) > 1):
                bypass[0] += 1
            self.ordinary = 0
        for job in batch:
            if job["_trial"] != self.queues[route].popleft():
                bypass[route] += 1

    def start(self, key, stamp, arrival):
        group, route = self.jobs[key]
        if route == 0 and (self.releases[group] is None or arrival < self.releases[group]):
            self.releases[group] = arrival
        wait = self.rows[group]["wait"]
        wait[route] = max(wait[route], stamp - arrival)
        self.starts[key] = stamp

    def finish(self, key, stamp):
        group, route = self.jobs[key]
        start = self.starts.pop(key)
        self.intervals[route].append((group, start, stamp))
        self.rows[group][("direct", "cross")[route]] += 1

    def evidence(self):
        direct, cross = self.intervals
        rows = [row.copy() for row in self.rows]
        for group, start, end in direct:
            if any(max(start, a) < min(end, b) for _, a, b in cross):
                rows[group]["overlap"] += 1
        for i, (row, release) in enumerate(zip(rows, self.releases)):
            # A delayed owner receipt does not keep a completed cross job alive.
            if release is not None:
                row["carried"] = sum(g < i and release < end for g, _, end in cross)
        return rows


def overlap_guard(audit, width, workers):
    """Check conservation, eligible waits and sustained demand without a time cutoff."""

    def require(condition):
        if not condition:
            raise ValueError("inconsistent admission overlap")

    samples = audit["samples"]
    totals = [samples.get(s + ".arrival_ns", [0])[0] for s in ROUTES]
    waits = [samples.get(s + ".wait_ns", [0] * 5)[4] for s in ROUTES]
    rows = audit["overlap"]
    expected = (totals[0] + width - 1) // width
    if width == 1:
        expected = max(totals)
    elif not expected and totals[1]:
        expected = 1  # Cross-only drain, without any direct bursts.
    require(isinstance(rows, list) and len(rows) == expected)
    crossed = capacity = 0
    prior = sustained = starved = False
    fields = ("direct", "cross", "carried", "reserved", "general", "overlap")
    pairs = ("wait", "deferred", "bypass")
    for i, row in enumerate(rows):
        require(isinstance(row, dict) and set(row) == set(fields + pairs))
        require(all(isinstance(row[k], list) and len(row[k]) == 2 for k in pairs))
        values = [row[k] for k in fields] + [v for k in pairs for v in row[k]]
        require(all(type(v) is int and 0 <= v < 2**63 for v in values))
        direct, cross, carry, reserved, general, overlap = (row[k] for k in fields)
        require(direct == min(width, max(0, totals[0] - i * width)))
        if width == 1:
            require(cross == int(i < totals[1]) and not carry)
        require(reserved <= 2 and general <= 6 and carry <= capacity)
        capacity = reserved + general
        require(carry <= capacity <= min(width, crossed + cross) and (not cross or capacity))
        require(overlap <= direct and (not overlap or (workers > 1 and cross + carry)))
        require(all(n or not wait for n, wait in zip((direct, cross), row["wait"])))
        crossed += cross
        starved |= any(row["bypass"])
        current = direct == width and overlap > 0
        sustained |= prior and current and carry > 0
        prior = current
    require(crossed == totals[1])
    require([max((r["wait"][j] for r in rows), default=0) for j in range(2)] == waits)
    if starved or audit["errors"]:
        return "failed"
    return "pass" if all(totals) and (width == 1 or sustained) else "uncertain"
