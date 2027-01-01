"""Reduce the portable learner observations without loading the training package."""

from collections import Counter
import hashlib
import json
from math import isfinite

AUDITS = ("admit", "cross_admit")
SOLVER_OUTCOMES = ("fitted", "inconsistent", "resource_exhausted", "invalid_operation",
                   "invalid_source", "unsupported", "indeterminate")
SOLVER_FIELDS = (*SOLVER_OUTCOMES, "service_ns", "fitted_ns", "full_visible", "censored",
                 *(stage + "." + key for stage in AUDITS for key in ("published", "eligible", "first")))
OUTCOMES = ("first", "reactivated", "alternative", "replacement", "unchanged")
PAYLOAD = ("bundle_bytes", "parent_entries", "parent_block_bytes", "loop_records",
           "loop_text_bytes", "training_row_block_bytes")
MEMORY = ("executions.sqlite_bytes", "current.sqlite_bytes", "cache.sqlite_bytes", "requests.sqlite_bytes",
          "recovery_bytes", "prompts_bytes", "pss_bytes", "rss_sum_bytes", "state_bytes", "wal_bytes", "memory.current",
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
    observed = [s["values"] for s in samples if s["stage"] == "measure"]
    for lane in ("supervisor", "helper"):
        registered = [row for row in observed if lane + ".running_ns" in row]
        if registered:
            times = {field: sum(s[lane + "." + field] for s in registered)
                     for field in ("running_ns", "runnable_ns", "blocked_estimate_ns", "unclassified_ns")
                     if all(lane + "." + field in s for s in registered)}
            meta[lane] = dict(samples=len(registered), intervals=max(0, len(observed)-1), **times)
    complete = [s for s in observed if {"tree_cpu_ns", "tree_elapsed_ns"} <= s.keys()]
    if complete:
        meta["process_tree"] = dict(samples=len(complete), intervals=max(0, len(observed)-1),
                                    cpu_ns=sum(s["tree_cpu_ns"] for s in complete),
                                    wall_ns=sum(s["tree_elapsed_ns"] for s in complete))


COORDINATION = {"owner_cpu_ns", "process_cpu_ns", "shifted_cpu_ns", "wall_ns",
                "model_service_overlap_ns", "observed_updates", "observed_replies"}


def coordination(window):
    """Use one inclusive process clock. Worker CPU moved outside it needs a separate measurement."""
    c = dict(window.get("coordination", {}))
    q = window.get("verification", {})
    counts = q.get("counters", {})
    process, shifted = c.get("process_cpu_ns"), c.get("shifted_cpu_ns")
    charged = process + shifted if process is not None and shifted is not None else None
    c.update(charged_cpu_ns=charged, cpu_seconds_per_1000_resolved=(
        ratio(charged / 1e6, counts.get("new_verdicts")) if charged is not None else None))
    observed = q.get("details")
    queues = [name for name in QUEUES if "service_" + name in counts]
    c["missing_completion_stamps"] = None
    if queues and observed is not None:
        c["missing_completion_stamps"] = sum(max(
            0, counts["service_" + name] - observed.get(name + ".completion_to_commit_ns", {}).get("count", 0))
            for name in queues)
    return c


def replay_charge(process_ns, worker_ns, shifted_ns, resolved):
    """Use the production charge. Also bound it with the entire worker pool."""
    if not all(map(natural, (process_ns, worker_ns, shifted_ns))) or shifted_ns > worker_ns:
        raise ValueError("invalid worker CPU attribution")
    result = coordination(dict(coordination=dict(process_cpu_ns=process_ns, shifted_cpu_ns=shifted_ns),
                               verification=dict(counters=dict(new_verdicts=resolved))))
    return dict(result, worker_cpu_ns=worker_ns, inclusive_cpu_ns=process_ns+worker_ns)


def validate(window):
    if "coordination" in window:
        c = window["coordination"]
        if (not {"owner_cpu_ns", "wall_ns"} <= c.keys() <= COORDINATION
                or not all(map(natural, c.values())) or not c["wall_ns"]
                or c.get("model_service_overlap_ns", 0) > c["wall_ns"]):
            raise ValueError("Invalid coordinator timing")
    if "verification" in window:
        validate_verification(window["verification"])
    if "solver_buckets" in window:
        validate_solver(window)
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


def validate_solver(w):
    seconds = w["settings"].get("solver_fit_seconds")
    if type(seconds) not in (int, float) or not isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid solver deadline")
    buckets = w["solver_buckets"]
    if not buckets or buckets[-1]["upper_ms"] is not None:
        raise ValueError("Missing solver overflow bucket")
    previous = 0
    total = Counter()
    for index, row in enumerate(buckets):
        limit = row["upper_ms"]
        if index < len(buckets) - 1 and (type(limit) is not int or limit <= previous):
            raise ValueError("Invalid solver duration bounds")
        counts = Counter({k: v for k, v in row.items() if k != "upper_ms"})
        if any(k not in SOLVER_FIELDS or type(v) is not int or v < 0 for k, v in counts.items()):
            raise ValueError("Invalid solver counts")
        replies = sum(counts[k] for k in SOLVER_OUTCOMES)
        for n, ns in ((replies - counts["fitted"], counts["service_ns"] - counts["fitted_ns"]),
                      (counts["fitted"], counts["fitted_ns"])):
            if ((not n and ns) or (previous and ns < n * (previous * 1_000_000 + 1))
                    or (limit is not None and ns > n * limit * 1_000_000)):
                raise ValueError("Inconsistent solver duration")
        if (counts["fitted_ns"] > counts["service_ns"] or (counts["cross_admit.published"] and not counts["fitted"]) or
                not counts["admit.published"] <= counts["full_visible"] <= counts["fitted"] or
                counts["censored"] > counts["fitted"] or
                any(not counts[s+".first"] <= counts[s+".eligible"] <= counts[s+".published"] for s in AUDITS)):
            raise ValueError("Inconsistent solver qualification counts")
        total.update(counts)
        previous = limit
    stage = w["stages"]["solver"]
    timeouts = w["flow"].get("solver.wall_timeouts", 0)
    if (sum(total[k] for k in SOLVER_OUTCOMES) != stage["completed"] or
            total["service_ns"] != stage["service_ns"] or
            type(timeouts) is not int or not 0 <= timeouts <= stage["timeout"]):
        raise ValueError("Solver buckets do not reconcile with worker service")


def solver_cutoffs(w):
    """Truncate observed work on fixed requests. A watchdog exit has no known answer."""
    deadline = w["settings"]["solver_fit_seconds"]
    timeouts = w["flow"].get("solver.wall_timeouts", 0)
    later = Counter()
    cutoffs = []
    for bucket in reversed(w["solver_buckets"]):
        ms = bucket["upper_ms"]
        if ms is not None and ms < deadline * 1000:
            n = sum(later[k] for k in SOLVER_OUTCOMES)
            cutoffs.append(dict(
                limit_ms=ms, later_replies=n, later_fits=later["fitted"],
                later_full_visible=later["full_visible"], later_inconsistent=later["inconsistent"],
                later_eligible={s: later[s+".eligible"] for s in AUDITS},
                later_first={s: later[s+".first"] for s in AUDITS},
                reply_seconds=(later["service_ns"] - n * ms * 1_000_000) / 1e9,
                timeout_seconds=timeouts * (deadline - ms / 1000)))
        later.update({k: v for k, v in bucket.items() if k != "upper_ms"})
    return cutoffs[::-1]


def ratio(n, d):
    return n / d if d else None


def offer_cohort(offers, uses, withdrawals, *, start_ns, end_ns):
    """Reduce same-clock first offers and successful optimizer uses on a fixed window.

    Include prior offers and their known uses in the input. A later withdrawal
    leaves the original offer in the denominator until the common cutoff.
    Return only aggregate counts and a digest of the fresh identities.
    """
    if not natural(start_ns) or not natural(end_ns) or end_ns <= start_ns:
        raise ValueError("Invalid observation interval")
    if any(not isinstance(k, str) or not natural(t) for k, t in offers.items()):
        raise ValueError("Invalid committed offer")
    for key, when in withdrawals.items():
        if key not in offers or not natural(when) or when < offers[key]:
            raise ValueError("Unmatched withdrawal")
    fresh = {k: t for k, t in offers.items() if start_ns <= t <= end_ns}
    prior = {k for k, t in offers.items() if t < start_ns and withdrawals.get(k, end_ns) >= start_ns}
    first = {}
    count = 0
    for key, when in uses:
        if key not in offers or not natural(when) or when < offers[key]:
            raise ValueError("Unmatched optimizer use")
        if when <= end_ns:
            first[key] = min(first.get(key, when), when)
            count += when >= start_ns
    used = sorted(first[k] - t for k, t in fresh.items() if k in first)
    waits = [end_ns - t for k, t in fresh.items() if k not in first]
    prior_used = sum(first.get(k, -1) >= start_ns for k in prior)
    n, served = len(fresh), len(used)
    digest = hashlib.sha256(json.dumps(sorted(fresh), separators=(",", ":")).encode()).hexdigest()
    return dict(cohort=digest, horizon_ns=end_ns-start_ns, offered=n, served=served,
                served_fraction=ratio(served, n), remaining=len(waits),
                withdrawn=sum(withdrawals.get(k, end_ns+1) <= end_ns for k in fresh),
                prior_offers=len(prior), prior_used=prior_used,
                repeated=count-sum(t >= start_ns for t in first.values()),
                oldest_wait_ns=max(waits, default=None), youngest_wait_ns=min(waits, default=None),
                mean_wait_ns=ratio(sum(waits), len(waits)),
                time_to_half_ns=used[(n-1)//2] if n and served * 2 >= n else None)


def compare_feedback(left, right, *, order_changes=None, service_rates=None, backlog_deltas=None,
                     rate_variation=0, served_variation=0):
    """Only publish a paired median when both arms reach half the same cohort.

    Order changes are log ratios with improvements positive. The two
    variation bounds are absolute differences in the corresponding units.
    """
    same = all(left[k] == right[k] for k in ("cohort", "horizon_ns", "offered"))
    pair = [left["time_to_half_ns"], right["time_to_half_ns"]]
    fractions = [left["served_fraction"], right["served_fraction"]]
    limits = []
    if not same:
        limits.append("different cohort or horizon")
    elif None in pair:
        limits.append("censored median")
    elif fractions[0] - fractions[1] > served_variation:
        limits.append("lower served fraction")
    if service_rates is not None and service_rates[0] - service_rates[1] > rate_variation:
        limits.append("lower recipient rate")
    if order_changes is not None and min(order_changes) <= 0 < max(order_changes):
        limits.append("order reversal")
    if backlog_deltas is not None and backlog_deltas[1] > max(0, backlog_deltas[0]):
        limits.append("growing backlog")
    return dict(comparable=same, median_ns=pair if same and None not in pair else None,
                fractions=fractions, limitations=limits)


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
    if not load:
        if "start_ns" in event and "end_ns" in event:
            payload["capture_ns"] = event["end_ns"] - event["start_ns"]
        payload.update({k: event[k] for k in ("generation", "phase_ns", "settle_ns", "overlap_updates", "commit_ns", "export_bytes",
                                             "next_update_ns", "outcome", "counters") if k in event})
    return dict(payload, trigger="restore" if load else event["trigger"], mb_per_second=speed,
                memory=recovery if load else {key: event[key] for key in MEMORY if key in event})


def describe(w, meta, tables):
    if "verification" in w:
        w["verification"] = verification_summary(w["verification"], w["active_seconds"])
    if "solver_buckets" in w:
        w["solver_cutoffs"] = solver_cutoffs(w)
    if "verification" not in w and "recipient.capacity_sample_ns" in w["counters"]:
        w["qualification"] = qualification(w)
    for name in ("supervisor", "helper", "process_tree"):
        if name in meta:
            w[name] = meta[name]
    w["coordination"] = coordination(w)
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


def solver_lines(w):
    stage = w["stages"]["solver"]
    timeouts = w["flow"].get("solver.wall_timeouts", 0)
    total = Counter()
    for bucket in w["solver_buckets"]:
        total.update({k: v for k, v in bucket.items() if k != "upper_ms"})
    lines = ["", "### Solver deadlines", "",
             f"Limit {w['settings']['solver_fit_seconds']:g} s per started fit. "
             f"{stage['completed']} replies, {timeouts} fit timeouts, {stage['timeout'] - timeouts} transport timeouts, "
             f"{stage['lost']} worker losses and {stage['failed']} handler failures.", "",
             f"Completed attempts used {total['service_ns']/1e9:.3f} worker seconds, "
             f"including {total['fitted_ns']/1e9:.3f} for fits that returned assignments. "
             f"Returned assignments · {total['fitted']} total · {total['full_visible']} matched all visible terms.", "",
             "The solver tables count a check only when both the solver reply and the publication "
             "fall inside this window. One fit can supply several recipients. Eligibility includes repeats.", "",
             "| Checks from solver replies | Eligible publications | First solutions |",
             "| --- | ---: | ---: |",
             f"| Direct | {total['admit.eligible']} | {total['admit.first']} |",
             f"| Cross-target | {total['cross_admit.eligible']} | {total['cross_admit.first']} |", ""]
    if total["censored"]:
        lines.append(f"{total['censored']} fitted replies have incomplete follow-up after suspension or tracking pressure.")
    if not w["solver_cutoffs"]:
        return [*lines, "No recorded duration boundary is shorter than the configured deadline."]
    lines += ["Each row below counts replies later than the proposed limit, excluding queue time. "
              "Eligible and First show direct / cross-target counts.", "",
              "| Limit | Late replies | Fits | Full visible | Inconsistent | Eligible | First | Reply s above limit | Timeout s above limit |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in w["solver_cutoffs"]:
        eligible, first = row["later_eligible"], row["later_first"]
        lines.append(f"| {row['limit_ms']} ms | {row['later_replies']} | {row['later_fits']} | "
                     f"{row['later_full_visible']} | {row['later_inconsistent']} | "
                     f"{eligible['admit']} / {eligible['cross_admit']} | {first['admit']} / {first['cross_admit']} | "
                     f"{row['reply_seconds']:.3f} | {row['timeout_seconds']:.3f} |")
    lines += ["", "Worker seconds assume fixed requests and count fit timeouts at the configured limit. "
              "Replies include presolve. Shorter limits can change retries, worker replacement and scheduling. "
              "Outcomes beyond the observed deadline are unknown."]
    return lines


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
    if "verification" not in w and "indexed.executions" in flow:
        lines += [f"Indexed evaluations reused {flow['indexed.local_hits']} local and "
                  f"{flow['indexed.shared_hits']} shared results. {flow['indexed.executions']} required execution."]
    if "verification" not in w and "shared.reads" in flow:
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
        for kind in ("qualification", "recipient", "comparison", "extension", "loop_witness"):
            if not any(k.startswith(kind + ".") for k in tested):
                continue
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
    lines = verification_lines(w["verification"]) if "verification" in w else []
    if w.get("evaluation_slices"):
        lines += ["", "### Committed evaluation slices", "",
                  "Each worker slice may serve multiple recipients. Times are attributed at commit, "
                  "including work sent before the window. A continuation has a nonzero input cursor.", "",
                  "| Queue | Slices | Continued | Carried in | Mean queue ms | Mean worker ms | Max worker ms | Mean reply to commit ms |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for name, row in sorted(w["evaluation_slices"].items()):
            scale = row["count"] * 1e6
            lines.append(f"| {name} | {row['count']} | {row['continued']} | {row['carried_in']} | "
                         f"{row['queue_ns']/scale:.3f} | {row['worker_ns']/scale:.3f} | "
                         f"{row['max_worker_ns']/1e6:.3f} | {row['completion_to_commit_ns']/scale:.3f} |")
    cpu = w["coordination"]
    lines += ["", "### Coordinator cost", "",
              "Process CPU includes native I/O, preparation helpers and model work. "
              "Exclusive owner phases partition one thread. Nested calls and sampled threads overlap.",
              f"Owner CPU {value(cpu.get('owner_cpu_ns'), 0)} ns · process CPU {value(cpu.get('process_cpu_ns'), 0)} ns "
              f"· shifted worker CPU {value(cpu.get('shifted_cpu_ns'), 0)} ns.",
              f"Observed model and worker overlap {value(cpu.get('model_service_overlap_ns'), 0)} ns "
              f"· missing completion stamps {value(cpu.get('missing_completion_stamps'), 0)}."]
    if cpu["charged_cpu_ns"] is None:
        lines.append("CPU charge unavailable without both process and shifted worker measurements.")
    else:
        lines.append(f"Charged CPU {cpu['charged_cpu_ns']/1e9:.3f} s · "
                     f"{value(cpu['cpu_seconds_per_1000_resolved'])} s per 1,000 resolved recipients.")
    if "helper" in w:
        h = w["helper"]
        lines.append(f"Preparation helpers ran for {h['running_ns']/1e6:.2f} ms in {h['samples']} sampled intervals.")
    if "process_tree" in w:
        tree = w["process_tree"]
        lines.append(f"Registered process tree CPU {tree['cpu_ns']/1e9:.3f} s over {tree['wall_ns']/1e9:.3f} s "
                     f"in {tree['samples']} of {tree['intervals']} resource intervals.")
    if "comparison_rate" in w["settings"]:
        rate = w["settings"]["comparison_rate"]
        if "rewrite_guard" in w["settings"]:
            lines += ["", f"Validation compares changed programs. Full comparisons on misses are set to {rate:g}%."]
        else:
            lines += ["", f"Configured comparison rate for changed executables is {rate:g}%. "
                      "The selected program always requires independent qualification."]
    if "solver_cutoffs" in w:
        lines.extend(solver_lines(w))
    if "qualification" in w:
        lines.extend(qualification_lines(w))
    flow = w["flow"]
    if (("verification" not in w and "indexed.executions" in flow)
            or "cache.read_ns" in flow or "cache.write_ns" in flow):
        lines.extend(cache_lines(w))
    elif "verification" in w:
        lines.append("No worker cache timing was recorded in this interval.")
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
    cuts = [row for row in w.get("checkpoints", ()) if "capture_ns" in row]
    if cuts:
        lines += ["", "### Checkpoint verification", "",
                  "Capture and settlement are foreground work. Verification can overlap updates. "
                  "Its time includes component passes and must not be added to pauses.", "",
                  "| Generation | Trigger | Outcome | Capture s | Settle s | Overlap updates | Background s | Expansion s |",
                  "|---|---|---|---:|---:|---:|---:|---:|"]
        for row in cuts:
            counters = row.get("counters", {})
            def seconds(key):
                return value(counters[key]/1e9) if key in counters else "—"
            settle = value(row["settle_ns"]/1e9) if "settle_ns" in row else "—"
            lines.append(f"| {row.get('generation', '—')} | {row['trigger']} | {row['outcome']} | "
                         f"{row['capture_ns']/1e9:.3f} | {settle} | {row.get('overlap_updates', '—')} | "
                         f"{seconds('checkpoint_background_ns')} | {seconds('background_publication_expand_ns')} |")
    return lines


# Keep this reader usable under Python -I -S on a machine without the learner.
BANDS = ("20-99", "100-999", "1000-9999", "10000-99999", "100000+")
GAUGES = ("pending", "pending_checks", "pending_layouts", "ready", "leased", "parked", "bytes",
          "blocked", "blocked_bytes", "runnable", "oldest_age", "possible_extensions",
          "pending_unavailable", "pending_stale", "pending_fuel_exhausted", "pending_memory_exhausted",
          "pending_interrupted", "pending_worker_failure", "pending_storage_pressure",
          "pending_visible", "visible_bytes", "visible_age", "execution_bytes", "pending_execution_full",
          "pending_audits", "learning_step", "pending_repairs", "active_bytes",
          "execution_owners", "idle_executions", "execution_target_bytes", "execution_overage_bytes")
REVIEWS = ("completed", "remaining", "unavailable", "stale", "reserved")
WORK = set("""guest_calls fuel positions pairs checked retries reused slices arrivals failed_fits
groups programs visible_recipients exclusions unresolved sparse spill_bytes pressure_events
execution_full audits_deferred audits_finished resident_hits page_decodes page_write_bytes owner_probes reclaimed_bytes reclaim_passes live_spills
comparison_guest_calls comparison_fuel sql_refill_items work_added work_removed work_parked work_reactivated work_discarded_parked replaced_groups original_successors
extension_calls extension_reused extension_failures comparison_positions visible_comparison_positions
recipient_pages recipient_page_bytes recipient_opens
maintenance_slices offered sampled used offered_entries sampled_entries used_entries
offers_first_used new_offers_used new_alternatives_offered new_alternatives_used
first_historical first_current restoration withdrawal
improvement alternative repeat losses reclassifications exhausted source_limited
catch_up coordinated new_verdicts new_eligible""".split())
SQL_PHASES = ("intake", "claim", "reply")
WORK.update(f"sql_{phase}_{unit}" for phase in SQL_PHASES for unit in ("batches", "items", "ns", "commit_ns"))
STOPS = {"stop_" + key for key in """source_end source_limited invalid_operation mismatch
source_conflict source_unavailable memory_exhausted fuel_exhausted worker_interrupted worker_failure""".split()}
QUEUES = {"fresh", "group", "visible", "check", "rare", "maintenance", "catalog", "review", "compare"}
WORK.update("service_" + queue for queue in QUEUES)
MEASURES = set("""worker_ns publish_ns enqueue_ns queue_ns index_ns request_bytes reply_bytes
continuation_bytes guest_calls pairs positions fuel retries refresh_ns sqlite_ns save_ns
recipient_pages recipient_page_bytes recipient_opens transfer_ns preparation_ns mutable_ns
bookkeeping_ns evidence_ns release_ns refill_ns completion_to_commit_ns completion_to_observe_ns
owner_cpu_ns preparation_cpu_ns delivery_ns permit_ns""".split())
STRATEGY = set("""original model independent expression_mutation constant_refit transfer_refit
transfer_mutation unknown stateful_mutation cross_target requalification coordinated""".split())
ALLOCATION = set("""model_opportunities visible_parents independent released released_stateful
released_related unused donor_unavailable transfer_disabled transfer_opportunities transfer_selected
edit_opportunities stateful_selected coordinated_opportunities coordinated fit_attempts
chain_valid unused_after_release fast_calls solver_calls fitted fit_failures timeouts
solver_deferrals subset_retries chain_unchanged chain_duplicate chain_invalid""".split())


REWRITE_METRICS = {"comparisons", "published", "fresh", "reused", "unavailable", "visible_events",
                   "agreement", "improvement", "rejected", "inconclusive", "supplemental",
                   "visible_agreement", "visible_improvement", "visible_rejected", "visible_inconclusive",
                   "visible_fresh", "selection_group_fallback", "selection_accepted", "selection_rejected",
                   "selection_unchecked", "selection_inconclusive"}
REWRITE_EFFECTS = {"numeric_disagreement", "invalid_change", "fuel_triggered", "fuel_resolved",
                   "dual_fuel", "dual_memory", "mixed_limits", "memory_triggered", "memory_resolved", "worker_failure",
                   "invalid_to_fuel", "fuel_to_invalid", "invalid_to_memory", "memory_to_invalid"}


def work_key(key):
    if key.startswith("rewrite."):
        _, channel, *parts = key.split(".")
        return (channel in ("training", "maintenance")
                and (len(parts) == 1 and parts[0] in REWRITE_METRICS or
                     len(parts) == 2 and parts[0] in ("effects", "windows", "reused_effects")
                     and parts[1] in REWRITE_EFFECTS))
    fuel = key.removeprefix("tier_")
    return key in WORK or key in STOPS or (key != fuel and len(fuel) <= 20 and fuel.isascii()
                                          and fuel.isdigit() and not fuel.startswith("0"))


def detail_key(key):
    queue, _, field = key.partition(".")
    return queue in QUEUES and field in MEASURES


def natural(n):
    return type(n) is int and n >= 0


def band_delta(first, last):
    if set(first) != set(BANDS) or set(last) != set(BANDS) or not all(
            natural(n) for n in (*first.values(), *last.values())):
        raise ValueError("Invalid current qualification bands")
    return {key: last[key] - first[key] for key in BANDS}


def counters_between(a, b):
    out = {}
    for key in a.keys() | b.keys():
        if not work_key(key):
            continue
        old, new = a.get(key, 0), b.get(key)
        if not natural(old) or not natural(new) or new < old:
            raise ValueError("Verification counter reset")
        out[key] = new - old
    return out


HISTOGRAM_KEYS = frozenset(map(str, range(129)))


def hist_valid(row):
    bins = row["bins"]
    if (set(row) != {"count", "total", "bins"} or not natural(row["count"])
            or not natural(row["total"]) or not all(k in HISTOGRAM_KEYS
                                                    and natural(n) for k, n in bins.items())
            or sum(bins.values()) != row["count"]):
        raise ValueError("Invalid evaluation histogram")
    lo = sum((1 << (int(k)-1)) * n for k, n in bins.items() if k != "0")
    hi = sum(((1 << int(k)) - 1) * n for k, n in bins.items())
    if not lo <= row["total"] <= hi:
        raise ValueError("Inconsistent evaluation histogram units")


def profile_delta(before, after):
    if before is None or after is None:
        return None
    result = {}
    for key in sorted(before.keys() | after.keys()):
        if not detail_key(key):
            continue
        old = before.get(key, dict(count=0, total=0, max=0, bins={}))
        new = after.get(key)
        if not new or new["max"] < old["max"]:
            raise ValueError("Reset evaluation histogram")
        for item in (old, new):
            hist_valid({k: item[k] for k in ("count", "total", "bins")})
            if (not natural(item["max"]) or item["max"] > item["total"] or
                    item["max"].bit_length() != max(map(int, item["bins"]), default=0)):
                raise ValueError("Invalid histogram maximum")
        bins = Counter(new["bins"])
        bins.subtract(old["bins"])
        delta = dict(count=new["count"]-old["count"], total=new["total"]-old["total"],
                     bins={k: n for k, n in bins.items() if n})
        hist_valid(delta)
        result[key] = delta
    return result


def check_balances(c, gauges):
    if "work_parked" in c:
        needed = {"work_added", "work_removed", "work_reactivated", "work_discarded_parked"}
        if (not needed.issubset(c) or not {"pending", "parked"}.issubset(gauges)
                or gauges["pending"][0] + c["work_added"] - c["work_removed"] != gauges["pending"][1]
                or gauges["parked"][0] + c["work_parked"] - c["work_reactivated"]
                - c["work_discarded_parked"] != gauges["parked"][1]):
            raise ValueError("Inconsistent verification queue balance")


def verification_period(a, b):
    if "verification" not in a and "verification" not in b:
        return
    if (any(k not in a or a[k] != b.get(k) for k in
            ("qualification_policy", "policy_epoch", "catalog_snapshot"))
            or "verification" not in a or "verification" not in b
            or b["membership_generation"] < a["membership_generation"]):
        raise ValueError("Changed verification period")
    counters_between(a["verification"], b["verification"])


def verification(rows, current=None):
    """Signed membership counts are gauges. Work counters never decrease."""
    for start, end in zip(rows, rows[1:]):
        verification_period(start, end)
        before, after = start["verification"], end["verification"]
        check_balances(counters_between(before, after), {
            k: [before[k], after[k]] for k in ("pending", "parked") if k in before and k in after})
    a, b = rows[0], rows[-1]
    bounds = [row["qualified_entries_by_band"] for row in (a, b)]
    changes = band_delta(*bounds)
    gauges = {key: [row["verification"][key] for row in (a, b)]
              for key in GAUGES if all(key in row["verification"] for row in (a, b))}
    if all("possible_extensions" in row for row in (a, b)):
        gauges["possible_extensions"] = [a["possible_extensions"], b["possible_extensions"]]
    reviews = {}
    if all("reviews" in row for row in (a, b)):
        reviews["jobs"] = [len(row["reviews"]) for row in (a, b)]
        for key in REVIEWS:
            if all(natural(item.get(key)) for row in (a, b) for item in row["reviews"]):
                reviews[key] = [sum(job[key] for job in row["reviews"]) for row in (a, b)]
    details = None
    if all("evaluation_profile" in row for row in rows):
        if len(rows) > 2:
            for start, end in zip(rows, rows[1:]):
                profile_delta(start["evaluation_profile"], end["evaluation_profile"])
        details = profile_delta(a["evaluation_profile"], b["evaluation_profile"])
    result = dict(policy=a["qualification_policy"], epoch=a["policy_epoch"], snapshot=a["catalog_snapshot"],
                  generations=[a["membership_generation"], b["membership_generation"]],
                  counters=counters_between(a["verification"], b["verification"]),
                  bands=bounds, changes=changes, net=sum(changes.values()), gauges=gauges,
                  details=details, reviews=reviews)
    if all("monotonic_ns" in row for row in rows):
        result["backlog"] = [dict(offset_ns=row["monotonic_ns"] - a["monotonic_ns"],
                                  **{key: row["verification"][key] for key in ("pending", "parked", "oldest_age")
                                     if key in row["verification"]}) for row in rows]
    if current:
        events = current["events"]
        result["discovery"] = dict(
            counts={k: v for k, v in current["counts"].items() if k in ALLOCATION},
            events={k: v for k, v in events.items() if k in WORK or k in (
                "structures", "behaviors", "inherited", "retried")},
            **{key: {k: v for k, v in events[key].items() if k in STRATEGY}
               for key in ("by_route", "by_strategy", "indirect", "earlier")})
    validate_verification(result)
    return result


def validate_verification(q):
    fields = {"policy", "epoch", "snapshot", "generations", "counters", "bands", "changes",
              "net", "gauges", "details", "reviews"}
    if (set(q) - {"discovery", "backlog"} != fields or q["policy"] != "oeis-original-pairs/v4"
            or not natural(q["epoch"]) or q["epoch"] < 1 or len(q["snapshot"]) != 64
            or set(q["snapshot"]) - set("0123456789abcdef")
            or len(q["generations"]) != 2 or not all(map(natural, q["generations"]))
            or q["generations"][0] > q["generations"][1]
            or not all(work_key(k) and natural(n) for k, n in q["counters"].items())):
        raise ValueError("Invalid verification identity or work counters")
    c = q["counters"]
    usage = {"offers_first_used", "new_offers_used", "new_alternatives_offered", "new_alternatives_used"}
    if usage.intersection(c) and (not usage.issubset(c)
            or not c["new_alternatives_used"] <= c["new_alternatives_offered"] <= c.get("offered", 0)
            or not c["new_alternatives_used"] <= c["new_offers_used"] <= c.get("offered", 0)
            or not c["new_offers_used"] <= c["offers_first_used"] <= c.get("used", 0)):
        raise ValueError("Inconsistent first optimizer use")
    if (len(q["bands"]) != 2 or q["changes"] != band_delta(*q["bands"])
            or any(type(n) is not int for n in q["changes"].values())
            or type(q["net"]) is not int or sum(q["changes"].values()) != q["net"]):
        raise ValueError("Invalid signed verification changes")
    for name, keys in (("gauges", GAUGES), ("reviews", (*REVIEWS, "jobs"))):
        if any(key not in keys or len(pair) != 2 or not all(map(natural, pair))
               for key, pair in q[name].items()):
            raise ValueError("Invalid verification gauge")
    check_balances(c, q["gauges"])
    if "backlog" in q:
        previous = -1
        for row in q["backlog"]:
            if (set(row) - {"offset_ns", "pending", "parked", "oldest_age"}
                    or not all(map(natural, row.values())) or row["offset_ns"] <= previous):
                raise ValueError("Invalid backlog observation")
            previous = row["offset_ns"]
        if not q["backlog"] or q["backlog"][0]["offset_ns"] != 0:
            raise ValueError("Missing opening backlog")
    if q["details"] is not None:
        for key, row in q["details"].items():
            if not detail_key(key):
                raise ValueError("Unknown verification histogram")
            hist_valid(row)
    if "discovery" in q:
        detail = q["discovery"]
        names = {"counts": ALLOCATION, "events": WORK | {"structures", "behaviors", "inherited", "retried"},
                 **dict.fromkeys(("by_route", "by_strategy", "indirect", "earlier"), STRATEGY)}
        if (set(detail) != set(names) or any(
                key not in names[group] or not natural(n)
                for group, counts in detail.items() for key, n in counts.items())
                or any(sum(detail[k].values()) != detail["events"]["first_current"]
                       for k in ("by_route", "by_strategy"))):
            raise ValueError("Invalid current discovery counters")


def percentiles(row):
    if not row["count"]:
        return {}
    def bounds(fraction):
        total = 0
        for k, n in sorted(row["bins"].items(), key=lambda x: int(x[0])):
            total += n
            if 100 * total >= row["count"] * fraction:
                return [1 << (int(k) - 1), (1 << int(k)) - 1] if int(k) else [0, 0]
    return {"p" + str(p): bounds(p) for p in (50, 95, 99)}


def verification_summary(q, seconds):
    if __package__:
        from .profile_roofline import verification_traffic
    else:
        from profile_roofline import verification_traffic

    c = q["counters"]
    def per(key, divisor, scale=1):
        return ratio(c[key] * scale, divisor) if key in c else None
    result = dict(q)
    rates = result["rates"] = dict(
        calls_per_check=per("guest_calls", c.get("checked")), sparse_per_check=per("sparse", c.get("checked")),
        pairs_per_active_second=per("pairs", seconds), fuel_per_call=per("fuel", c.get("guest_calls")),
        exclusions_per_group=per("exclusions", c.get("groups")),
        programs_per_active_second=per("programs", seconds),
        maintenance_share=per("maintenance_slices", c.get("slices")))
    rates.update(resolved_per_active_hour=per("new_verdicts", seconds, 3600),
                 pairs_per_resolved=per("pairs", c.get("new_verdicts")),
                 calls_per_resolved=per("guest_calls", c.get("new_verdicts")))
    for key in ("offered", "sampled", "used", "used_entries", "first_historical", "new_eligible"):
        rates[key + "_per_active_hour"] = per(key, seconds, 3600)
    for key in ("work_added", "work_removed", "work_parked", "work_reactivated", "work_discarded_parked",
                "audits_deferred", "audits_finished"):
        if key in c:
            rates[key + "_per_active_second"] = per(key, seconds)
    for phase in SQL_PHASES:
        prefix = f"sql_{phase}_"
        batches = c.get(prefix + "batches")
        if batches is not None:
            rates[prefix + "items_per_batch"] = per(prefix + "items", batches)
            rates[prefix + "commit_ms_per_batch"] = per(prefix + "commit_ns", batches, 1e-6)
            rates[prefix + "commit_seconds"] = per(prefix + "commit_ns", 1e9)
    if "offers_first_used" in c:
        rates.update(prior_offers_first_used=c["offers_first_used"] - c["new_offers_used"],
                     new_offers_unserved=c.get("offered", 0) - c["new_offers_used"],
                     repeats_per_active_hour=ratio((c.get("used", 0) - c["offers_first_used"]) * 3600, seconds),
                     new_offer_use_fraction=per("new_offers_used", c.get("offered")),
                     new_alternative_use_fraction=per("new_alternatives_used", c["new_alternatives_offered"]),
                     offers_first_used_per_active_hour=per("offers_first_used", seconds, 3600))
    if "resident_hits" in c and "page_decodes" in c:
        rates["resident_hit_share"] = per("resident_hits", c["resident_hits"] + c["page_decodes"])
    if "comparison_positions" in c:
        rates["comparison_positions_per_active_second"] = per("comparison_positions", seconds)
    if "discovery" in q:
        d = q["discovery"]
        rates.update(first_current_per_active_hour=ratio(3600 * d["events"]["first_current"], seconds),
                     first_current_per_1000_fits=ratio(1000 * d["events"]["first_current"],
                                                       d["counts"].get("fit_attempts")))
    result["traffic"] = verification_traffic(q, seconds)
    result["percentiles"] = {k: percentiles(v) for k, v in (q["details"] or {}).items()}
    return result


def verification_lines(q):
    lines = ["", "### Original-source verification", "",
             f"Epoch {q['epoch']} · membership generations {q['generations'][0]}–{q['generations'][1]} "
             f"· net current entries {q['net']:+d}.",
             "Band changes  " + ", ".join(f"{key} {q['changes'][key]:+d}" for key in BANDS),
             "", "Rates use active time including routine saves. A dash marks unavailable data or a zero denominator.",
             "Queue age uses scheduler ticks. Traffic counts logical bytes and can overlap across categories."]
    lines += ["", "Fresh resolutions count new verdicts, including decisive failures and recipients "
              "resolved by shared arithmetic. Reuse and retries stay separate. "
              "Offer-to-use latency is unavailable without matched monotonic events."]
    if q.get("backlog"):
        recorded = [row["pending"] for row in q["backlog"] if "pending" in row]
        if recorded:
            lines.append(f"Peak observed pending work {max(recorded)} across {len(recorded)} reports.")
    if "offers_first_used" in q["counters"]:
        lines += ["", "First use counts each verdict once on its first successful optimizer step. "
                  "New offers and alternatives count only those offered within the measured interval. "
                  "Their use fractions exclude later updates. Repeated draws still contribute to used."]
    if "work_parked" in q["counters"]:
        lines += ["", "Parking retains work. An explicit repair reactivates it. Removal counts retired "
                  "obligations, including cancellations. Programs count completed evaluations. "
                  "Active bytes reserve each owner's pins. Durable bytes count shared storage once."]
    if "sql_claim_batches" in q["counters"]:
        lines.extend(["", "SQL times cover coordinator batches. Commit time measures the outer SQLite release, "
                      "including any automatic checkpoint. It is part of the batch time.",
                      "Refill items are leases committed within reply batches. "
                      "Work added and removed include original replacements and maintenance. "
                      "Execution owners count binding links at the last observation, including links awaiting cleanup.",
                      "Overage is shared storage above the retention target. Execution full means a storage failure. "
                      "Page traffic counts writes accepted with a slice, excluding SQLite overhead and discarded work."])
    for name, values in (("Work", q["counters"]), ("Rates", q["rates"])):
        lines += ["", f"| {name} | Value |", "| --- | ---: |"]
        lines.extend(f"| {key} | {value(v)} |" for key, v in sorted(values.items()))
    if "discovery" in q:
        d = q["discovery"]
        lines.extend(["", "| First current entries | Count |", "| --- | ---: |"])
        for group in ("by_route", "by_strategy"):
            lines.extend(f"| {group} · {key} | {n} |" for key, n in sorted(d[group].items()))
    if q["traffic"]:
        lines.extend(["", "| Traffic | Logical bytes | Bytes / active second |", "| --- | ---: | ---: |"])
        for key, row in sorted(q["traffic"].items()):
            lines.append(f"| {key} | {row['logical_bytes']} | {value(row['bytes_per_active_second'])} |")
    for name, gauges in (("Reported totals", q["gauges"]), ("Review jobs", q["reviews"])):
        if gauges:
            lines += ["", f"| {name} | Opening | Closing |", "| --- | ---: | ---: |"]
            lines.extend(f"| {key} | {a} | {b} |" for key, (a, b) in sorted(gauges.items()))
    if q["details"]:
        lines += ["", "The bounds below come from power-of-two bins in the indicated units.",
                  "", "| Stage and unit | Count | Total | p50 | p95 | p99 |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for key, row in sorted(q["details"].items()):
            bounds = q["percentiles"][key]
            cells = ["–".join(map(str, bounds[k])) if k in bounds else "—" for k in ("p50", "p95", "p99")]
            lines.append(f"| {key} | {row['count']} | {row['total']} | " + " | ".join(cells) + " |")
    else:
        lines += ["", "Slice distributions unavailable in this interval."]
    return lines


def work_cut(row):
    """Replay ledger transitions in observed order. The acquisition clock starts at admission."""
    due = row["duration"] if row["duration"] is not None else row["wall"]
    active = {cursor: ["intake", round(t*1e9)] for cursor, _, t, _ in row["flow"] if t < due}
    visible = set(active)
    for ns, cursor, stage in row["ownership"]:
        if ns/1e9 >= due:
            break
        if stage == "visible":
            visible.discard(cursor)
        elif stage == "release":
            active.pop(cursor, None)
        elif cursor in active:
            active[cursor][0] = stage
    draws, learn = [], False
    for ns, queue, flag in row["training_queue"]:
        if ns/1e9 >= due:
            break
        draws, learn = queue, flag
    return dict(active=[[k, stage, round(due*1e9)-at] for k, (stage, at) in sorted(active.items())],
                visible=sorted(visible), pending_training=draws, learn_due=learn)


def ownership_error(row):
    """Each synthetic work ID has one owner, one visible result and one retirement."""
    intervals = {cursor: (round(start*1e9), round(end*1e9)) for cursor, _, start, end in row["flow"]}
    if list(intervals) != row["demand"] or len(intervals) != len(row["flow"]):
        return "changed ownership demand"
    groups = Counter(intervals.values())
    if row["queue"] != list(groups.values()) or any(not natural(n) for n in row["queue"]):
        return "queue differs from admissions"
    active, visible, retired = set(), set(), set()
    last = 0
    for ns, cursor, stage in row["ownership"]:
        if (not natural(ns) or ns < last or not natural(cursor) or cursor not in intervals
                or not intervals[cursor][0] <= ns <= intervals[cursor][1]):
            return "invalid release clock or owner"
        last = ns
        if stage == "visible":
            if cursor in visible or cursor not in active and cursor not in retired:
                return "duplicate or unowned visible delivery"
            visible.add(cursor)
        elif stage == "release":
            if cursor not in active:
                return "duplicate or unowned release"
            active.remove(cursor)
            retired.add(cursor)
        elif stage == "fresh" and cursor not in active and cursor not in retired:
            active.add(cursor)
        elif cursor not in active or stage not in ("group", "check", "rare", "maintenance"):
            return "invalid stage transition"
    if active or visible != set(intervals) or retired != set(intervals):
        return "missing release or visible delivery"
    closing = row["closing_work"]
    if (set(closing) != {"ready", "leased", "parked", "pending_checks", "pending_layouts", "pending_visible",
                         "pending_audits", "pending_repairs", "oldest_age", "inflight", "ready_fits"}
            or any(not natural(n) or n for n in closing.values())):
        return "undrained closing obligations"
    last = 0
    for ns, draws, due in row["training_queue"]:
        if (not natural(ns) or ns < last or ns > round(row["wall"]*1e9) or type(due) is not bool
                or not isinstance(draws, list) or any(not natural(n) or not 1 <= n <= 8 for n in draws)):
            return "invalid training obligation"
        last = ns
    if (not row["training_queue"] or row["training_queue"][0][0] != 0
            or row["pending_training"] != [] or row["learn_due"] is not False
            or row["training_queue"][-1][1:] != [row["pending_training"], row["learn_due"]]):
        return "undrained training obligation"
    if row["owned_cut"] != work_cut(row):
        return "changed work at cutoff"


LEARNER_DIGESTS = ("learning", "optimizer", "rng", "draws", "next_step", "torch_rng")


def is_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def learner_error(row):
    replay = row.get("learner_replay")
    if not isinstance(replay, dict) or not is_digest(row.get("delivery_order")):
        return "missing learner replay or delivery order"
    for name in (*LEARNER_DIGESTS, "version"):
        for source in (row, replay):
            value = source.get(name)
            if not (natural(value) if name == "version" else is_digest(value)):
                return f"invalid learner {name}"
        if replay[name] != row[name]:
            return f"learner replay changed {name}"


def finite_seconds(value):
    return type(value) in (int, float) and 0 < value < 2**63 and isfinite(value)


def durable_error(row):
    """Validate each side on its own, even when both arms are wrong in exactly the same way."""
    try:
        initial = row["start_counts"]
        for key in ("generation", "version", "learning_step", "new_verdicts"):
            if not natural(initial[key]):
                return "invalid opening " + key
        generation = initial["generation"]
        if (row["save_ids"] != [generation+i for i in (1, 2, 3)]
                or not all(map(natural, row["save_ids"]))):
            return "missing successive durable save"
        for key in ("version", "steps", "final_steps", "eligible", "guest_calls", "pairs", "programs",
                    "resolved", "execution_target", "resident_hits", "positions", "fuel", "reused"):
            if not natural(row[key]):
                return "invalid " + key
        if not row["execution_target"] or not is_digest(row["limits"]):
            return "invalid execution limits"
        if row["depth"] != "stopped" and (row["eligible"] != 16 or row["pairs"] != 24 * row["resolved"]
                                          or row["programs"] * 16 != row["resolved"] or row["reused"]
                                          or row["guest_calls"] != 24 * row["programs"]):
            return "changed synthetic verification work"
        if (not finite_seconds(row["restore"]) or not natural(row["restore_ns"])
                or row["restore_ns"]/1e9 != row["restore"]
                or not is_digest(row["final_cut"]) or row["restored"] != row["final_cut"]):
            return "changed independent restore or clock"
        if (len(row["save_ns"]) != 3 or len(row["saves"]) != 3
                or not all(natural(ns) and ns for ns in row["save_ns"])
                or any(not finite_seconds(v) for v in row["saves"])
                or [ns/1e9 for ns in row["save_ns"]] != row["saves"]):
            return "invalid save_ns"
        intervals = row["routine_windows"]
        if (len(intervals) != 2 or not finite_seconds(row["wall"]) or not finite_seconds(row["stop"])
                or not row["saves"][-1] <= row["stop"] < row["wall"]):
            return "invalid save windows"
        prior = 0
        settlement = row.get("settlement_windows", [None, None])
        if len(settlement) != 2:
            return "missing settlement windows"
        last_capture = 0
        for i, (start, end) in enumerate(intervals):
            if (not finite_seconds(start) or not finite_seconds(end)
                    or not prior < start < end <= row["wall"]-row["stop"]
                    or settlement[i] is not None and not (
                        len(settlement[i]) == 2 and all(map(finite_seconds, settlement[i]))
                        and end <= settlement[i][0] < settlement[i][1] <= row["wall"]-row["stop"])
                    or abs((end-start + (settlement[i][1]-settlement[i][0] if settlement[i] else 0))*1e9
                           - row["save_ns"][i]) > 1):
                return "invalid routine window"
            prior = settlement[i][1] if settlement[i] else end
            last_capture = end
        if row["version"] != initial["version"] + row["steps"]:
            return "unreconciled version"
        if not row["final_steps"] or row["final_steps"] != sum(
                step for ns, _, step in row["completions"] if ns/1e9 >= last_capture):
            return "wrong post-save updates"
    except KeyError as exc:
        return f"missing durable field {exc}"
    except (ValueError, TypeError, OverflowError, IndexError):
        return "invalid durable evidence"


def storage_work_errors(row):
    """Reject lost work before considering any speed ratio."""
    errors = []
    for key in ("backlog", "work_added", "work_removed", "pending", "resolved", "reused",
                "checked", "parked", "pending_visible", "failed", "steps"):
        if key in row and not natural(row[key]):
            return [f"invalid {key}"]
    if row["backlog"] + row["work_added"] != row["work_removed"] + row["pending"]:
        errors.append("unbalanced work release")
    if row["work_added"] != len(row["offered_ids"]) or row["demand"] != row["offered_ids"]:
        errors.append("different offered_ids or demand")
    if row["resolved"] + row["reused"] != row["checked"]:
        errors.append("unreconciled fresh verdicts")
    for key in ("pending", "parked", "pending_visible", "failed"):
        if row[key] != 0:
            errors.append(f"undrained {key}")
    if row["roots"] != row["replay"] or not row["roots"].get("membership"):
        errors.append("delivery replay changed roots")
    if not row["maint_done"]:
        errors.append("unfinished maintenance")
    if (len(row["save_ids"]) != len(row["saves"]) or len(row["saves"]) < 2
            or any(left >= right for left, right in zip(row["save_ids"], row["save_ids"][1:]))):
        errors.append("missing durable save")
    clocks = [row[k] for k in ("wall", "cpu", "tree_cpu", "process", "children", "cleanup", "restore")]
    if not all(map(finite_seconds, clocks + row["saves"])):
        errors.append("missing or reset clock")
    if row["cpu"] > row["process"] or abs(row["process"] + row["children"] - row["tree_cpu"]) > 1e-6:
        errors.append("unreconciled tree cpu")
    if "coordination" in row:
        c = row["coordination"]
        opening, end = row["helper_start_ns"], row["helper_stop_ns"]
        if (not all(natural(v) for v in (opening, end, c["shifted_cpu_ns"], c["process_cpu_ns"],
                                         c["charged_cpu_ns"]))
                or c["process_cpu_ns"] != round(row["cpu"]*1e9)
                or not opening < end <= round(row["children"] * 1e9) + 2000
                or c.get("worker_cpu_ns", c["shifted_cpu_ns"]) != end-opening
                or c["shifted_cpu_ns"] > end-opening
                or c["charged_cpu_ns"] != c["process_cpu_ns"] + c["shifted_cpu_ns"]
                or "worker_cpu_ns" in c and c.get("inclusive_cpu_ns") != c["process_cpu_ns"] + end-opening):
            errors.append("unreconciled CPU charge")
    if row["cleanup"] > row["wall"] or row["cleanup"] > row.get("stop", row["saves"][-1]):
        errors.append("cleanup missing from final save or clock")
    if "independent_cpu" in row:
        # The parent reaps the *whole* tree including interpreter shutdown.
        # getrusage reports microseconds, process_time can have finer resolution.
        extra = [row.get(k) for k in ("startup_cpu", "after_cpu", "independent_cpu", "exit_cpu")]
        if (any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in extra)
                or abs(row["startup_cpu"] + row["cpu"] + row["after_cpu"] - row["process"]) > 1e-6
                or abs(row["tree_cpu"] + row["exit_cpu"] - row["independent_cpu"]) > 1e-5):
            errors.append("independent CPU accounting mismatch")
        if (not row.get("independent_restore") or row["independent_restore"] == row.get("pid")
                or row.get("routine") != row["saves"][0] or row.get("final") != row["saves"][-1]
                or not isfinite(row["stop"]) or not row["final"] <= row["stop"] <= row["wall"]):
            errors.append("missing independent restore or invalid save clock")
    if row["duration"] is not None and (row.get("demand_exhausted", True)
                                         or row["duration"] <= 0 or row["duration"] > row["wall"]):
        errors.append("insufficient continuing demand")
    return errors
