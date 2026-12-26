"""Order-balanced storage comparisons. Scalar checks alone cannot approve a build."""

import argparse
import json
import math
from pathlib import Path
import random
from statistics import fmean, median

DRAWS = 10_000
SEED = 10
MIN_TAIL_SAMPLES = 100
RATES = {"checks_hour", "steps_hour", "late_checks_hour", "late_steps_hour"}
TAILS = {"save", "restore", "point_cold", "point_warm", "donor_cold", "donor_warm"}
COSTS = {"wall": 1.03, "cpu": 1.05, "cpu_per_attempt": 1.05, "import": 1.00,
         "inclusive_cpu": 1.05, "inclusive_cpu_per_attempt": 1.05,
         **dict.fromkeys(TAILS, 1.05)}


def held(reason):
    return dict(decision="inconclusive", reason=reason)


def _quantile(values, q):
    return sorted(values)[math.ceil(q*len(values))-1]


def _tail(pairs):
    def p95(arm):
        return _quantile([v for pair in pairs for v in pair[arm]], .95)
    return p95(1)/p95(0)


def _scalar(groups, rng):
    logs = [[math.log(y/x) for x, y in group] for group in groups]
    point = math.exp(fmean(map(fmean, logs)))
    orders = [math.exp(median(group)) for group in logs]
    draws = []
    for _ in range(DRAWS):
        means = [sum(rng.choices(group, k=len(group)))/len(group) for group in logs]
        draws.append(math.exp((means[0]+means[1])/2))
    return point, orders, draws


def _bounds(groups, tail):
    rng = random.Random(SEED)
    if not tail:
        return _scalar(groups, rng)
    draws = []
    for _ in range(DRAWS):
        chosen = [block for group in groups for block in rng.choices(group, k=len(group))]
        draws.append(_tail(chosen))
    return _tail(groups[0]+groups[1]), [_tail(group) for group in groups], draws


def _classify(metric, lower, upper, orders, calibration):
    rate = metric in RATES
    if calibration:
        factor = 1/.97 if rate else 1.03 if metric in ("wall", "import") else 1.05
        if min(lower, *orders) >= 1/factor and max(upper, *orders) <= factor:
            return "within margin"
        return "inconclusive"
    if rate:
        if min(lower, *orders) >= .97:
            return "improved" if min(lower, *orders) > 1 else "within margin"
        if max(upper, *orders) < .97:
            return "regression"
    else:
        if max(upper, *orders) <= COSTS[metric]:
            return "improved" if max(upper, *orders) < 1 else "within margin"
        if min(lower, *orders) > COSTS[metric]:
            return "regression"
    return "inconclusive"


def paired(rows, metric, *, calibration=False, count=12):
    """Estimate one preselected metric in one stratum after work reconciliation."""
    if metric not in COSTS and metric not in RATES:
        raise ValueError("unknown storage metric")
    if count not in (12, 24, 48) and not (calibration and count == 6):
        raise ValueError("invalid preselected count")
    expected = 6 if calibration else count
    tail = metric in TAILS
    groups = [[], []]
    pairs, builds = {}, {}
    sample_count = None
    zero = False
    try:
        if len({r["stratum"] for r in rows}) != 1:
            return held("mixed or absent strata")
        for row in rows:
            i, arm, pos = row["pair"], row["arm"], row["position"]
            if (any(type(x) is not int for x in (i, arm, pos)) or i not in range(expected)
                    or arm not in (0, 1) or pos != (arm ^ (i % 2))):
                return held("invalid pair or execution order")
            if not row["stratum"] or not row["build"] or builds.setdefault(arm, row["build"]) != row["build"]:
                return held("changed build")
            pair = pairs.setdefault(i, {})
            if arm in pair:
                return held("duplicate arm")
            pair[arm] = row["value"]
        if len(pairs) != expected or any(len(pair) != 2 for pair in pairs.values()):
            return held("missing pair or arm")
        if calibration and builds[0] != builds[1]:
            return held("calibration needs the same build")
        for i in range(expected):
            x, y = pairs[i][0], pairs[i][1]
            if tail:
                if not isinstance(x, list) or not isinstance(y, list) or not x or len(x) != len(y):
                    return held("incomplete paired operation samples")
                if sample_count is not None and len(x) != sample_count:
                    return held("unbalanced block lengths")
                sample_count = len(x)
                values = x+y
            else:
                values = [x, y]
            if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values):
                return held("invalid numeric sample")
            if metric in RATES:
                if x == 0:
                    return held("zero reference rate")
                zero |= y == 0
            elif min(values) == 0:
                return held("zero duration")
            groups[i % 2].append((x, y))
        if zero:
            return dict(decision="inconclusive" if calibration else "regression",
                        reason="zero candidate completions against positive reference demand")
        samples = expected*(sample_count or 1)
        if tail and samples < MIN_TAIL_SAMPLES:
            return dict(held(f"need at least {MIN_TAIL_SAMPLES} matched observations per arm"),
                        metric=metric, calibration=calibration, pairs=expected,
                        samples_per_arm=samples, required_samples_per_arm=MIN_TAIL_SAMPLES)
        point, orders, draws = _bounds(groups, tail)
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError) as exc:
        return held(f"invalid paired samples {exc}")
    lower, upper = _quantile(draws, .05), _quantile(draws, .95)
    decision = _classify(metric, lower, upper, orders, calibration)
    def absolute(arm):
        values = [pair[arm] for group in groups for pair in group]
        return _quantile([v for block in values for v in block], .95) if tail else median(values)
    return dict(decision=decision, metric=metric, direction="higher" if metric in RATES else "lower",
                reference=absolute(0), observed=absolute(1),
                pairs=expected, samples_per_arm=samples, ratio=point, orders=orders, lower=lower, upper=upper,
                seed=SEED, draws=DRAWS, calibration=calibration)


def _metrics(spec, blocks):
    """One arm of one pair. Pool operations only within a preselected replay block."""
    whole_cpu = sum(row["cpu"] for row in blocks)
    wall = sum(row["wall"] for row in blocks)
    if spec["duration"] is not None:
        rates = {}
        for prefix, offset in (("", 0), ("late_", 2)):
            parts = [p for row in blocks for p in row["thirds"][offset:]]
            for name in ("steps", "checks"):
                rates[prefix+name+"_hour"] = sum(p[name] for p in parts)*3600/sum(p["seconds"] for p in parts)
        return rates
    result = dict(wall=wall, cpu=1000*whole_cpu/sum(row["resolved"] for row in blocks),
                  cpu_per_attempt=1000*whole_cpu/sum(len(row["offered_ids"]) for row in blocks),
                  save=[t for row in blocks for t in row["saves"][:-1]], restore=[row["restore"] for row in blocks])
    if "waves" in spec:
        charged = sum(row["coordination"]["charged_cpu_ns"] for row in blocks) / 1e9
        result["inclusive_cpu"] = 1000*charged/sum(row["resolved"] for row in blocks)
        result["inclusive_cpu_per_attempt"] = 1000*charged/sum(len(row["offered_ids"]) for row in blocks)
    if spec["reads"]:
        result.update(_read_metrics(blocks))
    return result


def _read_metrics(blocks):
    result = {}
    for operation in ("point", "donor"):
        samples = [r["reads"][operation] for r in blocks]
        result[operation+"_cold"] = [r["cold"] for r in samples]
        result[operation+"_warm"] = [value for r in samples for value in r["warm"]]
    return result


def _valid_thirds(row):
    """Reconcile work before comparing rates, even when both arms share a bad trace."""
    parts, duration = row["thirds"], row["duration"]
    if len(parts) != 3 or any(type(p["seconds"]) not in (int, float)
                              or not math.isfinite(p["seconds"]) or p["seconds"] <= 0 for p in parts):
        return False
    if duration is None:
        if not math.isclose(sum(p["seconds"] for p in parts), row["wall"]):
            return False
    elif any(not math.isclose(p["seconds"], duration/3) for p in parts):
        return False
    for key, total in (("steps", row["steps"]), ("checks", row["resolved"])):
        counts = [p[key] for p in parts]
        if any(type(v) is not int or v < 0 for v in [total, *counts]):
            return False
        # A timed cutoff can leave work for the drain. Fixed work includes it all.
        if sum(counts) > total or (duration is None and sum(counts) != total):
            return False
    return True


def _valid_flow(row, waves):
    """Reconstruct the cutoff independently from raw receipts in offer order."""
    flow, duration = row["flow"], row["duration"]
    if (len(flow) != waves or [item[0] for item in flow] != row["offered_ids"]
            or len(set(row["offered_ids"])) != waves):
        return False
    prior = None
    for i, (_, due, entered, completed) in enumerate(flow):
        if (due != (i * .125 if row["mode"] == "paced" else 0.)
                or not due <= entered < completed <= row["wall"]
                or (prior and prior != (entered, completed) and entered < prior[1])):
            return False
        prior = entered, completed
    for key, total in (("steps", "steps"), ("checks", "resolved")):
        left = row["drain_"+key]
        if type(left) is not int or left < 0 or sum(p[key] for p in row["thirds"]) + left != row[total]:
            return False
    if "routine_windows" in row:
        windows = row["routine_windows"]
        if len(windows) != 2 or len(row["saves"]) != 3:
            return False
        for i, (start, end) in enumerate(windows):
            cut = (i+1)*waves//3
            if (not flow[cut-1][3] <= start < end <= flow[cut][2]
                    or not math.isclose(end-start, row["saves"][i], rel_tol=0, abs_tol=1e-9)):
                return False
    if duration is None:
        return row["cutoff"] is None and 0 <= row["drain"] <= row["wall"]
    due, entered, completed = (sum(item[i] < duration for item in flow) for i in (1, 2, 3))
    return (completed < waves and not row["demand_exhausted"] and 0 < entered <= due
            and math.isclose(duration + row["drain"], row["wall"])
            and row["cutoff"] == dict(due=due, entered=entered, completed=completed,
                                       owned=entered-completed, waiting=due-entered, future=waves-due))


def _reader_error(row, reference, extra):
    resolution = row["clock_resolution"]
    if row["extra"] != extra or not math.isfinite(resolution) or resolution <= 0:
        return held("wrong read workload or clock")
    if not row["start"] or row["start"] != reference["start"]:
        return held("changed starting cut")
    for kind in ("point", "donor"):
        read = row["reads"][kind]
        if (read["fanout"] != 64 + extra or len(read["warm"]) != 8 or not read["keys"] or not read["result"]
                or any(type(t) is not int or t * .05 <= 1e9 * resolution
                       for t in [read["cold"], read["restore"], *read["warm"]])
                or read["restore"] >= read["cold"]):
            return held("incomplete read block")
        for key in ("result", "keys"):
            if read[key] != reference["reads"][kind][key]:
                return dict(decision="regression", reason=f"different {kind} read {key}")
    if row["reads"]["point"]["keys"] != row["reads"]["donor"]["keys"]:
        return held("different requested page")


def reduce_stratum(rows, spec, *, count, repeat, calibration):
    from scripts.profile_report import storage_mismatches
    observations = {}
    try:
        if len(rows) != (6 if calibration else count)*2*repeat:
            return held("incomplete matrix or missing matched blocks")
        starts = set()
        for index, row in enumerate(rows):
            pair, rest = divmod(index, 2*repeat)
            position, block = divmod(rest, repeat)
            if (row["pair"], row["position"], row["block"], row["arm"]) != (
                    pair, position, block, position ^ (pair % 2)):
                return held("missing, duplicated or out-of-order block")
            if "extra" in spec:
                error = _reader_error(row, rows[0], spec["extra"])
                if error:
                    return error
            else:
                if (row["duration"] != spec["duration"] or row["mode"] != spec["mode"]
                        or row.get("depth", 0) != spec.get("depth", 0)):
                    return held("wrong workload")
                starts.add((row["start"], row["schedule"], row["device"]))
                if len(starts) != 1:
                    return held("changed starting cut, trace or device")
                resolution = row["clock_resolution"]
                if not math.isfinite(resolution) or resolution <= 0:
                    return held("missing monotonic resolution")
                readings = row["saves"] + [row["restore"]]
                if spec["reads"]:
                    for kind in ("point", "donor"):
                        read = row["reads"][kind]
                        if not read["keys"] or not read["result"] or len(read["warm"]) != 8:
                            return held("incomplete read block")
                        readings.extend(t / 1e9 for t in [read["cold"], *read["warm"]])
                if any(t*0.05 <= resolution for t in readings):
                    return held("clock cannot resolve the 5% tail margin")
                if row["final_steps"] < 1:
                    return held("no applied update after routine save")
                if not _valid_thirds(row):
                    return held("invalid time or work thirds")
                if "waves" in spec:
                    if (not _valid_flow(row, spec["waves"]) or len(row["saves"]) != 3
                            or "independent_cpu" not in row or "coordination" not in row
                            or row["retained_saves"] < int(bool(spec["depth"]))):
                        return held("incomplete sustained demand, CPU, history or drain")
                    if spec["depth"] != "stopped" and (
                            row["start_counts"]["new_verdicts"] != spec["depth"]*128
                            or row["resolved"] != spec["waves"]*16):
                        return held("incorrect age or incomplete suffix")
                if position:
                    a, b = rows[index-repeat], row
                    errors = storage_mismatches(a, b)
                    if errors:
                        failure = any(token in reason for token in ("replay", "verdicts", "membership", "release",
                                      "offered_ids", "undrained", "missing durable") for reason in errors)
                        return dict(decision="regression" if failure else "inconclusive", reason=", ".join(errors))
                    if ("waves" in spec and spec["mode"] == "paced"
                            and any(a[k] != b[k] for k in ("learning", "rng", "roots"))):
                        return dict(decision="regression", reason="deterministic learning or delivery changed")
                    if spec["reads"]:
                        for op in ("point", "donor"):
                            for key in ("result", "keys"):
                                if a["reads"][op][key] != b["reads"][op][key]:
                                    return dict(decision="regression", reason=f"different {op} read {key}")
            if block == repeat-1:
                group = rows[index-repeat+1:index+1]
                values = _read_metrics(group) if "extra" in spec else _metrics(spec, group)
                for metric, value in values.items():
                    observations.setdefault(metric, []).append(dict(
                        pair=pair, arm=row["arm"], position=position, stratum=row["stratum"],
                        value=value, build=row["build"]))
        metrics = {k: paired(v, k, count=count, calibration=calibration) for k, v in observations.items()}
        return {"pass": bool(metrics) and all(v["decision"] in {"within margin", "improved"}
                                              for v in metrics.values()), "metrics": metrics}
    except (KeyError, ValueError, IndexError, TypeError, ZeroDivisionError) as exc:
        return held(f"incomplete observation {exc}")


def assess_rates(directory, design):
    """A rate-only A/A result can never authorize a candidate comparison."""
    from scripts.profile_storage import throughput_result, workloads
    report = dict(diagnostic=True, rates_stable=False)
    try:
        cases = workloads(design["seconds"], design["waves"], stopped=False, burst_waves=design["burst_waves"])
        timed = {name: spec for name, spec in cases.items() if spec.get("duration")}
        if (design["version"] != 3 or design["purpose"] != "reference rates" or design["strata"] != timed
                or not 6 <= design["waves"] <= 8192 or not math.isfinite(design["seconds"])
                or design["seconds"] <= 0 or design["pairs"] != 6 or design["repeat"] != 1
                or design["stopped"] or design["draws"] != DRAWS or len(design["arms"]) != 2
                or design["arms"][0] != design["arms"][1]):
            return dict(report, reason="incomplete reference rate design")
        probe = directory / "preflight"
        if json.loads((probe / "design.json").read_text()) != dict(design, purpose="duration diagnostic", pairs=0):
            return dict(report, reason="changed preflight")
        rows = [json.loads(line) for line in (probe / "raw.jsonl").read_text().splitlines()]
        if [r["stratum"] for r in rows] != list(timed):
            return dict(report, reason="missing or out-of-order preflight")
        diagnostics = []
        for row in rows:
            spec = timed[row["stratum"]]
            if ("routine_windows" not in row or row["revision"] != design["arms"][0]["revision"]
                    or row["device"] != design["device"]
                    or row["accelerator"] != design["accelerator"] or row["held_out"]
                    or any(row[key] != spec[key] for key in ("duration", "mode", "depth"))):
                return dict(report, reason="unmatched preflight")
            diagnostics.append(throughput_result(row, spec["waves"]))
        report["preflight"] = diagnostics
        if any(r["issues"] for r in diagnostics):
            return dict(report, reason="incomplete preflight")
        verdict = _assess_rows(directory, design, calibration=True)
    except (KeyError, IndexError, OSError, TypeError, ValueError, ZeroDivisionError) as exc:
        return dict(report, reason=f"incomplete reference rates {exc}")
    report["rates_stable"] = verdict.pop("pass")
    return dict(report, **verdict)


def assess_matrix(directory, design, *, calibration):
    from scripts.profile_storage import workloads
    try:
        if (design.get("version") != 3 or design["strata"] != workloads(
                design["seconds"], design["waves"], stopped=bool(design["stopped"]),
                burst_waves=design.get("burst_waves"))):
            return {"pass": False, "reason": "obsolete or incomplete workload strata"}
        if (not 6 <= design["waves"] <= 8192 or not math.isfinite(design["seconds"])
                or design["seconds"] <= 0 or design["pairs"] not in (12, 24, 48)
                or len(design["arms"]) != 2 or design["draws"] != DRAWS or design["repeat"] < 1):
            return {"pass": False, "reason": "invalid workload design"}
    except (KeyError, TypeError, ValueError):
        return {"pass": False, "reason": "incomplete workload strata or settings"}
    return _assess_rows(directory, design, calibration=calibration)


def _assess_rows(directory, design, *, calibration):
    from scripts.profile_storage import fingerprint
    grouped = {k: [] for k in design["strata"]}
    if not grouped or design["repeat"] <= 0:
        return {"pass": False, "reason": "no strata"}
    with (directory / "raw.jsonl").open() as stream:
        for line in stream:
            try:
                row = json.loads(line)
                arm = 0 if calibration else row["arm"]
                if ("excluded" in row or row["calibration"] != calibration
                        or (design.get("purpose") == "reference rates" and "routine_windows" not in row)
                        or row["design"] != fingerprint(design)
                        or row["accelerator"] != design["accelerator"]
                        or ("extra" not in row and row["held_out"] != (not calibration))
                        or row["device"] != design["device"]
                        or row["build"] != fingerprint(design["arms"][arm])
                        or row["revision"] != design["arms"][arm]["revision"]):
                    return {"pass": False, "reason": row.get("excluded", "unmatched design, device or binary")}
                grouped[row["stratum"]].append(row)
            except (KeyError, ValueError, IndexError, TypeError) as exc:
                return {"pass": False, "reason": f"incomplete raw data {exc}"}
    results = {name: reduce_stratum(group, design["strata"][name], count=design["pairs"],
                                    repeat=1 if design["strata"][name].get("duration") else design["repeat"],
                                    calibration=calibration)
               for name, group in grouped.items()}
    return {"pass": all(r.get("pass", False) for r in results.values()), "strata": results,
            "calibration": calibration}


def pilot_report(directory):
    """Exploratory A/A timing only. No promotion from a short reference pilot."""
    with (directory / "raw.jsonl").open() as stream:
        return summarize_pilot([json.loads(line) for line in stream])


def summarize_pilot(rows):
    """Check the same trial ordering and work before reporting or diagnosing it."""
    if not rows or len(rows) % 12:
        return held("incomplete pilot")
    n = len(rows)//12
    # Earlier pilots recorded only the block index, without the planned length.
    if any("repeat" in row for row in rows) and any(row.get("repeat") != n for row in rows):
        return held("incomplete pilot")
    blocks = []
    for offset in range(0, len(rows), n):
        group = rows[offset:offset+n]
        first = group[0]
        pair, position = divmod(offset//n, 2)
        for i, row in enumerate(group):
            if ((row["pair"], row["position"], row["arm"], row.get("block", 0)) !=
                    (pair, position, position ^ (pair % 2), i) or not row["calibration"]
                    or row["roots"]["membership"] != rows[0]["roots"]["membership"]
                    or any(row[k] != rows[0][k] for k in ("driver", "mode", "schedule", "options", "revision", "device",
                                                         "offered_ids", "work_removed", "verdicts", "version",
                                                         "resolved", "reused", "pending", "eligible"))):
                return held("unmatched pilot block")
        blocks.append(dict(pair=pair, position=position, arm=first["arm"], build=first["revision"],
                           stratum=first["mode"], wall=sum(r["wall"] for r in group),
                           cpu=sum(r["cpu"] for r in group), save=[r["routine"] for r in group],
                           restore=[r["restore"] for r in group]))
    return {key: paired([dict(row, value=row[key]) for row in blocks], key, calibration=True)
            for key in ("wall", "cpu", "save", "restore")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--calibration", type=Path, help="required to evaluate a candidate comparison")
    args = parser.parse_args()
    if args.pilot:
        report = pilot_report(args.directory)
    else:
        design = json.loads((args.directory / "design.json").read_text())
        if args.calibration:
            frozen = json.loads((args.calibration / "design.json").read_text())
            if frozen != design or not assess_matrix(args.calibration, design, calibration=True)["pass"]:
                parser.error("unmatched or unresolved reference calibration")
        if design.get("purpose") == "reference rates":
            report = assess_rates(args.directory, design)
        else:
            report = assess_matrix(args.directory, design, calibration=args.calibration is None)
    print(json.dumps(report, indent=2, sort_keys=True))
