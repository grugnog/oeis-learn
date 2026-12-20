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


def outcomes(ids, left, right):
    if len(set(ids)) != len(ids) or set(ids) != set(left) or set(left) != set(right):
        raise ValueError("original assignments are required")
    result = dict(alternatives=[], wins=[], losses=[], shared=[], disputed=[], unresolved=[], safe=True)
    for key in ids:
        a, b = left[key], right[key]
        for r in (a, b):
            if r["status"] not in TERMINAL or not positive(r["cost"]):
                raise ValueError("invalid outcome")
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
    strata = defaultdict(lambda: defaultdict(lambda: [0] * 5))
    n = 0
    for r in rows:
        if r["stress"]:
            continue
        w = r["weight"]
        if not all(map(positive, (w, r["r_ns"], r["c_ns"]))):
            return failure
        b = strata[r["stratum"]][r["group"]]
        for j, v in enumerate((1, r["reference"], r["candidate"], r["r_ns"], r["c_ns"])):
            b[j] += w * v
        n += 1
    if not n or min(map(len, strata.values())) < 20 or replicates < 40:
        return failure
    rng = Random(seed)
    groups = [list(s.values()) for s in strata.values()]

    def estimate(draw):
        sums = [0.0] * 5
        for blocks in groups:
            sample = rng.choices(blocks, k=len(blocks)) if draw else blocks
            totals = [sum(v) for v in zip(*sample)]
            factor = sum(v[0] for v in blocks) / totals[0]
            for i, v in enumerate(totals):
                sums[i] += factor * v
        w, r, c, a, b = sums
        return (c - r) / w, b / a, [r / w, c / w]

    diff, ratio, rates = estimate(False)
    samples = [estimate(True) for _ in range(replicates)]
    k = ceil(0.025 * replicates) - 1
    gains = sorted(s[0] for s in samples)
    costs = sorted(s[1] for s in samples)
    lower, upper = gains[k], costs[-1 - k]
    stable = gains[k] < gains[-1 - k] and costs[k] < costs[-1 - k]
    eligible = stable and bounds_pass(lower, upper)
    return dict(
        status="fixture" if stable else "inconclusive",
        n=n,
        rates=rates,
        difference=diff,
        ratio=ratio,
        lower=lower,
        upper=upper,
        eligible=eligible,
    )


def population(jobs, completed):
    """Pair a solver dispatch with its fast result, including solver-only subset retries."""
    requests = {}
    latest = {}
    assignments = []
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
        if stage in row["attempts"]:
            raise ValueError("duplicate stage assignment")
        row["attempts"][stage] = i
        if stage == "solver":
            assignments.append(row["id"])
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
    skips = 0
    for r, group in zip(requests.values(), groups):
        if r["attempts"].keys() != r["outcomes"].keys():
            raise ValueError("missing fit terminal")
        r["group"] = group
        r["skipped"] = r["outcomes"].get("fast") == "needs_solver" and "solver" not in r["attempts"]
        skips += int(r["skipped"])
    return dict(requests=list(requests.values()), assignment_ids=assignments, skips=skips)
