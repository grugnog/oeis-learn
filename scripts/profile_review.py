"""Compact, allowlisted, versioned profile handoff and offline review (stdlib)."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import zipfile

LIMIT = 30 * 1024**2
EXPANDED = 256 * 1024**2
TABLES = ("windows", "timeline", "diagnostics", "capacity", "opportunities")
MEMBERS = ("manifest.json", "review.md", *(name + ".jsonl" for name in TABLES))
KINDS = ("system", "python", "native", "rocm", "training", "calibration")
STATUSES = ("completed", "limited", "failed", "interrupted")
POOLS = ("fast", "solver", "check")
RATES = {"proposals_per_second": "proposals", "tokens_per_second": "decoded_tokens",
         "steps_per_second": "optimizer_steps"}
REASONS = {"interval only", "CPU samples unavailable", "invalid Python trace", "py-spy unavailable",
           "perf unavailable", "shapes unavailable", "dependency unavailable", "cancelled"}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def numbers(row, names):
    return {key: row[key] for key in names if type(row.get(key)) in (int, float) and math.isfinite(row[key])}


def sha(data):
    return hashlib.sha256(data).hexdigest()


# Export numeric fields from known counter families only. Raw names, path
# fragments, symbols, process identities and exception messages stay local.
FAMILIES = re.compile(
    r"(?:fast|check|solver|admit|cross_admit|visible|stateful|coordinator|comparison|fit|"
    r"qualification|extension|loop_witness|catalog|cache|origin|submitted|recipient|calls|"
    r"unresolved_cache_deltas|blocking_poll|empty_reply|reply_messages|worker|accepted|not_accepted|"
    r"eligible|ineligible|assignments|encoder|feature|input|train|decode|released|gc|censored|"
    r"publication|recovery|loss|slow|deferral|results|proposals|optimizer|proposal|examples|result)"
    r"[a-z0-9_.]{0,96}")
RESOURCE = re.compile(
    r"(?:(?:fast|solver|check|coordinator)\.)?(?:cpu|memory|io|host|cgroup|other_host|gpu|mem|"
    r"power|temp|freq|fan|wal|state|pss|rss|shared|private|free|minor|major|main|read|write|rchar|"
    r"wchar|missing|unclassified|blocked|running|runnable|cores|MemTotal|MemAvailable|SwapFree|Dirty|"
    r"Writeback|archive.sqlite|visible-index.sqlite|tested-v2.sqlite|lineage.sqlite)[a-z0-9_.]{0,64}")
ROLES = (*POOLS, "coordinator", "other", "unresolved", "background")
SITES = ("allocation", "qualification", "simplification", "solving", "fitting", "execution", "data",
         "worker", "training", "generation", "wait", "unresolved")
LANES = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")
PHASES = set("""other recovery recovery_worker_shutdown archive_activation activate_compact bundle_checks bundle_load deserialize_bundle
unpack_parents membership_checks membership_joins read_bundle decode_training_snapshot verify_training_snapshot
restore_loops restore_visible novelty_attach learner_restore pending_dispatch save_selection capture_loops
capture_state publish bundle_serialize pack_parents serialize_bundle bundle_fsync bundle_directory_fsync
bundle_hash lineage_flush capture_training_snapshot bundle_write compact_weights commit_generation
seal_training_snapshot publication rotate export_model export_serialize export_fsync catalog_read donor_parent
stateful_input encode sample decode release_page worker_poll handle_results worker_select worker_drain
worker_dispatch training_draw prepare_input upload_input forward_loss targets prediction loss clear_gradients
backward optimizer chunk_encoding sequence_encoding grammar_mask grammar_step decode_step prefill update_to_input
sample_choice compact_rows deferred wait sampling apply_choice worker_wake worker_results""".split())
SOURCES = set("""archive_transfer independent edit model unattributed unknown transfer_refit cross original
direct cross_target expression_mutation stateful_mutation constant_refit transfer_mutation requalification
20-99 100-999 1000-10001""".split())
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
        for line in stream:
            row = json.loads(line)
            stage = row["stage"]
            if stage not in ("measure", "save", "warmup", "recovery"):
                continue
            values = counters(row["metrics"], RESOURCE)
            # Keep separate devices. Ordinals are anonymous and stable within a pass.
            for index, disk in enumerate(sorted(row.get("disks", {}))):
                values.update({f"disk{index}."+k: v for k, v in numbers(row["disks"][disk],
                               ("read_sectors", "write_sectors", "busy_ms", "weighted_ms")).items()})
            yield dict(kind="sample", stage=stage, start_ns=row["monotonic_ns"], values=values,
                       report_gap_s=row["report_gap_s"])


def window_record(name, w):
    record = dict(id=name, **numbers(w, WINDOW_FIELDS))
    record["occupancy"] = {pool: numbers(stats, ("assigned", "service"))
                           for pool, stats in w["occupancy"].items() if pool in POOLS}
    record["endpoints"] = list(map(safe_endpoint, w["endpoints"]))
    record["phase_ns"] = phases(w.get("phase_ns", {}))
    record["gc_main_ns"] = phases(w.get("gc_main_ns", {}))
    record["input_gap_phase_ns"] = phases(w.get("input_gap_phase_ns", {}))
    record["gc_generation_ns"] = {i: v for i, v in w.get("gc_generation_ns", {}).items() if str(i) in "012"}
    record["gap_open"] = w.get("gap_open")
    record["calls"] = {k: v for k, v in w.get("calls", {}).items() if k in PHASES and v["n"]}
    record["catalog_cost"] = numbers(w.get("catalog_cost", {}), ("lookups", "source_reads", "source_ns",
                "lookup_ns", "prompt_hits", "window_hits", "validation_ns", "validations", "evictions"))
    for key in ("training_metrics", "tested_signatures", "counters", "worker_failure_causes"):
        record[key] = counters(w.get(key, {}))
    record["flow"] = counters(w["balance"]["flow"])
    record["stages"] = {k: numbers(v, ("opening", "closing", "entered", "exited", "completed", "failed",
        "attempts", "requeued", "published", "timeout", "lost", "service_ns", "residual", "ns_per_receipt"))
        for k, v in w["balance"]["stages"].items() if k in LANES}
    record["settings"] = numbers(w.get("settings", {}).get("settings", {}), ("training_batch_size",
        "proposal_batch_size", "independent_draw_rate", "solver_fit_seconds", "fast_workers",
        "check_workers", "solver_workers", "comparison_rate"))
    return record

def add_pass(root, name, meta, data, tables):
    def add(table, kind, **kwargs):
        tables[table].append({"pass":name, "kind":kind, **kwargs})
    if root and meta["attempt"] and data:
        for row in samples(root, name, meta["attempt"]):
            add("timeline", **row)
    if "training" in data:
        w = data["training"]
        tables["windows"].append(window_record(name, w))
        for row in w["timeline"]:
            add("timeline", "work", **numbers(row, ("start_ns", "end_ns", "submissions", "updates", "tokens",
                                                    "waits_s", "saves_s", "failures")),
                queued=numbers(row["queued"], LANES), pending=numbers(row["pending"], LANES),
                phase_ns=phases(row["phase_ns"]),
                occupancy={k:numbers(v, ("assigned", "service")) for k, v in row["occupancy"].items() if k in POOLS})
        for kind, keys in (("gc", ("generation", "start_ns", "end_ns", "thread_cpu_ns")),
                           ("pauses", ("start_ns", "end_ns", "wall_ns", "cpu_ns")),
                           ("publications", ("generation", "start_ns", "end_ns", "last_update_ns", "next_update_ns",
                                             "bundle_bytes", "export_bytes"))):
            for row in w.get(kind, []):
                values = numbers(row, keys)
                if "phases" in row:
                    values["phase_ns"] = phases(row["phases"])
                if kind == "gc":
                    values["thread"] = sha(encode([name, row["native_tid"]]))[:12]
                if kind == "publications":
                    values["trigger"] = "exit" if row.get("trigger") == "exit" else "periodic"
                add("timeline", kind, **values)
        if "startup" in w:
            add("diagnostics", "startup", phase_ns=phases(w["startup"]["phase_ns"]),
                **numbers(w["startup"], ("session_start_ns", "first_update_ns")))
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
            direction = next((k for k in ("h2d", "d2h", "d2d", "hosttodevice", "devicetohost",
                                         "devicetodevice", "htod", "dtoh", "dtod") if k in label.lower()), "unknown")
            transfers[direction] = transfers.get(direction, 0)+n
        add("diagnostics", "gpu", clock=g["clock"], counts=g["counts"], copy_bytes=transfers,
            sites=g["summed_sites_ns"], launch_delay_ns=g["launch_delay_ns"], idle_ns=g["idle_ns"],
            lost=g["lost"], **numbers(g, ("start_ns", "end_ns", "busy_ns", "kernel_ns", "copy_ns",
                 "api_ns", "api_device_overlap_ns", "concurrent_ns", "overlap_ns", "unknown_ns", "uncovered_ns",
                 "short_gap_ns", "short_gaps", "significant_gaps", "duplicate_copies", "linked", "unmatched")))
        for gap in g["gaps"]:
            add("diagnostics", "gap", **gap)
        for row in g["examples"]:
            add("diagnostics", "example", population="launch", activity=row["kind"],
                rule=row["rule"], **numbers(row, ("issued_ns", "returned_ns", "start_ns", "end_ns")))
        if "training" in g:
            training = g["training"]
            add("diagnostics", "autograd", partial=training["partial"],
                **numbers(training, ("allocations", "allocated_bytes", "autograd_links", "autograd_unmatched")))
            for row in training["updates"]:
                add("timeline", "update", **numbers(row, ("batch", "start_ns", "end_ns", "consumed", "published",
                                                         "examples", "positions", "tokens", "draws", "page")))


def portable(summary, root=None):
    tables = {k: [] for k in TABLES}
    manifest = dict(schema=1, passes={}, device=summary["device"], source_verified=summary["source_verified"],
                    revision=summary["revision"], profile_id=summary.get("profile_id"), clock="monotonic_ns")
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
        manifest["passes"][kind] = meta
        if "before" in data:
            meta.update(split=data["split"], opening=data["before"]["generation"], closing=data["after"]["generation"])
        add_pass(root, kind, meta, data, tables)
    return manifest, tables


def summarize(manifest, tables):
    result = {"passes": manifest["passes"], "windows": {}, "source_verified": manifest["source_verified"]}
    for window in tables["windows"]:
        row = window.copy()
        seconds = row["active_seconds"]
        for rate, name in RATES.items():
            row[rate] = row[name] / seconds if seconds else None
        row["per_active_hour"] = 3600 * row["first_ids"] / seconds if seconds else None
        row["per_million"] = 1e6 * row["first_ids"] / row["proposals"] if row["proposals"] else None
        result["windows"][row["id"]] = row
    return result


def render(summary):
    lines = ["# Discovery profile", "",
             "Review before sharing. Hardware, software, revision, timing and workload fingerprints remain.",
             "Keep raw traces and local logs private.", ""]
    if not summary["source_verified"]:
        lines.append("**Source verification failed. Withhold all performance estimates.**")
    for name, info in summary["passes"].items():
        lines.extend(["", f"## {name} — {info['status']}", "", ", ".join(info["limitations"])])
        if name == "system" and not info["representative"]:
            lines.append("Interval only. Whole-run estimates unavailable.")
        row = summary["windows"].get(name)
        if row and row["active_seconds"]:
            lines += [f"{row['proposals_per_second']:.2f} proposals/s, {row['tokens_per_second']:.1f} tokens/s, "
                      f"{row['steps_per_second']:.3f} steps/s over {row['active_seconds']:.3f} active seconds.",
                      "", "| Pool | Assigned | In service |", "| --- | --- | --- |"]
            for pool, stats in row["occupancy"].items():
                lines.append(f"| {pool} | {stats.get('assigned', 'unknown')} | {stats.get('service', 'unknown')} |")
    return "\n".join(lines) + "\n"


def pack(root, manifest, tables):
    for reduction in range(3):
        manifest["reduction"] = reduction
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
