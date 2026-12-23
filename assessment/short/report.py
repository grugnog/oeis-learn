"""Frozen, exploratory comparisons. Only aggregate evidence leaves the workstation."""

import json
import re
from statistics import median
from zipfile import ZIP_DEFLATED, ZipFile

from ..sampler_files import atomic_output
from ..trial_records import CONTROL, digest

CAP = 30 << 20
PANELS = ("allocation", "compilation", "cache", "admission")
ENGINES = {"cvc5": "1.4.0", "z3-solver": "5.4.1.0"}


def schedule(
    mode,
    *,
    pages=12_000,
    templates=2048,
    incoming=False,
    compare_solvers=False,
    reuse_reference=False,
):
    if type(compare_solvers) is not bool or (compare_solvers and mode != "combined"):
        raise ValueError("solver comparison requires the combined screen")
    if type(reuse_reference) is not bool or (reuse_reference and mode != "confirm"):
        raise ValueError("previous reference only applies to confirmation")
    if mode in ("latency", "confirm"):
        from . import latency

        return latency.schedule(mode, reuse_reference)
    if mode == "matched":
        from .matched import schedule as paired

        return paired()
    if mode == "solver" and templates > 0:
        panels = ["archive", "requests"] if incoming else ["archive"]
        return dict(
            mode=mode,
            templates=templates,
            incoming=incoming,
            arms=[dict(kind=p, name=p) for p in panels],
        )
    if mode not in ("hip", "combined", "finalist") or type(pages) is not int or pages < 1:
        raise ValueError("invalid study or work count")
    if mode == "finalist":
        arms = [
            dict(
                kind="application",
                name=f"app-1-{key}",
                variant=key,
                block=1,
                pages=pages,
                warmup=max(1, pages // 10),
                manager="rust",
                runtime="pooled",
                solver="z3",
                coverage=True,
                split=split,
                finalist=True,
            )
            for key, split in (("U", None), ("I", [2, 12, 14]))
        ]
        return dict(mode=mode, pages=pages, arms=arms)
    # Reconstruct retired schedules so sealed historical reviews still verify.
    arms = []
    if mode == "hip" or compare_solvers:
        arms.append(dict(name="capture", kind="capture"))
    if compare_solvers:
        arms.append(dict(name="qualification", kind="qualification"))
    if mode == "hip":
        # Balance early/late placement of isolated controls and loaded observations.
        for i, panel in enumerate(PANELS):
            for busy in (bool(i % 2), not i % 2):
                arms.append(
                    dict(
                        name=panel + ("-busy" if busy else "-idle"),
                        kind=panel,
                        pressure=busy,
                    )
                )
    # Preserve the Phase 16 letters so old receipts and schedules still verify.
    variants = {
        "A": ("python", "reference", 12),
        "B": ("rust", "reference", 12),
        "C": ("python", "indexed", 12),
        "D": ("rust", "indexed", 12),
        "E": ("python", "pooled", 12),
        "F": ("rust", "pooled", 12),
        "G": ("python", "reference", 14),
        "H": ("rust", "reference", 14),
        "I": ("rust", "pooled", 14),
        "J": ("rust", "pooled", 12),
    }
    order = "ABEFHI" if mode == "combined" else "ABCDEFGH"
    if compare_solvers:
        # Interleave F/J in both directions. Their only configured difference
        # is the general solver implementation in disposable workers.
        order = "ABEFJHI"
    for block, keys in enumerate(("A", order, order[::-1])):
        for key in keys:
            manager, runtime, checks = variants[key]
            arms.append(
                dict(
                    kind="application",
                    name=f"app-{block}-{key}",
                    variant=key,
                    block=block,
                    pages=pages,
                    warmup=max(1, pages // 10),
                    manager=manager,
                    runtime=runtime,
                    split=[2, 12, checks],
                    **({"coverage": True} if mode == "combined" else {}),
                    **({"solver": "cv100_z3" if key == "J" else "z3"} if compare_solvers else {}),
                )
            )
    plan = dict(mode=mode, pages=pages, arms=arms)
    if compare_solvers:
        plan["compare_solvers"] = True
    return plan


def _rates(m):
    if m["ns"] <= 0 or m["proposals"] <= 0 or any(s["residual"] for s in m["stages"].values()):
        raise ValueError("unbalanced application work")
    return dict(
        submissions_per_s=m["proposals"] * 1e9 / m["ns"],
        pages_per_s=m["pages"] * 1e9 / m["ns"],
        stage_completions_per_s=m["completed"] * 1e9 / m["ns"],
        updates_per_s=m["optimizer_steps"] * 1e9 / m["ns"],
        pending_change=sum(s["closing"] - s["opening"] for s in m["stages"].values()),
        worker_failures=m["worker_failures"],
        replacements=m["replacements"],
    )


def _audit_rates(m):
    c = m["coverage"]
    hits = c["matching"]
    rate = {}
    eligible = hits["checks_submitted"] + hits["capacity_skips"]
    for key, value in (
        ("direct", m["stages"]["admit"]["published"]),
        ("cross", m["stages"]["cross_admit"]["published"]),
        ("hits", hits["exact_hits"]),
        ("eligible", eligible),
        ("checks", hits["checks_submitted"]),
    ):
        rate[key + "_per_s"] = value * 1e9 / m["ns"]
        rate[key + "_per_page"] = value / m["pages"]
    for stage, key in (("admit", "direct"), ("cross_admit", "cross")):
        waits = c["wait_ns"][stage]
        known = waits[0] and not c["unknown_waits"][stage]
        rate[key + "_p95_ns"] = waits[2] if known else None
        if "solver" in m:
            qualified, published = qualification_counts(m, stage)
            rate[key + "_qualified_per_s"] = qualified * 1e9 / m["ns"]
            rate[key + "_qualified_per_page"] = qualified / m["pages"]
            rate[key + "_qualified_share"] = qualified / published if published else None
    rate["checks_per_eligible"] = hits["checks_submitted"] / eligible if eligible else None
    return rate


def qualification_counts(m, stage):
    """This is live audit traffic, separate from the paired assignment cohort."""
    published = m["stages"][stage]["published"]
    n = m["coverage"]["work"][stage].get("eligible", None if published else 0)
    if type(n) is not int or not 0 <= n <= published:
        raise ValueError("invalid live qualification totals")
    return n, published


def validate_pair(capture, metrics=...):
    """Bind the CPU audits to the exact HIP capture, also on offline review."""
    try:
        opening = capture["metrics"]["opening"]
        if (
            not re.fullmatch("[0-9a-f]{64}", opening)
            or not re.fullmatch("[0-9a-f]{64}", capture["signature"])
            or capture["metrics"]["pages"] != 256
        ):
            raise ValueError("invalid qualification capture")
        if metrics is ...:  # A partial review may end just after capture.
            return opening
        from ..solver import qualification

        if metrics["opening"] != opening or metrics["signature"] != capture["signature"]:
            raise ValueError("qualification differs from capture")
        if metrics["engines"] != ENGINES:
            raise ValueError("wrong solver engine versions")
        cpu = metrics.get("solver_cpu")
        if set(metrics) - {"opening", "signature", "engines", "result", "solver_cpu"} or (
            cpu is not None and (type(cpu) is not int or cpu < 0)
        ):
            raise ValueError("unexpected qualification data")
        qualification.validate(metrics["result"], capture)
        return opening
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("missing qualification evidence") from exc


def compare(arms, results):
    blocks = {}
    sustained = any(a.get("matched") for a in arms)
    paired = any(a["kind"] == "qualification" for a in arms)
    opening = None
    if paired and "capture" in results:
        opening = validate_pair(results["capture"], results.get("qualification", ...))
    matched = None
    combined = any(a.get("coverage") for a in arms)
    for arm in arms:
        if arm["kind"] != "application" or arm["name"] not in results:
            continue
        m = results[arm["name"]]
        if m.get("solver") != arm.get("solver"):
            raise ValueError("wrong solver for application")
        if "solver" in arm or "solver_activity" in m:
            validate_activity(m)
        fields = ("pages", "warmup", "manager", "runtime", "split")
        if arm.get("latency"):
            from . import latency

            latency.validate(arm, m)
        if arm.get("finalist"):
            from . import finalist

            if sustained:
                from .matched import validate

                validate(arm, m)
                matched = arm["warmup"]
            finalist.validate(arm, m, matched)
            matched = m["warmup"]
            fields = ("manager", "runtime") if sustained else ("pages", "manager", "runtime")
        if any(m.get(k, None if combined else arm[k]) != arm[k] for k in fields):
            raise ValueError("wrong application work or configuration")
        if combined:
            validate_coverage(m)
            if not re.fullmatch("[0-9a-f]{64}", m.get("opening", "")) or (
                opening is not None and opening != m["opening"]
            ):
                raise ValueError("different application opening")
            opening = m["opening"]
        timed = dict(m, ns=m["active_s"] * 1e9) if sustained else m
        rates = _rates(timed)
        if combined:
            rates.update(_audit_rates(timed))
        if arm.get("latency"):
            rates.update(latency.rates(m))
        blocks[arm["block"], arm["variant"]] = rates
    comparisons = {}
    # Include incremental runtime effects, both manager effects and both allocations.
    contrasts = (
        "BA",
        "CA",
        "DB",
        "DC",
        "EC",
        "FD",
        "FE",
        "GA",
        "HB",
        "HG",
        "EA",
        "FA",
        "DA",
    )
    if combined:
        contrasts = ("BA", "EA", "FA", "HA", "IA", "FE", "FB", "HB", "IF", "IH")
        if paired:
            contrasts += ("JF", "JA")
    if any(arm.get("latency") for arm in arms):
        contrasts = ("SR", "DS", "CD", "CP", "CR")
    if matched is not None:
        contrasts = ("CR",) if sustained else ("UI",)
    for x, y in contrasts:
        pairs = [
            (blocks[i, x], blocks[i, y]) for i in (1, 2, 3) if (i, x) in blocks and (i, y) in blocks
        ]
        if pairs:
            comparisons[f"{x}/{y}"] = {
                **{
                    k + ("_change" if k.endswith("_p95_ns") or "_ns_per_" in k else "_gain"): [
                        a[k] / b[k] - 1 if b[k] and a[k] is not None else None for a, b in pairs
                    ]
                    for k in pairs[0][0]
                    if "_ns_per_" in k
                    or k.endswith(("_per_s", "_per_page", "_per_eligible", "_p95_ns"))
                },
                **{
                    k + "_delta": [
                        a[k] - b[k] if a[k] is not None and b[k] is not None else None
                        for a, b in pairs
                    ]
                    for k in pairs[0][0]
                    if k.endswith("_qualified_share")
                },
                **{
                    k: [a[k] for a, _ in pairs]
                    for k in ("pending_change", "worker_failures", "replacements")
                },
            }
    if sustained and "C/R" in comparisons:
        from .matched import assess

        assess(arms, results, comparisons["C/R"])
    refs = [r["submissions_per_s"] for (_, name), r in blocks.items() if name == "A"]
    if len(refs) > 1:
        comparisons["reference"] = dict(
            submissions_per_s=refs, spread=(max(refs) - min(refs)) / median(refs)
        )
    return comparisons


def _check(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "guest" and isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v):
                continue
            if k in {
                "assignment",
                "structure",
                "ground",
                "prompt",
                "terms",
                "entry",
                "jobs",
                "executable",
                "guest",
                "cases",
                "inputs",
                "state",
                "path",
                "binding",
            }:
                raise ValueError(f"private field {k}")
            _check(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _check(v)
    elif isinstance(value, str) and (value.startswith("/") or "(program " in value):
        raise ValueError("private string in review")


def validate_rows(plan, rows, revision):
    results = {row["name"]: row["metrics"] for row in rows}
    if plan["mode"] in ("matched", "confirm", "latency"):
        for row, arm in zip(rows, plan["arms"]):
            expected = CONTROL if arm["variant"] == "R" else revision
            metrics = row["metrics"]
            if plan.get("reuse_reference") and arm["variant"] == "R":
                h = row.get("historical", {})
                if (
                    set(h) != {"key", "digest", "seal", "observation", "revision"}
                    or any(not re.fullmatch("[0-9a-f]{64}", h[k]) for k in h if k != "revision")
                    or not re.fullmatch("[0-9a-f]{40}", h["revision"])
                    or h["observation"]
                    != digest({k: v for k, v in row.items() if k != "historical"})
                ):
                    raise ValueError("invalid historical reference")
            elif "historical" in row:
                raise ValueError("unexpected historical control")
            if plan["mode"] != "matched" and metrics.get("platform") != rows[0]["metrics"].get(
                "platform"
            ):
                raise ValueError("different workstation platform")
            if metrics.get("build") != expected or (
                arm.get("matched") and metrics["restart"].get("build") != expected
            ):
                raise ValueError("different matched build")
    return compare(plan["arms"], results)


def _review(key, plan, rows, verified, revision):
    _check(rows)
    config = {k: v for k, v in plan.items() if k != "arms"}
    if (
        schedule(**config) != plan
        or not re.fullmatch("[0-9a-f]{64}", key)
        or not re.fullmatch("[0-9a-f]{40}", revision)
        or [r["name"] for r in rows] != [a["name"] for a in plan["arms"][: len(rows)]]
    ):
        raise ValueError("inconsistent comparison schedule")
    return dict(
        key=key,
        revision=revision,
        plan=plan,
        rows=rows,
        verified=verified,
        complete=verified and len(rows) == len(plan["arms"]),
        comparisons=validate_rows(plan, rows, revision),
        decision="exploratory",
    )


def write(path, key, plan, rows, verified, revision):
    result = _review(key, plan, rows, verified, revision)
    result["digest"] = digest(result)
    raw = json.dumps(result, allow_nan=False, sort_keys=True).encode()
    if len(raw) > CAP:
        raise ValueError("aggregate results exceed the review budget")
    with (
        atomic_output(path) as stream,
        ZipFile(stream, "w", compression=ZIP_DEFLATED) as z,
    ):
        z.writestr("measurements.json", raw)
    return result


def read(path):
    with ZipFile(path) as z:
        if z.namelist() != ["measurements.json"] or z.infolist()[0].file_size > CAP:
            raise ValueError("invalid short review")
        value = json.loads(z.read("measurements.json"))
    checksum = value.pop("digest", None)
    if checksum != digest(value) or value != _review(
        value["key"], value["plan"], value["rows"], value["verified"], value["revision"]
    ):
        raise ValueError("invalid short review")
    return dict(value, digest=checksum)


def validate_coverage(metrics):
    """Recompute the opportunity and exit denominators from independent owner counts."""
    try:
        stages = metrics["stages"]
        if (
            metrics["end_ns"] - metrics["start_ns"] != metrics["ns"]
            or metrics["pages"] != metrics["page_ns"][0]
            or metrics["completed"] != sum(v["completed"] for v in stages.values())
            or any(
                v["opening"] + v["entered"] != v["closing"] + v["exited"]
                or v["exited"] != sum(v[k] for k in ("completed", "lost", "timeout", "failed"))
                for v in stages.values()
            )
        ):
            raise ValueError("unbalanced coverage window")
        c = metrics["coverage"]
        hits, blocked, lanes = c["matching"], c["blocked"], c["lanes"]
        cross = metrics["stages"]["cross_admit"]
        counts = (
            hits,
            blocked,
            c["unknown_waits"],
            c["retries"],
            *lanes.values(),
            *c["work"].values(),
        )
        depths = c["cross_depth_ns"]
        if (
            any(type(n) is not int or n < 0 for row in counts for n in row.values())
            or len(depths) != 9
            or any(type(n) is not int or n < 0 for n in depths)
            or sum(depths) != metrics["ns"]
            or type(c["hit_probes"]) is not int
            or not 0 <= c["hit_probes"] <= hits["exact_hits"]
            or hits["exact_hits"]
            != sum(
                hits[k]
                for k in (
                    "checks_submitted",
                    "pending_skips",
                    "fanout_skips",
                    "capacity_skips",
                )
            )
            or blocked["general_only"] + blocked["full"] != hits["capacity_skips"]
            or blocked["reserve_eligible"] > hits["capacity_skips"]
            or set(lanes) != {"general", "reserved"}
            or sum(v.get("submitted", 0) for v in lanes.values()) != hits["checks_submitted"]
            or sum(v.get("completed", 0) for v in lanes.values()) != hits["checks_completed"]
            or sum(v["published"] for v in lanes.values()) != cross["published"]
            or hits["checks_submitted"] > cross["entered"]
            or set(c["retries"]) != {"fast", "solver"}
        ):
            raise ValueError("inconsistent coverage totals")
        for stage in ("admit", "cross_admit"):
            if c["work"][stage].get("published", 0) != stages[stage]["published"]:
                raise ValueError("inconsistent coverage publication count")
            n, *times = c["wait_ns"][stage]
            if (
                type(n) is not int
                or n < 0
                or len(times) != 4
                or (n == 0 and any(times))
                or sorted(times) != times
                or times[0] < 0
                or n + c["unknown_waits"][stage] != metrics["stages"][stage]["exited"]
            ):
                raise ValueError("inconsistent coverage waits")
    except (TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ValueError("missing coverage evidence") from exc


# Historical Phase 19 evidence only.
COUNTS = {"completed", "cvc5_calls", "z3_calls", "fallbacks", "rescued", "cvc5_overruns"}


def validate_activity(metrics):
    """Check solver evidence without importing the learner or either engine."""
    from ..trial_fitting import FIT_OUTCOMES

    if metrics.get("solver", "z3") == "z3":
        if "solver_activity" in metrics:
            raise ValueError("unexpected solver challenger activity")
        return
    try:
        s = metrics["solver_activity"]
        outcomes = s["outcomes"]
        stage = metrics["stages"]["solver"]
        if (
            metrics["solver"] != "cv100_z3"
            or set(s) != COUNTS | {"outcomes"}
            or set(outcomes) - (FIT_OUTCOMES - {"needs_solver"} | {"timeout"})
            or any(
                type(v) is not int or v < 0 for v in [*(s[k] for k in COUNTS), *outcomes.values()]
            )
            or stage["failed"]
            or s["completed"] != stage["completed"]
            or sum(outcomes.values()) != s["completed"]
            or max(s["cvc5_calls"], s["fallbacks"], s["cvc5_overruns"]) > s["completed"]
            or s["z3_calls"] > s["fallbacks"]
            or s["rescued"] > min(s["fallbacks"], outcomes.get("fitted", 0))
        ):
            raise ValueError("inconsistent solver activity")
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("missing solver activity") from exc
