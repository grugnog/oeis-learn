"""Reconcile a private release ledger against frozen studies and matched direct imports."""

import json
import math
import re

from scripts.profile_workload import is_digest
from scripts.storage_cut import (INVALID, REFERENCE, direct_review, engine_review, _document, _natural, _text,
                                 _unique_fields)
from scripts.storage_study import (DRAWS, SEED, MIN_TAIL_SAMPLES, RATES, READ_TAILS, TIMED, accuracy, import_arms,
                                   required_cells, study_designs, timings)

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
    if component == "combined" or "live" in selected or "observer" in selected:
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
    "calibration": {"wall", "cpu", "cpu_per_attempt", "save", "restore"} | RATES,
    "parity": {"reference", "candidate"},
    "peak": {"peak", "next_save"},
    "equal_work": {"offered", "drain", "save"},
    "cpu": {"wall", "cpu", "cpu_per_attempt"},
    "save_restore": {"save", "restore"},
    "live_rates": RATES,
    "mature_reads": READ_TAILS,
    "endurance": {"duration", "growth", "initial", "retained", "saves", "steps_after", "final_stop"},
    "portable_recovery": {"restore", "continuation"},
    "rollback": {"rollback"},
    "install_time": {"import"},
    "verified_install": {"order", "recovery"},
    "live_slopes": {"growth", "seconds"},
    "accuracy": {"cells", "seeds", "largest_bytes"},
    "reporting_approval": {"approval"},
    "backup_peak": {"peak", "next_save"},
}


def _positive(value):
    return type(value) in (int, float) and 0 < value < math.inf


def _worst(results):
    return next(x for x in ("regression", "inconclusive", "within margin", "improved") if x in results)


def _timed(gate, pair, design, imports, data):
    name = pair["stratum"]
    metrics = GATE_RESULTS[gate]
    if gate == "calibration":
        if name in imports:
            metrics = {"import"}
        elif name.endswith("/time"):
            metrics = RATES
        else:
            metrics = GATE_RESULTS["cpu"] | GATE_RESULTS["save_restore"]
    build = imports.get(name, REFERENCE)
    measured = timings(pair, metrics, design, build, calibration=gate == "calibration")
    if gate == "mature_reads":
        aa = pair["control"]
        calibration = timings(aa, metrics, design, build, calibration=True)
        if (aa["stratum"] != name or aa["work"] != pair["work"] or not _natural(aa["denominator"])
                or data["comparison"][name]["metrics"] != measured or data["calibration"][name]["metrics"] != calibration
                or any(r["decision"] != "diagnostic only" for phase in (measured, calibration) for r in phase.values())):
            raise ValueError("unmatched diagnostic tails")
        decision = "within margin"
    else:
        decision = _worst([r["decision"] for r in measured.values()])
    return {k:r["ratio"] for k,r in measured.items()}, decision


def _observed(gate, pair):
    """Reconcile one complete matched cut. Never pool partial rows across cuts."""
    keys = GATE_RESULTS[gate]
    ref, cand = pair["reference"], pair["candidate"]
    if not all(isinstance(side, dict) and set(side) == keys for side in (ref, cand)):
        raise ValueError("incomplete work pair")
    if gate in ("parity", "portable_recovery", "rollback", "verified_install", "reporting_approval"):
        if not all(is_digest(v) for side in (ref, cand) for v in side.values()):
            raise ValueError("missing proof roots")
        agrees = ref == cand and (gate != "parity" or ref["reference"] == ref["candidate"])
        return cand, "within margin" if agrees else "regression"

    if gate == "endurance":
        for side in (ref,cand):
            if (not _positive(side["duration"]) or not is_digest(side["final_stop"])
                    or _natural(side["saves"]) < 2 or _natural(side["steps_after"]) < 1
                    or _natural(side["retained"])-_natural(side["initial"]) != _natural(side["growth"])):
                raise ValueError("unmeasured endurance growth or missing save")
    elif not all(_positive(v) for side in (ref, cand) for v in side.values()):
        raise ValueError("invalid cost or count")
    ratios = {k:cand[k] if not ref[k] or isinstance(ref[k], str) else cand[k]/ref[k] for k in keys}
    if gate == "live_slopes":
        if pair["denominator"] != 65536 or not all(_natural(side["growth"]) for side in (ref,cand)):
            raise ValueError("unmatched growth or attempt count")
        limit = dict(repeated=.5, mixed=.75, unique=1.05)[pair["stratum"]]
        return ratios, "within margin" if ratios["growth"] <= limit else "regression"
    if gate == "backup_peak" and ratios["peak"] > .70:
        return ratios, "regression"
    if gate == "equal_work" and (ref != cand or not all(_natural(v) for v in ref.values())):
        return ratios, "regression"
    return ratios, "within margin"


def gate_evidence(directory, scope, report, design, record):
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
        component = report["component"]
        if (component in ("live", "combined") and gate in ("parity", "portable_recovery")
                and not retention_review(data.get("retention", {}), scope["builds"][component])):
            return False
        if gate == "mature_reads" and _review_reads(data) is None:
            return False
        imports = {}
        if component in ("combined","importer") and gate in ("install_time","calibration"):
            imports = import_arms(directory, scope, record, calibration=gate == "calibration")
        expected = required_cells(gate, design, imports)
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
                name = pair["stratum"]
                if (name not in expected or name in samples or pair["work"] != data["work"]
                        or gate != "accuracy" and not _natural(pair["denominator"])):
                    return False
                if gate in TIMED:
                    samples[name], decision = _timed(gate, pair, design, imports, data)
                elif gate == "accuracy":
                    samples[name] = accuracy(directory, scope, raw["build"], pair)
                    decision = "within margin"
                else:
                    samples[name], decision = _observed(gate, pair)
                decisions.append(decision)
        if (set(samples) != expected or data["outcomes"] != samples
                or any(type(v) is bool for cell in data["outcomes"].values() for v in cell.values())):
            return False
        return claimed in (_worst(decisions), "inconclusive")
    except INVALID:
        return False


def release_record(directory):
    """Check the private review ledger. No individual observation can authorize a change."""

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
                or ("observer" in scope) != ("observer" in builds)
                or type(scope["native_import"]) is not bool):
            return hold

        # Both training targets share the one reviewed host conversion.
        record = _document(directory, scope["migration"]["evidence"])
        if not direct_review(scope, record, directory):
            return hold

        studies = {target:study_designs(directory, scope, target) for target in targets}
        replacing = engine_review(scope, directory)["disposition"] == "replace"

        def review(component, target, gate, attempts, reads):
            if not isinstance(attempts, list) or not attempts:
                return "missing"
            for number, attempt in enumerate(attempts):
                report = _document(directory, attempt["report"])
                if (report["scope"] != scope or report["component"] != component or report["target"] != target
                        or report["gate"] != gate or not report["measurements"]
                        or not isinstance(report["measurements"], dict)
                        or not gate_evidence(directory, scope, report, studies[target][component], record)):
                    return "unmatched evidence"
                decision = report["decision"]
                if decision not in ("improved", "within margin", "regression", "inconclusive"):
                    return "invalid decision"
                if not all(isinstance(attempt[k], str) and (not number or attempt[k].strip())
                           for k in ("fix", "response")):
                    return "unexplained retest"
            if decision not in ("within margin", "improved"):
                return decision
            if gate == "mature_reads":
                summary = _review_reads(report["measurements"])
                if decision != "within margin" or summary is None:
                    return "invalid mature read review"
                reads[target] = summary
            if gate == "install_time" and replacing and decision != "improved":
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
