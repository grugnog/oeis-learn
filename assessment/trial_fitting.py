"""Private discovery replay and fixture-only solver decision checks."""

import json
from collections import defaultdict
from math import ceil
from random import Random

from scripts.profile_report import distribution

from .trial_metrics import positive
from .trial_records import digest

TERMINAL = {
    "verified",
    "inconsistent",
    "unsupported",
    "indeterminate",
    "skipped",
    "abandoned",
    "resource_exhausted",
    "timeout",
    "invalid_source",
    "invalid_operation",
    "infrastructure",
    "invalid",
    "oracle",
}


def account(requests):
    seen = {}
    for row in requests:
        key = row["id"]
        if (
            key in seen
            or not positive(row["cost"])
            or row["result"] not in TERMINAL | {"fitted"}
            or row["calls"] not in (0, 1)
            or row["calls"] > int(row["assigned"])
            or row["replaced"] < 0
            or not row["subset"]
            or sorted(set(row["subset"])) != row["subset"]
        ):
            raise ValueError("invalid fitting request")
        if row["parent"] is not None:
            parent = seen.get(row["parent"])
            if (
                not parent
                or any(parent[k] != row[k] for k in ("entry", "structure"))
                or not set(row["subset"]) < set(parent["subset"])
                or parent["result"] not in ("inconsistent", "invalid_operation", "resource_exhausted")
            ):
                raise ValueError("unlinked retry")
        seen[key] = row
    return dict(
        total=len(seen),
        assigned=sum(r["assigned"] for r in requests),
        calls=sum(r["calls"] for r in requests),
        skipped=sum(r["result"] == "skipped" for r in requests),
        reassigned=sum(r["replaced"] for r in requests),
        retries=sum(r["parent"] is not None for r in requests),
        cost=sum(r["cost"] for r in requests),
    )


def cohort(requests):
    account(requests)
    return [r["id"] for r in requests if r["assigned"]]


def selection(reference, candidate, *, matched):
    """Changes of eligibility or downstream choices require independent review."""

    def choices(rows):
        return [{k: v for k, v in r.items() if k not in ("cost", "calls")} for r in rows]

    return (
        matched
        and cohort(reference) == cohort(candidate)
        and digest(choices(reference)) == digest(choices(candidate))
    )


def partition(pairs):
    """Connected entry and exact repeated-problem components, before assigning splits."""
    parent = {}

    def root(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for entry, problem in pairs:
        a, b = root((0, entry)), root((1, problem))
        parent[max(a, b)] = min(a, b)
    return [digest(root((0, entry))) for entry, _ in pairs]


def verify(case, assignment):
    from oeis_learn import _native

    positions = case["subset"]
    terms = case["terms"]
    if (
        not positions
        or positions != sorted(set(positions))
        or any(type(i) is not int or i < 0 or i >= len(terms) for i in positions)
    ):
        raise ValueError("invalid selected positions")
    try:
        ground = _native.validate_assignment(case["structure"], assignment)
    except (ValueError, TypeError):
        return dict(status="invalid", full=False)
    try:
        values = json.loads(_native.execute(ground, [x for x, _ in terms]))
        if len(values) != len(terms) or any(got["index"] != x for got, (x, _) in zip(values, terms)):
            raise ValueError("oracle order")
        equal = [got["outcome"] == "value" and got["value"] == y for got, (_, y) in zip(values, terms)]
    except (RuntimeError, TypeError, ValueError, KeyError):
        return dict(status="oracle", full=False)
    return dict(status="verified" if all(equal[i] for i in positions) else "invalid", full=all(equal))


def outcomes(cases, left, right):
    if not isinstance(cases, dict) or not cases:
        raise ValueError("frozen original cases required")
    ids = list(cases)
    if len(set(ids)) != len(ids) or set(ids) != set(left) or set(left) != set(right):
        raise ValueError("original assignments are required")
    result = dict(alternatives=[], wins=[], losses=[], shared=[], disputed=[], unresolved=[], safe=True)
    for key in ids:
        a, b = left[key], right[key]
        for r in (a, b):
            if (
                r["status"] not in TERMINAL
                or not positive(r["cost"])
                or not 0 <= r.get("recovery", 0) <= r["cost"]
            ):
                raise ValueError("invalid outcome")
            if r["status"] == "verified":
                if "binding" not in r or not isinstance(r["binding"], list):
                    raise ValueError("missing binding")
                if verify(cases[key], r["binding"])["status"] != "verified":
                    raise ValueError("unsafe or unresolved binding")
            elif r.get("binding") is not None:
                raise ValueError("unscored binding")
            if r["status"] in {"invalid", "oracle", "infrastructure"}:
                result["safe"] = False
        l, r = a["status"] == "verified", b["status"] == "verified"
        if l and r:
            result["shared"].append(key)
            if a["binding"] != b["binding"]:
                result["alternatives"].append(key)
        elif l != r:
            result["wins" if r else "losses"].append(key)
            if "inconsistent" in (a["status"], b["status"]):
                result["disputed"].append(key)
                result["safe"] = False
        else:
            result["unresolved"].append(key)
    result["costs"] = [distribution([r[k]["cost"] for k in ids]) for r in (left, right)]
    return result


def bounds_pass(lower, upper):
    return lower > -0.005 and upper < 1.05


def decide(rows, *, fixture=False, seed=731, replicates=10000):
    """No scoring path for a private pilot or evaluation before agreement."""
    if not fixture:
        return dict(status="unscored", eligible=False)
    failure = dict(status="inconclusive", eligible=False)
    ordinary = [r for r in rows if not r["stress"]]
    if len(set(r["id"] for r in rows)) != len(rows) or not ordinary or replicates < 40:
        return failure
    summaries = {}
    for stress in (False, True):
        families = {}
        for family in sorted({r["family"] for r in rows if r["stress"] == stress}):
            selected = [r for r in rows if r["stress"] == stress and r["family"] == family]
            cases = {r["id"]: r for r in selected}
            arms = [{r["id"]: r[k] for r in selected} for k in ("reference", "candidate")]
            try:
                checked = outcomes(cases, *arms)
            except (TypeError, ValueError, KeyError):
                return failure
            if not checked["safe"]:
                return failure
            families[family] = dict(
                {k: len(checked[k]) for k in ("wins", "losses", "alternatives", "shared", "unresolved")},
                costs=checked["costs"],
                timeouts=[sum(v["status"] == "timeout" for v in arm.values()) for arm in arms],
                recovery=[sum(v.get("recovery", 0) for v in arm.values()) for arm in arms],
            )
        summaries["stress" if stress else "families"] = families
    ids = partition([(r["entry"], digest([r["structure"], r["terms"], r["subset"]])) for r in ordinary])
    blocks = defaultdict(lambda: defaultdict(lambda: [0.0] * 5))
    strata = defaultdict(set)
    weights = defaultdict(float)
    for key, r in zip(ids, ordinary):
        a, b = r["reference"], r["candidate"]
        w = r["weight"]
        if not positive(w):
            return failure
        stratum = r["stratum"]
        strata[stratum].add(key)
        weights[stratum] += w
        for j, v in enumerate(
            (1, a["status"] == "verified", b["status"] == "verified", a["cost"], b["cost"])
        ):
            blocks[key][stratum][j] += v * w
    if min(map(len, strata.values())) < 20:
        return failure
    groups = list(blocks.values())
    n = len(ordinary)
    rng = Random(seed)

    def estimate(draw, exclude=None):
        sums = [0.0] * 5
        # Resample a connected block once, even across family/stratum boundaries.
        totals = defaultdict(lambda: [0.0] * 5)
        for block in rng.choices(groups, k=len(groups)) if draw else groups:
            if block is exclude:
                continue
            for k, values in block.items():
                for i, v in enumerate(values):
                    totals[k][i] += v
        if totals.keys() != weights.keys():
            raise ValueError("missing stratum")
        for k, values in totals.items():
            for i, v in enumerate(values):
                sums[i] += v * weights[k] / values[0]
        w, r, c, a, b = sums
        return (c - r) / w, b / a, [r / w, c / w]

    diff, ratio, rates = estimate(False)
    try:
        samples = [estimate(True) for _ in range(replicates)]
    except ValueError:
        return failure
    k = ceil(0.025 * replicates) - 1
    gains = sorted(s[0] for s in samples)
    costs = sorted(s[1] for s in samples)
    lower, upper = gains[k], costs[-1 - k]
    stable = gains[k] < gains[-1 - k] and costs[k] < costs[-1 - k]
    # A single expensive block must not decide noninferiority. Keep the
    # predeclared strata weights when dropping the most costly cluster.
    influential = max(groups, key=lambda g: sum(v[3] + v[4] for v in g.values()))
    trimmed = estimate(False, exclude=influential)
    stable &= (ratio < 1.05) == (trimmed[1] < 1.05) and (diff > -0.005) == (trimmed[0] > -0.005)
    eligible = stable and bounds_pass(lower, upper)
    return dict(
        status="fixture" if stable else "inconclusive",
        n=n,
        clusters=len(groups),
        **summaries,
        rates=rates,
        difference=diff,
        without_costliest=trimmed[:2],
        ratio=ratio,
        lower=lower,
        upper=upper,
        eligible=eligible,
    )


def population(jobs, completed, dispatches=None):
    """Pair a solver dispatch with its fast result, including solver-only subset retries."""
    requests = {}
    latest = {}
    for i, (stage, job, submitted, page) in enumerate(jobs):
        if stage not in ("fast", "solver"):
            continue
        cursor = job["cursor"]
        key = cursor, tuple(job["subset"])
        if key not in requests:
            parent = latest.get(cursor)
            if parent is not None and not set(key[1]) < set(parent["subset"]):
                raise ValueError("broken assignment lineage")
            row = dict(
                id=len(requests),
                cursor=cursor,
                entry=job["prompt"]["entry"],
                structure=job["structure"],
                subset=job["subset"],
                parent=parent["id"] if parent is not None else None,
                submitted=submitted,
                page=page,
                attempts={},
                outcomes={},
                engine_calls=None,
            )
            latest[cursor] = requests[key] = row
        row = requests[key]
        if (row["entry"], row["structure"]) != (job["prompt"]["entry"], job["structure"]):
            raise ValueError("wrong fitting assignment")
        if stage in row["attempts"]:
            raise ValueError("duplicate stage assignment")
        row["attempts"][stage] = i
    for stage, cursor, subset, value, error in completed:
        if stage not in ("fast", "solver"):
            continue
        row = requests[cursor, tuple(subset)]
        if stage in row["outcomes"]:
            raise ValueError("duplicate fit terminal")
        row["outcomes"][stage] = "failure" if error else value["outcome"]
    groups = partition(
        [
            (
                r["entry"],
                digest(
                    [
                        jobs[next(iter(r["attempts"].values()))][1]["structure"],
                        jobs[next(iter(r["attempts"].values()))][1]["prompt"]["terms"],
                        r["subset"],
                    ]
                ),
            )
            for r in requests.values()
        ]
    )
    ordered = list(requests.values())
    for r in ordered:
        r["dispatched"] = (
            None if dispatches is None else {k: dispatches.get(i, 0) for k, i in r["attempts"].items()}
        )
        if r["dispatched"] is not None and any(v <= 0 for v in r["dispatched"].values()):
            raise ValueError("unassigned request")
        if r["parent"] is not None:
            parent = ordered[r["parent"]]
            if (
                parent["structure"] != r["structure"]
                or parent["entry"] != r["entry"]
                or parent["outcomes"].get("solver", parent["outcomes"].get("fast"))
                not in ("inconsistent", "invalid_operation", "resource_exhausted")
            ):
                raise ValueError("invalid retry parent")
    skips = 0
    for r, group in zip(requests.values(), groups):
        if r["attempts"].keys() != r["outcomes"].keys():
            raise ValueError("missing fit terminal")
        r["group"] = group
        r["skipped"] = r["outcomes"].get("fast") == "needs_solver" and "solver" not in r["attempts"]
        skips += int(r["skipped"])
    # A replacement can dispatch the same handle twice. Preserve the
    # original population once and report the extra work separately.
    assigned = [r for r in ordered if "solver" in r["attempts"]]
    return dict(
        requests=ordered,
        assignment_ids=[r["id"] for r in assigned],
        dispatches=None if dispatches is None else sum(r["dispatched"]["solver"] for r in assigned),
        skips=skips,
    )


def fixture_handler(reader, stage, items):
    """Synthetic development cases only. Both placements share one bounded rule."""
    from math import isqrt
    from time import monotonic_ns, thread_time_ns

    from oeis_learn.workers import native_stage

    (job,) = items
    started = thread_time_ns()
    placement = job["placement"]
    check = (stage == "fast" and placement == "early") or (stage == "solver" and placement == "inside")
    miss = 0
    if check:
        t = monotonic_ns()
        y = int(job["prompt"]["terms"][job["subset"][0]][1])
        if (
            job["structure"] == SQUARE
            and 0 <= y < 2**62
            and isqrt(y) ** 2 == y
            and all(job["prompt"]["terms"][i][1] == str(y) for i in job["subset"])
        ):
            return [
                dict(
                    outcome="fitted",
                    assignment=[str(isqrt(y))],
                    first=True,
                    miss=0,
                    cpu=thread_time_ns() - started,
                )
            ]
        miss = monotonic_ns() - t
    (value,) = native_stage(reader, stage, [job])
    return [dict(value, first=False, miss=miss, cpu=thread_time_ns() - started)]


SQUARE = "(program (return (mul (param.get p0) (param.get p0))))"


def route_fixture(placement):
    """Observe release, a full queue, replacement and reopening on real workers."""
    from contextlib import closing
    from time import monotonic_ns, thread_time_ns

    from oeis_learn.workers import Workers

    if placement not in ("early", "inside", "current"):
        raise ValueError("invalid placement")

    def pool():
        return Workers(
            None,
            handler=fixture_handler,
            solver_fit_seconds=2,
            solver_workers=1,
            check_workers=1,
            fast_workers=1,
        )

    start = monotonic_ns()
    cpu = thread_time_ns()

    def job(cursor, structure, values):
        return dict(
            cursor=cursor,
            structure=structure,
            subset=list(range(len(values))),
            placement=placement,
            prompt=dict(entry=str(cursor), terms=[[str(i), str(v)] for i, v in enumerate(values)]),
        )

    jobs = [
        job(0, SQUARE, [81]),
        job(1, SQUARE, [64]),
        job(2, SQUARE, [25]),
        job(3, "(program (return (add (mul (param.get p0) (param.get p0)) (int 1))))", [10, 11]),
    ]
    with closing(pool()) as original:
        for j in jobs:
            original.submit("fast", j)
        pending = json.loads(json.dumps(original.pending()))
    dispatched = []
    elapsed = []
    work = miss = skips = retries = noncalls = fallback = 0
    with closing(pool()) as workers:
        old = workers.slots[1].incarnation
        replace = monotonic_ns()
        workers.cancel(1)
        recovery = monotonic_ns() - replace
        replacements = int(workers.slots[1].incarnation != old)
        send = workers._send

        def dispatch(slot, stage):
            dispatched.extend((stage, j["cursor"], tuple(j["subset"])) for j in slot.active)
            send(slot, stage)

        workers._send = dispatch

        def collect():
            nonlocal work, miss, fallback, noncalls
            while workers.depth():
                for stage, j, v, error in workers.poll(0.1):
                    if error:
                        raise ValueError("fixture failed")
                    miss += v["miss"]
                    work += v["cpu"]
                    noncalls += int(v["first"])
                    if stage == "solver" and not v["first"]:
                        fallback += v["cpu"]
                    yield j, v

        started = {}
        for stage, j in pending:
            started[j["cursor"]] = monotonic_ns()
            workers.submit(stage, j)
        # Release two fast results together to exercise the occupied queue.
        # Later releases see the same slot after its previous completion.
        fast = list(collect())

        def settle(j, v):
            if (
                v["outcome"] != "fitted"
                or verify(dict(j, terms=j["prompt"]["terms"]), v["assignment"])["status"] != "verified"
            ):
                raise ValueError("unsafe fixture solve")
            elapsed.append(monotonic_ns() - started[j["cursor"]])

        for group in (fast[:2], fast[2:3], fast[3:]):
            for j, v in group:
                if v["outcome"] != "needs_solver":
                    settle(j, v)
                elif workers.depth("solver") >= sum(s.lane == "solver" for s in workers.slots):
                    skips += 1
                    elapsed.append(monotonic_ns() - started[j["cursor"]])
                else:
                    workers.submit("solver", j)
            for j, v in collect():
                if v["outcome"] == "inconsistent":
                    elapsed.append(monotonic_ns() - started[j["cursor"]])
                    retries += 1
                    started[j["cursor"]] = monotonic_ns()
                    workers.submit("solver", dict(j, subset=[0]))
                else:
                    settle(j, v)
        return dict(
            requests=len(elapsed),
            assignments=sum(k == "solver" for k, *_ in dispatched),
            events=dispatched,
            calls=None,
            noncalls=noncalls,
            tail=distribution(elapsed),
            cpu_ns=work + thread_time_ns() - cpu,
            elapsed_ns=monotonic_ns() - start,
            skips=skips,
            retries=retries,
            replacements=replacements,
            restart=pending == [["fast", j] for j in jobs],
            recovery_ns=recovery,
            fallback_cpu_ns=fallback,
            timeouts=0,
            deadline=workers.solver_fit_seconds,
            miss_ns=miss,
        )
