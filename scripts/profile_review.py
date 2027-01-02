"""Compact, allowlisted, versioned profile handoff and offline review (stdlib)."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import zipfile

import profile_workload as workload

LIMIT = 30 * 1024**2
EXPANDED = 256 * 1024**2
TABLES = ("windows", "timeline", "diagnostics", "capacity", "opportunities")
MEMBERS = ("manifest.json", "review.md", *(name + ".jsonl" for name in TABLES))
KINDS = ("system", "python", "native", "rocm", "training", "calibration")
STATUSES = ("completed", "limited", "failed", "interrupted")
PERF_REASONS = ("tool", "targets", "container", "mapping", "record_start", "recording", "record_exit",
                "record_timeout", "empty_recording", "script", "script_timeout", "no_samples", "sampled")
KERNEL_GROUPS = ("attention", "gemm", "normalization", "softmax", "optimizer", "indexing", "reduction",
                 "copy", "elementwise", "unresolved")
SAMPLE_STAGES = ("recovery", "warmup", "measure", "save")
POOLS = ("fast", "solver", "check")
MATCHING_MODES = ("full", "visible-only", "disabled")
RATES = {"proposals_per_second": "proposals", "tokens_per_second": "decoded_tokens",
         "steps_per_second": "optimizer_steps"}
REASONS = {"interval only", "CPU samples unavailable", "invalid Python trace", "py-spy unavailable",
           "perf unavailable", "partial calibration", "split measurement", "limited perf coverage", "missing device activity", "shapes unavailable", "dependency unavailable", "cancelled",
           "truncated final record"}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def numbers(row, names):
    return {key: row[key] for key in names if type(row.get(key)) in (int, float) and math.isfinite(row[key])}


def sha(data):
    return hashlib.sha256(data).hexdigest()


# Export numeric fields from known counter families only. Raw names, path
# fragments, symbols, process identities and exception messages stay local.
FAMILIES = re.compile(
    r"verified_(?:files|file_bytes|integrity_ns|imported_events|imported_blocks|template_keys|template_logical_bytes)|"
    r"reused_verified_file_bytes|evidence_(?:written|reused)_bytes|new_work_image_bytes|bundle_written_bytes|"
    r"evidence_(?:(?:inventory|bounds|paths|metadata|digest|copy)_ns|digest_hits|digest_misses|repairs|files)|"
    r"checkpoint_(?:ledger|references|pack|prefetch|expand)_(?:cpu_ns|in_blocks|out_blocks)|"
    r"checkpoint_(?:prefetch_bytes|queued_bytes|(?:background|background_cpu|wait|settle|verification_lag)_ns|"
    r"(?:packing|deferred|outstanding|reclaimed)_(?:bytes|allocated_bytes|unknown)|defer_(?:proof|reader|inventory|replacement))|"
    r"settle_(?:recheck|training|export|commit|retire)_ns|range_(?:frames|(?:written|reused|changed|index)_bytes)|"
    r"background_(?:archive_ranges|rotate|prefetch_work|verify_[a-z_]+|publication_[a-z_]+|bundle_[a-z_]+|"
    r"deserialize_bundle|export_[a-z_]+|other)_ns|"
    r"shared\.(?:hits|writes|bypasses|reads|read_bytes|write_bytes)|indexed_(?:probes|evaluations)_sampled|"
    r"indexed\.(?:local_hits|shared_hits|executions)|"
    r"wasm\.(?:compilations|compile_ns|module_hits|prepared_hits|executions|execute_ns|"
    r"guest_instances|program_instances|instance_ns|warm_memory_reuses)|"
    r"dispatch_slots|lane_count_slots|drain_slots|wakeups|queue_stamps_dropped|invalid_intervals|"
    r"recent_receipts_overwritten|parent_block_bytes|parent_entries|loop_records|loop_text_bytes|"
    r"(?:fast|check|solver|admit|cross_admit|visible|evaluation|stateful|coordinator|comparison|fit|"
    r"qualification|extension|loop_witness|catalog|cache|origin|submitted|recipient|calls|"
    r"unresolved_cache_deltas|blocking_poll|empty_reply|reply_messages|worker|accepted|not_accepted|"
    r"eligible|ineligible|assignments|encoder|feature|input|train|decode|released|gc|censored|"
    r"publication|recovery|loss|slow|deferral|results|proposals|optimizer|proposal|examples|result)"
    r"[a-z0-9_.]{0,96}")
RESOURCE = re.compile(
    r"footprint_ns|parquet_(?:bytes|files)|packed_bytes|range_index_bytes|"
    r"tree_(?:cpu|elapsed)_ns|(?:supervisor|helper)\.(?:running|runnable|blocked_estimate|unclassified)_ns|"
    r"(?:(?:fast|solver|check|coordinator)\.)?(?:cpu|memory|io|host|cgroup|other_host|gpu|mem|"
    r"power|temp|freq|fan|wal|state|pss|rss|shared|private|free|minor|major|main|read|write|rchar|"
    r"wchar|missing|unclassified|blocked|running|runnable|cores|MemTotal|MemAvailable|SwapFree|Dirty|"
    r"Writeback|archive.sqlite|visible-index.sqlite|tested-v2.sqlite|lineage.sqlite|"
    r"executions\.sqlite|current\.sqlite|cache\.sqlite|requests\.sqlite|"
    r"recovery_bytes|prompts_bytes)[a-z0-9_.]{0,64}")
ROLES = (*POOLS, "coordinator", "other", "unresolved", "background")
CHECKPOINT_COSTS = {"prefetch_work", "bundle_replica", "verify_live_steps", "freeze_ledger", "sqlite_backup", "verify_prior",
                    "verify_fallback", "verify_new", "archive_ranges", "verify_ranges",
                    "publication_roots", "publication_inputs", "publication_expand", "publication_membership",
                    "verify_references", "evidence_pair", "verify_imported", "verify_ledger",
                    "verify_transition", "verify_publication", "verify_steps", "verify_training", "verify_projection", "retire"}
SITES = ("allocation", "qualification", "simplification", "solving", "fitting", "execution", "data",
         "supervision", "scheduling", "shared_execution", "retained", "sqlite", "z3_integer", "anonymous", "extension",
         "worker", "training", "generation", "wait", "unresolved")
LANES = ("fast", "solver", "visible", "admit", "cross_admit", "stateful", "evaluation")
PHASES = set("""other recovery recovery_worker_shutdown archive_activation activate_compact bundle_checks bundle_load deserialize_bundle
unpack_parents membership_checks membership_joins read_bundle decode_training_snapshot verify_training_snapshot
restore_loops restore_visible novelty_attach learner_restore pending_dispatch save_selection capture_loops
capture_state publish bundle_serialize pack_parents serialize_bundle bundle_fsync bundle_directory_fsync
bundle_hash lineage_flush capture_training_snapshot bundle_write compact_weights commit_generation
seal_training_snapshot publication rotate export_model export_serialize export_fsync catalog_read donor_parent
stateful_input encode sample decode release_page worker_poll handle_results worker_select worker_drain
worker_dispatch training_draw prepare_input upload_input forward_loss targets prediction loss clear_gradients
backward optimizer optimizer_completion chunk_encoding sequence_encoding grammar_mask grammar_step decode_step prefill update_to_input
sample_choice compact_rows deferred wait sampling apply_choice worker_wake worker_results
review verification evaluation evaluation_enqueue evaluation_publish
sqlite_write checkpoint_owner""".split()) | CHECKPOINT_COSTS
SOURCES = set("""archive_transfer independent edit model unattributed unknown transfer_refit cross original
direct cross_target expression_mutation stateful_mutation constant_refit transfer_mutation requalification""".split()) | set(workload.BANDS)
# Older archives can still contain live query spans and a capped final band.
PHASES.update(("related_refresh", "related_query"))
SOURCES.add("1000-10001")
WINDOW_FIELDS = (*RATES.values(), "active_seconds", "first_ids", "save_stalls", "wait_pct", "worker_failures",
                 "decoder_steps", "residual_ns", "input_gaps", "proposal_deferral_seconds")


def counters(data, pattern=FAMILIES):
    return numbers(data, [k for k in data if pattern.fullmatch(k)])


def phases(data):
    return {k: v for k, v in data.items() if k in PHASES and len(v) == 2 and all(type(n) is int for n in v)}


def safe_endpoint(row):
    out = numbers(row, ("active_seconds", "save_stalls", "generation", "decoded_tokens", "optimizer_steps"))
    out["submitted"] = numbers(row["submitted"], SOURCES)
    events = row["events"]
    out["events"] = numbers(events, ("first_ids", "conversions", "promotions", "repeats", "requalified", "retries"))
    for key in ("first_by_band", "first_by_route", "first_by_source"):
        out["events"][key] = numbers(events[key], SOURCES)
    return out


def samples(root, key, number):
    source = root / "attempts" / key / f"{number:04}" / key / "samples.jsonl"
    if not source.is_file():
        return
    with source.open() as stream:
        yield from sample_records(map(json.loads, stream))


def sample_records(rows):
    for row in rows:
        stage = row["stage"]
        if stage not in SAMPLE_STAGES or type(row["report_gap_s"]) not in (int, float):
            raise ValueError("Invalid resource sample")
        values = counters(row["metrics"], RESOURCE)
        # Keep separate devices. Ordinals are anonymous and stable within a pass.
        for index, disk in enumerate(sorted(row.get("disks", {}))):
            values.update({f"disk{index}."+k: v for k, v in numbers(row["disks"][disk],
                           ("read_sectors", "write_sectors", "busy_ms", "weighted_ms")).items()})
        yield dict(kind="sample", stage=stage, start_ns=row["monotonic_ns"], values=values,
                   report_gap_s=row["report_gap_s"])


def slice_summary(data):
    fields = ("count", "continued", "carried_in", "queue_ns", "worker_ns", "completion_to_commit_ns",
              "max_worker_ns", "max_queue_ns", "max_to_commit_ns")
    return {name: numbers(row, fields) for name, row in data.items() if name in workload.QUEUES}


def window_record(name, w):
    record = dict(id=name, **numbers(w, WINDOW_FIELDS))
    if "learning_exposure" in w:
        def exposure(sample):
            item = numbers(sample, ("offered", "sampled", "used", "recurrent", "unknown", "oldest_use_s",
                                    "eligible_seconds", "continuous", "replaced", "withdrawn", "restored"))
            for key in ("first_use_s", "first_use_steps"):
                item[key] = numbers(sample.get(key) or {}, ("p50", "p95", "p99", "p100")) or None
            return item
        record["learning_exposure"] = [
            {k: exposure(sample[k]) for k in ("opening", "new")} for sample in w["learning_exposure"]]
    if "qualification_service" in w:
        q = w["qualification_service"]
        record["qualification_service"] = {k: q[k] for k in (
            "service_ns", "shared_ns", "unknown_ns", "fuel", "unknown_fuel", "dropped", "clipped",
            "entries", "by_queue", "dispatch_wait_ns", "observed_gap_ns", "concentration", "intervals")}
        record["qualification_service"]["scheduling"] = numbers(q.get("scheduling", {}), (
            "observations", "oldest", "no_support", "known_prior", "no_end", "other_owners"))
        record["qualification_service"]["attempts"] = numbers(q.get("attempts", {}), (
            "unobserved_slices", "boundary_slices", "omitted", "observed", "spent", "granted", "exhausted"))
        need = record["qualification_service"]["by_need"] = {}
        for support in ("unsupported", "one", "multiple"):
            for band in ("<20", "20–99", "100–999", "1,000–9,999", "10,000–99,999", "100,000+"):
                key = f"{support}/{band}"
                if item := q.get("by_need", {}).get(key):
                    need[key] = numbers(item, ("service_ns",))
                    for metric in ("queue_wait_ns", "first_ns", "resume_ns", "wait_ticks"):
                        need[key][metric] = numbers(item.get(metric) or {},
                                                  ("n", "mean", "p50", "p95", "p99", "max")) or None
        record["qualification_service"]["busiest"] = [
            dict(entry=r["entry"], service_ns=r["service_ns"], simultaneous=r["simultaneous"])
            for r in q["busiest"][:10] if re.fullmatch(r"A[0-9]{6,}", r["entry"])]
    if "evaluation_slices" in w:
        record["evaluation_slices"] = slice_summary(w["evaluation_slices"])
    if "coordination" in w:
        record["coordination"] = numbers(w["coordination"], workload.COORDINATION)
    if "verification" in w:
        workload.validate_verification(w["verification"])
        record["verification"] = w["verification"]
    if "cross_target_mode" in w:
        record["cross_target_mode"] = w["cross_target_mode"]
    if "draws" in w:
        record["draws"] = numbers(w["draws"], (*workload.AUDITS, "existing"))
    if "matching" in w:
        record["matching"] = numbers(w["matching"], (
            "grounded", "same_probes", "alternate_probes", "extra_indices", "examined", "truncated",
            "failed_layouts", "recipient_read_errors", "exact_hits", "checks_submitted", "checks_completed",
            "archived_skips", "pending_skips", "capacity_skips", "fanout_skips", "policy_skips"))
    if "recipient_audits" in w:
        record["recipient_audits"] = {k: numbers(v, ("submitted", "completed", "first_full"))
                                      for k, v in w["recipient_audits"].items() if k in ("reserved", "general")}
    record["occupancy"] = {pool: numbers(stats, ("assigned", "service"))
                           for pool, stats in w["occupancy"].items() if pool in POOLS}
    record["endpoints"] = list(map(safe_endpoint, w["endpoints"]))
    record["segments"] = [dict(numbers(seg, ("start_ns", "end_ns", "reports")), selected=bool(seg["selected"]))
                          for seg in w.get("segments", ())]
    record["writer"] = versions(w.get("writer", {}), ("requested", "used", "variant"))
    record["writer"]["fallbacks"] = w.get("writer", {}).get("fallbacks", 0)
    record["phase_ns"] = phases(w.get("phase_ns", {}))
    record["gc_main_ns"] = phases(w.get("gc_main_ns", {}))
    if "full_gc" in w:
        record["full_gc"] = numbers(w["full_gc"], ("collections", "wall_ns", "cpu_ns", "collected", "uncollectable"))
    record["input_gap_phase_ns"] = phases(w.get("input_gap_phase_ns", {}))
    record["gc_generation_ns"] = {i: v for i, v in w.get("gc_generation_ns", {}).items() if str(i) in "012"}
    record["gap_open"] = w.get("gap_open")
    record["calls"] = {k: v for k, v in w.get("calls", {}).items() if k in PHASES and v["n"]}
    record["catalog_cost"] = numbers(w.get("catalog_cost", {}), ("lookups", "page_ns", "source_reads", "source_ns",
                "lookup_ns", "prompt_hits", "window_hits", "validation_ns", "validations", "evictions"))
    record["worker_failure_causes"] = numbers(w.get("worker_failure_causes", {}), (
        "worker_failure", "worker_loss", "solver_wall_timeout", "stateful_wall_timeout", "audit_wall_timeout",
        "transport_timeout", "handler_error", "other"))
    for key in ("training_metrics", "tested_signatures", "counters"):
        record[key] = counters(w.get(key, {}))
    record["flow"] = counters(w["balance"]["flow"])
    if "solver_buckets" in w:
        record["solver_buckets"] = [dict(numbers(row, workload.SOLVER_FIELDS), upper_ms=row["upper_ms"])
                                    for row in w["solver_buckets"]]
    record["stages"] = {k: numbers(v, ("opening", "closing", "entered", "exited", "completed", "failed",
        "attempts", "requeued", "published", "timeout", "lost", "service_ns", "failed_service_ns", "residual", "ns_per_completion"))
        for k, v in w["balance"]["stages"].items() if k in LANES}
    record["settings"] = numbers(w.get("settings", {}).get("settings", {}), ("training_batch_size",
        "proposal_batch_size", "independent_draw_rate", "solver_fit_seconds", "fast_workers",
        "check_workers", "solver_workers", "comparison_rate"))
    if w.get("settings", {}).get("settings", {}).get("rewrite_guard") == "validation":
        record["settings"]["rewrite_guard"] = "validation"
    return record


def add_pass(root, name, meta, data, tables):
    def add(table, kind, **kwargs):
        tables[table].append({"pass":name, "kind":kind, **kwargs})
    mode = data.get("cross_target_mode", data.get("training", {}).get("cross_target_mode"))
    if mode is not None:
        check(mode in MATCHING_MODES)
        meta["cross_target_mode"] = mode
    resources = data.get("recovered_samples", ())
    if root and meta["attempt"] and data:
        resources = list(samples(root, name, meta["attempt"]))
    for row in resources:
        add("timeline", **row)
    if resources:
        workload.resources(meta, resources)
        meta["sampling"] = dict(samples=len(resources), nominal_ns=10**9,
            max_interval_ns=max((b["start_ns"]-a["start_ns"] for a,b in zip(resources, resources[1:])), default=0),
            available={k:sum(k in r["values"] for r in resources) for k in
                       ("pss_bytes","gpu_busy_percent","mem_busy_percent","power1_average","temp1_input","freq1_input",
                        "cpu_mean_khz","power1_cap","power_package0_limit0_uw","power_package0_limit1_uw")})
    if "perf" in data:
        perf = data["perf"]
        meta["perf"] = numbers(perf, ("targets", "attached", "mapping_failures", "record_exit", "script_exit",
                                      "record_bytes", "permission_hint"))
        if perf.get("reason") in PERF_REASONS:
            meta["perf"]["reason"] = perf["reason"]
    if "shutdown" in data:
        meta["shutdown"] = numbers(data["shutdown"], ("publication_seconds", "drain_seconds"))
    if "last_live_to_final_phase_ns" in data:
        meta["tail_phase_ns"] = phases(data["last_live_to_final_phase_ns"])
    if "training" in data:
        w = data["training"]
        tables["windows"].append(window_record(name, w))
        for row in w["timeline"]:
            add("timeline", "work", **numbers(row, ("start_ns", "end_ns", "submissions", "updates", "tokens",
                                                    "waits_s", "saves_s", "failures", "pending_generation")),
                verification=numbers(row.get("verification", {}), workload.WORK | workload.STOPS | set(workload.GAUGES)),
                queued=numbers(row["queued"], LANES), pending=numbers(row["pending"], LANES),
                position=numbers(row.get("position", {}), ("catalog_pass", "usable", "released_pages", "submitted")),
                flow=counters(row.get("flow", {}), re.compile(r"(?:admit|cross_admit|solver|cache|fast|evaluation|check|visible)\.[a-z0-9_.]{1,96}")),
                phase_ns=phases(row["phase_ns"]),
                occupancy={k:numbers(v, ("assigned", "service")) for k, v in row["occupancy"].items() if k in POOLS})
        for row in w.get("timeouts", ()):
            if row.get("cause") in ("transport_timeout", "solver_wall_timeout"):
                add("diagnostics", "timeout", cause=row["cause"], **numbers(row, (
                    "start_ns", "end_ns", "age_ns", "subset", "terms", "member", "structure_bytes",
                    "queue_ns", "worker_peak_bytes", "work_limit", "replacement_ns")))
        for kind, keys in (("gc", ("generation", "start_ns", "end_ns", "thread_cpu_ns", "collected", "uncollectable")),
                           ("pauses", ("start_ns", "end_ns", "wall_ns", "cpu_ns")),
                           ("publications", ("generation", "start_ns", "end_ns", "last_update_ns", "next_update_ns",
                                             "export_bytes", "settled_ns", "settle_ns", "commit_ns",
                                             "settle_start_ns", "overlap_updates", *workload.PAYLOAD))):
            records = list(w.get(kind, []))
            if kind == "publications":
                records.extend(data.get("exit_saves", []))
            for row in records:
                values = numbers(row, keys)
                if "phases" in row:
                    values["phase_ns"] = phases(row["phases"])
                if kind == "gc":
                    values["thread"] = sha(encode([name, row["native_tid"]]))[:12]
                    if type(row.get("owner")) is bool:
                        values["owner"] = row["owner"]
                    if row.get("phase") in PHASES:
                        values["phase"] = row["phase"]
                if kind == "publications":
                    values["trigger"] = row["trigger"] if row.get("trigger") in ("exit", "explicit") else "periodic"
                    if "counters" in row:
                        values["counters"] = counters(row["counters"])
                    if row.get("outcome") in ("failed", "pending", "complete"):
                        values["outcome"] = row["outcome"]
                    hit = [r["values"] for r in resources if row["start_ns"] <= r["start_ns"] <= row["end_ns"]]
                    values["samples"] = len(hit)
                    values.update(workload.memory(hit))
                add("timeline", kind, **values)
        if "startup" in w:
            add("diagnostics", "startup", phase_ns=phases(w["startup"]["phase_ns"]),
                **numbers(w["startup"], ("session_start_ns", "first_update_ns", "deserialize_calls",
                                         *("recovery_" + k for k in workload.PAYLOAD))))
        if "handoffs" in w:
            add("diagnostics", "handoffs", counts=counters(w["handoffs"]["counts"]),
                delays={k:v for k,v in w.get("delays", {}).items() if FAMILIES.fullmatch(k)})
        for label, fields in (("updates", ("start_ns", "end_ns", "batch", "page", "consumed", "published",
                                              "examples", "tokens", "positions", "draws")),
                              ("proposals_seen", ("cursor", "submitted_ns", "page", "version")),
                              ("receipts", ("cursor", "batch", "incarnation", "start_ns", "finish_ns", "collected_ns"))):
            for row in w.get(label, [])[-512:]:
                keys = numbers(row, fields)
                if row.get("stage") in LANES:
                    keys["stage"] = row["stage"]
                if row.get("operation") in SOURCES:
                    keys["operation"] = row["operation"]
                add("diagnostics", "example", population=label, **keys)
    for key, field in (("python", "by_role"), ("native", "by_role_ns")):
        if key in data:
            row = data[key]
            add("diagnostics", key, sites={r: numbers(v, SITES) for r,v in row[field].items() if r in ROLES},
                **numbers(row, ("start_ns", "end_ns", "sampled_ns", "mapped_processes", "lost_records", "thread_samples")))
    if "gpu" in data:
        g = data["gpu"]
        transfers = {}
        for label, n in g["copy_bytes"].items():
            compact = re.sub("[^a-z0-9]", "", label.lower())
            direction = next((k for k, aliases in (
                ("h2d", ("h2d", "hosttodevice", "htod")), ("d2h", ("d2h", "devicetohost", "dtoh")),
                ("d2d", ("d2d", "devicetodevice", "dtod")), ("h2h", ("h2h", "hosttohost", "htoh")))
                if any(alias in compact for alias in aliases)), "unknown")
            transfers[direction] = transfers.get(direction, 0)+n
        add("diagnostics", "gpu", clock=g["clock"], counts=g["counts"], copy_bytes=transfers,
            phase_summed_ns=numbers(g.get("phase_summed_ns", {}), PHASES | {"unresolved"}),
            fence_phase_summed_ns=numbers(g.get("fence_phase_summed_ns", {}), PHASES | {"unresolved"}),
            kernel_summed_ns=numbers(g.get("kernel_summed_ns", {}), KERNEL_GROUPS),
            operator_summed_ns=numbers(g.get("operator_summed_ns", {}), KERNEL_GROUPS),
            kernel_symbols_ns=numbers(g.get("kernel_symbols_ns", {}), [
                k for k in g.get("kernel_symbols_ns", {}) if re.fullmatch(r"[0-9a-f]{16}|other", k)]),
            sites=g["summed_sites_ns"], launch_delay_ns=g["launch_delay_ns"], idle_ns=g["idle_ns"],
            lost=g["lost"], **numbers(g, ("start_ns", "end_ns", "busy_ns", "kernel_ns", "copy_ns",
                 "api_ns", "api_device_overlap_ns", "concurrent_ns", "overlap_ns", "unknown_ns", "uncovered_ns",
                 "short_gap_ns", "short_gaps", "significant_gaps", "duplicate_copies", "linked", "unmatched")))
        for tile in g["activity"]:
            add("timeline", "device", **tile)
        for gap in g["gaps"]:
            add("diagnostics", "gap", **numbers(gap, ("start_ns", "end_ns", "outstanding", "fence_ns")),
                host_summed_ns=numbers(gap.get("host_summed_ns", {}), SITES),
                **{k:gap.get(k) if gap.get(k) in ("kernel","copy") else None for k in ("prior","following")},
                **{k:gap.get(k) if type(gap.get(k)) is int else None for k in ("next_api_ns","next_return_ns")},
                next_rule=gap.get("next_rule") if gap.get("next_rule") in ("correlation","issuer_parent") else None,
                next_phase=gap["next_phase"] if gap.get("next_phase") in PHASES else "unresolved")
        for row in g["examples"]:
            add("diagnostics", "example", population="launch", activity=row["kind"],
                rule=row["rule"], **numbers(row, ("issued_ns", "returned_ns", "start_ns", "end_ns")))
        if "training" in g:
            training = g["training"]
            add("diagnostics", "autograd", partial=training["partial"],
                memory={k:numbers(v, ("allocations","frees","allocated_bytes","freed_bytes"))
                        for k,v in training.get("memory", {}).items() if k in ("gpu","cpu","unknown")},
                **numbers(training, ("allocations", "allocated_bytes", "autograd_links", "autograd_unmatched")))
            for row in training["updates"]:
                add("timeline", "update", launch_summed_ns=numbers(row.get("launch_summed_ns", {}), PHASES),
                    **numbers(row, ("batch", "start_ns", "end_ns", "consumed", "published", "busy_overlap_ns", "covered_ns",
                                                         "examples", "positions", "tokens", "draws", "page")))


def portable(summary, root=None):
    tables = {k: [] for k in TABLES}
    manifest = dict(schema=1, passes={}, device=summary["device"], source_verified=summary["source_verified"],
                    revision=summary["revision"], profile_id=summary.get("profile_id"), clock="monotonic_ns")
    if "generation_decision" in summary:
        manifest["generation_decision"] = summary["generation_decision"]
    for kind in summary["modes"]:
        entry = summary["passes"][kind]
        data = summary["results"].get(kind, {})
        errors = list(data.get("limitations", []))
        if entry.get("reason"):
            errors.append(entry["reason"])
        refs = [dict(size=r["size"], sha256=r["sha256"]) for r in entry.get("artifacts", {}).values()]
        meta = dict(status=entry["status"], attempt=entry.get("number"), raw=refs,
                    limitations=[s if s in REASONS else "see local log" for s in errors],
                    representative=bool(data.get("representative") and summary["source_verified"]),
                    **numbers(data, ("prepare_s", "first_live_s", "warmup_s", "stop_to_exit_s",
                                     "start_ns", "end_ns", "cpu_capacity")))
        meta["history"] = [row["status"] for row in summary.get("history", {}).get(kind, [])
                           if row["status"] in STATUSES]
        manifest["passes"][kind] = meta
        if "recovered_samples" in data:
            meta["recovered"] = True
        if "before" in data:
            meta.update(split=data["split"], opening=data["before"]["generation"], closing=data["after"]["generation"])
        add_pass(root, kind, meta, data, tables)
        if "roofline" in data:
            tables["capacity"].extend(capacity_records(data["roofline"]))
        if "hardware" in data:
            meta["hardware"] = dict(versions(data["hardware"], ("architecture",)),
                                    **numbers(data["hardware"], ("memory", "compute_units")))
        if "versions" in data:
            meta["versions"] = versions(data["versions"], ("torch", "python", "hip"))
        if "stages" in entry:
            meta["stages"] = numbers(entry["stages"], ("prepare", "restore", "warmup", "measure", "save", "validate", "seal"))
        if "shape_digest" in data:
            meta["shape_digest"] = data["shape_digest"]
        if "terminal" in data:
            meta["terminal"] = numbers(data["terminal"], ("save_generation", "model_version"))
    runtime = summary.get("runtime", {})
    manifest["runtime"] = versions(runtime, ("machine", "kernel", "python", "device", "vendor", "revision", "driver"))
    manifest["runtime"].update(numbers(runtime, ("cpu_count",)))
    manifest["runtime"]["threads"] = numbers({k:int(v) for k,v in runtime.get("threads", {}).items()
                                      if v and v.isdigit()}, ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"))
    manifest["tools"] = {k:bool(v) for k,v in summary.get("tool_availability", {}).items() if k in KINDS}
    if summary.get("image"):
        manifest["image"] = summary["image"]
    for name in manifest["passes"]:
        for table in ("diagnostics", "timeline", "capacity"):
            for i, item in enumerate(row for row in tables[table] if row["pass"] == name):
                item["id"] = f"{name}.{table}.{i}"
    tables["opportunities"] = findings(tables["windows"])
    return manifest, tables


def between_pauses(window, timeline):
    """Supplement the active clock with whole, settled intervals clear of long pauses."""
    from bisect import bisect_left
    rows = [r for r in timeline if r["pass"] == "system"]
    full = [r for r in rows if r["kind"] == "gc" and r["generation"] == 2]
    expected = window["counters"].get("gc_generation_2_collections", 0 if "full_gc" in window else None)
    work = sorted((r for r in rows if r["kind"] == "work"), key=lambda r: r["start_ns"])
    if (expected != len(full) or not work or sum(r["submissions"] for r in work) != window["proposals"]
            or any(a["end_ns"] != b["start_ns"] for a,b in zip(work, work[1:]))):
        return
    if window.get("save_stalls") and not any(r["saves_s"] for r in work):
        return
    pauses = full + [r for r in rows if r["kind"] == "publications" and r["trigger"] == "periodic"]
    pauses += [dict(start_ns=r["settle_start_ns"], end_ns=r["settled_ns"]) for r in pauses
               if "settle_start_ns" in r and "settled_ns" in r]
    starts, ends = [], []
    for pause in sorted(pauses, key=lambda r: r["start_ns"]):
        starts.append(pause["start_ns"])
        ends.append(max(ends[-1] if ends else 0, pause["end_ns"]))
    count = ns = submitted = 0
    for r in work:
        i = bisect_left(starts, r["end_ns"])
        if r["saves_s"] or (i and ends[i-1] > r["start_ns"]):
            continue
        count += 1
        ns += r["end_ns"]-r["start_ns"]
        submitted += r["submissions"]
    if ns:
        return dict(intervals=count, wall_s=ns/1e9, submissions=submitted, proposals_per_second=submitted*1e9/ns)


def summarize(manifest, tables, overrides=None):
    result = dict(passes=manifest["passes"], windows={}, source_verified=manifest["source_verified"],
                  revision=manifest["revision"], analysis_revision=sha(Path(__file__).read_bytes() +
                                                                    Path(workload.__file__).read_bytes() +
                                                                    Path(__file__).with_name("profile_roofline.py").read_bytes()),
                  diagnostics=tables["diagnostics"], capacity=capacities(tables["capacity"]),
                  device=manifest["device"], ranking=[], findings={}, coverage={})
    if "generation_decision" in manifest:
        result["generation_decision"] = manifest["generation_decision"]
    for window in tables["windows"]:
        row = window.copy()
        seconds = row["active_seconds"]
        for rate, name in RATES.items():
            row[rate] = row[name] / seconds if seconds else None
        row["per_active_hour"] = 3600 * row["first_ids"] / seconds if seconds else None
        row["per_million"] = 1e6 * row["first_ids"] / row["proposals"] if row["proposals"] else None
        if row["id"] == "system":
            clear = between_pauses(row, tables["timeline"])
            if clear:
                row["between_pauses"] = clear
        workload.describe(row, manifest["passes"][row["id"]], tables)
        result["windows"][row["id"]] = row
    assess(result, tables, overrides or {})
    return result


def render(summary):
    lines = ["# Discovery profile", "",
             "Review before sharing. Hardware, software, revision, timing and workload fingerprints remain.",
             "Keep raw traces and local logs private.", "",
             f"Capture `{summary['revision']}` · analysis `{summary['analysis_revision'][:16]}`"]
    if decision := summary.get("generation_decision"):
        lines += ["", f"Selected generation {decision['selected']}."]
        lines.extend(f"Skipped generation {row['generation']} ({row['reason']})." for row in decision["skipped"])
    if summary.get("manifest_sha256"):
        lines += ["", f"Manifest SHA-256 `{summary['manifest_sha256']}`"]
    if not summary["source_verified"]:
        lines += ["", "**Source verification failed. Withhold all performance estimates.**"]
    if summary["passes"].get("system", {}).get("recovered"):
        lines += ["", "**Recovered interval from an unfinished system pass.** "
                  "The original source check passed. The learner exit and final save are unverified. "
                  "Raw stream hashes were taken at recovery. This interval cannot certify or resume a capture."]
    lines += ["", "## Evidence coverage", "", "| Area | Evidence |", "| --- | --- |"]
    for key, row in summary["coverage"].items():
        lines.append(f"| {key} · {row['title']} | {row['status']} |")
    lines += ["", "Only the ordinary window supports throughput conclusions. Each diagnostic has its own "
              "clock and instrumentation. Compare work mix and rates across passes. Chart lanes share time "
              "only within one pass. Resource points nominally span one second. Blank intervals lack samples.",
              "", "Summed RSS can count shared pages repeatedly. Machine GPU and physical disk readings include "
              "competing work. Blocked intervals use a sampled wait channel and may include other off-CPU time."]
    for name, info in summary["passes"].items():
        lines.extend(["", f"## {name} — {info['status']}", ""])
        if "cross_target_mode" in info:
            lines.append(f"Cross-target matching uses `{info['cross_target_mode']}`.")
        limitations = [item for item in info["limitations"] if item != "interval only"]
        if limitations:
            lines.append(", ".join(limitations))
        if info.get("regrouped"):
            lines.append("Regrouped offline from verified local trace files. Capture conditions are unchanged.")
        if "perf" in info:
            p = info["perf"]
            lines.append(f"Native sampling outcome `{p.get('reason', 'unknown')}`. "
                         f"Attached {p.get('attached','unknown')} of {p.get('targets','unknown')} targets. "
                         f"Recorder exit {p.get('record_exit','unknown')}, script exit {p.get('script_exit','unknown')}.")
            if p.get("permission_hint"):
                lines.append("The local supervisor log contains a permission diagnostic.")
        if name == "system" and not info["representative"]:
            lines.append("Interval only. Whole-run estimates unavailable.")
        if "start_ns" in info:
            lines.append(f"Measured window {(info['end_ns']-info['start_ns'])/1e9:.3f} s. "
                         f"Local evidence includes {len(info['raw'])} hashed artifacts.")
        row = summary["windows"].get(name)
        if row and row["active_seconds"]:
            lines += ["", f"{row['proposals_per_second']:.2f} proposals/s, {row['tokens_per_second']:.1f} tokens/s, "
                      f"{row['steps_per_second']:.3f} steps/s over {row['active_seconds']:.3f} active seconds.",
                      f"{row['proposals']} submissions, {row['decoded_tokens']} generated tokens and "
                      f"{row['optimizer_steps']} updates. Save stalls account for {row['save_stalls']:.3f} s.",
                      f"Newly solved entries across all routes · {row['first_ids']} total · "
                      f"{row['per_active_hour']:.3f} per active hour · "
                      + (f"{row['per_million']:.3f} per million submissions." if row["proposals"] else
                         "per-million rate undefined with zero submissions.")]
            if row["occupancy"]:
                lines += ["", "| Worker pool | Assigned | In service |", "| --- | ---: | ---: |"]
                for pool, stats in sorted(row["occupancy"].items()):
                    assigned, service = (f"{stats[k]:.1%}" if k in stats else "—" for k in ("assigned", "service"))
                    lines.append(f"| {pool} | {assigned} | {service} |")
                lines += ["", "Both percentages use available worker time. Assignment runs from dispatch to collection. "
                          "Service counts time inside jobs, including waits. A dash means the measurement is unavailable."]
            if clear := row.get("between_pauses"):
                lines += ["", f"Between full collections and periodic saves, {clear['proposals_per_second']:.2f} "
                          f"proposals/s across {clear['intervals']} whole reports ({clear['wall_s']:.3f} wall s). "
                          "The headline rate retains all pauses."]
            if row["phase_ns"]:
                lines += ["", "| Exclusive phase | Wall s | Thread CPU s | Calls |", "| --- | ---: | ---: | ---: |"]
                for phase,(wall,cpu) in sorted(row["phase_ns"].items(), key=lambda p: (-p[1][0],p[0])):
                    if wall:
                        lines.append(f"| {phase} | {wall/1e9:.4f} | {cpu/1e9:.4f} | "
                                     f"{row['calls'].get(phase, {}).get('n','unknown')} |")
                lines += ["", f"Signed clock residual {row.get('residual_ns',0)/1e6:.3f} ms. "
                          "Phase totals include nested main-thread GC. The sensitivity analysis separates it once. "
                          "Collections on other threads may overlap these phases."]
            detail = {**row["counters"], **row["flow"]}
            costs = sorted(k.removesuffix(".wall_ns") for k in detail
                           if k.startswith(("proposal.", "admit.", "cross_admit.")) and k.endswith(".wall_ns"))
            if costs:
                lines += ["", "Diagnostic substeps are nested in coordinator or worker service. "
                          "Parallel worker totals can exceed elapsed time.", "",
                          "| Substep | Intervals | Wall s | Thread CPU s |", "| --- | ---: | ---: | ---: |"]
                for k in costs:
                    lines.append(f"| {k} | {detail.get(k+'.calls',0)} | {detail[k+'.wall_ns']/1e9:.4f} | "
                                 f"{detail.get(k+'.cpu_ns',0)/1e9:.4f} |")
            if row["stages"]:
                lines += ["", "| Stage | Opening | Entered | Exited | Closing | Unexplained |",
                          "| --- | ---: | ---: | ---: | ---: | ---: |"]
                for lane, v in sorted(row["stages"].items()):
                    lines.append(f"| {lane} | {v['opening']} | {v['entered']} | {v['exited']} | "
                                 f"{v['closing']} | {v.get('residual','unknown')} |")
            lines.extend(workload.render(row))
        for diagnostic in summary["diagnostics"]:
            if diagnostic["pass"] != name:
                continue
            if diagnostic["kind"] == "handoffs" and "delays" in diagnostic:
                lines.extend(workload.latency_lines(diagnostic))
            if diagnostic["kind"] in ("python","native"):
                unit = "wall samples" if name == "python" else "sampled user CPU ns"
                for role, sites in sorted(diagnostic["sites"].items()):
                    ranking = sorted(sites.items(), key=lambda x:(-x[1],x[0]))
                    lines += ["", f"{role} {unit} · " + ", ".join(f"{k} {v}" for k,v in ranking)]
            if diagnostic["kind"] == "gpu":
                g = diagnostic
                lines += ["", f"Device busy {g['busy_ns']/1e6:.3f} ms · concurrent {g['concurrent_ns']/1e6:.3f} ms · "
                          f"unknown {g['unknown_ns']/1e6:.3f} ms. Clock uncertainty {g['clock']['uncertainty_ns']} ns. "
                          f"{g['linked']} linked and {g['unmatched']} unmatched activities. "
                          f"{g['significant_gaps']} gaps of at least 10 ms appear in diagnostics.jsonl."]
                if g.get("phase_summed_ns"):
                    lines.append("Summed device time by issuing phase (can overlap) in ms. " +
                                 ", ".join(f"{k} {v/1e6:.2f}" for k,v in
                                           sorted(g["phase_summed_ns"].items(), key=lambda x: -x[1])) + ".")
                    lines.append("Kernel groups by summed ms. " +
                                 ", ".join(f"{k} {v/1e6:.2f}" for k,v in
                                           sorted(g["kernel_summed_ns"].items(), key=lambda x: -x[1])) + ".")
                    lines.append(f"Synchronization API union {g['counts'].get('fence_ns',0)/1e6:.3f} ms. "
                                 "Coincidence with idle time does not establish a dependency.")
    if summary["capacity"]:
        lines += ["", "## Roofline and resource references", "",
                  "Operand bytes are estimates. Measured utilization requires compatible traffic counters. "
                  "Values above a reference call for a check of cache residency, scope and replay fidelity.",
                  "", "| Group | Direction | Calls | Service µs | Ideal ops/byte | Rate / reference |",
                  "| --- | --- | ---: | ---: | ---: | ---: |"]
        for row in summary["capacity"]:
            if "limits" in row:
                limits = row["limits"]
                lines.append(f"| {row['operator']} {row['index']} | {row['direction']} | {row['calls']} | "
                             f"{row['seconds']*1e6:.2f} | {limits['ideal_intensity']:.2f} | "
                             f"{limits['ideal_fraction']:.1%} |")
        controls = [r for r in summary["capacity"] if r["kind"] == "control"]
        if controls:
            lines += ["", "### Fixed projection replays under host load", "",
                      "Ordered controls reuse one shape per direction. Load rates count CPU operations/s "
                      "or copy bytes/s including reads and writes. Clock samples bracket the trial.",
                      "", "| Shape | Order | Load | Status | Service µs | Host rate |",
                      "| --- | ---: | --- | --- | ---: | ---: |"]
            for r in controls:
                elapsed = f"{r['seconds']*1e6:.2f}" if r.get("seconds") else "unknown"
                rate = f"{r['load_rate']:.3g}" if r.get("load_rate") else "—"
                lines.append(f"| {r.get('index','—')} | {r.get('order','—')} | {r['load']} | "
                             f"{r['status']} | {elapsed} | {rate} |")
        if any(r.get("traffic_quality") == "zero_only" for r in summary["capacity"]):
            lines += ["", "Zero-only traffic counters cannot support measured utilization."]
    lines += ["", "## Conditional savings", "",
              "Each scenario shortens a single coordinator phase. The upper bound assumes its wall time is exposed "
              "unless a competing path or service floor is known. The lower bound is zero. Overlapping gains cannot "
              "be added. Ranking uses seconds saved at 25% reduction, then the stable ID.",
              "", "| Evidence | Cost s | 10% | 25% | 50% | Scope |", "| --- | ---: | ---: | ---: | ---: | --- |"]
    order = summary["ranking"] + sorted(summary["findings"].keys()-set(summary["ranking"]))
    for name in order:
        f = summary["findings"][name]
        values = f["scenarios"]
        bounds = " | ".join(f"{values[p]['saved']:.4f}s · {values[p]['factor']:.2f}×" if values else "unknown"
                            for p in ("10","25","50"))
        lines.append(f"| {name} | {f['inputs']['cost']:.4f} | {bounds} | {f['reason']} |")
    if not summary["ranking"]:
        lines += ["", "No supported whole-run ranking."]
    lines += ["", "Use windows.jsonl for inherited counts, denominators and histograms, timeline.jsonl for "
              "pauses and resource samples, diagnostics.jsonl for CPU sites and device gaps, capacity.jsonl "
              "for replay trials, and opportunities.jsonl for scenario inputs. An offline rebuild produces "
              "summary.json and one SVG per learner pass."]
    return "\n".join(lines) + "\n"


def pack(root, manifest, tables):
    for reduction in range(3):
        manifest["reduction"] = reduction
        validate(manifest, tables)
        report = render(summarize(manifest, tables))
        members = {name+".jsonl": b"".join(map(encode, rows)) for name, rows in tables.items()}
        members["review.md"] = report.encode()
        manifest["members"] = {k: dict(size=len(v), sha256=sha(v)) for k, v in members.items()}
        members["manifest.json"] = encode(manifest)
        with tempfile.NamedTemporaryFile(dir=root) as tmp:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                for name, content in members.items():
                    z.writestr(name, content)
            if tmp.tell() <= LIMIT and sum(map(len, members.values())) <= EXPANDED:
                tmp.flush()
                os.fsync(tmp.fileno())
                (root / "review.md").write_text(report)
                with open(root / "review.zip.pending", "wb") as stream:
                    tmp.seek(0)
                    stream.write(tmp.read())
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(root / "review.zip.pending", root / "review.zip")
                return
        if reduction == 0:
            tables["timeline"] = coarsen(tables["timeline"])
        elif reduction == 1:
            tables["diagnostics"] = [r for r in tables["diagnostics"] if r.get("kind") != "example"]
    raise ValueError("Mandatory review evidence exceeds archive budget. Raw evidence retained.")


def coarsen(rows):
    reduced = []
    for name in KINDS:
        group = [r for r in rows if r.get("pass") == name and r.get("kind") == "sample"]
        for i in range(0, len(group), 10):
            block = group[i:i+10]
            stats = {}
            for key in set().union(*(r["values"] for r in block)):
                values = [r["values"][key] for r in block if key in r["values"]]
                stats[key] = [min(values), max(values), sum(values)/len(values), len(values)]
            reduced.append(dict(kind="bin", **{"pass": name}, start_ns=block[0]["start_ns"],
                                end_ns=block[-1]["start_ns"], stats=stats, count=len(block)))
    return reduced + [r for r in rows if r.get("kind") != "sample"]


def export(root, summary):
    pack(root, *portable(summary, root))

def versions(source, fields):
    return {k:source[k] for k in fields if isinstance(source.get(k), str)
            and re.fullmatch(r"[a-zA-Z0-9_.+-]{1,80}", source[k])}


def capacity_records(data):
    yield {"pass":"calibration", "kind":"selection", "digest":data["shape_digest"],
           **numbers(data, ("total_calls", "selected_calls", "budget_s", "elapsed_s", "threads",
                            "compute_units", "competing_bytes_s", "trial_timeout_s"))}
    fields = ("status", "service_s", "dispatch_s", "seconds", "warmup", "repetitions")
    for row in data.get("controls", []):
        yield {"pass":"calibration", "kind":"control", "load":row["load"], "status":row["status"],
               **numbers(row, ("index", "order", "load_rate", "load_steps", "block_s", "seconds", "warmup", "repetitions")),
               **{k:counters(row.get(k, {}), RESOURCE) for k in ("before", "after")},
               **{k:row[k] for k in ("dispatch_s", "service_s", "grad") if k in row}}
    for key, kind, allowed in (
            ("references", "reference", ("name", "work", "unit", "pressure", "rate", "dtype", *fields)),
            ("shapes", "operator", ("index", "shape", "stride", "key_shape", "key_stride", "value_stride",
                "mask_shape", "mask_dtype", "causal", "input_grad", "grad", "padding_idx", "weight_dtype",
                "vocab", "bias", "normalized", "outputs", "operator", "direction", "calls", "dtype",
                "work", "ideal_bytes", "reason", *fields)),
            ("counters", "counter", ("index", "unit", "explicit", "values", "status", "name"))):
        for row in data[key]:
            yield {"pass":"calibration", "kind":kind, **{k:row[k] for k in allowed if k in row}}


def roofline(work, ideal, seconds, compute, bandwidth, measured=None):
    movement = ideal/seconds
    rate = work/seconds
    intensity = work/ideal
    memory = bandwidth*intensity
    roof = min(memory, compute)
    actual = min(compute, bandwidth*work/measured) if measured and work else None
    ratio = rate/actual if actual else None
    fraction = rate/roof if roof else movement/bandwidth
    return dict(operations_s=rate, bytes_s=movement, ideal_intensity=intensity, compute=compute,
                bandwidth=bandwidth, memory=memory, roof=roof, ideal_fraction=fraction,
                measured_bytes=measured, measured_fraction=ratio, above_reference=(ratio or fraction) > 1)


def capacities(records):
    refs, counters = {}, {}
    on_device = any(r.get("name") == "device" for r in records)
    for r in records:
        if r["kind"] == "reference" and r.get("rate") and r["status"] == "complete":
            refs[r["name"], r["dtype"], r["pressure"]] = r["rate"]
        if r["kind"] == "counter" and r["status"] == "complete" and r["unit"] == "KiB":
            if any(r["values"]):
                counters[r["index"], r["name"]] = sum(r["values"])*1024
    output = []
    for r in records:
        row = r.copy()
        if row["kind"] == "counter" and row["unit"] == "KiB" and row["status"] == "complete" and not any(row["values"]):
            row["traffic_quality"] = "zero_only"
        if row["kind"] == "operator" and row.get("seconds"):
            # Match the idle and contended references separately. Only idle
            # replays have comparable service times for utilization.
            dtype = r.get("weight_dtype", r["dtype"])
            compute = refs.get(("gemm", dtype, False))
            bandwidth = refs.get(("device" if on_device else "host", None, False))
            traffic = [counters.get((r["index"], k)) for k in ("FETCH_SIZE", "WRITE_SIZE")]
            if compute and bandwidth:
                row["limits"] = roofline(r["work"], r["ideal_bytes"], r["seconds"], compute, bandwidth,
                                        sum(traffic) if all(v is not None for v in traffic) else None)
        output.append(row)
    return output


def scenarios(duration, cost, exposed, competing=0, floor=0):
    """Compare a path with its fixed competitor, recomputing the maximum after each change."""
    if exposed is None or duration <= 0:
        return None
    if min(cost, exposed, competing, floor) < 0 or floor > cost or exposed > duration:
        raise ValueError("Invalid scenario inputs")
    out = {}
    for pct in (10, 25, 50):
        faster = max(floor, cost*(1-pct/100))
        saved = min(exposed, max(cost, competing)-max(faster, competing))
        out[str(pct)] = dict(saved=saved, lower=0, factor=duration/(duration-saved) if saved < duration else None)
    return out


AREAS = {
    "FR-005": "Submissions and first qualifications",
    "FR-006": "Proposal and recipient outcomes",
    "FR-007": "Coordinator time and pauses",
    "FR-008": "Worker queues and handoffs",
    "FR-009": "CPU sites and scheduling",
    "FR-010": "Generation and training",
    "FR-011": "Storage, caches and publication",
    "FR-012": "Resources and overlap",
    "FR-013": "Device timeline and dependencies",
    "FR-014": "Compute and memory limits",
}
STORAGE = set("""capture_state capture_loops publish lineage_flush pack_parents capture_training_snapshot
bundle_write bundle_serialize serialize_bundle bundle_fsync bundle_directory_fsync bundle_hash compact_weights
commit_generation seal_training_snapshot publication export_model export_serialize export_fsync rotate""".split()) | CHECKPOINT_COSTS


def findings(windows):
    result = []
    for w in windows:
        if w["id"] != "system" or not w["active_seconds"]:
            continue
        durations = {}
        for phase, (wall, _) in w["phase_ns"].items():
            nested = w["gc_main_ns"].get(phase, (0, 0))[0]
            durations[phase] = max(0, wall-nested)
            durations["gc"] = durations.get("gc", 0)+nested
        for phase, ns in sorted(durations.items()):
            if not ns:
                continue
            cost = ns/1e9
            # A phase can be shortened only up to its ordinary wall share.
            # Host waits, concurrent device service and unclassified time have
            # no demonstrated independent work reduction.
            unsupported = phase in ("other", "worker_select", "worker_poll", "worker_wake", "wait", "deferred")
            area = "FR-011" if phase in STORAGE or phase == "catalog_read" else (
                "FR-008" if phase.startswith("worker") or phase == "handle_results" else
                "FR-007" if phase in ("other", "gc") else "FR-010")
            group = "publication" if phase in STORAGE else "coordinator"
            result.append(dict(id="system."+phase, window="system", area=area, population=group,
                               inputs=dict(duration=w["active_seconds"], cost=cost, competing=0, floor=0,
                                           exposed=None if unsupported else min(cost, w["active_seconds"])),
                               calls=w["calls"].get(phase, {}).get("n")))
    return result


def assess(result, tables, overrides):
    w = result["windows"].get("system", {})
    for row in result["windows"].values():
        seconds, count = row["active_seconds"], row["proposals"]
        row["first"] = {}
        a, b = [e["events"] for e in row["endpoints"]]
        for field in ("first_by_band", "first_by_source", "first_by_route"):
            counts = {k:v-a[field].get(k, 0) for k,v in b[field].items()}
            row["first"][field] = {k:dict(count=v, per_active_hour=3600*v/seconds if seconds else None,
                per_million=v*1e6/count if count else None) for k,v in counts.items()}
        for stage in row["stages"].values():
            stage["work_per_submission"] = stage["entered"]/count if count else None
        row["by_source"] = {}
        for key, n in row["flow"].items():
            if key.startswith("origin.") and key.endswith(".completed") and n:
                group = key[:-len(".completed")]
                _, stage, source = group.split(".")
                submitted = row["endpoints"][1]["submitted"].get(source, 0)-row["endpoints"][0]["submitted"].get(source, 0)
                row["by_source"][stage+"."+source] = dict(completed=n,
                    ns_per_completion=row["flow"].get(group+".service_ns", 0)/n,
                    completed_per_submission=n/submitted if submitted else None)
        for pool in row["occupancy"].values():
            if "assigned" in pool:
                pool["unassigned"] = 1-pool["assigned"]
                if "service" in pool:
                    pool["assigned_outside_service"] = pool["assigned"] - pool["service"]

    kinds = {r["kind"] for r in tables["diagnostics"]}
    evidence = [bool(w), any("residual" in v for v in w.get("stages", {}).values()), bool(w.get("phase_ns")),
                "handoffs" in kinds, {"python","native"} <= kinds, "backward" in w.get("phase_ns", {}),
                bool(w.get("catalog_cost")), any(r["kind"] in ("sample","bin") for r in tables["timeline"]),
                any(r["kind"] == "gpu" and r.get("busy_ns") and not r.get("lost") for r in tables["diagnostics"]),
                any("limits" in r for r in result["capacity"])]
    for (area, title), present in zip(AREAS.items(), evidence):
        result["coverage"][area] = dict(title=title, status="observed" if present else "limited or missing")

    representative = result["passes"].get("system", {}).get("representative") and result["source_verified"]
    for record in tables["opportunities"]:
        key = record["id"]
        params = dict(record["inputs"], **overrides.get(key, {}))
        values = scenarios(**params)
        eligible = bool(representative and values and values["25"]["saved"] > 0)
        result["findings"][key] = dict(record, inputs=params, scenarios=values, eligible=eligible,
            reason="unresolved dependency" if not values else "interval only" if not representative else
                   "conditional upper bound" if eligible else "fully hidden or at floor")
        if eligible:
            result["ranking"].append(key)
    result["ranking"].sort(key=lambda key: (-result["findings"][key]["scenarios"]["25"]["saved"], key))
    if overrides:
        result["overrides"] = overrides

def check(ok):
    if not ok:
        raise ValueError("Invalid profile record, reference or units")


def json_record(raw):
    def unique(pairs):
        obj = dict(pairs)
        check(len(pairs) == len(obj))
        return obj
    def finite(token):
        value = float(token)
        check(math.isfinite(value))
        return value
    result = json.loads(raw, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
    check(isinstance(result, dict))
    return result


def validate(manifest, tables):
    check(type(manifest["schema"]) is int and manifest["schema"] == 1 and manifest["clock"] == "monotonic_ns")
    check(manifest["device"] in ("cpu", "hip") and type(manifest["source_verified"]) is bool)
    check(re.fullmatch(r"[0-9a-f]{40,64}", manifest["revision"]))
    check(0 < len(manifest["passes"]) <= len(KINDS))
    for field in ("profile_id", "image"):
        if manifest.get(field) is not None:
            check(re.fullmatch("[0-9a-f]{64}", manifest[field]))
    if "generation_decision" in manifest:
        import profile_capture
        decision = manifest["generation_decision"]
        check(decision == profile_capture.selection(dict(
            publication={"generation": decision["selected"]}, recovery_warnings=decision["skipped"])))
        check(all(row.get("opening", decision["selected"]) == decision["selected"]
                  for row in manifest["passes"].values()))
    policies = [p["cross_target_mode"] for p in manifest["passes"].values() if "cross_target_mode" in p]
    check(all(p in MATCHING_MODES and p == policies[0] for p in policies))
    for name, entry in manifest["passes"].items():
        check(name in KINDS and entry["status"] in STATUSES and type(entry["representative"]) is bool)
        check(all(s in REASONS or s == "see local log" for s in entry["limitations"]))
        if "perf" in entry:
            check(name == "native" and entry["perf"].get("reason") in PERF_REASONS)
        if entry["representative"]:
            check(name == "system" and manifest["source_verified"] and entry["status"] in ("completed", "limited"))
        if "recovered" in entry:
            check(entry["recovered"] is True and name == "system" and manifest["source_verified"]
                  and entry["status"] in ("failed", "interrupted") and not entry["representative"]
                  and "interval only" in entry["limitations"] and "terminal" not in entry
                  and "start_ns" in entry and len(entry["raw"]) == 2)
        if "start_ns" in entry:
            check(type(entry["start_ns"]) is int and type(entry["end_ns"]) is int and entry["end_ns"] >= entry["start_ns"])
        for item in entry["raw"]:
            check(type(item["size"]) is int and item["size"] >= 0 and re.fullmatch("[0-9a-f]{64}", item["sha256"]))
    epochs = {(q["policy"], q["epoch"], q["snapshot"]) for w in tables["windows"]
              if (q := w.get("verification"))}
    check(len(epochs) <= 1)
    ids = set()
    for w in tables["windows"]:
        key = w["id"]
        check(key in manifest["passes"] and key not in ids and key in ("system", "native", "python"))
        ids.add(key)
        left, right = w["endpoints"]
        entry = manifest["passes"][key]
        check(w.get("cross_target_mode") == entry.get("cross_target_mode"))
        workload.validate(w)
        if entry.get("recovered"):
            segment, = w["segments"]
            check(segment["selected"] and segment["reports"] >= 2 and w["active_seconds"] > 0
                  and entry["start_ns"] == segment["start_ns"] < segment["end_ns"] == entry["end_ns"])
        else:
            check(entry["status"] in ("completed", "limited"))
        check(set(w["stages"]) <= set(LANES) and set(w["occupancy"]) <= set(POOLS))
        for pool in w["occupancy"].values():
            check(0 <= pool.get("service", 0) <= pool.get("assigned", 0) <= 1)
        for name in ("optimizer_steps", "decoded_tokens", "active_seconds", "save_stalls"):
            check(type(w[name]) in (int, float) and w[name] >= 0 and w[name] == right[name]-left[name])
        for e in (left, right):
            check(all(type(e[k]) is int and e[k] >= 0 for k in ("optimizer_steps","decoded_tokens","generation")))
            check(all(k in SOURCES and type(n) is int and n >= 0 for k,n in e["submitted"].items()))
            events = e["events"]
            for field in ("first_by_route", "first_by_band", "first_by_source"):
                check(sum(events[field].values()) == events["first_ids"] and set(events[field]) <= SOURCES)
                check(all(type(n) is int and 0 <= n <= right["events"][field].get(k, 0)
                          for k,n in events[field].items()))
        check(type(w["proposals"]) is int and w["proposals"] >= 0 and
              w["proposals"] == sum(right["submitted"].values())-sum(left["submitted"].values()))
        check(w["first_ids"] == right["events"]["first_ids"]-left["events"]["first_ids"] >= 0)
        check(all(right["submitted"].get(k,0) >= n for k,n in left["submitted"].items()))
        for phase, times in w["phase_ns"].items():
            check(phase in PHASES and len(times) == 2 and all(type(v) is int and v >= 0 for v in times))
        for call in w["calls"].values():
            check(len(call["counts"]) == 64 and sum(call["counts"]) == call["n"])
            check(all(type(n) is int and n >= 0 for n in call["counts"]))
        for stage in w["stages"].values():
            if "residual" in stage:
                check(stage["residual"] == stage["opening"]+stage["entered"]-stage["exited"]-stage["closing"])
        if manifest["passes"][key]["representative"]:
            check(key == "system" and w["active_seconds"] >= 3900 and right["generation"] > left["generation"])
            check(w["optimizer_steps"] > 0 and w["decoded_tokens"] > 0 and w["proposals"] > 0)
    system = manifest["passes"].get("system", {})
    if system.get("representative") or system.get("recovered"):
        check("system" in ids)
    check(tables["opportunities"] == findings(tables["windows"]))
    kinds = {"timeline": ("work", "sample", "bin", "update", "gc", "pauses", "publications", "device"),
             "diagnostics": ("example", "native", "python", "gpu", "gap", "handoffs", "startup", "autograd", "timeout"),
             "capacity": ("operator", "reference", "selection", "counter", "control")}
    for table, valid in kinds.items():
        for row in tables[table]:
            name = row["pass"]
            check(name in manifest["passes"] and row["kind"] in valid)
            if "id" in row:
                check(row["id"] not in ids and re.fullmatch(name+r"\."+table+r"\.\d+", row["id"]))
                ids.add(row["id"])
            if "start_ns" in row:
                check(type(row["start_ns"]) is int and row.get("end_ns", row["start_ns"]) >= row["start_ns"])
            if row["kind"] == "sample":
                check(row["stage"] in SAMPLE_STAGES)
                check(all(type(v) in (float,int) for v in row["values"].values()))
            if row["kind"] == "work":
                check(row["end_ns"] >= row["start_ns"] and set(row["pending"]) <= set(LANES))
                check(all(type(n) is int and n >= 0 for n in row["pending"].values()))
            if row["kind"] == "update" and "busy_overlap_ns" in row:
                check(0 <= row["busy_overlap_ns"] <= row["covered_ns"] <= row["end_ns"]-row["start_ns"])
            if row["kind"] == "timeout":
                check(row["cause"] in ("transport_timeout", "solver_wall_timeout"))
                check(all(type(n) is int and n >= 0 for k,n in row.items()
                          if k not in ("id","pass","kind","cause")))
            if row["kind"] == "device":
                duration = row["end_ns"]-row["start_ns"]
                check(duration > 0 and 0 <= row["busy_ns"] <= duration and 0 <= row["api_ns"] <= duration)
            if row["kind"] in ("operator", "reference", "counter", "control"):
                check(row["status"] in ("complete", "truncated", "unsupported"))
            if row["kind"] == "control":
                check(row["load"] in ("idle", "compute", "copy"))
                if row["status"] == "complete":
                    check(row["seconds"] > 0 and 0 <= row["order"] < 6 and "index" in row)
                    check(row["load"] == "idle" or row["load_rate"] > 0)
                    check(len(row["service_s"]) == len(row["dispatch_s"]) == 7)
            if row["kind"] == "operator":
                check(row["operator"] in ("projection","embedding","normalization","adamw","attention"))
                check(len(row["shape"]) == len(row["stride"]) <= 16)
                if row["status"] == "complete":
                    check(row["ideal_bytes"] > 0 and row["seconds"] > 0 and row["work"] >= 0)
                    check(row["direction"] in ("training", "forward", "update"))
            if row["kind"] == "reference":
                check(row["name"] in ("device","gemm","h2d","d2h","host","multicore"))
                check(row["unit"] == ("operations/s" if row["name"] == "gemm" else "bytes/s"))
            if row["kind"] == "counter":
                check(re.fullmatch("[A-Za-z][A-Za-z0-9_]*", row["name"]))
                check(all(type(v) in (int,float) and v >= 0 for v in row.get("values", ())))
                check(row["unit"] in ("raw", "cycles", "requests", "waves", "KiB"))
            if row["kind"] == "gpu":
                check(row["clock"]["unit"] == "ns" and row["clock"]["source"] == "monotonic")
                duration = row["end_ns"]-row["start_ns"]
                check(0 <= row["concurrent_ns"] <= row["busy_ns"] <= duration)
                check(row["busy_ns"] + (row["idle_ns"] or 0) + row["unknown_ns"] == duration)
                check(set(row.get("phase_summed_ns", {})) <= PHASES | {"unresolved"})
                check(set(row.get("kernel_summed_ns", {})) <= set(KERNEL_GROUPS))
                check(set(row.get("operator_summed_ns", {})) <= set(KERNEL_GROUPS))
                check(sum(row.get("kernel_summed_ns", {}).values()) == sum(row.get("kernel_symbols_ns", {}).values()))
                check(0 <= row["counts"].get("fence_ns", 0) <= row["api_ns"])
                gaps = [g for g in tables["diagnostics"] if g["pass"] == name and g["kind"] == "gap"]
                check(len(gaps) == row["significant_gaps"])
                prior = row["start_ns"]
                for gap in gaps:
                    check(prior <= gap["start_ns"] <= gap["end_ns"]-10_000_000 <= row["end_ns"]-10_000_000)
                    check(0 <= gap.get("fence_ns", 0) <= gap["end_ns"]-gap["start_ns"])
                    check(gap.get("next_rule") in (None, "issuer_parent", "correlation"))
                    check(gap.get("next_phase", "unresolved") in PHASES | {"unresolved"})
                    prior = gap["end_ns"]
    shapes = {r["index"] for r in tables["capacity"] if r["kind"] == "operator"}
    for row in tables["capacity"]:
        check(row["pass"] == "calibration")
        if row["kind"] in ("counter", "control") and "index" in row:
            check(row["index"] in shapes)
        if row["kind"] == "selection" and "python" in manifest["passes"]:
            check(row["digest"] == manifest["passes"]["python"]["shape_digest"])


def read(archive):
    """Validate bounded streams in memory. Never extract or trust a member path."""
    import stat
    try:
        check(Path(archive).stat().st_size <= LIMIT)
        with zipfile.ZipFile(archive) as z:
            items = z.infolist()
            check(len(items) == len(MEMBERS) and set(z.namelist()) == set(MEMBERS))
            check(sum(m.file_size for m in items) <= EXPANDED)
            for info in items:
                check(info.orig_filename == info.filename and not info.flag_bits & 1)
                check(stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG))
                check(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
            check(z.getinfo("manifest.json").file_size <= 4*1024**2)
            manifest = json_record(z.read("manifest.json"))
            check(set(manifest["members"]) == set(MEMBERS)-{"manifest.json"})
            tables = {key:[] for key in TABLES}
            for name, meta in manifest["members"].items():
                check(meta["size"] == z.getinfo(name).file_size)
                digest = hashlib.sha256()
                size = 0
                with z.open(name) as stream:
                    while line := stream.readline(4*1024**2+1):
                        size += len(line)
                        check(size <= meta["size"] and len(line) <= 4*1024**2)
                        digest.update(line)
                        if name.endswith(".jsonl"):
                            rows = tables[name[:-6]]
                            check(len(rows) < 500_000)
                            rows.append(json_record(line))
                check(size == meta["size"] and digest.hexdigest() == meta["sha256"])
            validate(manifest, tables)
            return manifest, tables
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError,
            zipfile.BadZipFile, RuntimeError, EOFError) as err:
        raise ValueError("Malformed or corrupt review archive") from err


def chart(name, tables):
    """Static lanes on a shared monotonic scale inside this pass only."""
    from html import escape
    rows = [r for t in ("timeline", "diagnostics") for r in tables[t] if r["pass"] == name and "start_ns" in r]
    begin = min((r["start_ns"] for r in rows), default=0)
    end = max((r.get("end_ns",r["start_ns"]) for r in rows), default=begin)
    span = max(1, end-begin)
    lanes = {"Submissions/s":[], "Pending jobs":[], "CPU cores":[], "Runnable ms":[],
             "GPU busy % (host)":[], "PSS GiB":[], "Writes MiB/s":[], "WAL MiB":[], "GC":[], "Save":[],
             "Trace busy %":[], "Host API %":[], "Device idle ≥10 ms":[]}
    for r in rows:
        t = r["start_ns"]
        if r["kind"] in ("bin", "sample"):
            data = r["values"] if "values" in r else {k:v[2] for k,v in r["stats"].items()}
            for key, lane, unit in (("cores","CPU cores",1), ("gpu_busy_percent","GPU busy % (host)",1),
                        ("pss_bytes","PSS GiB",2**30), ("write_bytes_per_s","Writes MiB/s",2**20),
                        ("coordinator.runnable_ns","Runnable ms",1e6), ("wal_bytes","WAL MiB",2**20)):
                if key in data:
                    lanes[lane].append((t,r.get("end_ns",t)+10**9, data[key]/unit))
        elif r["kind"] == "work" and r["end_ns"] > t:
            lanes["Submissions/s"].append((t,r["end_ns"],r["submissions"]*1e9/(r["end_ns"]-t)))
            lanes["Pending jobs"].append((t,r["end_ns"],sum(r["pending"].values())))
        elif r["kind"] == "device":
            for field, lane in (("busy_ns", "Trace busy %"), ("api_ns", "Host API %")):
                lanes[lane].append((t,r["end_ns"],100*r[field]/(r["end_ns"]-t)))
        elif r["kind"] in ("gc","publications","gap"):
            lane = {"gc":"GC","publications":"Save","gap":"Device idle ≥10 ms"}[r["kind"]]
            lanes[lane].append((t,r["end_ns"],1))
            if r["kind"] == "publications" and "settle_start_ns" in r and "settled_ns" in r:
                lanes[lane].append((r["settle_start_ns"], r["settled_ns"], 1))
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="780" viewBox="0 0 1100 780">',
           '<rect width="1100" height="780" fill="#f6f9fc"/><g font-family="sans-serif" fill="#17324a">',
           f'<text x="16" y="28" font-size="19">{escape(name)} · {span/1e9:.3f} seconds · empty lanes lack samples</text>']
    for i, (title, points) in enumerate(lanes.items()):
        y = 88+i*55
        high = max((v for _,_,v in points), default=0)
        out.append(f'<text x="16" y="{y-17}" font-size="13">{title}</text>')
        if points:
            out.append(f'<text x="16" y="{y}" font-size="11">peak {high:.3g}</text>')
        out.append(f'<path d="M160 {y}h915" stroke="#b8cad6"/>')
        for a,b,value in points:
            x, width = 160+915*(a-begin)/span, max(.6,915*(min(end,b)-a)/span)
            h = max(.6, 42*value/high) if high else .6
            color = "#ad4a2c" if i>=8 else "#007879"
            out.append(f'<rect x="{x:.2f}" y="{y-h:.2f}" width="{width:.2f}" height="{h:.2f}" fill="{color}">'
                       f'<title>{(a-begin)/1e9:.3f}s · {value:.4g}</title></rect>')
    return "".join(out)+"</g></svg>\n"


def rebuild(archive, dest):
    if dest.exists():
        raise FileExistsError(dest)
    manifest, tables = read(archive)
    result = summarize(manifest, tables)
    with zipfile.ZipFile(archive) as z:
        result["manifest_sha256"] = sha(z.read("manifest.json"))
    result["profile_id"] = manifest.get("profile_id")
    result["runtime"] = manifest["runtime"]
    report = render(result)
    dest.mkdir(parents=True)
    for name in manifest["passes"]:
        if name != "calibration":
            (dest/f"{name}.svg").write_text(chart(name, tables))
    (dest/"summary.json").write_bytes(encode(result))
    (dest/"review.md").write_text(report)
    return result
