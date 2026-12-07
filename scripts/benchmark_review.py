"""Offline review of a full workstation capture. All rates use learner report boundaries."""

from collections import Counter
import json


def read(directory, name):
    path = directory / name
    return json.loads(path.read_text()) if path.is_file() else {}


def window_rates(rows):
    whole, filtered = Counter(), Counter()
    exclusions, blocks = [], []
    block = Counter()
    # These exclusive child spans used to be charged directly to sample.
    sample_phases = ("sample", "prefill", "grammar_mask", "grammar_step", "cache_compaction", "decode_step")
    def snapshot(row):
        timing = row["coordinator_timing"]
        return dict(seconds=row["elapsed_seconds"], submissions=sum(s["submitted"] for s in row["proposal_sources"].values()),
                    tokens=row["decoded_tokens"], updates=row["training_metrics"]["optimizer_steps"],
                    full_ids=row["solved_full"], publications=row["save_generation"], collections=timing["full_gc"]["collections"],
                    sampling_ns=sum(timing["phase_ns"].get(p, (0,))[0] for p in sample_phases))

    def rates(totals):
        def ratio(n, d):
            return n / d if d else None
        seconds, tokens, submissions = (totals[k] for k in ("seconds", "tokens", "submissions"))
        return dict(totals=dict(totals), submissions_per_second=ratio(submissions, seconds),
                    decoded_tokens_per_second=ratio(tokens, seconds), optimizer_steps_per_second=ratio(totals["updates"], seconds),
                    sampling_us_per_token=ratio(totals["sampling_ns"], tokens * 1000),
                    full_ids_per_hour=ratio(3600 * totals["full_ids"], seconds),
                    full_ids_per_million_submissions=ratio(1e6 * totals["full_ids"], submissions))

    session = rows[0].get("coordinator_timing", {}).get("session_start_ns")
    if session is None or any(r.get("coordinator_timing", {}).get("session_start_ns") != session or
                              "full_gc" not in r["coordinator_timing"] for r in rows):
        return dict(unavailable="Comparable per-report GC and coordinator session counters are required.")
    if "sample" not in rows[-1]["coordinator_timing"]["phase_ns"]:
        return dict(unavailable="Program-sampling phase counters are missing.")
    previous = snapshot(rows[0])
    for row in rows[1:]:
        current = snapshot(row)
        delta = {k: v - previous[k] for k, v in current.items()}
        previous = current
        if not any(delta.values()):
            continue
        if delta["seconds"] <= 0 or min(delta.values()) < 0:
            raise ValueError("A cumulative benchmark counter moved backwards or changed at a duplicate timestamp.")
        reasons = [k for k in ("publications", "collections") if delta[k]]
        if delta["seconds"] >= 10:
            reasons.append("report_gap")
        whole.update(delta)
        block.update(delta)
        if block["seconds"] >= 300:
            blocks.append(rates(block))
            block.clear()
        if reasons:
            exclusions.append(dict(end_elapsed_seconds=current["seconds"], seconds=delta["seconds"], reasons=reasons))
        else:
            filtered.update(delta)
    if block:
        blocks.append(rates(block))
    return dict(whole=rates(whole), excluding_pause_intervals=rates(filtered), excluded_intervals=exclusions,
                five_minute_blocks=blocks)


def throttle_residency(report, start_ns, end_ns):
    path = report / "lifecycle.jsonl"
    if not path.is_file() or start_ns is None or end_ns is None:
        return None
    first, last = None, None
    with path.open() as f:
        for line in f:
            row = json.loads(line)
            if start_ns <= row["monotonic_ns"] <= end_ns:
                metrics = row.get("hardware", {}).get("amdgpu_metrics") or {}
                if values := metrics.get("throttle_residency"):
                    if first is None:
                        first = values
                    else:
                        last = values
    if last is None:
        return None
    return {k: v - first[k] if v is not None and first.get(k) is not None and v >= first[k] else None
            for k, v in last.items()}


def summarize(report):
    result = read(report, "result.json")
    summary = read(report, "system-summary.json")
    timing = summary.get("coordinator_timing", {})
    ordinary = read(report, "ordinary-outcome.json")
    traces = read(report, "recovery.json")
    plan = read(report, "full-benchmark.json")
    findings = []
    env = read(report, "environment.json")
    before = read(report, "before.json")
    review = dict(collection=result, ordinary_run=ordinary or None, findings=findings,
                  identity={k: env.get(k) for k in ("revision", "collector_revision", "image", "gpu_device")},
                  opening={k: before.get(k) for k in ("run_id", "save_generation", "checkpoint_digest", "catalog_revision")},
                  recovery_seconds=read(report, "first-live.json").get("progress", {}).get("recovery_seconds"),
                  visible_index=read(report, "visible-index.json") or None)
    if not result.get("complete"):
        findings.append("Collection incomplete. Inspect the recorded error and retained measurements.")
    if not ordinary.get("complete"):
        findings.append("The ordinary run has no verified clean stop and advancing final publication.")
    if summary:
        def delta(a, b, key):
            if key in a and key in b:
                return {k: v - a[key].get(k, 0) for k, v in b[key].items() if k != "from_generation"}
        stream = report / "system-progress-recovered.jsonl"
        if not stream.exists():
            stream = report / "system-progress.jsonl"
        with stream.open() as f:
            rows = [json.loads(line)["progress"] for line in f]
        a, b = rows[0], rows[-1]
        causes = delta(a, b, "worker_failure_causes")
        source_errors = b["source_errors"] - a["source_errors"] if "source_errors" in a and "source_errors" in b else None
        review["throttle_residency_delta"] = throttle_residency(
            report, a.get("coordinator_timing", {}).get("monotonic_ns"), b.get("coordinator_timing", {}).get("monotonic_ns"))
        phases = sorted(timing.get("phase_ns", {}).items(), key=lambda p: -p[1][0])
        review.update(rates=window_rates(rows), exclusive_phases=[
            dict(phase=p, wall_seconds=pair[0]/1e9, thread_cpu_seconds=pair[1]/1e9,
                 percent_of_window=100 * pair[0]/1e9/summary["active_seconds"]) for p, pair in phases],
            worker_failures=summary["worker_failures"], worker_failure_causes=causes, source_errors=source_errors,
            full_gc=timing.get("full_gc"), polling=timing.get("worker_polling"),
            publications=summary["publications"], longest_report_gap_seconds=summary["longest_live_report_gap_seconds"],
            gpu_busy_percent=summary["gpu"]["gpu_busy_percent"], available_memory_kib=summary["available_memory_kib"],
            memory=summary.get("memory_pressure"), proposals_by_source={
                source: {k: v - a["proposal_sources"].get(source, {}).get(k, 0) for k, v in counts.items()}
                for source, counts in b["proposal_sources"].items()})
        if review["rates"].get("unavailable"):
            findings.append(review["rates"]["unavailable"])
        if source_errors:
            findings.append(f"{source_errors} source errors occurred in the ordinary window.")
        if summary["worker_failures"] and (causes is None or summary["worker_failures"] != sum(
                causes.get(k, 0) for k in ("solver_wall_timeout", "stateful_wall_timeout"))):
            findings.append("Some worker failures were outside the recorded wall-time limits or lack a cause.")
        if not summary["publications"]:
            findings.append("No routine publication occurred during the measured window.")
        if any(i["reasons"] == ["report_gap"] for i in review["rates"].get("excluded_intervals", [])):
            findings.append("A report gap of at least ten seconds had no recorded publication or completed full GC.")
        if any((summary.get("memory_pressure", {}).get("cgroup_events") or {}).get(k, 0)
               for k in ("oom", "oom_kill")):
            findings.append("The learner cgroup recorded an out-of-memory event.")
    handoff_path = traces.get("handoff_window")
    review["handoff_window"] = handoff_path
    if handoff_path:
        handoffs = read(report / handoff_path, "system-summary.json")["worker_handoffs"]["counts"]
        probes = handoffs.get("indexed_probes_sampled", 0)
        evaluations = handoffs.get("indexed_evaluations_sampled")
        review["indexed_cache"] = dict(sampled_probes=probes, native_evaluations=evaluations,
                                       sampled_hit_fraction=(probes-evaluations)/probes
                                       if probes and evaluations is not None and 0 <= evaluations <= probes else None)
    attempts = {p.parent.name: read(p.parent, p.name) for p in sorted(report.glob("trace-retry-*/diagnostic-outcome.json"))}
    review["diagnostic_attempts"] = attempts
    for name, outcome in attempts.items():
        if not outcome["complete"]:
            findings.append(f"Diagnostic attempt {name} failed: {outcome['error']}")
    pauses = read(report, "pause-samples.json")
    if pauses.get("error"):
        findings.append("Passive thread sampling was incomplete. See pause-samples.json.")
    if not (report / "retention.json").is_file():
        findings.append("The requested opening/ending retention comparison is missing.")
    review.update(trace_locations=traces.get("accepted_traces", {}), hardware_calibration=read(report, "roofline-status.json") or None,
                  retention=read(report, "retention.json").get("change"), retention_panel=plan.get("retention_panel") or "first 32 distinct opening archive IDs",
                  retention_unavailable=(read(report, "retention.json").get("unavailable")
                                         or read(report, "retention-error.json").get("error")),
                  passive_pause_events=len(pauses["events"]) if "events" in pauses else None)
    return review
