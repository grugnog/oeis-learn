"""Fail-closed paired reductions. No trainer or accelerator imports."""

from math import isfinite
from statistics import median

from scripts.profile_report import distribution, work_balance


def positive(x):
    return type(x) in (int, float) and isfinite(x) and x > 0


def paired(rows):
    result = dict(status="inconclusive", pairs=rows)
    if len(rows) < 3:
        return result
    unit = rows[0]["unit"]
    gains, refs = [], []
    for i, row in enumerate(rows):
        r, c = row["reference"], row["candidate"]
        if (
            unit not in ("cost", "rate")
            or row["unit"] != unit
            or row["order"] != ("cr" if i % 2 else "rc")
            or row.get("disrupted")
            or not positive(r)
            or not positive(c)
            or len(row["work"]) != 2
            or not positive(row["work"][0])
            or row["work"][0] != row["work"][1]
        ):
            return result
        gains.append(((r - c) if unit == "cost" else (c - r)) / r)
        refs.append(r)
    spread, gain = (max(refs) - min(refs)) / median(refs), median(gains)
    status = "rejected" if gain <= 0.03 else "inconclusive" if gain <= spread else "supported"
    if any(row.get("guard") is False for row in rows):
        status = "rejected"
    return dict(result, status=status, gain=gain, gains=gains, spread=spread)


def choose(combo, simpler):
    """Only keep a prerequisite if its combination beats the best simpler path."""
    return (
        combo["status"] == "supported"
        and "gain" in simpler
        and combo["gain"] - max(0, simpler["gain"]) > max(combo["spread"], simpler["spread"])
    )


def tails(reference, candidate, counts, tolerance=0, minimum=100):
    """An interval straddling the boundary or a conflicting repeat blocks a pass."""
    if (
        len(reference) < 3
        or len(candidate) != len(reference)
        or len(counts) != len(reference) * 2
        or min(counts) < minimum
    ):
        return "uncertain"

    def interval(v):
        return v if isinstance(v, (list, tuple)) else (v, v)

    r, c = list(map(interval, reference)), list(map(interval, candidate))
    if any(hi is None or not (0 <= lo <= hi and isfinite(hi)) for lo, hi in r + c):
        return "uncertain"
    if median(lo for lo, _ in c) > median(hi for _, hi in r) * (1 + tolerance):
        return "failed"
    if all(hi <= lo * (1 + tolerance) for (lo, _), (_, hi) in zip(r, c)):
        return "pass"
    return "uncertain"


def window(rows, timeline=()):
    from oeis_learn.discovery_windows import benchmark_window, occupancy_window
    from scripts.profile_review import between_pauses

    if len(rows) < 2:
        raise ValueError("missing work endpoints")
    for left, right in zip(rows, rows[1:]):
        benchmark_window(left, right)
        stages = work_balance(left, right)["stages"]
        if set(stages) != {"fast", "solver", "visible", "admit", "cross_admit", "stateful"}:
            raise ValueError("missing flow")
        for stage in stages.values():
            if (
                stage["residual"] != 0
                or stage["exited"] != sum(stage[k] for k in ("completed", "failed", "timeout", "lost"))
                or min(stage["opening"], stage["closing"], stage["entered"], stage["exited"]) < 0
            ):
                raise ValueError("unreconciled stage")
    a, b = rows[0], rows[-1]
    work = work_balance(a, b)
    totals = benchmark_window(a, b)
    if timeline:
        starts, ends = (r["coordinator_timing"]["full_gc"]["collections"] for r in (a, b))
        totals["counters"] = {"gc_generation_2_collections": ends - starts}
        between_pauses(totals, timeline)
    return dict(
        totals,
        work=work,
        occupancy=occupancy_window(a, b),
        trajectories=[r["pending_by_stage"] for r in rows],
        intervals=distribution(
            [r["elapsed_seconds"] - l["elapsed_seconds"] for l, r in zip(rows, rows[1:])]
        ),
    )


PANELS = ("full", "sparse", "inputs", "update")


def contention(rows):
    """Compare against the *slower* adjacent idle endpoint in each order."""
    effects = {}
    for name in PANELS:
        for load in ("compute", "copy"):
            orders = []
            for order in (0, 1):
                group = [r for r in rows if r["panel"] == name and r["order"] == order]
                if (
                    len(group) != 3
                    or {r["i"] for r in group} != {0, 1, 2}
                    or any(
                        len(r["idle"]) != 2
                        or len(r["pressure"]) != 2
                        or not all(positive(t) for t in [*r["idle"], r[load], *r["pressure"]])
                        or max(r["idle"]) / min(r["idle"]) > 1.15
                        for r in group
                    )
                ):
                    orders.append(None)
                    continue
                idle = [x for r in group for x in r["idle"]]
                drift = (max(idle) - min(idle)) / median(idle)
                increases = [(r[load] - max(r["idle"])) / max(r["idle"]) for r in group]
                gain = median(increases)
                noise = median(abs(g - gain) for g in increases)
                orders.append(
                    dict(slowdown=gain, spread=drift, mad=noise, trigger=gain > max(0.05, drift, noise))
                )
            effects[name + "_" + load] = orders
    return dict(
        effects=effects,
        allocate=any(all(v and v["trigger"] for v in values) for values in effects.values())
        and all(all(x) for x in effects.values()),
    )


def qualify(arm, epoch, boundary):
    """Take the first eligible whole endpoints, including ordinary waits and saves."""
    rows = arm["rows"]
    start = rows[0]

    def advances(a, b):
        return all(b[k] > a[k] for k in ("submitted", "updates", "tokens", "release"))

    if any(
        r["settings"] != start["settings"] or r["split"] != start["split"] or r["pending"] > 96
        for r in rows
    ):
        raise ValueError("allocation, settings or backlog")
    for a, b in zip(rows, rows[1:]):
        if any(
            a[k] > b[k] for k in ("submitted", "updates", "tokens", "active", "generation", "release")
        ):
            raise ValueError("counter reset")
    warm = next(
        (
            r
            for r in rows
            if r["active"] - start["active"] >= 300
            and advances(start, r)
            and r["epoch"] == epoch
            and boundary <= r["usable"] <= boundary + 2048
        ),
        None,
    )
    if not warm:
        raise ValueError("missed alignment")
    end = next((r for r in rows if r["active"] - warm["active"] >= 3900), None)
    if not end:
        raise ValueError("short window")
    selected = rows[rows.index(warm) : rows.index(end) + 1]
    if (
        not any(155000 <= r["usable"] < 162000 for r in selected)
        or not any(20000 <= r["usable"] < 45000 or r["usable"] >= 162000 for r in selected)
        or not any(r["generation"] > warm["generation"] and advances(r, end) for r in selected)
        or not arm["save_stalls"]
        or not all(map(positive, arm["save_stalls"]))
    ):
        raise ValueError("missing region or periodic save and later update")
    if (
        arm["exit"] != 0
        or arm["latest"] != arm["terminal"]
        or arm["shadow"] != arm["latest"]
        or arm["latest"] <= end["generation"]
        or not arm["hash_ok"]
        or not arm["replay"]
        or not 0 < arm["restart_s"] <= 1800
        or min(arm["new_submissions"], arm["new_completions"]) <= 0
    ):
        raise ValueError("unverified exit or no new completed work")
    return dict(
        active=end["active"] - warm["active"],
        submitted=end["submitted"] - warm["submitted"],
        save=median(arm["save_stalls"]),
        start=warm,
        end=end,
    )
