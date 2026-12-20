"""Fail-closed paired reductions. No trainer or accelerator imports."""

from math import isclose, isfinite
from statistics import median

from scripts.profile_report import distribution, work_balance


def positive(x):
    return type(x) in (int, float) and isfinite(x) and x > 0


def clears(gain, threshold):
    # Normalizing work and chaining ratios can round an exact tie upwards.
    return gain > threshold and not isclose(gain, threshold, rel_tol=1e-12)


def gain_status(gain, spread):
    if not clears(gain, 0.03):
        return "rejected"
    return "supported" if clears(gain, spread) else "inconclusive"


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
    status = gain_status(gain, spread)
    if any(row.get("guard") is False for row in rows):
        status = "rejected"
    return dict(result, status=status, gain=gain, gains=gains, spread=spread)


def combined_cost(base, extension):
    """Compose matched cost ratios at equal work, keeping both actual controls.

    No fabricated pair or direct head-to-head claim. Drift between repeated
    measurements of the common build counts against the derived estimate.
    """
    if "gain" not in base or "gain" not in extension or len(base["pairs"]) != len(extension["pairs"]):
        return dict(status="inconclusive")
    gains, shared = [], []
    for first, second in zip(base["pairs"], extension["pairs"]):
        if (
            first["work"] != second["work"]
            or first["order"] != second["order"]
            or first["unit"] != "cost"
            or second["unit"] != "cost"
            or not first["guard"]
            or not second["guard"]
        ):
            return dict(status="inconclusive")
        shared.extend((first["candidate"], second["reference"]))
        gains.append(
            1 - first["candidate"] / first["reference"] * second["candidate"] / second["reference"]
        )
    spread = max(base["spread"], extension["spread"], (max(shared) - min(shared)) / median(shared))
    gain = median(gains)
    status = gain_status(gain, spread)
    return dict(status=status, gain=gain, gains=gains, spread=spread, method="matched cost ratios")


def choose(combo, simpler):
    """Only keep a prerequisite if its combination beats the best simpler path."""
    if combo["status"] != "supported" or "gain" not in simpler:
        return False
    threshold = max(0, simpler["gain"]) + max(combo["spread"], simpler["spread"])
    return clears(combo["gain"], threshold)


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


_STAGES = {"fast", "solver", "visible", "admit", "cross_admit", "stateful"}


def _count(value):
    return type(value) is int and value >= 0


def _stage_snapshot(row):
    """Workers.submit records restored jobs too. Idle routes have sparse flow keys."""
    try:
        pending, queued = row["pending_by_stage"], row["queued_by_stage"]
        flow, counters = row["profile_flow"], row["coordinator_timing"]["counters"]
        sources = {s: v["submitted"] for s, v in row["proposal_sources"].items()}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("missing live stage counters") from exc
    cumulative = (flow, counters, sources, row.get("tested_signatures", {}))
    if (
        any(
            not isinstance(values, dict) or not all(map(_count, values.values()))
            for values in (pending, queued, *cumulative)
        )
        or pending.keys() != _STAGES
        or queued.keys() != _STAGES
        or not _count(row.get("worker_failures"))
    ):
        raise ValueError("invalid stage counters")
    for name in _STAGES:
        # An assignment removes queued jobs while keeping them pending.
        # A requeue reverses the assignment without a new arrival or exit.
        entered = flow.get(name + ".entered", 0)
        origins = sum(
            n for k, n in flow.items() if k.startswith(f"origin.{name}.") and k.count(".") == 2
        )
        if (
            entered != origins
            or queued[name] > pending[name]
            or entered - flow.get(name + ".exited", 0) != pending[name]
            or entered + flow.get(name + ".requeued", 0) - flow.get(name + ".attempts", 0)
            != queued[name]
        ):
            raise ValueError(f"unreconciled {name} traffic")
    return cumulative


def _stage_interval(left, right, totals):
    from scripts.profile_report import delta

    stages = work_balance(left, right)["stages"]
    counters = delta(left["coordinator_timing"]["counters"], right["coordinator_timing"]["counters"])
    failures = {}
    for name, stage in stages.items():
        failures[name] = sum(stage[k] for k in ("failed", "timeout", "lost"))
        if stage["residual"] or stage["exited"] != stage["completed"] + failures[name]:
            raise ValueError(f"unreconciled {name} exits")

    # A new proposal starts at fast. A subset retry is another entry in
    # the same stage, while an untouched sibling only adds an assignment.
    submitted = sum(v for k, v in counters.items() if k.startswith("submitted."))
    fast, solver = stages["fast"], stages["solver"]
    retry = counters.get("proposal.subset_retry.fast", 0)
    solver_retry = counters.get("proposal.subset_retry.solver", 0)
    forwarded = solver["entered"] - solver_retry
    available = fast["completed"] - retry - forwarded
    visible = stages["visible"]
    cross = stages["cross_admit"]["entered"] - counters.get("recipient.checks_submitted", 0)
    if (
        submitted != totals["proposals"]
        or fast["entered"] != submitted + retry
        or min(forwarded, available) < 0
        or solver_retry > solver["completed"]
        or visible["entered"] > available + solver["completed"] - solver_retry
        or stages["admit"]["entered"] > visible["completed"] + failures["admit"]
        or not 0 <= cross <= failures["cross_admit"]
        or sum(failures.values()) != totals["worker_failures"]
    ):
        raise ValueError("unreconciled submissions, retries or stage transitions")


def window(rows, timeline=()):
    from oeis_learn.discovery_windows import benchmark_window, occupancy_window
    from scripts.profile_review import between_pauses

    if len(rows) < 2:
        raise ValueError("missing work endpoints")
    previous = _stage_snapshot(rows[0])
    for left, right in zip(rows, rows[1:]):
        current = _stage_snapshot(right)
        if any(b.get(k, -1) < v for a, b in zip(previous, current) for k, v in a.items()):
            raise ValueError("missing or reset flow counter")
        _stage_interval(left, right, benchmark_window(left, right))
        previous = current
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


def _live_coordinates(row, gate):
    """Compare the collector's coordinates to Run.report, including during warm-up."""
    from .sampler_validation import WORKLOAD_SETTINGS

    live = row["report"]
    pos, timing = live["profile_position"], live["coordinator_timing"]
    clock, training = live["discovery_clock"], live["training_metrics"]
    observed = dict(
        epoch=pos["catalog_pass"],
        usable=pos["usable"],
        submitted=pos["submitted"],
        generation=live["save_generation"],
        updates=training["optimizer_steps"],
        release=training["released_pages"],
        tokens=live["decoded_tokens"],
        pending=sum(live["pending_by_stage"].values()),
    )
    if (
        any(not _count(v) or not _count(row[k]) or row[k] != v for k, v in observed.items())
        or row["pending"] > gate["capacity"]
        or sum(v["submitted"] for v in live["proposal_sources"].values()) != row["submitted"]
        or not _count(pos["released_pages"])
        or pos["released_pages"] != timing["pages"]
        or timing["pages"] > row["release"]
        or row["active"] != clock["active_seconds"]
        or any(
            type(v) not in (int, float) or not isfinite(v) or v < 0
            for v in (row["active"], row["stall"], clock["save_stalls"])
        )
        or not 0 < timing["session_start_ns"] <= timing["monotonic_ns"]
        or "shutdown_timing" in live
        or "worker_handoffs" in live
    ):
        raise ValueError("unreconciled live report")

    period = live["settings_history"][-1]
    settings = period["settings"]
    split = [live[k + "_workers"] for k in ("fast", "solver", "check")]
    fields = (*WORKLOAD_SETTINGS, "independent_draw_rate", "discovery_policy")
    if (
        not 0 < period["from_generation"] <= row["generation"] + 1
        or settings != gate["settings"]
        or row["settings"] != settings
        or any(live[k] != settings[k] for k in fields)
        or split != gate["split"]
        or split != row["split"]
        or bool(settings.get("auto_workers")) != ("worker_scaling" in live)
    ):
        raise ValueError("unreconciled allocation or effective settings")
    scaling = live.get("worker_scaling")
    if "worker_scaling" not in live:
        if row["settled"] is not True:
            raise ValueError("unsettled fixed allocation")
    elif (
        not isinstance(scaling, dict)
        or scaling["split"] != split
        or scaling["settled"] is not row["settled"]
        or scaling["settled"] is not (scaling["reason"] is not None)
        or scaling["error"] is not None
    ):
        raise ValueError("unreconciled worker settlement")
    # Timing pages restart at invocation. Training counters include prior
    # generations, so their offset must remain constant throughout this arm.
    return timing["session_start_ns"], row["release"] - timing["pages"]


def _live_interval(a, b):
    from oeis_learn.discovery_windows import benchmark_window

    totals = benchmark_window(a["report"], b["report"])
    left, right = (r["report"]["coordinator_timing"] for r in (a, b))
    if (
        left["monotonic_ns"] >= right["monotonic_ns"]
        or b["release"] < a["release"]
        or (b["epoch"], b["usable"]) < (a["epoch"], a["usable"])
        or (a["settled"] and not b["settled"])
    ):
        raise ValueError("counter reset")

    # Publications persist in a rolling history. Only this interval's new
    # generation may carry a stall, and the timed checkpoint encloses it.
    new = [p for p in right["publications"] if p["generation"] > a["generation"]]
    stall = totals["save_stalls"]
    if b["generation"] == a["generation"]:
        if new or stall or b["stall"] or b["trigger"] is not None:
            raise ValueError("save outside its generation interval")
        return
    if (
        b["generation"] != a["generation"] + 1
        or len(new) != 1
        or new[0]["generation"] != b["generation"]
        or new[0]["outcome"] != "complete"
        or new[0]["trigger"] != "periodic"
        or b["trigger"] != "periodic"
        or not 0 < stall <= totals["active_seconds"] + 1e-6
        or not positive(b["stall"])
        or abs(b["stall"] - stall) > 1e-6
        or not left["monotonic_ns"] <= new[0]["start_ns"] < new[0]["end_ns"] <= right["monotonic_ns"]
        or stall > (new[0]["end_ns"] - new[0]["start_ns"]) / 1e9 + 1e-6
    ):
        raise ValueError("unreconciled periodic publication")


def qualify(arm, epoch, boundary, *, gate):
    """Use only live summary reports, with coordinates fixed before either arm."""
    rows = [r for r in arm["rows"] if r["phase"] == "live" and r["timing"] == "summary"]
    if not rows:
        raise ValueError("missing live reports")
    start = rows[0]
    counters = ("submitted", "updates", "tokens", "release")

    def advances(a, b):
        return all(b[k] > a[k] for k in counters)

    try:
        if len({_live_coordinates(r, gate) for r in rows}) != 1:
            raise ValueError("changed session or release offset")
        for a, b in zip(rows, rows[1:]):
            _live_interval(a, b)
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ValueError("incomplete live report") from exc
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
    if not saves or not advances(saves[-1], end) or [r["stall"] for r in saves] != arm["save_stalls"]:
        raise ValueError("missing routine save and later progress")
    reports = [r["report"] for r in selected]
    evidence = window(reports, arm.get("timeline", ()))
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
