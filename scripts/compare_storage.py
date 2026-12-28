"""Order-balanced storage comparisons. Scalar checks alone cannot approve a build."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import fmean, median

INVALID = (KeyError, ValueError, IndexError, TypeError, ZeroDivisionError, OverflowError, AttributeError, OSError)
DRAWS = 10_000
SEED = 10
MIN_TAIL_SAMPLES = 100
RATES = {"checks_hour", "steps_hour", "late_checks_hour", "late_steps_hour"}
READ_TAILS = {"point_cold", "point_warm", "donor_cold", "donor_warm"}
TAILS = {"save", "restore"} | READ_TAILS
COSTS = {"wall": 1.03, "cpu": 1.05, "cpu_per_attempt": 1.05, "import": 1.00,
         "inclusive_cpu": 1.05, "inclusive_cpu_per_attempt": 1.05,
         "save": 1.05, "restore": 1.05}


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
    if metric in READ_TAILS:
        return "diagnostic only"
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
    if metric not in COSTS and metric not in RATES and metric not in READ_TAILS:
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
        result = dict(metric=metric, calibration=calibration, pairs=expected, samples_per_arm=samples)
        if tail and samples < MIN_TAIL_SAMPLES:
            result.update(held(f"need at least {MIN_TAIL_SAMPLES} matched observations per arm"),
                          required_samples_per_arm=MIN_TAIL_SAMPLES)
            if metric not in READ_TAILS:
                return result
        point, orders, draws = _bounds(groups, tail)
        if not all(math.isfinite(n) and n > 0 for n in (point, *orders, *draws)):
            return held("non-finite or underflowed paired ratio")
    except INVALID:
        return held("invalid paired samples")
    lower, upper = _quantile(draws, .05), _quantile(draws, .95)
    if "decision" not in result:  # An exploratory read estimate cannot qualify a short sample.
        result["decision"] = _classify(metric, lower, upper, orders, calibration)
    def absolute(arm):
        values = [pair[arm] for group in groups for pair in group]
        return _quantile([v for block in values for v in block], .95) if tail else median(values)
    reference, observed = absolute(0), absolute(1)
    if not (math.isfinite(reference) and math.isfinite(observed)):
        return held("non-finite sample statistic")
    result.update(direction="higher" if metric in RATES else "lower", reference=reference, observed=observed,
                  ratio=point, orders=orders, lower=lower, upper=upper, seed=SEED, draws=DRAWS)
    if metric in READ_TAILS:
        result["unit"] = "ns"
    return result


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
        for prefix, key in (("", "charged_cpu_ns"), ("inclusive_", "inclusive_cpu_ns")):
            charged = sum(row["coordination"].get(key, row["coordination"]["charged_cpu_ns"])
                          for row in blocks) / 1e9
            result[prefix+"cpu"] = 1000*charged/sum(row["resolved"] for row in blocks)
            result[prefix+"cpu_per_attempt"] = 1000*charged/sum(len(row["offered_ids"]) for row in blocks)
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


def completion_error(row):
    """Rebuild the three bins and drain independently of the driver's cumulative counters."""
    events, duration = row["completions"], row["duration"]
    if not isinstance(events, list) or not events:
        return "missing completion receipts"
    wall_ns = round(row["wall"] * 1e9)
    edges = [duration/3, duration*2/3, duration] if duration is not None else []
    bins = [[0, 0] for _ in range(4)]
    last, applied, checks = 0, None, 0
    for ns, fresh, steps in events:
        if (any(type(n) is not int or n < 0 for n in (ns, fresh, steps))
                or ns < last or ns > wall_ns or steps > 1 or not (fresh or steps)):
            return "invalid completion receipt"
        if steps and applied is None:
            applied = ns
        checks += fresh
        if duration is None:
            while len(edges) < 2 and checks*3 >= (len(edges)+1)*row["resolved"]:
                edges.append(ns/1e9)
            index = sum(ns/1e9 > edge for edge in edges)
        else:
            index = sum(ns/1e9 >= edge for edge in edges)
        bins[index][0] += fresh
        bins[index][1] += steps
        last = ns
    if applied is None or applied != round(row["first_update"]*1e9):
        return "wrong first update"
    if duration is None:
        edges.append(row["wall"])
    if len(edges) != 3 or len(row["thirds"]) != 3:
        return "missing third"
    for i, part in enumerate(row["thirds"]):
        width = edges[i] - (edges[i-1] if i else 0)
        if ([part["checks"], part["steps"]] != bins[i]
                or not math.isclose(width, part["seconds"], abs_tol=1e-9, rel_tol=0)):
            return f"completion mismatch in third {i+1}"
    if (bins[3] != [row["drain_checks"], row["drain_steps"]] or checks != row["resolved"]
            or sum(b[1] for b in bins) != row["steps"]):
        return "completion mismatch in drain or total"


def _valid_flow(row, waves):
    """Reconstruct the cutoff independently from raw receipts in offer order."""
    flow, duration = row["flow"], row["duration"]
    if (len(flow) != waves or [item[0] for item in flow] != row["offered_ids"]
            or len(set(row["offered_ids"])) != waves):
        return False
    prior = None
    for i, (_, due, entered, completed) in enumerate(flow):
        if (any(type(t) not in (int, float) or not math.isfinite(t) for t in (due, entered, completed))
                or due != (i * .125 if row["mode"] == "paced" else 0.)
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
    if type(row["drain"]) not in (int, float) or not 0 <= row["drain"] <= row["wall"]:
        return False
    if duration is None:
        return row["cutoff"] is None
    if (not isinstance(row["cutoff"], dict) or any(type(v) is not int for v in row["cutoff"].values())
            or type(row["demand_exhausted"]) is not bool):
        return False
    due, entered, completed = (sum(item[i] < duration for item in flow) for i in (1, 2, 3))
    return (completed < waves and not row["demand_exhausted"] and 0 < entered <= due
            and math.isclose(duration + row["drain"], row["wall"])
            and row["cutoff"] == dict(due=due, entered=entered, completed=completed,
                                       owned=entered-completed, waiting=due-entered, future=waves-due))


def _reader_error(row, reference, extra=None):
    from scripts.profile_workload import finite_seconds, is_digest, natural

    resolution = row["clock_resolution"]
    reads = row["reads"]
    if not finite_seconds(resolution) or set(reads) != {"point", "donor"}:
        return held("wrong read workload or clock")
    if extra is not None:
        if not natural(row["extra"]) or row["extra"] != extra or row["stratum"] != f"read/{extra}":
            return held("wrong read workload")
        if not is_digest(row["start"]) or row["start"] != reference["start"]:
            return held("changed starting cut")
    for kind, limit in (("point", 1), ("donor", 64)):
        read = reads[kind]
        # Preserve clock precision independently of the observed B/A ratio.
        if (not natural(read["fanout"]) or (extra is not None and read["fanout"] != 64 + extra)
                or not isinstance(read["warm"], list) or len(read["warm"]) != 8
                or not isinstance(read["loads"], list) or len(read["loads"]) != 9
                or any(type(t) is not int or t <= 20 * 1e9 * resolution
                       for t in [read["cold"], read["restore"], read["first"], *read["warm"]])
                or read["cold"] != read["restore"] + read["first"]):
            return held("incomplete read block")
        for load in read["loads"]:
            if not all(natural(load[k]) for k in ("metadata", "payload", "queries")):
                return held("invalid read counts")
            if max(load["metadata"], load["payload"]) > limit:
                return dict(decision="regression", reason=f"unbounded {kind} read")
            if load["metadata"] + load["payload"] > load["queries"]:
                return held("inconsistent read counts")
        for key in ("result", "keys"):
            if not is_digest(read[key]):
                return held("incomplete read digest")
            if read[key] != reference["reads"][kind][key]:
                return dict(decision="regression", reason=f"different {kind} read {key}")
    if any(reads["point"][key] != reads["donor"][key] for key in ("keys", "fanout")):
        return held("different requested page")


def location(row, pair, arm, block):
    import re
    label = row.get("stratum") if isinstance(row, dict) else None
    valid = r"(?:(?:burst|paced)/(?:0|1|10|stopped)/(?:work|time)|read/(?:1|100|10000))"
    return dict(stratum=label if isinstance(label, str) and re.fullmatch(valid, label) else "unknown",
                pair=pair, arm=arm, block=block)


def sustained_error(row):
    """The preflight and the paired reduction must establish the same work."""
    from scripts.profile_workload import (learner_error, ownership_error, durable_error, natural,
                                          finite_seconds, is_digest)
    if not finite_seconds(row["clock_resolution"]):
        return "invalid clock_resolution"
    for name in ("roots", "replay"):
        roots = row[name]
        if (not natural(roots.get("generation"))
                or not all(is_digest(roots.get(k)) for k in ("membership", "learning", "evidence"))):
            return f"invalid {name}"
    return learner_error(row) or durable_error(row) or ownership_error(row) or completion_error(row)


def reduce_stratum(rows, spec, *, count, repeat, calibration):
    from scripts.profile_report import storage_mismatches
    from scripts.profile_workload import finite_seconds, LEARNER_DIGESTS
    where = {}
    field = "matrix"
    def reject(reason, mismatch=False):
        return dict(decision="regression" if mismatch else "inconclusive", reason=reason, where=where)

    observations = {}
    try:
        if len(rows) != (6 if calibration else count)*2*repeat:
            return reject("incomplete matrix or missing matched blocks")
        starts = set()
        for index, row in enumerate(rows):
            pair, rest = divmod(index, 2*repeat)
            position, block = divmod(rest, repeat)
            where = location(row, pair, position ^ (pair % 2), block)
            field = "execution order"
            if any(type(row[k]) is not int for k in ("pair", "position", "block", "arm")):
                return reject("invalid pair position")
            if (row["pair"], row["position"], row["block"], row["arm"]) != (
                    pair, position, block, position ^ (pair % 2)):
                return reject("missing, duplicated or out-of-order block")
            if "extra" in spec:
                field = "reads"
                error = _reader_error(row, rows[0], spec["extra"])
                if error:
                    return dict(error, where=where)
            else:
                if (row["duration"] != spec["duration"] or row["mode"] != spec["mode"]
                        or row.get("depth", 0) != spec.get("depth", 0)):
                    return reject("wrong workload")
                field = "start"
                for key in ("start", "schedule", "verdicts"):
                    if not isinstance(row[key], str) or not row[key]:
                        return reject(f"missing {key}")
                field = "roots"
                for name in ("roots", "replay"):
                    for key in ("membership", "learning"):
                        if not isinstance(row[name][key], str) or not row[name][key]:
                            return reject(f"invalid {name} {key}")
                for key in ("resolved", "steps", "work_added", "work_removed", "checked", "reused", "final_steps"):
                    if type(row[key]) is not int or row[key] < 0:
                        return reject(f"invalid {key}")
                starts.add((row["start"], row["schedule"], row["device"]))
                if len(starts) != 1:
                    return reject("changed starting cut, trace or device")
                resolution = row["clock_resolution"]
                if not finite_seconds(resolution):
                    return reject("invalid clock_resolution")
                field = "restore"
                if not finite_seconds(row["restore"]):
                    return reject("invalid restore")
                field = "saves"
                if not all(map(finite_seconds, row["saves"])):
                    return reject("invalid saves")
                readings = row["saves"] + [row["restore"]]
                if spec["reads"]:
                    field = "reads"
                    error = _reader_error(row, rows[index-repeat] if position else row)
                    if error:
                        return dict(error, where=where)
                if any(t*0.05 <= resolution for t in readings):
                    return reject("clock cannot resolve the 5% tail margin")
                if row["final_steps"] < 1:
                    return reject("no applied update after routine save")
                field = "thirds"
                if not _valid_thirds(row):
                    return reject("invalid time or work thirds")
                if "waves" in spec:
                    field = "worker CPU"
                    if not {"inclusive_cpu_ns", "worker_cpu_ns"} <= row["coordination"].keys():
                        return reject("missing worker CPU")
                    field = "sustained proof"
                    if error := sustained_error(row):
                        return reject(error, any(s in error for s in (
                            "learner replay changed", "release", "visible delivery", "undrained",
                            "changed synthetic verification work", "stage transition")))
                    if (not _valid_flow(row, spec["waves"]) or len(row["saves"]) != 3
                            or "independent_cpu" not in row or "coordination" not in row
                            or row["retained_saves"] < int(bool(spec["depth"]))):
                        return reject("incomplete sustained demand, CPU, history or drain")
                    if spec["depth"] != "stopped" and (
                            row["start_counts"]["new_verdicts"] != spec["depth"]*128
                            or row["resolved"] != spec["waves"]*16):
                        return reject("incorrect age or incomplete suffix")
                if position:
                    a, b = rows[index-repeat], row
                    errors = storage_mismatches(a, b)
                    if errors:
                        failure = any(token in reason for token in ("replay", "verdicts", "membership", "release",
                                      "offered_ids", "undrained", "missing durable") for reason in errors)
                        return reject(errors[0], failure)
                    if ("waves" in spec and (spec["mode"] == "paced" or a["delivery_order"] == b["delivery_order"])
                            and any(a[k] != b[k] for k in (*LEARNER_DIGESTS, "version", "roots", "delivery_order"))):
                        return reject("deterministic learning or delivery changed", True)
            if block == repeat-1:
                group = rows[index-repeat+1:index+1]
                values = _read_metrics(group) if "extra" in spec else _metrics(spec, group)
                for metric, value in values.items():
                    observations.setdefault(metric, []).append(dict(
                        pair=pair, arm=row["arm"], position=position, stratum=row["stratum"],
                        value=value, build=row["build"]))
        metrics = {k: paired(v, k, count=count, calibration=calibration) for k, v in observations.items()}
        passed = all(v["decision"] == "diagnostic only" if k in READ_TAILS
                     else v["decision"] in {"within margin", "improved"} for k, v in metrics.items())
        result = {"pass": bool(metrics) and passed, "metrics": metrics}
        if "extra" in spec and rows:
            from scripts.profile_storage import fingerprint
            reads = rows[0]["reads"]
            result["work"] = fingerprint([spec["extra"], rows[0]["start"], reads["point"]["keys"],
                                          reads["point"]["result"], reads["donor"]["result"]])
        return result
    except INVALID:
        return reject(f"incomplete observation in {field}")


REFERENCE = "14ddde5e363f8194d209e4d03cd57ccc47c42614"
HOST_KEYS = ("machine", "cpus", "device", "cache", "driver", "thread_settings", "hash_seed", "timing")


def design_error(design, *, candidate):
    """A diagnostic may use the current wheel. A deployment claim needs the frozen release."""
    from scripts.profile_storage import THREADS, DRIVER_FILES, FIXTURES, CACHE_MODE
    from scripts.profile_workload import is_digest, natural
    try:
        if (design["version"] != 4 or design["accelerator"] not in ("cpu", "hip")
                or any(not natural(design[k]) for k in ("waves", "pairs", "repeat", "draws"))
                or type(design["seconds"]) not in (int, float) or not 0 < design["seconds"] < math.inf
                or not is_digest(design["machine"]) or not natural(design["device"])
                or not design["cpus"] or not all(map(natural, design["cpus"]))
                or design["cpus"] != sorted(set(design["cpus"])) or design["timing"] is not None
                or design["cache"] != CACHE_MODE or design["thread_settings"] != dict.fromkeys(THREADS, "1")
                or design["seed"] != 8181 or design["hash_seed"] != "0" or design["workers"] != [1,1,2]
                or design["order"] != "alternating AB BA"):
            return "incomplete workload strata or host settings"
        if (set(design["driver"]) != {f"{name}.py" for name in (*DRIVER_FILES, *FIXTURES)}
                or not all(map(is_digest, design["driver"].values()))):
            return "incomplete driver or fixture pins"
        a, b = design["arms"]
        for arm in (a, b):
            hw = arm["hardware"]
            if (hw["accelerator"] != design["accelerator"]
                    or hw["accelerator"] == "hip" and (not natural(hw["memory"]) or not hw["memory"]
                    or not all(isinstance(hw[k], str) and hw[k] for k in ("hip", "name", "architecture")))):
                return "incomplete hardware"
            if (not all(is_digest(arm[k]) for k in ("guest", "record", "native"))
                    or not isinstance(arm["revision"], str) or len(arm["revision"]) != 40
                    or any(c not in "0123456789abcdef" for c in arm["revision"])
                    or not {"__init__.py", "learning.py", "run.py", "state.py", "evaluation.py"} <= arm["modules"].keys()
                    or not all(map(is_digest, arm["modules"].values()))
                    or not isinstance(arm["options"], list) or not arm["options"]
                    or not all(isinstance(k, str) and k for k in arm["options"])
                    or not all(isinstance(arm[k], str) and arm[k] for k in ("python", "sqlite", "z3", "torch"))):
                return "incomplete installed build"
        if any(a[k] != b[k] for k in ("guest", "hardware", "python", "torch", "sqlite", "z3", "options")):
            return "changed runtime"
        if candidate and (a["revision"] != REFERENCE or a["revision"] == b["revision"]
                          or a["record"] == b["record"] or a["native"] == b["native"]):
            return "need the approved release and a distinct candidate"
    except (KeyError, ValueError, AttributeError, TypeError):
        return "incomplete workload strata or build manifest"


def observation_error(row, design, index):
    from scripts.profile_storage import fingerprint
    expected = {k: design[k] for k in HOST_KEYS}
    expected["build"] = fingerprint(design["arms"][index])
    if row.get("observed") != expected:
        return "unmatched execution host, driver or wheel"
    if "extra" not in row and row.get("restored_install") != expected:
        return "unmatched restore host, driver or wheel"
    if any(r.get("observed") != expected for r in row["reads"].values()):
        return "unmatched reader host, driver or wheel"


def assess_rates(directory, design):
    """A rate-only A/A result can never authorize a candidate comparison."""
    from scripts.profile_storage import throughput_result, workloads
    report = dict(diagnostic=True, rates_stable=False)
    try:
        cases = workloads(design["seconds"], design["waves"], stopped=False, burst_waves=design["burst_waves"])
        timed = {name: spec for name, spec in cases.items() if spec.get("duration")}
        if (design_error(design, candidate=False) or design["purpose"] != "reference rates" or design["strata"] != timed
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
            if (observation_error(row, design, 0) or "routine_windows" not in row or row["revision"] != design["arms"][0]["revision"]
                    or row["device"] != design["device"]
                    or row["accelerator"] != design["accelerator"] or row["held_out"]
                    or any(row[key] != spec[key] for key in ("duration", "mode", "depth"))):
                return dict(report, reason="unmatched preflight")
            diagnostics.append(throughput_result(row, spec["waves"]))
        report["preflight"] = diagnostics
        if any(r["issues"] for r in diagnostics):
            return dict(report, reason="incomplete preflight")
        verdict = _assess_rows(directory, design, calibration=True)
    except INVALID:
        return dict(report, reason="incomplete reference rates or missing preflight")
    report["rates_stable"] = verdict.pop("pass")
    return dict(report, **verdict)


def assess_matrix(directory, design, *, calibration):
    from scripts.profile_storage import workloads
    try:
        if error := design_error(design, candidate=not calibration):
            return {"pass": False, "reason": error}
        if (design["strata"] != workloads(
                design["seconds"], design["waves"], stopped=bool(design["stopped"]),
                burst_waves=design.get("burst_waves"))):
            return {"pass": False, "reason": "obsolete or incomplete workload strata"}
        if (not 6 <= design["waves"] <= 8192 or not math.isfinite(design["seconds"])
                or design["seconds"] <= 0 or design["pairs"] not in (12, 24, 48)
                or len(design["arms"]) != 2 or design["draws"] != DRAWS or design["repeat"] < 1):
            return {"pass": False, "reason": "invalid workload design"}
        return _assess_rows(directory, design, calibration=calibration)
    except INVALID:
        return {"pass": False, "reason": "incomplete workload strata, settings or data"}


def _assess_rows(directory, design, *, calibration):
    from scripts.profile_storage import fingerprint
    grouped = {k: [] for k in design["strata"]}
    if not grouped or design["repeat"] <= 0:
        return {"pass": False, "reason": "no strata"}
    with (directory / "raw.jsonl").open() as stream:
        for line in stream:
            where = {}
            try:
                row = json.loads(line)
                label = row["stratum"]
                length = 1 if design["strata"][label].get("duration") else design["repeat"]
                pair, index = divmod(len(grouped[label]), 2*length)
                position, block = divmod(index, length)
                where = location(row, pair, position ^ (pair%2), block)
                arm = 0 if calibration else row["arm"]
                if "excluded" in row:
                    return {"pass": False, "reason": "excluded observation", "where": where}
                if error := observation_error(row, design, arm):
                    return {"pass": False, "reason": error, "where": where}
                if (row["calibration"] is not calibration
                        or (design.get("purpose") == "reference rates" and "routine_windows" not in row)
                        or row["design"] != fingerprint(design)
                        or row["accelerator"] != design["accelerator"]
                        or ("extra" not in row and row["held_out"] != (not calibration))
                        or row["device"] != design["device"]
                        or row["build"] != fingerprint(design["arms"][arm])
                        or row["revision"] != design["arms"][arm]["revision"]):
                    return {"pass": False, "reason": "unmatched design, device or binary", "where": where}
                grouped[label].append(row)
            except INVALID:
                return {"pass": False, "reason": "incomplete raw observation", "where": where}
    results = {name: reduce_stratum(group, design["strata"][name], count=design["pairs"],
                                    repeat=1 if design["strata"][name].get("duration") else design["repeat"],
                                    calibration=calibration)
               for name, group in grouped.items()}
    return {"pass": all(r.get("pass", False) for r in results.values()), "strata": results,
            "calibration": calibration}


def paired_only(directory):
    """Recover the historical scalar A/A ratios without inventing unavailable observations."""
    from scripts.profile_storage import fingerprint, workloads
    from scripts.profile_report import storage_mismatches

    try:
        design = json.loads((directory/"design.json").read_text())
        strata = workloads(design["seconds"], design["waves"], stopped=False, burst_waves=design["burst_waves"])
        timed = {name: spec for name, spec in strata.items() if spec.get("duration")}
        arm, other = design["arms"]
        if (arm != other or design["version"] not in (3, 4) or design["purpose"] != "reference rates"
                or design["pairs"] != 6 or design["repeat"] != 1 or design["strata"] != timed
                or design["stopped"] or design["draws"] != DRAWS):
            return held("not a reference rate diagnostic")
        if design["version"] == 4:
            if reason := design_error(design, candidate=False):
                return held(reason)
            report = _assess_rows(directory, design, calibration=True)
            if "strata" not in report or any("metrics" not in r for r in report["strata"].values()):
                return held("unmatched or incomplete paired rate evidence")
            return dict(diagnostic=True, paired_only=True, preflight_verified=False, version=4,
                        strata={name: r["metrics"] for name, r in report["strata"].items()})
        rows = [json.loads(line) for line in (directory/"raw.jsonl").read_text().splitlines()]
        if len(rows) != len(timed)*12:
            return held("incomplete paired data")
        results = {}
        for case, (name, spec) in enumerate(timed.items()):
            metrics = {metric: [] for metric in RATES}
            for n, row in enumerate(rows[case*12:case*12+12]):
                pair, pos = divmod(n, 2)
                side = pos ^ (pair % 2)
                if (row["stratum"] != name or row["pair"] != pair or row["arm"] != side
                        or row["position"] != pos or row["block"] != 0 or not row["calibration"]
                        or row["held_out"] or row["design"] != fingerprint(design)
                        or row["build"] != fingerprint(arm) or row["revision"] != arm["revision"]
                        or any(row[k] != design[k] for k in ("device", "accelerator"))
                        or any(row[k] != spec[k] for k in ("mode", "depth", "duration"))
                        or "excluded" in row or not _valid_thirds(row) or not _valid_flow(row, spec["waves"])
                        or pos and storage_mismatches(rows[case*12+n-1], row)):
                    return dict(held("unmatched historical rate observation"), where=location(row, pair, side, 0))
                for metric, value in _metrics(spec, [row]).items():
                    metrics[metric].append(dict(pair=pair, position=pos, arm=side, stratum=name,
                                                build=row["build"], value=value))
            results[name] = {key: paired(values, key, calibration=True) for key, values in metrics.items()}
        return dict(diagnostic=True, paired_only=True, preflight_verified=False, version=design["version"],
                    strata=results)
    except INVALID:
        return held("paired rate files unavailable or incomplete")


def pilot_report(directory):
    """Exploratory A/A timing only. No promotion from a short reference pilot."""
    try:
        with (directory / "raw.jsonl").open() as stream:
            return summarize_pilot([json.loads(line) for line in stream])
    except INVALID:
        return held("pilot unavailable")


def evidence_pilot(directory):
    """Describe isolated costs only after verifying all matched work and panel sizes."""
    from scripts.profile_storage import fingerprint

    try:
        plan = json.loads((directory/"design.json").read_text())
        pairs = plan["pairs"]
        installed = plan["scope"] == "CPU installed evidence diagnostic"
        if (not installed and plan["scope"] != "CPU evidence diagnostic only") or pairs < 2 or pairs % 2:
            return held("invalid evidence pilot design")
        design = fingerprint(plan)
        lines = iter((directory/"raw.jsonl").read_text().splitlines())
        sizes = {"import": 1, "replay": 1, "restore": 1, "save": 5, "point_cold": 100,
                 "point_warm": 100, "page": 8, "aggregate": 100}
        if installed:
            sizes = dict(preview=1, install=1, restore=1, save=1, point=50, page=8, export=1, review=1,
                         receipt=50, donor=50, replay=1)
        cases = {}
        for cuts in ([261, 271, 281, 291, 301], [576]*5):
            n = cuts[-1]
            expected = plan["inputs"][str(n)]["ordered"]
            arms = {"sqlite": [], "parquet": []}
            for pair in range(pairs):
                for position in range(2):
                    arm = ("sqlite", "parquet")[(pair % 2) ^ position]
                    row = json.loads(next(lines, ""))
                    work = row["work"]
                    if ((row["pair"], row["position"], row["arm"]) != (pair, position, arm)
                            or row["design"] != design or row["revision"] != plan["revision"]
                            or work["events"] != n or work["ordered"] != expected
                            or (position and work != previous)):
                        return held("unmatched evidence pilot")
                    if installed:
                        source = plan["inputs"][str(n)]
                        if (work["roots"] != source["expected"]["roots"]
                                or work["classification"] != source["historical"]["classification"]
                                or not work["learner"]["next_step"] or not work["reviews"]
                                or not work["receipts"] or not work["donors"] or not work["replay"]
                                or work["replayed"] <= 0
                                or (row["first"]["segments"] > 0) != (arm == "parquet")
                                or row["second"]["segments"] != 2*row["first"]["segments"]):
                            return held("unmatched installed publication")
                    else:
                        files = row["files"]
                        if ([s["generation"] for s in row["saves"]] != list(range(1, 6))
                                or [s["events"] for s in row["saves"]] != cuts
                                or files["length"] != files["index"] + files["segments"] + files["seal"]):
                            return held("unmatched evidence pilot")
                    for key, count in sizes.items():
                        samples = row["timing"][key]
                        if len(samples) != count or any(len(t) != 2 or any(
                                type(value) is not int or value <= 0 for value in t) for t in samples):
                            return held("invalid evidence pilot clock or sample count")
                    previous = work
                    arms[arm].append(row)
            cases[str(n)] = {arm: _evidence_costs(rows, sizes) for arm, rows in arms.items()}
        if next(lines, None) is not None:
            return held("unexpected evidence observation")
        return dict(decision="diagnostic only", cases=cases, revision=plan["revision"], pairs=pairs)
    except INVALID:
        return held("missing or invalid evidence pilot")


def _evidence_costs(rows, sizes):
    metrics = {}
    for key in sizes:
        samples = [t for row in rows for t in row["timing"][key]]
        wall, cpu = zip(*samples, strict=True)
        metrics[key] = dict(samples=len(wall), wall_ns=median(wall), cpu_ns=median(cpu),
                            p95_ns=_quantile(wall, .95), min_ns=min(wall), max_ns=max(wall))
    if "install" in sizes:
        def cut(key):
            items = [row[key] for row in rows]
            result = {field: median(item[field] for item in items) for field in ("image", "segments")}
            for part in ("installed", "stage", "rollback", "recovery"):
                result[part] = {field: median(item[part][field] for item in items)
                                for field in ("length", "allocated")}
            return result

        return dict(metrics=metrics, first=cut("first"), second=cut("second"))
    return dict(metrics=metrics, files={k: median(r["files"][k] for r in rows) for k in rows[0]["files"]},
                copied=median(sum(s["copied"] for s in r["saves"]) for r in rows),
                reused=median(sum(s["reused"] for s in r["saves"]) for r in rows),
                retained=median(r["saves"][-1]["allocated"] for r in rows))


def summarize_pilot(rows):
    """Check the same trial ordering and work before reporting or diagnosing it."""
    try:
        return _pilot_blocks(rows)
    except INVALID:
        return held("invalid pilot fields")


def _pilot_blocks(rows):
    from scripts.profile_workload import finite_seconds, natural
    if not rows or len(rows) % 12:
        return held("incomplete pilot")
    n = len(rows)//12
    # Earlier pilots recorded only the block index, without the planned length.
    numbered = "repeat" in rows[0]
    blocks = []
    for offset in range(0, len(rows), n):
        group = rows[offset:offset+n]
        first = group[0]
        pair, position = divmod(offset//n, 2)
        for i, row in enumerate(group):
            arm = position ^ (pair % 2)
            mode = rows[0].get("mode")
            where = dict(stratum=mode if mode in ("burst", "paced") else "unknown", pair=pair, arm=arm, block=i)
            field = "order"
            try:
                if ("repeat" in row) != numbered or (numbered and (not natural(row["repeat"]) or row["repeat"] != n)):
                    return dict(held("incomplete pilot"), where=where)
                if (not all(natural(v) for v in (row["pair"], row["position"], row["arm"], row.get("block", 0)))
                        or (row["pair"], row["position"], row["arm"], row.get("block", 0)) != (pair, position, arm, i)
                        or row["calibration"] is not True or where["stratum"] == "unknown"):
                    return dict(held("invalid pilot order"), where=where)
                for field in ("wall", "cpu", "routine", "restore"):
                    if not finite_seconds(row[field]):
                        return dict(held(f"invalid pilot {field}"), where=where)
                for field in ("work_removed", "version", "resolved", "reused", "pending", "eligible"):
                    if not natural(row[field]):
                        return dict(held(f"invalid pilot {field}"), where=where)
                field = "membership"
                root = row["roots"]["membership"]
                if not isinstance(root, str) or not root or root != rows[0]["roots"]["membership"]:
                    return dict(held("invalid pilot membership"), where=where)
                for field in ("driver", "mode", "schedule", "options", "revision", "device", "offered_ids",
                              "work_removed", "verdicts", "version", "resolved", "reused", "pending", "eligible"):
                    if row[field] != rows[0][field]:
                        return dict(held(f"unmatched pilot {field}"), where=where)
            except INVALID:
                return dict(held(f"invalid pilot {field}"), where=where)
        blocks.append(dict(pair=pair, position=position, arm=first["arm"], build=first["revision"],
                           stratum=first["mode"], wall=sum(r["wall"] for r in group),
                           cpu=sum(r["cpu"] for r in group), save=[r["routine"] for r in group],
                           restore=[r["restore"] for r in group]))
    return {key: paired([dict(row, value=row[key]) for row in blocks], key, calibration=True)
            for key in ("wall", "cpu", "save", "restore")}


def _natural(value):
    if type(value) is not int or value < 0:
        raise ValueError("missing or invalid count")
    return value


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("ambiguous evidence")
    return fields


def _document(directory, digest):
    """Private reports and receipts are adjacent, content-addressed JSON documents."""
    from scripts.profile_workload import is_digest

    if not is_digest(digest):
        raise ValueError("invalid evidence")
    path = directory / (digest + ".json")
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing evidence")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("changed evidence")
    return json.loads(raw, object_pairs_hook=_unique_fields)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _receipts(directory, report, increase, allocated):
    """Bind accounting inputs. A reviewer verifies the measurements and attribution."""
    from oeis_learn.evidence_records import MAX_GROUPS, MAX_ROWS
    from scripts.profile_workload import is_digest

    src, dst, refs = report["source"], report["target"], report["evidence"]
    review = report["review"]
    if (review["proofs"] != "verified" or review["findings"] != [] or not _text(review["uncertainty"])
            or increase and not _text(review["raw_increase"])):
        return False

    geometry = dst["geometry"]
    rows, groups = _natural(geometry["rows"]), _natural(geometry["shard_groups"])
    replicas = dst["replicas"]
    if (not 0 < rows <= MAX_ROWS or not 0 < groups <= MAX_GROUPS or not _text(dst["engine"])
            or not isinstance(replicas, list) or len(replicas) != 2 or not all(map(is_digest, replicas))):
        return False

    def receipt(kind):
        obj = _document(directory, refs[kind])
        if (obj["kind"] != kind or obj["source_inventory"] != src["inventory"]
                or obj["target_root"] != dst["target_root"] or obj["build"] != dst["build"]
                or obj["catalog"] != src["catalog"] or obj["geometry"] != geometry
                or obj["policy"] != dst["policy"] or obj["engine"] != dst["engine"]):
            raise ValueError("unmatched receipt")
        return obj

    for side, layout, build in (("source", "format6", src["producer"]), ("target", dst["layout"], dst["build"])):
        empty = receipt(side)
        if side == "source":
            required = {"archive", "lineage"} if src["graph"]["history"] else {"archive"}
            optional = ()
        else:
            required, optional = {"active", "manifest"}, ("dictionary", "journal", "index")
        if (empty["revision"] != build or empty["layout"] != layout or _natural(empty["events"]) != 0
                or allocated(empty, required, optional) != report["fixed"][side]):
            return False

    order = receipt("exports")
    if (order["source"] != src["graph"]["order"] or order["target"] != dst["order"]
            or _natural(order["events"]) != dst["events"] or not is_digest(order["decisions"])):
        return False

    manifest = receipt("manifest")
    if manifest["files"] != dst["files"] or manifest["layout"] != dst["layout"] or manifest["replicas"] != replicas:
        return False
    total = 0
    segments = [row for row in dst["files"] if row["role"] == "segment"]
    for row, shard in zip(segments, manifest["shards"], strict=True):
        # A Parquet file has leading and trailing magic plus a footer length.
        if (row["length"] <= 12 or row["sha256"] != shard["sha256"] or _natural(shard["first"]) != total+1
                or not 0 < len(shard["groups"]) <= groups
                or not all(0 < _natural(n) <= rows for n in shard["groups"])
                or _natural(shard["records"]) != sum(shard["groups"])):
            return False
        total += shard["records"]
    if segments and total != dst["events"]:
        return False

    peaks = receipt("peaks")
    if (peaks["devices"] != report["devices"]
            or not {"installation", "cold_restore", "next_save"}.issubset(peaks["included"])):
        return False
    if not report["facts"]:
        return "facts" not in refs
    facts = receipt("facts")
    return (facts["facts"] == report["facts"] and facts["decisions"] == order["decisions"]
            and facts["method"] in ("objects", "paired_sizing") and review["attribution"] == "verified"
            and is_digest(facts["encoding"]) and is_digest(facts["attribution"]))


def direct_storage(report, directory=None):
    """Recompute SC-002 from matched inventories. Physical space has no evidence allowance."""
    from scripts.profile_workload import is_digest

    from scripts.profile_storage import fingerprint

    hold = held("incomplete or unmatched direct import")
    try:
        src, dst = report["source"], report["target"]
        graph = src["graph"]
        n = _natural(graph["events"])
        if (not n or graph["unreferenced"] != {} or not src["producer"] or not src["catalog"]
                or src["inventory"] != fingerprint({k: v for k, v in src.items() if k != "inventory"})
                or dst["source_inventory"] != src["inventory"]
                or dst["route"] != ["format6", "direct", "installed"]
                or src["format"] != 6 or src["publication"]["archive_format"] != 6
                or src["publication"]["source_revision"] != src["producer"]
                or src["publication"]["catalog_revision"] != src["catalog"]
                or dst["format"] != 10 or dst["layout"] not in ("sqlite", "parquet")
                or dst["direct"] is not True or dst["indexes"] is not True
                or not dst["policy"] or _natural(dst["events"]) != n or dst["order"] != graph["order"]
                or not all(map(is_digest, (src["source"], src["template_digest"], dst["order"], dst["target_root"])))
                or any(src[key] != dst[key] for key in ("source", "period", "templates", "template_digest"))):
            return hold

        devices = set()
        inodes = set()

        def allocated(image, required, optional=()):
            counts = {}
            total = 0
            for row in image["files"]:
                key = _natural(row["device"]), _natural(row["inode"])
                if key in inodes or not is_digest(row["sha256"]) or not _natural(row["length"]):
                    raise ValueError("duplicated or invalid asset")
                devices.add(key[0])
                inodes.add(key)
                if not _natural(row["allocated"]) or not key[1]:
                    raise ValueError("missing allocation or inode")
                total += row["allocated"]
                name = row["role"]
                counts[name] = counts.get(name, 0) + 1
                if counts[name] > 1 and name not in ("segment", "dictionary", "journal", "index"):
                    raise ValueError("duplicate asset")
            if not required.issubset(counts) or set(counts) - required - set(optional):
                raise ValueError("unmatched inventory")
            return total

        original = allocated(src, {"archive", "lineage"} if _natural(graph["history"]) else {"archive"})
        required = {"active", "manifest"}
        if dst["layout"] == "parquet":
            required.add("segment")
        installed = allocated(dst, required, ("dictionary", "journal", "index"))
        d6 = original - _natural(report["fixed"]["source"])
        d10 = installed - _natural(report["fixed"]["target"])
        if d6 <= 0 or d10 <= 0 or not _receipts(directory, report, d10 > d6, allocated):
            return hold
        facts = set()
        extra = attributed = 0
        for row in report["facts"]:
            if (row["kind"] not in ("coverage", "mismatch", "obligation") or row["root"] != dst["target_root"]
                    or not is_digest(row["digest"]) or row["digest"] in facts):
                return hold
            facts.add(row["digest"])
            attributed += _natural(row["allocated"])
            extra += min(row["allocated"], _natural(row["encoded"]))
        if attributed > d10:
            return hold

        margins, seen = [], set()
        for dev in report["devices"]:
            ident = _natural(dev["device"])
            if ident in seen or not _natural(dev["peak"]) or not _natural(dev["next_save"]):
                return hold
            seen.add(ident)
            need = max(dev["peak"], dev["next_save"])
            free, reserve = _natural(dev["free"]), _natural(dev["reserve"])
            single = _natural(dev["indivisible"])
            if not single or reserve < max((free+9)//10, 2*single):
                return hold
            margins.append(free - reserve - need)
        if devices - seen:
            return hold
        fits = d10 - extra <= d6 and min(margins) >= 0
        return dict(decision="within margin" if fits else "regression",
                    original_bytes=original, installed_bytes=installed, d6=d6, d10=d10, extra=extra, events=n,
                    source_per_event=d6/n, target_per_event=d10/n, extra_per_event=extra/n,
                    raw=d10/d6, adjusted=(d10-extra)/d6, margins=margins)
    except INVALID:
        return hold


def direct_review(scope, record, directory=None):
    """One host-side review for the actual conversion, shared by both accelerator reviews."""

    try:
        from scripts.profile_storage import fingerprint
        from oeis_learn.migration_capacity import IMPORT_PHASES

        pins = scope["migration"]
        if (record["version"] != 2 or record["build"] != scope["builds"]["importer"]
                or record["combined"] != scope["builds"]["combined"] or not record["held_out"]):
            return False
        review = record["layout_review"]
        if (pins["layout"] not in ("sqlite", "parquet") or review[pins["layout"]] != "selected"
                or review["sqlite" if pins["layout"] == "parquet" else "parquet"] != "excluded"
                or review["duckdb"] not in ("selected", "excluded", "unavailable")):
            return False
        unique = set()
        for cut in (record["fixture"], *record["held_out"], record["full"]):
            src, dst = cut["source"], cut["target"]
            if (src["source"] in unique or dst["layout"] != pins["layout"] or dst["policy"] != pins["policy"]
                    or dst["engine"] != pins["engine"] or dst["geometry"] != pins["geometry"]
                    or src["producer"] != pins["producer"] or src["catalog"] != record["full"]["source"]["catalog"]
                    or dst["build"] != record["build"] or direct_storage(cut, directory)["decision"] != "within margin"):
                return False
            unique.add(src["source"])
        full = record["full"]["source"]
        if (record["fixture"]["source"]["graph"]["events"] != 401000
                or full["source"] != pins["source"] or full["producer"] != pins["producer"]
                or full["inventory"] != pins["inventory"] or full["graph"]["events"] != 29970545):
            return False
        clocks = record["duration"]
        phases = set(IMPORT_PHASES)
        seconds = clocks["seconds"]
        if (len(clocks["included"]) != len(phases) or set(clocks["included"]) != phases
                or set(seconds) != phases or not all(
                    type(t) in (float, int) and 0 < t < math.inf for t in seconds.values())
                or not all(type(clocks[k]) in (float, int) and 0 <= clocks[k] < math.inf
                           for k in ("machine_seconds", "first_cold_restore_seconds", "approval_wait"))
                or seconds["cold_restore"] != clocks["first_cold_restore_seconds"]
                or not math.isclose(sum(seconds.values()), clocks["machine_seconds"])):
            return False
        installed = record["full"]["target"]
        exports = _document(directory, record["full"]["evidence"]["exports"])
        expected = dict(source_inventory=full["inventory"], build=record["build"], combined=record["combined"],
                        catalog=full["catalog"], decisions=exports["decisions"], timing=fingerprint(clocks),
                        cut=fingerprint(record["full"]), outcome="verified")
        expected.update({k: installed[k] for k in
                         ("engine", "layout", "geometry", "target_root", "policy", "order", "replicas")})
        for name in ("direct", "recovery", "order", "rollback"):
            proof = _document(directory, record["proofs"][name])
            if proof["kind"] != name or any(proof[k] != value for k, value in expected.items()):
                return False
        return True
    except INVALID:
        return False


def variety_accuracy(path):
    """Check one observation per predeclared seed in every cell, independent of speed."""
    from fixtures.storage_variety import SIZES, mixes, evaluate_cell

    cells = {(size, mix): {} for size in SIZES for mix in mixes}
    with path.open() as stream:
        for line in stream:
            item = json.loads(line)
            key, seed = (item["count"], item["mode"]), item["seed"]
            if (type(key[0]) is not int or type(key[1]) is not str or type(seed) is not int
                    or key not in cells or seed in cells[key] or type(item["observations"]) is not int
                    or item["observations"] != key[0] * mixes[key[1]]):
                raise ValueError("changed variety design, missing draws or duplicate seed")
            cells[key][seed] = item["estimate"], item["bytes"]
    return {f"{size}/{mix}": evaluate_cell(series, size) for (size, mix), series in cells.items()}


RETENTION = {
    # The production policy keeps complete receipts in all seven capture
    # configurations. Binary keys and payload reduction are isolated controls.
    "control": dict(terminal=False, hours=0, mode="normal"),
    "binary": dict(terminal=False, hours=0, mode="binary"),
    "disabled": dict(terminal=True, hours=0, mode="normal"),
    "default": dict(terminal=False, hours=24, mode="normal"),
    **{mode: dict(terminal=False, hours=24, mode=mode)
       for mode in ("changed", "expired", "full", "absent", "inaccessible")},
}


def retention_review(cases, revision=None):
    """Match admissions, counters and next learner across all capture policies."""
    import re
    from scripts.profile_workload import is_digest

    try:
        if set(cases) != set(RETENTION):
            return False
        control = cases["control"]
        revision = control["revision"] if revision is None else revision
        if (not re.fullmatch("[0-9a-f]{40}", revision)
                or not all(is_digest(control[k]) for k in ("work", "source"))):
            return False
        for name, settings in RETENTION.items():
            row = cases[name]
            info = row["diagnostics"]
            policy = "terminal-experiment" if settings["terminal"] else ("binary-control" if name == "binary" else "full")
            if (row["settings"] != settings or row["settings"]["terminal"] is not settings["terminal"]
                    or type(row["settings"]["hours"]) is not int or row["revision"] != revision
                    or info["policy"] != policy or info["portable"] is not True
                    or info["portable_next_step"] != info["next_step"] or info["conflicts"] != 2
                    or not all(is_digest(info[k]) and info[k] == control["diagnostics"][k]
                               for k in ("counters", "next_step"))
                    or any(row[k] != control[k] for k in ("work", "source"))
                    or any(info[k] != control["diagnostics"][k] for k in ("failures", "deliveries"))
                    or any(type(info[k]) is not int or info[k] < 0 for k in (
                        "failures", "deliveries", "written", "visible", "expired_visible", "bytes",
                        "raw_count", "raw_bytes", "budget_per_hour", "hours", "resumed_hours",
                        "conflicts", "omitted", "allocated"))
                    or not 0 < info["failures"] < info["deliveries"]
                    or info["omitted"] + info["written"] != info["failures"]
                    or info["hours"] != settings["hours"]
                    or info["resumed_hours"] != settings["hours"] + (7 if name == "changed" else 0)
                    or info["cleanup_stable"] is not True or info["expired_visible"]
                    or info["deferred_cleanup"] is not (name == "inaccessible")
                    or info["budget_per_hour"] != 1 << 20 or info["bytes"] > info["budget_per_hour"]
                    or bool(info["bytes"]) != bool(info["written"])
                    or info["written"] > info["failures"]):
                return False
            # The fixed trace contains both reducible failures and an unclassified
            # one. Hold binary keys fixed when attributing the payload difference.
            expected = cases["disabled" if settings["terminal"] else "control"]["diagnostics"]
            if not info["raw_bytes"] or any(info[k] != expected[k] for k in ("raw_count", "raw_bytes")):
                return False
            if settings["terminal"]:
                if (info["raw_count"] != 1 or info["raw_count"] >= info["failures"]
                        or info["raw_bytes"] >= cases["binary"]["diagnostics"]["raw_bytes"]):
                    return False
            elif info["raw_count"] != info["failures"]:
                return False
            captures = name in ("default", "changed", "expired", "absent")
            if (bool(info["written"]) != captures
                    or bool(info["visible"]) != (name in ("default", "changed", "full"))):
                return False
            for clock in ("cpu_ns", "elapsed_ns"):
                for stage in ("admit", "retry", "read", "save", "restore", "cleanup", "portable"):
                    value = row[clock][stage]
                    if type(value) is not int or value <= 0:
                        return False
        return True
    except INVALID:
        return False


def required_gates(scope, component):
    """Reviewed component and integration evidence. The matrix covers only part of this set."""
    gates = {"peak", "parity", "equal_work", "cpu", "save_restore", "mature_reads", "live_rates",
             "endurance", "portable_recovery", "rollback", "calibration"}
    selected = set(scope["builds"]) if component == "combined" else {component}
    if "importer" in selected:
        gates.update(("install_time", "verified_install"))
    if "live" in selected or "observer" in selected:
        gates.add("live_slopes")
    if "observer" in selected:
        gates.update(("accuracy", "reporting_approval"))
    if "backup" in selected:
        gates.add("backup_peak")
    return sorted(gates)


def _review_reads(measurements):
    """Check the paired SC-008 summaries. Only export counts and timings."""
    from scripts.profile_workload import is_digest, natural

    if not isinstance(measurements["review"], str) or not measurements["review"].strip():
        return None
    summary = dict(training={})
    for arm in ("reference", "candidate"):
        usage = measurements["training"][arm]
        counts = {key: usage[key] for key in ("submissions", "point", "donor")}
        if not all(map(natural, counts.values())) or not counts["submissions"]:
            return None
        summary["training"][arm] = counts

    labels = {"read/1", "read/100", "read/10000"}
    fields = ("pairs", "samples_per_arm", "reference", "observed", "ratio", "orders", "lower", "upper", "unit")
    repeats, work = set(), set()
    for phase in ("calibration", "comparison"):
        cases = measurements[phase]
        calibration = phase == "calibration"
        if set(cases) != labels:
            return None
        summary[phase] = {}
        counts = set()
        for name, case in cases.items():
            metrics = case["metrics"]
            if (case["pass"] is not True or set(metrics) != READ_TAILS or not is_digest(case["work"])
                    or case["work"] != measurements["calibration"][name]["work"]):
                return None
            work.add(case["work"])
            summary[phase][name] = {}
            for key, m in metrics.items():
                n, pairs, orders = m["samples_per_arm"], m["pairs"], m["orders"]
                if (m["metric"] != key or m["decision"] != "diagnostic only" or m["unit"] != "ns"
                        or m["calibration"] is not calibration or m["draws"] != DRAWS or m["seed"] != SEED
                        or not natural(pairs) or pairs not in ((6,) if calibration else (12, 24, 48))
                        or not natural(n) or n < MIN_TAIL_SAMPLES
                        or not isinstance(orders, list) or len(orders) != 2
                        or not all(type(v) in (int, float) and 0 < v < math.inf for v in
                                   (m["reference"], m["observed"], m["ratio"], m["lower"], m["upper"], *orders))
                        or m["lower"] > m["upper"] or m["ratio"] != m["observed"]/m["reference"]):
                    return None
                blocks, remainder = divmod(n, pairs * (8 if key.endswith("_warm") else 1))
                if remainder:
                    return None
                repeats.add(blocks)
                counts.add(pairs)
                summary[phase][name][key] = {k: m[k] for k in fields}
        if len(counts) != 1:
            return None
    return summary if len(repeats) == 1 and len(work) == len(labels) else None


# Minimal result names in the private review. The reviewer checks the underlying
# strata and the stated limits. Counts, measurements and proof roots are retained
# privately, independently of whether a comparison has a favorable outcome.
GATE_RESULTS = {
    "calibration": {"pairs", "orders", "tails"},
    "parity": {"reference", "candidate"},
    "peak": {"peak", "next_save"},
    "equal_work": {"offered", "drain", "save"},
    "cpu": {"wall", "cpu", "cpu_per_attempt"},
    "save_restore": {"save", "restore"},
    "live_rates": RATES,
    "mature_reads": READ_TAILS,
    "endurance": {"duration", "growth"},
    "portable_recovery": {"restore", "continuation"},
    "rollback": {"rollback"},
    "install_time": {"import"},
    "verified_install": {"order", "recovery"},
    "live_slopes": {"repeated", "mixed", "unique"},
    "accuracy": {"error"},
    "reporting_approval": {"approval"},
    "backup_peak": {"peak", "next_save"},
}


def _positive(value):
    return type(value) in (int, float) and 0 < value < math.inf


def _observed(gate, data, pair):
    """Reconcile one complete matched cut. Never pool partial rows across cuts."""
    from scripts.profile_workload import is_digest

    keys = GATE_RESULTS[gate]
    ref, cand = pair["reference"], pair["candidate"]
    if (pair["work"] != data["work"] or not _natural(pair["denominator"])
            or not all(isinstance(side, dict) and set(side) == keys for side in (ref, cand))):
        raise ValueError("incomplete work pair")
    if gate in ("parity", "portable_recovery", "rollback", "verified_install", "reporting_approval"):
        if not all(is_digest(v) for side in (ref, cand) for v in side.values()):
            raise ValueError("missing proof roots")
        agrees = ref == cand and (gate != "parity" or ref["reference"] == ref["candidate"])
        return cand, "within margin" if agrees else "regression"

    def valid(value):
        return _positive(value) or gate in ("accuracy", "endurance") and type(value) in (int, float) and value == 0

    if not all(valid(v) for side in (ref, cand) for v in side.values()):
        raise ValueError("invalid cost or count")
    ratios = {key: cand[key]/ref[key] if ref[key] else cand[key] for key in keys}
    if gate in ("cpu", "save_restore", "live_rates", "install_time"):
        results = []
        for key in keys:
            bounds = pair["bounds"][key]
            low, high, orders = bounds["lower"], bounds["upper"], bounds["orders"]
            count, samples = _natural(bounds["pairs"]), _natural(bounds["samples_per_arm"])
            if (count not in (12, 24, 48) or samples < count or samples % count
                    or key in TAILS and samples < MIN_TAIL_SAMPLES
                    or not isinstance(orders, list) or len(orders) != 2
                    or not all(map(_positive, (low, high, *orders))) or low > high
                    or gate == "install_time" and any(data[k] != bounds[k] for k in ("pairs", "lower", "upper", "orders"))):
                raise ValueError("invalid comparison bounds")
            results.append(_classify(key, low, high, orders, False))
        for result in ("regression", "inconclusive", "within margin", "improved"):
            if result in results:
                return ratios, result
    if gate == "calibration":
        if any(side["pairs"] != 6 or side["orders"] != 2 or _natural(side["tails"]) < MIN_TAIL_SAMPLES
               for side in (ref, cand)):
            raise ValueError("unbalanced calibration")
    if gate == "accuracy":
        return ratios, "within margin" if cand["error"] <= .03 else "regression"
    if gate == "live_slopes":
        limits = dict(repeated=.5, mixed=.75, unique=1.05)
        return ratios, "within margin" if all(ratios[k] <= limits[k] for k in keys) else "regression"
    if gate == "backup_peak" and ratios["peak"] > .70:
        return ratios, "regression"
    if gate == "equal_work" and (ref != cand or not all(_natural(v) for v in ref.values())):
        return ratios, "regression"
    # Diagnostic read costs and operational headroom require the recorded
    # review of the underlying cases. A ratio alone cannot authorize them.
    return ratios, "within margin"


def _gate_evidence(directory, scope, report):
    from scripts.profile_workload import is_digest

    gate, data, claimed = report["gate"], report["measurements"], report["decision"]
    try:
        if (not is_digest(data["work"]) or not isinstance(data["outcomes"], dict)
                or not all(_text(data[key]) for key in ("limits", "provenance", "uncertainty"))
                or not isinstance(data["exclusions"], list) or not all(map(_text, data["exclusions"]))
                or data["findings"] != [] or not isinstance(data["raw"], list) or not data["raw"]
                or len(data["raw"]) != len(set(data["raw"]))):
            return False
        if claimed in ("within margin", "improved"):
            reviewed = data["reviewed"]
            if (not _text(reviewed["by"]) or not _text(reviewed["rationale"]) or reviewed["decision"] != claimed
                    or reviewed["raw"] != data["raw"] or reviewed["work"] != data["work"]):
                return False
        decisions = []
        samples = {}
        for key in data["raw"]:
            raw = _document(directory, key)
            if (raw["study"] != scope["targets"][report["target"]] or raw["gate"] != gate
                    or raw["build"] != scope["builds"][report["component"]] or raw["work"] != data["work"]
                    or raw["combined"] != scope["builds"]["combined"] or raw["reference"] != scope["reference"]
                    or not isinstance(raw["observations"], list) or not raw["observations"]):
                return False
            for pair in raw["observations"]:
                name = pair.get("stratum", "all")
                if not _text(name) or name in samples:
                    return False
                samples[name], decision = _observed(gate, data, pair)
                decisions.append(decision)
        expected = samples["all"] if set(samples) == {"all"} else samples
        if (data["outcomes"] != expected or any(type(v) is bool for v in data["outcomes"].values())):
            return False
        # Keep inconclusive attempts in history, including human holds. A
        # claimed win requires favorable evidence in every required cut.
        disposition = next(x for x in ("regression", "inconclusive", "within margin", "improved") if x in decisions)
        return claimed in (disposition, "inconclusive")
    except INVALID:
        return False


def release_record(directory):
    """Check the private review ledger. No individual observation can authorize a change."""
    import re
    from scripts.profile_workload import is_digest

    hold = dict(keep_reference=True, review_complete=False, deployment_approved=False, reason="incomplete release review")
    try:
        ledger = json.loads((directory / "release.json").read_bytes(), object_pairs_hook=_unique_fields)
        scope, history = ledger["scope"], ledger["history"]
        builds, targets = scope["builds"], scope["targets"]
        if (ledger["version"] != 2 or scope["reference"] != REFERENCE
                or set(targets) != {"cpu", "hip"} or not all(map(is_digest, targets.values()))
                or targets["cpu"] == targets["hip"] or not isinstance(ledger["findings"], list)
                or not {"combined", "importer"}.issubset(builds)
                or not set(builds) <= {"combined", "importer", "live", "backup", "observer"}
                or any(not re.fullmatch("[0-9a-f]{40}", rev) or rev == REFERENCE for rev in builds.values())
                or type(scope["native_import"]) is not bool):
            return hold

        # Both training targets share the one reviewed host conversion.
        record = _document(directory, scope["migration"]["evidence"])
        if not direct_review(scope, record, directory):
            return hold

        def review(component, target, gate, attempts, reads):
            if not isinstance(attempts, list) or not attempts:
                return "missing"
            for number, attempt in enumerate(attempts):
                report = _document(directory, attempt["report"])
                if (report["scope"] != scope or report["component"] != component or report["target"] != target
                        or report["gate"] != gate or not report["measurements"]
                        or not isinstance(report["measurements"], dict) or not _gate_evidence(directory, scope, report)):
                    return "unmatched evidence"
                decision = report["decision"]
                if decision not in ("improved", "within margin", "regression", "inconclusive"):
                    return "invalid decision"
                if not all(isinstance(attempt[k], str) and (not number or attempt[k].strip())
                           for k in ("fix", "response")):
                    return "unexplained retest"
                if (component in ("live", "combined") and gate in ("parity", "portable_recovery")
                        and not retention_review(report["measurements"].get("retention", {}), builds[component])):
                    return "missing or unmatched retention evidence"
                if gate == "install_time":
                    result = report["measurements"]
                    orders = result["orders"]
                    if (result["calibration"] is not False or result["metric"] != "import"
                            or result["pairs"] not in (12, 24, 48) or result["draws"] != DRAWS
                            or result["seed"] != SEED or len(orders) != 2
                            or not all(type(v) in (int, float) and 0 < v < math.inf
                                       for v in (result["lower"], result["upper"], *orders))
                            or result["lower"] > result["upper"]
                            or _classify("import", result["lower"], result["upper"], orders, False) != decision):
                        return "invalid install comparison"
            if decision not in ("within margin", "improved"):
                return decision
            if gate == "mature_reads":
                summary = _review_reads(report["measurements"])
                if decision != "within margin" or summary is None:
                    return "invalid mature read review"
                reads[target] = summary
            if gate == "install_time" and scope["native_import"] and decision != "improved":
                return "no strict engine win"

        components, expected = {}, set()
        for component in builds:
            problems, reads = {}, {}
            for target in targets:
                for gate in required_gates(scope, component):
                    key = f"{component}/{target}/{gate}"
                    expected.add(key)
                    try:
                        issue = review(component, target, gate, history.get(key), reads)
                    except INVALID:
                        issue = "invalid evidence"
                    if issue:
                        problems[f"{target}/{gate}"] = issue
            components[component] = dict(ready=not problems, issues=problems, mature_reads=reads)
        pending = bool(ledger["findings"] or set(history) - expected)
        complete = not pending and all(v["ready"] for v in components.values())
        return dict(components=components, unresolved=pending, review_complete=complete,
                    deployment_approved=False, keep_reference=not complete)
    except INVALID:
        return hold


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pilot", action="store_true")
    mode.add_argument("--evidence-pilot", action="store_true", help="summarize matched CPU evidence diagnostics")
    mode.add_argument("--release", action="store_true", help="check a private release evidence ledger")
    mode.add_argument("--paired-only", action="store_true", help="reconstruct diagnostic ratios only")
    parser.add_argument("--calibration", type=Path, help="required to evaluate a candidate comparison")
    args = parser.parse_args()
    if args.release:
        report = release_record(args.directory)
    elif args.paired_only:
        report = paired_only(args.directory)
    elif args.evidence_pilot:
        report = evidence_pilot(args.directory)
    elif args.pilot:
        report = pilot_report(args.directory)
    else:
        try:
            design = json.loads((args.directory / "design.json").read_text())
            if args.calibration:
                frozen = json.loads((args.calibration / "design.json").read_text())
                if frozen != design or not assess_matrix(args.calibration, design, calibration=True)["pass"]:
                    parser.error("unmatched or unresolved reference calibration")
            if design.get("purpose") == "reference rates":
                report = assess_rates(args.directory, design)
            else:
                report = assess_matrix(args.directory, design, calibration=args.calibration is None)
        except INVALID:
            report = held("unavailable design or observation")
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
