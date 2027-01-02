"""Fixed work diagnostics for Spec 011. All events here are synthetic,
except the optional opening-set reconstruction. No production policy
switches, real time, random learning updates or historical time imputation.
"""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
import csv
import io
import json
from math import ceil
from random import Random
import zipfile


HOT = ("A000027", "A001477")
ARMS = ("rotation", "binary", "absolute", "fraction", "combined", "promise", "fair", "borrow")


def observed(path):
    with zipfile.ZipFile(path) as archive:
        def read(name):
            return json.load(archive.open("backlog/" + name))

        interval = read("study.json")["interval"]
        jobs = {j["id"]: tuple(j["active"]) for j in read("jobs.json")
                if set(j["active"]) in ({HOT[0]}, set(HOT))}
        costs = defaultdict(Counter)
        all_costs = Counter()
        for row in csv.DictReader(io.TextIOWrapper(archive.open("backlog/slices.csv"))):
            work, at = int(row["work"]), int(row["observed_ns"])
            if at > interval["end_ns"]:
                continue
            width = len(jobs.get(work, ()))
            if width and not (row["lane"] == "check" and row["status"] == "ready" and int(row["checked"]) == 0
                              and int(row["open_entries"]) == int(row["recipient_opens"]) == width):
                del jobs[work]
            if at > interval["start_ns"]:
                amounts = dict(slices=1, **{k: int(row[k]) for k in ("service_ns", "fuel", "retries")})
                all_costs.update(amounts)
                if width:
                    costs[work].update(amounts)
        rows = [costs[w] for w in jobs if w in costs]
        return dict(opening=Counter(len(v) for v in jobs.values()), measured=len(rows),
                    hot=sum(rows, Counter()), all=all_costs)


@dataclass
class Candidate:
    work: int
    entries: tuple
    arrival: int
    extent: int
    depth: int
    stop: int
    prior: tuple | str | None
    improvement: bool
    costly: bool
    limited: bool
    waiting: int = -1
    turns: int = 0
    available: int = 0


def holdout(family):
    return int.from_bytes(sha256(("holdout/v1/" + family).encode()).digest(), "big") % 5 == 0


def workload(hot=HOT, pressure=108, *, omit=None):
    rng = Random(511)
    support = {hot[0]: 9, hot[1]: 8}
    tasks = []
    for i in range(pressure):
        entries = tuple(e for e in (hot[:1] if i % 10 == 0 else hot) if e != omit)
        if entries:
            tasks.append(Candidate(len(tasks), entries, 0, 500_000, 800, 500_000, (800, 500_000),
                                   False, True, False))
    for i in range(240):
        family = f"source-{i:03}"
        support[family] = rng.choice((0, 0, 0, 1, 3))
        extent = rng.choice((200, 500, 2_000))
        prior = rng.choice((None, "unknown", (0, extent), (12, extent), (100, extent),
                            (extent * 8 // 10, extent), (40, None)))
        arrival = rng.randrange(440)
        for j in range(rng.choice((1, 1, 2, 3, 4))):
            depth = rng.choice((0, 0, 0, 50, extent // 2, extent * 9 // 10))
            stop = extent if rng.randrange(4) == 0 else rng.randrange(depth + 1, extent)
            tasks.append(Candidate(len(tasks), (family,), arrival + j, extent, depth, stop, prior,
                                   bool(rng.randrange(2)), i % 11 == 0, i % 13 == 0))
    return support, tasks


def priority(job, support, arm):
    first, history = support == 0, job.prior
    if arm == "binary":
        return (not first,)
    need = support
    if first:
        if history is None:
            need = 0
        elif history == "unknown":
            need = 1_000_001
        else:
            matched, extent = history
            absolute = 1_000_000 * matched // (100 + matched)
            fraction = 1_000_000 * matched // extent if extent else 500_000
            need = {"absolute": 2 * absolute, "fraction": 2 * fraction}.get(arm, absolute + fraction) + 1
    if arm in {"absolute", "fraction", "combined"}:
        return not first, need
    near = 10 * job.depth >= 9 * job.extent
    best = isinstance(history, tuple) and job.depth > history[0]
    category = ((0 if near else 1) if first else 2 if near else
                (3 if job.improvement else 4) if support == 1 else (5 if job.improvement else 6))
    return category, not best, -job.depth, need


def percentile(data, fraction=.95):
    return sorted(data)[ceil(len(data) * fraction) - 1] if data else None


def simulate(arm, *, higher=False, **options):
    support, tasks = workload(**options)
    prepared = deque(sorted(tasks, key=lambda t: t.arrival))
    ready = {}
    in_flight = defaultdict(list)
    owners, last, cost, work, firsts = (Counter() for _ in range(5))
    waits, repeats = [], []
    clock = overlap = grants = charged = complete = parked = new_best = 0
    slots = 900
    first_ages = []
    while clock < slots:
        for job in in_flight.pop(clock, ()):
            for e in job.entries:
                owners[e] -= 1
        while prepared and prepared[0].arrival <= clock:
            new = prepared.popleft()
            new.waiting = new.arrival
            ready[new.work] = new
        contenders = [t for t in ready.values() if t.available <= clock]
        if clock % 2 == 0 and arm != "rotation":
            def score(t):
                entry = t.entries[0]
                rank = priority(t, support[entry], arm)
                if arm == "borrow":
                    rank = (owners[entry] > 0, *rank)
                if arm in ("fair", "borrow"):
                    rank += (owners[entry], last[entry], cost[entry])
                return *rank, t.waiting, t.work
        else:
            def score(t):
                return t.waiting, t.work
        job = min(contenders, key=score)
        entries = job.entries
        entry = entries[0]
        spent = 40 if job.costly else 10
        overlap += int(any(owners[e] > 0 for e in entries))
        (repeats if job.turns else waits).append(clock - job.waiting)
        job.turns += 1
        job.waiting = clock + 1
        prior = job.depth
        job.depth = min(job.stop, job.depth + (10 if job.costly else 100))
        new_best += int(isinstance(job.prior, tuple) and prior <= job.prior[0] < job.depth)
        charged += spent
        for i, e in enumerate(sorted(entries)):
            cost[e] += spent // len(entries) + int(i < spent % len(entries))
            last[e] = clock + 1
            owners[e] += 1
            work[e] += job.depth - prior
        # At most four active seats. Publish progress synchronously and
        # release the lease at the end of its simulated owner interval.
        job.available = clock + spent // 10
        in_flight[job.available].append(job)
        if job.limited and job.turns == 1:
            grants += int(higher)
        if job.depth == job.stop:
            complete += 1
            for other in tasks:
                if other is job or other.entries != job.entries:
                    continue
                if not isinstance(other.prior, tuple) or other.prior[0] < job.depth:
                    other.prior = (job.depth, job.extent)
            if job.stop == job.extent:
                if not support[entry]:
                    firsts[entry] += 1
                    first_ages.append(clock - job.arrival)
                support[entry] += 1
            del ready[job.work]
        elif job.limited and job.turns == 1 and not higher:
            parked += 1
            del ready[job.work]
        clock += 1
    assert sum(cost.values()) == charged and not prepared
    missing = [clock - t.waiting for t in ready.values()]
    families = sorted(set(support) - set(HOT))
    reserved = [e for e in families if holdout(e)]
    weighted = sum(sum(work[e] for e in t.entries) / len(t.entries) for t in tasks)
    return dict(served=len(cost), settled=complete, firsts=len(firsts), new_best=new_best,
                holdout=len(reserved), holdout_first=sum(firsts[e] for e in reserved),
                age50=percentile(first_ages, .5), first95=percentile(waits), repeat95=percentile(repeats),
                first99=percentile(waits, .99), open95=percentile(missing), max_open=max(missing, default=0),
                unresolved=len(ready), blocked=parked, grants=grants, work=sum(work.values()), spent=charged,
                family_progress=round(sum(work[e] for e in families) / len(families), 1),
                weighted_progress=round(weighted / len(tasks), 1),
                expensive=sum(work[e] for e in families if int(e[-3:]) % 11 == 0),
                top1=round(100 * max(cost.values()) / charged, 2),
                top2=round(100 * sum(v for _, v in cost.most_common(2)) / charged, 2),
                top10=round(100 * sum(v for _, v in cost.most_common(10)) / charged, 2),
                overlap=overlap, reserved={e: firsts[e] for e in reserved})


def decisions():
    results = {arm: simulate(arm) for arm in ARMS}
    rng = Random(511)
    base = results["binary"]["reserved"]
    for arm in ARMS:
        reserved = results[arm]["reserved"]
        deltas = [reserved[e] - count for e, count in base.items()]
        samples = [sum(rng.choices(deltas, k=len(deltas))) for _ in range(2000)]
        results[arm]["paired_interval"] = [percentile(samples, x) for x in (.025, .975)]
    for row in results.values():
        del row["reserved"]
    for label, options in (("reversed", dict(hot=HOT[::-1])), ("dense", dict(pressure=324)),
                           ("thin", dict(pressure=27)), ("higher", dict(higher=True)),
                           ("omit_a", dict(omit=HOT[0])), ("omit_b", dict(omit=HOT[1]))):
        for arm in ("binary", "fair"):
            row = simulate(arm, **options)
            del row["reserved"]
            results[arm + "_" + label] = row
    return results


def seats(controller, scenario):
    """One deterministic arrival/departure event per 50 ms of simulated time."""
    from oeis_learn.autoscale import ContinuingScaler, StartupScaler

    split = [2, 14, 14]
    scaler = None
    if controller != "fixed":
        scaler = StartupScaler(28) if controller == "startup" else ContinuingScaler(28, int(controller))
        split = list(scaler.split)
    lanes = ("solver", "check")
    seat_seconds, done, peak = Counter(), Counter(), Counter()
    waits = defaultdict(list)
    moves = Counter()
    arrivals = Counter()
    debt = {lane: deque() for lane in lanes}
    resources = dict(cpu_headroom=4, minimum_available_bytes=3 << 30)
    progress = set()
    clock = 0

    def add(lane):
        moves["added"] += 1
        split[lanes.index(lane) + 1] += 1

    def move(source, target):
        if scenario == "disturbed" and not moves["failed"]:
            moves["failed"] += 1
            return False
        split[lanes.index(source) + 1] -= 1
        split[lanes.index(target) + 1] += 1
        moves["to_" + target] += 1
        return True

    def trace():
        if scenario == "stable":
            return [(12, 12)] * 120
        if scenario == "sustained":
            return [(2, 24)] * 120
        return [(5, 22)] * 24 + [(4, 4)] * 20 + [(18, 4)] * 24 + [(4, 4)] * 20 + [(5, 22)] * 32

    for index, requested in enumerate(trace()):
        paused = scenario == "disturbed"
        reason = ({12: "gc", 14: "publication", 55: "storage", 91: "missing"}.get(index)
                  if paused else None)
        snapshot = tuple(split)
        rows = {}
        if paused and index == 38 and isinstance(scaler, ContinuingScaler):
            saved = scaler.report()
            scaler = ContinuingScaler(28, int(controller))
            scaler.restore(saved)
            assert scaler.split == snapshot
        for lane, desired, seats in zip(lanes, requested, snapshot[1:], strict=True):
            seat_seconds[lane] += seats * 5
            queue = debt[lane]
            completed = []
            for tick in range(clock, clock + 100):
                queue.extend([tick] * desired)
                arrivals[lane] += desired
                count = min(len(queue), seats)
                if paused and lane == "check" and index == 13:  # one lost seat this window
                    count = min(count, seats - 1)
                for _ in range(count):
                    delay = (tick - queue.popleft()) * 50
                    completed.append(delay)
                    done[lane] += 1
                    if lane == "check" and done[lane] % 40 == 1:
                        progress.add(done[lane] // 40)
            peak[lane] = max(peak[lane], len(queue))
            waits[lane].extend(completed)
            rows[lane] = dict(seconds=5., queue_end=len(queue), busy=len(completed) / (100 * seats),
                              completed=len(completed), assigned_worker_s=len(completed) * .05,
                              p95_queue_ms=percentile(completed), median_service_ms=50 if completed else None,
                              p95_collection_ms=500. if paused and index == 92 else 1.,
                              failures={"worker_loss": 1} if paused and index == 13 else {})
        clock += 100
        if isinstance(scaler, ContinuingScaler):
            scaler.observe(rows, resources, add, move, disturbed=reason)
        elif scaler:
            scaler.observe(rows, resources, add)
        assert split[0] == 2 and min(split) >= 1 and sum(split) <= 30
        assert not scaler or tuple(split) == scaler.split
    assert all(arrivals[lane] == done[lane] + len(debt[lane]) for lane in lanes)
    return dict(final=split, requested=list(requested), service_s={k: v * .05 for k, v in done.items()},
                completed=done, total=sum(done.values()), turns=seat_seconds, cohorts=len(progress),
                moves=moves, peak_debt=peak, residual={k: len(v) for k, v in debt.items()},
                wait95={k: percentile(v) for k, v in waits.items()},
                oldest={k: (clock - v[0]) * 50 if v else 0 for k, v in debt.items()})


def sizing():
    return {scenario: {controller: seats(controller, scenario)
                       for controller in ("fixed", "startup", "16", "20", "24")}
            for scenario in ("alternating", "sustained", "stable", "disturbed")}


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        print(json.dumps({"observed": observed(sys.argv[1])}))
    print(json.dumps({"recipient_turns": decisions()}))
    print(json.dumps({"worker_windows": sizing()}))
