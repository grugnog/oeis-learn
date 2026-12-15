"""Trace and acceptance calculations for the Spec 005 review."""

from collections import Counter, defaultdict
from fractions import Fraction
from functools import cache
import math
from pathlib import Path
import re
import runpy
from statistics import median


MODES = ("reference", "device")
SAMPLE_PHASES = (
    "sample", "prefill", "grammar_mask", "grammar_step", "cache_compaction", "decode_step",
    "decode_boundary", "decode_final_history",
)


@cache
def window_accounting():
    # The workstation controller also runs outside the installed learner image.
    source = Path(__file__).resolve().parents[1] / "src/oeis_learn/discovery_windows.py"
    return runpy.run_path(str(source))


def phases_ns(endpoint):
    phases = endpoint["coordinator_timing"]["phase_ns"]
    return sum(phases.get(name, [0])[0] for name in SAMPLE_PHASES)


def discovery_window(arm):
    start, end = arm["start"], arm["end"]
    session = start["coordinator_timing"]["session_start_ns"]
    if end["coordinator_timing"]["session_start_ns"] != session:
        raise ValueError("discovery endpoints span different sampler sessions")
    measures = window_accounting()["window"](start, end)
    seconds = measures["active_seconds"]
    tokens = end["decoded_tokens"] - start["decoded_tokens"]
    ns = phases_ns(end) - phases_ns(start)
    if not math.isfinite(seconds) or seconds <= 0 or measures["proposals"] <= 0 or tokens <= 0 or ns <= 0:
        raise ValueError("missing or nonpositive discovery denominator or sampler time")
    failures = arm["after"]["worker_failures"] - arm["opening"]["worker_failures"]
    fallbacks = arm["after"]["model_writer"]["fallbacks"]
    if failures < 0 or fallbacks < 0:
        raise ValueError("writer or worker failure counter reset")
    before_causes = arm["opening"].get("worker_failure_causes", {})
    causes = {key: count - before_causes.get(key, 0)
              for key, count in arm["after"].get("worker_failure_causes", {}).items()
              if key != "from_generation"}
    if any(n < 0 for n in causes.values()):
        raise ValueError("worker failure cause counter reset")
    measures.update(worker_failures=failures, worker_failure_causes=causes, writer_fallbacks=fallbacks,
                    decoded_tokens=tokens, decoded_tokens_per_second=tokens / seconds, sampler_wall_ns=ns,
                    sampler_ns_per_token=ns / tokens, clean=arm["clean"], reopened=arm["reopened"])
    return measures


def alternating(index):
    return list(MODES if index % 2 else reversed(MODES))


def status(value, reason=None, **metrics):
    return dict(status=value, reason=reason, **metrics)


def fixed_decision(trace, replay):
    if trace and trace.get("failure"):
        return status("incomplete", trace["failure"])
    if trace and trace.get("incomplete"):
        return status("incomplete", trace["incomplete"])
    if replay and replay.get("failure"):
        return status("failed", replay["failure"])
    if replay and replay.get("incomplete"):
        return status("incomplete", replay["incomplete"])
    if trace is None or replay is None:
        return status("incomplete", "fixed trace or replay missing")
    try:
        for mode in MODES:
            if not 0 < trace[mode]["waits"] or not 0 < trace[mode]["steps"]:
                raise ValueError("trace has no verified decoding work")
        trace_waits = {mode: Fraction(trace[mode]["waits"], trace[mode]["steps"]) for mode in MODES}
        if trace["device"]["max_group"] < 2 or trace_waits["device"] >= trace_waits["reference"]:
            return status("failed", "trace did not show fewer waits with successive device choices")
        if len(replay["pairs"]) != 5:
            return status("incomplete", "five warmed sampler pairs required")
        savings = []
        waits = dict.fromkeys(MODES, 0)
        steps = dict.fromkeys(MODES, 0)
        for index, pair in enumerate(replay["pairs"], 1):
            if pair["order"] != alternating(index):
                return status("failed", "fixed pair did not follow the alternating order")
            r, c = (pair[mode]["ordinary"] for mode in MODES)
            if any(r[key] != c[key] for key in ("tokens", "steps")) or c["max_group"] < 2:
                return status("failed", "fixed work changed or had no multi-choice group")
            if any(min(row[key] for key in ("tokens", "steps", "elapsed_ns", "waits")) <= 0 for row in (r, c)):
                raise ValueError("empty fixed sampler timing")
            for mode, row in zip(MODES, (r, c), strict=True):
                waits[mode] += row["waits"]
                steps[mode] += row["steps"]
            times = [Fraction(row["elapsed_ns"], row["tokens"]) for row in (r, c)]
            savings.append(float(100 * (times[0] - times[1]) / times[0]))
        rates = {mode: waits[mode] / steps[mode] for mode in MODES}
    except (ArithmeticError, KeyError, TypeError, ValueError) as error:
        return status("incomplete", str(error))
    passed = median(savings) > 0 and rates["device"] < rates["reference"]
    return status("passed" if passed else "failed",
                  None if passed else "fixed sampler timing or wait count missed its gate",
                  per_pair_savings_percent=savings, median_savings_percent=median(savings),
                  round_trips_per_step=rates)


def discovery_decision(stages):
    pairs, rates, gains, failed = [], [], [], []
    incomplete = False
    for index in range(1, 4):
        pair = stages.get(f"pair{index}")
        if pair is None or pair.get("incomplete"):
            incomplete = True
            continue
        if pair.get("failure"):
            failed.append(f"pair {index}: {pair['failure']}")
            continue
        if pair.get("order") != alternating(index):
            failed.append(f"pair {index}: wrong writer order")
        try:
            left, right = (pair[mode]["opening"]["checkpoint_digest"] for mode in MODES)
            if left != right:
                failed.append(f"pair {index}: different starting checkpoint")
            metrics = {mode: discovery_window(pair[mode]) for mode in MODES}
        except (KeyError, TypeError, ArithmeticError, ValueError):
            incomplete = True
            continue
        r, c = (Fraction(value["proposals"]) / Fraction(str(value["active_seconds"])) for value in metrics.values())
        gain = 100 * (c - r) / r
        pairs.append(dict(index=index, order=pair["order"], arms=metrics, gain_percent=float(gain)))
        rates.append(r)
        gains.append(gain)
        if gain <= 0:
            failed.append(f"pair {index}: gain was not positive")
        for mode, row in metrics.items():
            if not row["clean"] or not row["reopened"] or not pair[mode].get("bundle"):
                failed.append(f"pair {index} {mode}: clean publication or reopen failed")
            if row["worker_failures"] or row["writer_fallbacks"]:
                failed.append(f"pair {index} {mode}: worker failure or fallback")
    if incomplete or len(gains) < 3:
        return status("failed" if failed else "incomplete", "one or more discovery pairs unavailable",
                      pairs=pairs, failures=failed)
    spread = 100 * (max(rates) - min(rates)) / median(rates)
    gain = median(gains)
    if gain <= max(2, spread):
        failed.append("median gain did not exceed both 2% and reference spread")
    return status("failed" if failed else "passed", failed[0] if failed else None,
                  pairs=pairs, failures=failed, median_gain_percent=float(gain),
                  reference_spread_percent=float(spread))


def decision(stages):
    checks = stages.get("checks", {})
    criteria = {}
    for key, names in (("SC-001", ("grammar",)), ("SC-002", ("draws", "resume")), ("SC-003", ("faults",))):
        values = [checks.get(name) for name in names]
        result = "failed" if False in values else "passed" if all(v is True for v in values) else "incomplete"
        reason = (checks.get("failure") or checks.get("incomplete")) if result != "passed" else None
        criteria[key] = status(result, reason)
    criteria["SC-004"] = fixed_decision(stages.get("trace"), stages.get("fixed"))
    criteria["SC-005"] = discovery_decision(stages)
    seals = stages.get("input_recheck")
    accepted = all(value["status"] == "passed" for value in criteria.values()) and seals is True
    return dict(decision="recommend-device" if accepted else "keep-reference",
                criteria=criteria, input_recheck=seals)


TRACE_PHASES = {
    "prefill": "setup",
    "decode_mask_upload": "legality_upload",
    "decode_choice_readback": "completion",
    "decode_boundary": "completion",
    "decode_compaction_indices": "compaction",
    "cache_compaction": "compaction",
    "decode_final_history": "final_history",
    "harness_fence": "harness_fence",
}


def summarize_trace(events):
    """Count HIP host waits in sampled ranges and keep physical copies separate."""
    events = [event for event in events if event.get("ph") == "X"]
    ranges = [(event["ts"], event["ts"] + event.get("dur", 0), event["name"].removeprefix("oeis."))
              for event in events if event["name"].startswith("oeis.")]
    samples = [(start, end) for start, end, name in ranges if name == "sample"]
    phases = [(start, end, TRACE_PHASES[name]) for start, end, name in ranges if name in TRACE_PHASES]
    widths = sorted((start, name.rsplit(".", 1)[1]) for start, _, name in ranges if name.startswith("decode_live."))
    if not samples:
        raise ValueError("trace lacks a sampler range")

    def sample_at(time):
        return next((start for start, end in samples if start <= time < end), None)

    def phase_at(time):
        region = next(((label, start) for start, end, label in phases if start <= time < end), None)
        return region or (("decode", time) if sample_at(time) is not None else ("outside", time))

    synchronizations = Counter()
    copies = defaultdict(lambda: defaultdict(Counter))
    boundaries = set()
    hidden = 0
    launches = {}
    by_live_rows = defaultdict(Counter)
    kernels = 0
    for event in sorted(events, key=lambda value: value["ts"]):
        name, timestamp, args = event["name"], event["ts"], event.get("args", {})
        category = event.get("cat", "").lower()
        phase, start = phase_at(timestamp)
        sample_start = sample_at(timestamp)
        if name.startswith(("hip", "cuda")) and ("runtime" in category or "driver" in category):
            lower = name.lower()
            if "launchkernel" in lower and sample_start is not None:
                width = next((w for t, w in reversed(widths) if sample_start <= t <= timestamp), "prefill")
                if args.get("correlation") is not None:
                    launches[args["correlation"]] = width
                by_live_rows[width]["launches"] += 1
            if "synchronize" in lower or ("memcpy" in lower and "async" not in lower):
                synchronizations[phase] += 1
                if phase == "completion":
                    boundaries.add(start)
                elif phase == "decode":
                    hidden += 1
        if category == "kernel" and (sample_start is not None or args.get("correlation") in launches):
            width = launches.get(args.get("correlation"), "unattributed")
            kernels += 1
            by_live_rows[width]["kernels"] += 1
            by_live_rows[width]["kernel_us"] += event.get("dur", 0)
        if category == "gpu_memcpy":
            match = re.search(r"[HD]to[HD]", name, re.I)
            direction = next((key for key in ("HtoD", "DtoH", "DtoD") if match and key.lower() == match[0].lower()),
                             "unknown")
            copies[phase][direction]["count"] += 1
            size = args.get("bytes", args.get("Bytes"))
            if isinstance(size, (int, float)):
                copies[phase][direction]["bytes"] += size
    return dict(waits=len(boundaries) + hidden, completion_waits=len(boundaries), hidden_waits=hidden,
                synchronizations=dict(synchronizations),
                copies={phase: {kind: dict(row) for kind, row in values.items()} for phase, values in copies.items()},
                kernels=kernels, by_live_rows={width: dict(row) for width, row in by_live_rows.items()})
