"""Reduce the portable learner observations without loading the training package."""

AUDITS = ("admit", "cross_admit")
OUTCOMES = ("first", "reactivated", "alternative", "replacement", "unchanged")
PAYLOAD = ("bundle_bytes", "parent_entries", "parent_block_bytes", "loop_records",
           "loop_text_bytes", "training_row_block_bytes")
MEMORY = ("pss_bytes", "rss_sum_bytes", "state_bytes", "wal_bytes", "memory.current",
          "shared_execution_allocated_bytes", "private_bytes", "coordinator.private_bytes",
          "fast.private_bytes", "solver.private_bytes", "check.private_bytes")


def memory(samples):
    result = {}
    for key in MEMORY:
        values = [sample[key] for sample in samples if key in sample]
        if values:
            result[key] = dict(peak=max(values), samples=len(values))
            if len(values) > 1:
                result[key]["change"] = values[-1] - values[0]
    return result


def resources(meta, samples):
    recovery = memory([s["values"] for s in samples if s["stage"] == "recovery"])
    if recovery:
        meta["recovery_memory"] = recovery
    observed = [s["values"] for s in samples if s["stage"] == "measure"
                and "supervisor.running_ns" in s["values"]]
    if observed:
        times = {field: sum(s["supervisor." + field] for s in observed)
                 for field in ("running_ns", "runnable_ns", "blocked_estimate_ns", "unclassified_ns")
                 if all("supervisor." + field in s for s in observed)}
        meta["supervisor"] = dict(samples=len(observed), **times)


def validate(window):
    if "draws" in window:
        counts = window["draws"]
        if (set(counts) != {*AUDITS, "existing"} or
                any(type(v) is not int or v < 0 for v in counts.values()) or
                sum(counts.values()) != window["training_metrics"].get("examples", 0)):
            raise ValueError("Inconsistent training draw counts")
    c = window["counters"]
    if "recipient.capacity_sample_ns" in c:
        for field in ("recipient.capacity_full_ns", "recipient.general_full_ns"):
            if not 0 <= c.get(field, 0) <= c["recipient.capacity_sample_ns"]:
                raise ValueError("Invalid recipient capacity duration")
        for stage in AUDITS:
            counts = [c.get(stage + "." + key, 0) for key in OUTCOMES]
            if min(counts) < 0 or sum(counts) != c.get(stage + ".eligible", 0):
                raise ValueError("Inconsistent eligible publication counts")


def ratio(n, d):
    return n / d if d else None


def qualification(w):
    c = w["counters"]
    seconds = w["active_seconds"]
    pages = w["training_metrics"].get("released_pages", 0)
    duration = c["recipient.capacity_sample_ns"]
    result = {kind + "_fraction": ratio(c.get("recipient." + kind + "_ns", 0), duration)
              for kind in ("capacity_full", "general_full")}
    for stage in AUDITS:
        route = {key: c.get(stage + "." + key, 0) for key in (*OUTCOMES, "eligible", "ineligible")}
        work = w["stages"][stage]
        # Successful and failed attempts may both cost time. Timed-out
        # attempts have no completion stamp and stay separate.
        service = work["service_ns"] + work["failed_service_ns"]
        route["service_ns_per_eligible"] = ratio(service, route["eligible"])
        for key in ("entered", "completed", "published"):
            route[key] = work[key]
        for key in ("published", "eligible"):
            route[key + "_per_page"] = ratio(route[key], pages)
            route[key + "_per_second"] = ratio(route[key], seconds)
        result[stage] = route
    return result


def checkpoint(event, recovery):
    load = event["kind"] == "startup"
    prefix = "recovery_" if load else ""
    payload = {key: event[prefix + key] for key in PAYLOAD if prefix + key in event}
    phase = "deserialize_bundle" if load else "serialize_bundle"
    elapsed = event.get("phase_ns", {}).get(phase, [0])[0]
    complete = event.get("deserialize_calls") == 1 if load else event.get("outcome") == "complete"
    speed = payload["bundle_bytes"] * 1000 / elapsed if complete and elapsed and "bundle_bytes" in payload else None
    return dict(payload, trigger="restore" if load else event["trigger"], mb_per_second=speed,
                memory=recovery if load else {key: event[key] for key in MEMORY if key in event})


def describe(w, meta, tables):
    if "recipient.capacity_sample_ns" in w["counters"]:
        w["qualification"] = qualification(w)
    if "supervisor" in meta:
        w["supervisor"] = meta["supervisor"]
    diagnostics = [r for r in tables["diagnostics"] if r["pass"] == w["id"]]
    saves = [r for r in diagnostics if r["kind"] == "startup" and "recovery_bundle_bytes" in r]
    saves.extend(r for r in tables["timeline"] if r["pass"] == w["id"] and
                 r["kind"] == "publications" and "outcome" in r)
    if saves:
        w["checkpoints"] = [checkpoint(event, meta.get("recovery_memory", {})) for event in saves]


def value(n, digits=3):
    return "—" if n is None else f"{n:.{digits}f}"


def mb(n):
    return value(n / 1e6 if n is not None else None)


def qualification_lines(w):
    q = w["qualification"]
    lines = ["", "### Independent checks", "",
             "| Route | Submitted | Completed | Published | Eligible | Eligible/s | Eligible/page | Service ms/eligible |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for stage, label in zip(AUDITS, ("Direct", "Cross-target")):
        r = q[stage]
        ns = r["service_ns_per_eligible"]
        lines.append(f"| {label} | {r['entered']} | {r['completed']} | {r['published']} | {r['eligible']} | "
                     f"{value(r['eligible_per_second'])} | {value(r['eligible_per_page'], 5)} | "
                     f"{value(ns / 1e6 if ns is not None else None)} |")
    lines += ["", "Service sums completed and failed calls with timestamps. Worker times overlap. "
              "Eligibility includes repeats. A dash indicates an unavailable rate.", "",
              "| Route | First | Reactivated | New structure on solved entry | Replaced binding | Unchanged | Later draws |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for stage, label in zip(AUDITS, ("Direct", "Cross-target")):
        r = q[stage]
        lines.append(f"| {label} | {r['first']} | {r['reactivated']} | {r['alternative']} | {r['replacement']} | "
                     f"{r['unchanged']} | {w.get('draws', {}).get(stage, '—')} |")
    if "draws" in w:
        lines += ["", f"Draws follow the row installed during this window. {w['draws']['existing']} draws used "
                  "earlier rows. Repeats leave ownership unchanged."]
    else:
        lines += ["", "The draw history is incomplete. Route attribution is unavailable."]
    if "matching" in w:
        hits = w["matching"]
        lines += ["", f"{hits.get('exact_hits', 0)} exact matches on other entries. Skips by reason include "
                  f"{hits.get('capacity_skips', 0)} for capacity, {hits.get('pending_skips', 0)} already pending, "
                  f"{hits.get('fanout_skips', 0)} for fan-out and {hits.get('policy_skips', 0)} for policy."]
    if q["capacity_full_fraction"] is not None:
        lines.append(f"All recipient slots were occupied for {q['capacity_full_fraction']:.1%} of observed time. "
                     f"General slots were full for {q['general_full_fraction']:.1%}. These intervals overlap.")
    return lines


def cache_lines(w):
    flow, tested = w["flow"], w["tested_signatures"]
    lines = ["", "### Execution and data reuse", ""]
    if "indexed.executions" in flow:
        lines += [f"Indexed evaluations reused {flow['indexed.local_hits']} local and "
                  f"{flow['indexed.shared_hits']} shared results. {flow['indexed.executions']} required execution."]
    if "shared.reads" in flow:
        lines += [f"The shared cache received {flow['shared.reads']} page reads and "
                  f"{tested.get('shared.writes', 0)} writes with {tested.get('shared.bypasses', 0)} bypasses. "
                  f"Complete transfers read {flow['shared.read_bytes']/1e6:.2f} MB and wrote "
                  f"{flow['shared.write_bytes']/1e6:.2f} MB. These are logical bytes. Physical traffic is unknown."]
    if "catalog.group_reads" in flow:
        lines.append(f"Visible index groups had {flow['catalog.group_hits']} hits and {flow['catalog.group_reads']} reads. "
                     f"Worker catalog lookups took {flow.get('catalog.lookup_ns', 0)/1e6:.2f} ms "
                     f"with {flow.get('catalog.source_reads', 0)} source reads and "
                     f"{flow.get('catalog.prompt_hits', 0)} prompt hits.")
    if "cache.read_ns" in flow or "cache.write_ns" in flow:
        lines += ["", "| Verdict | Local hits | SQLite hits | Misses |", "| --- | ---: | ---: | ---: |"]
        for kind in ("qualification", "comparison", "extension", "loop_witness"):
            lines.append(f"| {kind} | {tested.get(kind+'.hot_hits', 0)} | "
                         f"{tested.get(kind+'.durable_hits', 0)} | {tested.get(kind+'.misses', 0)} |")
        lines += ["", f"SQLite reads took {flow.get('cache.read_ns', 0)/1e6:.2f} ms and writes took "
                  f"{flow.get('cache.write_ns', 0)/1e6:.2f} ms across workers. "
                  f"Initialization lock time was {flow.get('cache.init_lock_ns', 0)/1e6:.2f} ms."]
        if "cache.read_offcpu_ns" in flow:
            lines.append(f"Off-CPU estimates were {flow['cache.read_offcpu_ns']/1e6:.2f} ms for reads and "
                         f"{flow['cache.write_offcpu_ns']/1e6:.2f} ms for writes. "
                         "Scheduling, storage and lock waits can all contribute.")
    if "wasm.executions" in flow:
        lines += ["", f"Wasmtime spent {flow['wasm.compile_ns']/1e6:.2f} ms compiling "
                  f"{flow['wasm.compilations']} candidate modules and reused "
                  f"{flow['wasm.module_hits']} compiled modules and {flow['wasm.prepared_hits']} prepared programs. "
                  f"{flow['wasm.executions']} executions took {flow['wasm.execute_ns']/1e6:.2f} ms including "
                  f"{flow['wasm.instance_ns']/1e6:.2f} ms creating instances. "
                  f"{flow['wasm.warm_memory_reuses']} of {flow['wasm.guest_instances']} guest instances "
                  "reused pooled memory. Execution includes extension probes."]
    if flow.get("unresolved_cache_deltas"):
        lines.append(f"{flow['unresolved_cache_deltas']} interrupted jobs may have unreported cache work.")
    return lines


def latency_lines(detail):
    counts = detail["counts"]
    lines = ["", "### Worker latency", "",
             "Bounds in milliseconds for observed calls. Queue ends at dispatch. Wait ends at worker start. "
             "Delivery covers a batch. Service and collection cover individual jobs.", "",
             "| Stage | Interval | Samples | p50 | p95 | p99 |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    for key, dist in sorted(detail["delays"].items()):
        stage, _, metric = key.partition(".")
        if metric not in ("queue_ns", "dispatch_to_start_ns", "wait_ns", "delivery_ns", "native_ns",
                          "collection_ns", "replacement_ns", "ready_refill_ns"):
            continue
        label = "service" if metric == "native_ns" else metric[:-3].replace("_", " ")
        bounds = []
        for p in ("p50", "p95", "p99"):
            low, high = dist[p]
            bounds.append(f"{low/1e6:.3g}–{high/1e6:.3g}" if high is not None else f"≥{low/1e6:.3g}")
        lines.append(f"| {stage} | {label} | {dist['n']} | " + " | ".join(bounds) + " |")
    lines += ["", f"Dropped {counts.get('queue_stamps_dropped', 0)} queue timestamps and "
              f"excluded {counts.get('invalid_intervals', 0)} invalid intervals."]
    if "indexed_probes_sampled" in counts:
        lines.append(f"{counts['indexed_probes_sampled']} sampled visible probes required "
                     f"{counts.get('indexed_evaluations_sampled', 0)} indexed evaluations.")
    idle = [f"{k.split('.')[0]} {v/1e9:.3f} s" for k,v in sorted(counts.items()) if k.endswith(".eligible_slot_ns")]
    if idle:
        lines.append("Idle worker time with queued work eligible for the pool was " + ", ".join(idle) +
                     ". Multiple slots can observe the same job.")
    return lines


def render(w):
    lines = []
    if "qualification" in w:
        lines.extend(qualification_lines(w))
    flow = w["flow"]
    if "indexed.executions" in flow:
        lines.extend(cache_lines(w))
    if "supervisor" in w:
        s = w["supervisor"]
        delay = f"{s['runnable_ns']/1e6:.2f} ms" if "runnable_ns" in s else "an unknown duration"
        lines += ["", f"Across {s['samples']} sampled intervals the Rust I/O supervisor ran for "
                  f"{s['running_ns']/1e6:.2f} ms and waited runnable for {delay}. "
                  "These times are included in the coordinator process."]
    for pool in ("fast", "solver", "check"):
        if pool + ".replacements" in flow:
            lines += ["", f"Replacing {flow[pool+'.replacements']} {pool} workers took "
                      f"{flow[pool+'.replacement_ns']/1e6:.2f} ms on the coordinator."]
    if "checkpoints" in w:
        lines += ["", "### Checkpoint payloads", "",
                  "| Event | Bundle MB | MB/s | Parents | Parent MB | Loop records | Loop text MB | Private Δ MB | Shared cache peak MB |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for record in w["checkpoints"]:
            private = record["memory"].get("private_bytes", {}).get("change")
            peak = record["memory"].get("shared_execution_allocated_bytes", {}).get("peak")
            lines.append(f"| {record['trigger']} | {mb(record.get('bundle_bytes'))} | {value(record['mb_per_second'], 1)} | "
                         f"{record.get('parent_entries', '—')} | {mb(record.get('parent_block_bytes'))} | "
                         f"{record.get('loop_records', '—')} | {mb(record.get('loop_text_bytes'))} | "
                         f"{mb(private)} | {mb(peak)} |")
        lines += ["", "Rates cover bundle serialization or deserialization. Parent sizes use encoded blocks. "
                  "Loop text counts logical UTF-8 bytes. Private memory changes use the first and last samples. "
                  "Shared cache size counts allocated file blocks. A dash indicates missing evidence."]
    return lines
