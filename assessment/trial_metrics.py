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
        for record in (left, right):
            if (
                set(record.get("pending_by_stage", {}))
                != {"fast", "solver", "visible", "admit", "cross_admit", "stateful"}
                or "profile_flow" not in record
            ):
                raise ValueError("missing stage counters")
        for field in ("profile_flow", "tested_signatures"):
            if any(
                k not in right.get(field, {}) or right[field][k] < v
                for k, v in left.get(field, {}).items()
            ):
                raise ValueError("missing or reset flow counter")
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
    sensitivity = None
    if timeline:
        starts, ends = (r["coordinator_timing"]["full_gc"]["collections"] for r in (a, b))
        totals["counters"] = {"gc_generation_2_collections": ends - starts}
        sensitivity = between_pauses(totals, timeline)
    from scripts.profile_report import delays, delta

    exposure = {}
    for key in ("first_by_source", "first_by_band", "first_by_route"):
        exposure[key] = {
            k: dict(
                count=v,
                per_hour=v * 3600 / totals["active_seconds"] if totals["active_seconds"] else None,
                per_million=v * 1e6 / totals["proposals"] if totals["proposals"] else None,
            )
            for k, v in totals["events"][key].items()
        }
    counts = {
        k: b[k] - a[k] if k in a and k in b else None
        for k in (
            "solver_capacity_skips",
            "solver_capacity_recoveries",
            "proposal_deferrals",
            "worker_failures",
        )
    }

    def counters(row):
        return row.get("coordinator_timing", {}).get("counters", {})

    diagnostics = delta(counters(a), counters(b))
    latency = (
        delays(a["worker_handoffs"], b["worker_handoffs"])
        if all("worker_handoffs" in r for r in rows)
        else None
    )
    return dict(
        totals,
        work=work,
        inherited=a["pending_by_stage"],
        exposure=exposure,
        between_pauses=sensitivity,
        between_pauses_reason=None if sensitivity else "missing or incomplete pause intervals",
        counters=counts,
        training=delta(a["training_metrics"], b["training_metrics"]),
        diagnostics=diagnostics,
        retries={k: v for k, v in diagnostics.items() if "subset_retry" in k},
        delay=latency,
        coverage=delta(a.get("tested_signatures", {}), b.get("tested_signatures", {})),
        variety=sorted(k for k, v in work["submitted"].items() if v),
        unavailable=[
            k
            for k, v in {**counts, "handoff delays": latency, "unique program variety": None}.items()
            if v is None
        ],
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


def qualify(arm, epoch, boundary, *, gate):
    """Use only live summary reports, with coordinates fixed before either arm."""
    rows = [r for r in arm["rows"] if r["phase"] == "live" and r["timing"] == "summary"]
    if not rows:
        raise ValueError("missing live reports")
    start = rows[0]
    counters = ("submitted", "updates", "tokens", "release")

    def advances(a, b):
        return all(b[k] > a[k] for k in counters)

    for r in rows:
        if (
            r["settings"] != gate["settings"]
            or r["split"] != gate["split"]
            or type(r["pending"]) is not int
            or not 0 <= r["pending"] <= gate["capacity"]
            or r["pending"] != sum(r["report"]["pending_by_stage"].values())
            or any(not isfinite(r[k]) or r[k] < 0 for k in (*counters, "active", "generation", "usable"))
        ):
            raise ValueError("allocation, settings or backlog")
    for a, b in zip(rows, rows[1:]):
        if (
            any(a[k] > b[k] for k in (*counters, "active", "generation", "epoch"))
            or a["epoch"] == b["epoch"]
            and a["usable"] > b["usable"]
        ):
            raise ValueError("counter reset")
    settled = next((i for i, r in enumerate(rows) if r["settled"] and advances(start, r)), None)
    if settled is None or not all(r["settled"] for r in rows[settled:]):
        raise ValueError("missing settlement")
    base = rows[settled]
    first = next(
        (
            i
            for i, r in enumerate(rows)
            if r["active"] - base["active"] >= 300
            and advances(base, r)
            and r["epoch"] == epoch
            and r["usable"] >= boundary
        ),
        None,
    )
    if first is None:
        raise ValueError("missed alignment")
    warm = rows[first]
    if warm["usable"] > boundary + gate["tolerance"] or any(
        abs(warm[k] - gate[k]) > gate[k + "_tolerance"] for k in ("release", "submitted")
    ):
        raise ValueError("release or submission outside alignment")
    last = next((i for i, r in enumerate(rows) if r["active"] - warm["active"] >= 3900), None)
    if last is None:
        raise ValueError("short window")
    selected = rows[first : last + 1]
    end = selected[-1]
    if (
        not all(
            any(r["epoch"] == epoch and lo <= r["usable"] < hi for r in selected)
            for lo, hi in gate["regions"]
        )
        or len(gate["regions"]) < 2
        or end["pending"] > warm["pending"] + gate["backlog_slack"]
    ):
        raise ValueError("missing coverage or growing backlog")
    saves = [r for a, r in zip(selected, selected[1:]) if r["generation"] > a["generation"]]
    if (
        not saves
        or any(r["trigger"] != "periodic" or not positive(r["stall"]) for r in saves)
        or not advances(saves[-1], end)
        or [r["stall"] for r in saves] != arm["save_stalls"]
    ):
        raise ValueError("missing routine save and later progress")
    reports = [r["report"] for r in selected]
    evidence = window(reports, arm.get("timeline", ()))
    for r, report in zip(selected, reports):
        if (
            report["discovery_clock"]["active_seconds"] != r["active"]
            or report["save_generation"] != r["generation"]
            or report["training_metrics"]["optimizer_steps"] != r["updates"]
            or report["decoded_tokens"] != r["tokens"]
            or sum(v["submitted"] for v in report["proposal_sources"].values()) != r["submitted"]
            or report["training_metrics"]["released_pages"] != r["release"]
            or [report[k + "_workers"] for k in ("fast", "solver", "check")] != r["split"]
        ):
            raise ValueError("unreconciled live report")
    if abs(evidence["save_stalls"] - sum(arm["save_stalls"])) > 1e-6:
        raise ValueError("unreconciled routine saves")
    if (
        arm["exit"] != 0
        or arm["latest"] != arm["terminal"]
        or arm["shadow"] != arm["latest"]
        or arm["latest"] <= end["generation"]
        or not arm["hash_ok"]
        or not arm["replay"]
        or not positive(arm["restart_s"])
        or min(arm["new_submissions"], arm["new_completions"]) <= 0
    ):
        raise ValueError("unverified exit or no new completed work")
    return dict(
        active=evidence["active_seconds"],
        submitted=evidence["proposals"],
        save=median(arm["save_stalls"]),
        restart_s=arm["restart_s"],
        start=warm,
        end=end,
        evidence=evidence,
    )


PARITY = (
    "features",
    "padding",
    "masks",
    "logits",
    "targets",
    "weights",
    "order",
    "loss",
    "gradients",
    "moments",
    "parameters",
    "draws",
    "restore",
    "portable",
)


def charged(costs):
    """Only for disjoint costs. Concurrent work needs an observed enclosing clock."""
    if set(costs) != {"use", "copy", "maintenance"} or not all(
        isfinite(n) and n >= 0 for n in costs.values()
    ):
        raise ValueError("incomplete cost attribution")
    return sum(costs.values())


FRAMES = (
    "request_frames",
    "reply_frames",
    "request_bytes",
    "reply_bytes",
    "worker_cpu_ns",
    "request_send_ns",
    "notify_ns",
    "notified",
    "coalesced",
)


def tail_gaps(coverage, plan):
    minimum = plan["minimum_tail"]
    mixed = coverage["mixed"]
    gaps = {
        "B": [f"mixed.{stage}.refill" for stage, n in sorted(mixed.items()) if n < minimum],
        "K": [f"mixed.{s}.arrival" for s in ("admit", "cross_admit") if mixed[s] < minimum],
    }
    for load in plan["audit_loads"]:
        for stage in ("admit", "cross_admit"):
            if min(coverage["suffix"][stage], plan["audit_count"]) < minimum:
                gaps["K"].append(f"{load}.{stage}.arrival")
                gaps["B"].append(f"{load}.{stage}.refill")
    return gaps
