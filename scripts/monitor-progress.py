#!/usr/bin/env python3
"""Display minute summaries from the learner's JSONL stream."""

import argparse
from collections import Counter
import json
import math
import os
import re
import select
import shutil
import sys
import time
from pathlib import Path

# The host monitor runs outside the training container without native dependencies.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'oeis_learn'))
try:
    from discovery_windows import (CURRENT_BANDS, failure_window, next_actions, occupancy_window,
                                   verification_window, window as discovery_window)
finally:
    sys.path.pop(0)


# Read the capped bands only from older logs.
HISTORICAL_BANDS = (
    ("Qualified 1,000–10,001 terms", "1000-10001", "/h"),
    ("Qualified 100–999 terms", "100-999", "/h"),
    ("Qualified 20–99 terms", "20-99", "/h"),
)
HISTORICAL_METRICS = HISTORICAL_BANDS + (
    ("Full matches", "full_matches", "/h"),
    ("Possible extensions", "possible_extensions", "/h"),
    ("Sequences solved", "sequences_solved", "/h"),
    ("Verified structures", "verified_structures", "/s"),
    ("Visible terms matched", "visible_terms_matched", "/s"),
    ("Sequence visits", "visits", "/s"),
    ("Proposals submitted", "submissions", "/s"),
    ("Optimizer steps", "updates", "/s"),
)


CURRENT_METRICS = (
    ("Qualified 100,000+ terms", "100000+", "/h"),
    ("Qualified 10,000–99,999 terms", "10000-99999", "/h"),
    ("Qualified 1,000–9,999 terms", "1000-9999", "/h"),
    *HISTORICAL_BANDS[1:],
    ("Possible extensions", "possible_extensions", "/h"),
    ("First current IDs", "first_current", "/h"),
    ("First historical IDs", "first_historical", "/h"),
    ("Improvements", "improvement", "/h"),
    ("Alternatives", "alternative", "/h"),
    ("Repeat links", "repeat", "/h"),
    ("Restored IDs", "restoration", "/h"),
    ("Lost IDs", "losses", "/h"),
    ("Reclassified IDs", "reclassifications", "/h"),
    ("Proof withdrawals", "withdrawal", "/h"),
    ("Pairs checked", "pairs", "/s"),
    ("Checks returned", "checked", "/s"),
) + HISTORICAL_METRICS[len(HISTORICAL_BANDS) + 2:]


def counts(row):
    sources = row.get("proposal_sources") or {}
    return {
        **row.get("verification", {}),
        **row["qualified_entries_by_band"],
        "full_matches": row.get("full_matches"),
        "possible_extensions": row.get("possible_extensions"),
        "sequences_solved": row.get("sequences_solved"),
        "verified_structures": row.get("verified_structures"),
        "visible_terms_matched": row.get("visible_terms_matched"),
        "visits": sources.get("model", {}).get("submitted"),
        "submissions": sum(source["submitted"] for source in sources.values()) if sources else None,
        "updates": (row.get("training_metrics") or {}).get("optimizer_steps"),
    }


def rate(value, old, seconds, unit, *, signed=False):
    if seconds <= 0 or value is None or old is None or (value < old and not signed):
        return "—"
    return f"{(value - old) / seconds * (3600 if unit == '/h' else 1):,.1f}{unit}"


def failure_counts(counts):
    return " ".join(f"{cause}={count}" for cause, count in sorted(counts.items())
                    if count and cause != "from_generation") or "none"


POOLS = {"fast": ("fast",), "solver": ("solver", "stateful"), "check": ("evaluation", "visible", "admit", "cross_admit")}


def queue_snapshot(row):
    """Keep just three small samples from each progress line between redraws."""
    pending, active = row.get("pending_by_stage"), row.get("active_workers")
    if not isinstance(pending, dict) or not isinstance(active, list) or (not active and "queued_by_stage" not in row):
        return {}
    slots = Counter(worker.get("stage") for worker in active)
    queued = row.get("queued_by_stage") or {}
    sample = {}
    for lane, stages in POOLS.items():
        count = row.get(lane + "_workers")
        if not isinstance(count, int) or count < 1:
            continue
        jobs = sum(pending.get(s, 0) for s in stages)
        assigned = sum(slots[s] for s in stages)
        # A log from an older producer has no evaluation stage at all.
        observed = [s for s in stages if s in pending or s in queued or slots[s]]
        waiting = sum(queued[s] for s in observed) if observed and all(s in queued for s in observed) else None
        sample[lane] = (assigned, count, waiting, jobs)
    return sample


def queue_lines(previous, current, samples, compact):
    snapshot = queue_snapshot(current)
    if not snapshot:
        return
    timed = "worker_occupancy" in current
    occupancy = occupancy_window(previous, current)

    def percent(value):
        if value is None:
            return "—"
        if 0 < value < .001:
            return "<0.1%"
        return f"{value:.1%}" if timed else f"{value:.0%}"

    def columns(pool, slots, queued, batch, total, assigned, service, peak):
        if compact:
            return (f"{pool:<7}{slots:>6}{queued:>7}{batch:>6}{total:>6}{assigned:>7}"
                    + (f"{service:>7}" if timed else ""))
        return (f"{pool:<7}{slots:>8}{queued:>8}{batch:>10}{total:>8}{assigned:>10}"
                + (f"{service:>9}" if timed else "") + f"{peak:>13}")

    label = ("Assign" if compact else "Assigned") if timed else ("Sample" if compact else "Sampled")
    yield columns("Pool", "Slots", "Queued", "Batch" if compact else "In batch", "Total", label,
                  "Svc" if compact else "Service", "Peak queued")
    for pool, (assigned, count, queued, total) in snapshot.items():
        window = [s[pool] for s in samples if pool in s]
        metrics = occupancy.get(pool, {})
        avg = metrics.get("assigned")
        service = metrics.get("service")
        if not timed and window:
            avg = sum(x[0] for x in window) / sum(x[1] for x in window)
        peak = max((x[2] for x in window if x[2] is not None), default="—")
        batch = total - queued if queued is not None else "—"
        yield columns(pool.capitalize(), f"{assigned}/{count}", queued if queued is not None else "—",
                      batch, total, percent(avg), percent(service), peak)
    p = current["pending_by_stage"]
    if "evaluation" in p and ("verification" in current or p["evaluation"]):
        yield f"Pending  Universal evaluation {p['evaluation']}  ·  fit {p.get('fast', 0)}  ·  solver {p.get('solver', 0)}"
    elif "visible" in p:
        yield (f"Pending  Score {p['visible']}  Direct {p.get('admit', 0)}  Cross {p.get('cross_admit', 0)}"
               + (f"  Loop {p['stateful']}" if p.get("stateful") else ""))
    elapsed = current["elapsed_seconds"] - previous["elapsed_seconds"]
    keys = ("proposal_deferrals", "proposal_deferral_seconds")
    if elapsed > 0 and all(k in previous and k in current for k in keys):
        stops, seconds = (current[k] - previous[k] for k in keys)
        if stops >= 0 and seconds >= 0:
            yield f"Proposal waits   {stops:,}   {seconds:.1f}s ({seconds / elapsed:.0%})"


def worker_lines(row, previous=None, compact=False):
    lines = []
    scale = row.get("worker_scaling")
    if scale:
        split = "/".join(map(str, scale["split"]))
        if scale.get("policy") == "continuing/v1":
            events = scale.get("events", {})
            latest = (scale.get("windows") or [{}])[-1].get("reason", "startup")
            lines.append(f"Auto workers {split}   ·   budget {scale['budget']}   ·   checker cap {scale['ceiling']}")
            lines.append(f"Continuing   {events.get('transfer', 0):,} transfers   ·   {latest.replace('_', ' ')}")
        else:
            phase = scale["reason"] if scale["settled"] else "measuring"
            lines.append(f"Auto workers {split}   ·   budget {scale['budget']}   ·   {phase} after {scale['elapsed_s']:.1f}s")
        if scale.get("error"):
            lines.append(f"Worker scale-up stopped   {scale['error']}")
    current = row.get("worker_handoffs") or {}
    if not current and not scale and all(row.get(k) for k in ("fast_workers", "solver_workers", "check_workers")):
        lines.append(f"Fixed workers {row['fast_workers']}/{row['solver_workers']}/{row['check_workers']}")
    if current.get("pools"):
        split = "/".join(map(str, current["split"]))
        # Only older reports recorded a cross-target limit.
        cap = f"   ·   cross cap {current['cap']}" if "cap" in current else ""
        lines.append(f"Workers {split}{cap}")
        for lane, metrics in current["pools"].items():
            wait, busy = metrics.get("p95_wait_ms"), metrics.get("busy_worker_s")
            delay = f"{wait:.1f} ms" if wait is not None else "—"
            service = f"{busy:.2f} worker-s" if busy is not None else "—"
            lines.append(f"{lane}   {metrics['pending']} pending   ·   wait p95 {delay}   ·   busy {service}")
            if metrics["failures"]:
                lines.append(f"  {lane} trace failures   {failure_counts(metrics['failures'])}")
    elapsed = row["elapsed_seconds"] - previous["elapsed_seconds"] if previous else 0
    failures = row.get("worker_failures")
    if isinstance(failures, int):
        prior = previous.get("worker_failures") if previous else None
        change = (f" (+{failures-prior:,} this window)"
                  if elapsed > 0 and isinstance(prior, int) and failures >= prior else "")
        lines.append(f"Worker failures to date {failures:,}{change}")
    changes = failure_window(previous, row) if previous else {}
    causes = row.get("worker_failure_causes") or {}
    for cause in sorted(causes, key=lambda name: (-changes.get(name, 0), name)):
        count = causes[cause]
        if cause == "from_generation" or not count:
            continue
        label = "Deadline" if cause.endswith("_wall_timeout") else "Error"
        line = f"{label:<9} {cause}={count}"
        if cause in changes:
            change = changes[cause]
            per_hour = rate(change, 0, elapsed, "/h")
            details = f"+{change:,} this window   {per_hour}"
            if compact:
                lines.append(line)
                line = f"  {details}"
            else:
                line = f"{line:<42} {details}"
        lines.append(line)
    return lines


def service_lines(current, delta):
    """Keep durable counts apart from per-window work and optional traces."""
    verification = current["verification"]
    if {"pending_executions", "ready_executions"} <= verification.keys():
        yield (f"Active executions {verification['pending_executions']:,}"
               f"   ·   ready {verification['ready_executions']:,}")
    if {"pending_screen_waiters", "pending_recipients", "assigned_recipients",
            "recipient_wait_ticks", "leased_peers"} <= verification.keys():
        yield (f"Visible waiters {verification['pending_screen_waiters']:,}"
               f"   ·   recipient turns pending {verification['pending_recipients']:,}"
               f"   ·   assigned {verification['assigned_recipients']:,}")
        yield (f"Oldest eligible recipient {verification['recipient_wait_ticks']:,} ticks"
               f"   ·   executions blocked by leases {verification['leased_peers']:,}")
    if "pending_layouts" in verification:
        yield f"Unresolved layouts {verification['pending_layouts']:,}"
    if {"screen_owners", "screen_attachments", "origin_jobs"} <= verification.keys():
        yield (f"To date   {verification['screen_owners']:,} screen owners"
               f"   ·   {verification['screen_attachments']:,} attachments"
               f"   ·   {verification['origin_jobs']:,} extra origin jobs")
    if delta["seconds"] > 0:
        if {"claims", "empty_claims", "empty_claim_ns"} <= delta.keys():
            yield (f"All claims {delta['claims']:,} this window   ·   {delta['empty_claims']:,} empty polls"
                   f" in {delta['empty_claim_ns']/1e9:.3f}s")
        if {"screen_owners", "screen_attachments", "origin_jobs"} <= delta.keys():
            yield (f"Screen owners +{delta['screen_owners']:,}   ·   attachments +{delta['screen_attachments']:,}"
                   f"   ·   extra origin jobs +{delta['origin_jobs']:,}")
        if {"check_claims", "oldest_claims", "charged_ns"} <= delta.keys():
            yield (f"Check claims {delta['check_claims']:,}   ·   oldest {delta['oldest_claims']:,}"
                   f"   ·   charged {delta['charged_ns']/1e9:,.2f} worker-s")
        if "fuel" in delta:
            yield f"Fuel spent {delta['fuel']:,} this window   ·   {verification['fuel']:,} total"
        if "optimizer_steps" in delta:
            line = f"Learning updates {delta['optimizer_steps']:,}"
            if "rotation_opportunities" in delta:
                line += f"   ·   backlog opportunities {delta['rotation_opportunities']:,}"
            if "backlog_optimizer_steps" in delta:
                line += f"   ·   backlog updates {delta['backlog_optimizer_steps']:,}"
            yield line
    tiers = sorted((int(k[5:]), n) for k, n in verification.items()
                   if k.startswith("tier_") and k[5:].isdigit() and n)
    if tiers:
        yield "Attempts by fuel limit to date   " + "   ·   ".join(f"{n:,} at {limit:,}" for limit, n in tiers)
    if {"offered_entries", "sampled_entries", "used_entries"} <= verification.keys():
        yield (f"Learning IDs to date   {verification['offered_entries']:,} offered"
               f"   ·   {verification['sampled_entries']:,} sampled   ·   {verification['used_entries']:,} used")
    for cohort, exposure in (current.get("learning_exposure") or {}).items():
        yield (f"Learning {cohort}   {exposure['offered']:,} offered   ·   {exposure['sampled']:,} sampled"
               f"   ·   {exposure['used']:,} used   ·   {exposure['recurrent']:,} recurrent")


def rewrite_lines(row, ink):
    for channel, counts in row.get("rewrite_checks", {}).items():
        effects = counts["effects"]
        if not (counts["comparisons"] or counts["unavailable"] or effects):
            continue
        yield (f"Rewrites ({channel})   {counts['comparisons']:,} windows   ·   {counts['reused']:,} reused"
               f"   ·   {counts['unavailable']:,} unavailable   ·   {counts['visible_events']:,} visible events")
        if effects:
            changes = failure_counts(effects)
            if effects.get("numeric_disagreement") or effects.get("invalid_change"):
                yield ink(f"  ALERT  Changed behavior   {changes}", "1;31")
            else:
                yield f"  Resource outcomes   {changes}"
            rules = sorted(rule for rule, detail in counts["by_rule"].items() if detail["effects"])
            yield "  Rules in affected traces   " + ", ".join(rules)
    for key, phase in (("rewrite_metrics", "saved"), ("pending_rewrite_metrics", "in progress")):
        metrics = row.get(key)
        if not metrics:
            continue
        yield (f"Rewrites G{metrics['generation']} ({phase})   {metrics['comparisons']:,} compared"
               f"   ·   {metrics.get('unchecked', 0):,} skipped"
               f"   ·   {metrics['rejected']:,} rejected   ·   {metrics['inconclusive']:,} inconclusive")
        unavailable = metrics["attempts"] - metrics["comparisons"]
        if unavailable:
            yield f"  Attempts without comparison evidence   {unavailable:,}"
        alerts = metrics["alerts"]
        if alerts["numeric_disagreement"]:
            yield ink(f"  ALERT  Numeric disagreement   {alerts['numeric_disagreement']:,}", "1;31")
        if alerts["resource_exhaustion"]:
            yield ink(f"  ALERT  Resource exhaustion   {alerts['resource_exhaustion']:,}", "1;33")
        if metrics["by_reason"]:
            yield "  Reasons   " + failure_counts(metrics["by_reason"])
            yield "  Rules in failed traces   " + failure_counts({
                rule: data["rejected"] + data["inconclusive"] for rule, data in metrics["by_rule"].items()
            })


def frame(first, previous, current, quiet, color, width=80, samples=()):
    def ink(text, code):
        return f"\033[{code}m{text}\033[0m" if color else text

    original = "verification" in current
    if original:
        try:
            verification_window(previous, current)
            verification_window(first, current)
        except ValueError:
            first = previous = current
    window = current["elapsed_seconds"] - previous["elapsed_seconds"]
    watched = current["elapsed_seconds"] - first["elapsed_seconds"]
    total, before, start = (counts(row) for row in (current, previous, first))
    title = f"OEIS discovery   G{current.get('save_generation', '—')}"
    if isinstance(current.get("model_version"), int):
        title += f"   ·   model {current['model_version']:,}"
    compact = width < 75

    def columns(label, number, change, recent, average):
        # Share the first 36 columns so long band names and large proposal counts both fit.
        left = f"{label:<{35 - len(number)}} {number}"
        if compact:
            if original:
                label = label.removeprefix("Qualified ")
                return f"{label:<18} {number:>8} {change:>6} {recent:>9}"
            return f"{left} {recent:>9}"
        return f"{left} {change:>10} {recent:>13} {average:>13}"

    header = columns("Metric", "Total", "Change", "Rate" if compact else "Window rate", "Watch avg")
    lines = [ink(title, "1;36"), f"Window {window:,.0f}s   ·   watched {watched / 60:,.1f} min", header]
    if original:
        lines.insert(1, f"Catalog {current['catalog_snapshot'][:12]}   ·   epoch {current['policy_epoch']}"
                        f"   ·   membership {current['membership_generation']}   ·   v4")
    for label, key, unit in (CURRENT_METRICS if original else HISTORICAL_METRICS):
        value, old = total.get(key), before.get(key)
        signed = original and key in (*CURRENT_BANDS, "sequences_solved", "verified_structures", "possible_extensions")
        comparable = window > 0 and old is not None and value is not None and (signed or value >= old)
        change = f"{value - old:+,}" if comparable else "—"
        number = f"{value:,}" if value is not None else "—"
        recent = rate(value, old, window, unit, signed=signed)
        average = rate(value, start.get(key), watched, unit, signed=signed)
        line = columns(label, number, change, recent, average)
        lines.append(ink(line, "1;32") if key in ("1000-10001", "100000+") else line)

    if original:
        verification = current["verification"]
        lines.append(f"Pending checks {verification.get('pending_checks', '—')}"
                     f"   ·   obligations {verification.get('pending', '—')}"
                     f"   ·   parked {verification.get('parked', '—')}"
                     f"   ·   oldest {verification.get('oldest_age', '—')} ticks")
        if "pending_audits" in verification:
            lines[-1] += f"   ·   background audits {verification['pending_audits']:,}"
        if "coordinator_state" in current:
            lines.append(f"Coordinator {current['coordinator_state']}   ·   fits waiting {current['waiting_fits']:,}"
                         f"   ·   visible deliveries {verification['pending_visible']:,}"
                         f"   ·   in service {verification['leased']:,}")
        delta = verification_window(previous, current)
        lines.extend(service_lines(current, delta))
        service = [f"{k[8:]} {v:,}" for k, v in delta.items() if k.startswith("service_") and v]
        if service and window > 0:
            lines.append("Replies   " + "   ·   ".join(service))
        if window > 0 and {"new_verdicts", "new_eligible"} <= delta.keys():
            lines.append(f"New proofs {delta['new_verdicts']:,}   ·   eligible {delta['new_eligible']:,}"
                         f"   ·   pairs checked {delta.get('pairs', 0):,}")
        rates = (("work_added", "admitted"), ("work_removed", "retired"), ("programs", "completed"),
                 ("work_parked", "parked"), ("work_reactivated", "reactivated"))
        if window > 0 and all(key in delta for key, _ in rates):
            lines.append("Verification   " + "   ·   ".join(
                f"{label} {delta[key] / window:.2f}/s" for key, label in rates))
        if {"pending_repairs", "runnable", "active_bytes", "bytes"} <= verification.keys():
            lines.append(f"Runnable {verification['runnable']:,}   ·   queued repairs {verification['pending_repairs']:,}"
                         f"   ·   active {verification['active_bytes'] / 2**20:.1f} MiB"
                         f"   ·   durable {verification['bytes'] / 2**20:.1f} MiB")
        gaps = (("unavailable", "sources"), ("stale", "stale"), ("fuel_exhausted", "fuel"),
                ("memory_exhausted", "memory"), ("worker_failure", "workers"),
                ("interrupted", "interruptions"), ("storage_pressure", "storage"))
        blocked = [f"{label} {verification['pending_' + key]:,}" for key, label in gaps
                   if verification.get("pending_" + key)]
        if blocked:
            lines.append("Suspended   " + "   ·   ".join(blocked))
        lines.extend(current.get("next_actions", next_actions(current)))
        if "arrivals" in verification:
            checks = verification.get("checked", 0)
            calls = verification.get("guest_calls", 0)
            ratio = f"{calls / checks:,.2f}" if checks else "—"
            lines.append(f"Fitted {verification['arrivals']:,}   ·   groups {verification.get('groups', 0):,}"
                         f"   ·   exclusions {verification.get('exclusions', 0):,}"
                         f"   ·   reused {verification.get('reused', 0):,}   ·   calls/check {ratio}")
            lines.append(f"Offered {verification.get('offered', 0):,} proofs"
                         f"   ·   sampled {verification.get('sampled', 0):,} draws"
                         f"   ·   used {verification.get('used', 0):,} draws"
                         f"   ·   pressure events {verification.get('pressure_events', 0):,}")
        if "extension_calls" in verification:
            lines.append(f"Extension calls {verification['extension_calls']:,}"
                         f"   ·   reused {verification.get('extension_reused', 0):,}"
                         f"   ·   failed {verification.get('extension_failures', 0):,}")
        if "maintenance" in current:
            control = current["maintenance"]
            remaining = sum(r.get("remaining", 0) for r in current.get("reviews", []))
            lines.append(f"Maintenance {control['mode']}   ·   remaining {remaining:,}"
                         f"   ·   slices {verification.get('maintenance_slices', 0):,}")
        details = (("stale", "Stale"), ("missing_source", "Unavailable"), ("source_limited", "Limited"),
                   ("exhausted", "Exhausted"), ("restoration", "Restored"))
        line = "   ·   ".join(f"{label} {verification[key]:,}" for key, label in details
                              if verification.get(key) is not None)
        if line:
            lines.append(line)

    if "discovery_clock" in current:
        try:
            interval = discovery_window(previous, current)
        except (ValueError, KeyError):
            lines.append("Discovery window reset")
        else:
            lines.append(f"Active {interval['active_seconds']:.1f}s (includes saves)"
                         f" · save stalls {interval['save_stalls']:.1f}s")
            for label, key in [("First IDs", "first_ids"), ("Proposals/active s", "proposals_per_second"),
                               ("Steps/active s", "steps_per_second"), ("IDs/million", "per_million"),
                               ("IDs/step", "per_step"), ("IDs/active h", "per_active_hour")]:
                value = interval[key]
                lines.append(f"{label} " + ("—" if value is None else f"{value:.6g}"))

    pending = current.get("pending_by_stage")
    workers = current.get("active_workers")
    details = []
    if isinstance(pending, dict):
        details.append(f"Pending {sum(pending.values()):,}")
    if isinstance(workers, list) and (workers or "queued_by_stage" in current):
        details.append(f"Assigned workers {len(workers)}")
    if details:
        lines.append("   ·   ".join(details))
    lines.extend(queue_lines(previous, current, samples, compact))
    lines.extend(rewrite_lines(current, ink))
    lines.extend(worker_lines(current, previous, compact))
    if quiet >= 60:
        lines.append(ink(f"No new report received for {quiet:.0f}s", "1;33"))
    if compact and original:
        from textwrap import wrap

        wrapped = []
        for line in lines:
            colored = re.fullmatch(r"(\033\[[\d;]+m)(.*)(\033\[0m)", line)
            prefix, plain, reset = colored.groups() if colored else ("", line, "")
            wrapped.extend(prefix + part + reset for part in
                           wrap(plain, width=max(1, width), break_on_hyphens=False))
        return wrapped
    return lines


def read_stream(stream, timeout):
    """Wake even if recovery, publication or a stall pauses the JSONL stream."""
    pending = b""
    while True:
        wait = timeout()
        if wait <= 0 or not select.select([stream], [], [], wait)[0]:
            yield None
            continue
        block = os.read(stream.fileno(), 65536)
        if not block:
            if pending:
                yield pending
            return
        *lines, pending = (pending + block).split(b"\n")
        yield from lines


def monitor(stream, out, interval=60):
    terminal = out.isatty() and os.environ.get("TERM") != "dumb"
    color = terminal and "NO_COLOR" not in os.environ
    height = 0
    last_width = None
    first = previous = current = None
    samples = []
    started = received = last_draw = time.monotonic()

    def display(lines):
        nonlocal height, last_draw, last_width
        columns, rows = shutil.get_terminal_size()
        # Long rule lists can span several terminal rows. ANSI colors take no cells.
        occupied = sum(max(1, math.ceil(len(re.sub(r"\033\[[\d;]*m", "", line)) / columns))
                       for line in lines) if terminal else 0
        fits = columns >= 46 and rows > occupied
        prefix = f"\033[{height}F\033[J" if terminal and fits and height and columns == last_width else ""
        print(prefix + "\n".join(lines), file=out, flush=True)
        # Fall back to scrolling snapshots when the table would scroll off screen.
        height = occupied if fits else 0
        last_width = columns
        last_draw = time.monotonic()

    def draw_report(quiet=0):
        width = shutil.get_terminal_size().columns if terminal else 80
        display(frame(first, previous, current, quiet, color, width, samples))
        samples.clear()

    if terminal:
        display(["Waiting for the learner's first progress report…"])
    for line in read_stream(stream, lambda: last_draw + interval - time.monotonic()):
        if line is None:
            if current is not None:
                draw_report(time.monotonic() - received)
                previous = current
            else:
                minutes = (time.monotonic() - started) / 60
                display([f"Waiting for the learner's first progress report… {minutes:.0f} min"])
            continue
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError):
            print(line.decode(errors="replace"), file=sys.stderr, flush=True)
            height = 0
            continue
        bands = row.get("qualified_entries_by_band") if isinstance(row, dict) else None
        if not isinstance(bands, dict):
            continue
        original = "verification" in row
        expected = set(CURRENT_BANDS) if original else {k for _, k, _ in HISTORICAL_BANDS}
        if set(bands) != expected or any(type(n) is not int or n < 0 for n in bands.values()):
            continue
        if original and (not isinstance(row["verification"], dict)
                         or not isinstance(row.get("catalog_snapshot"), str)
                         or "policy_epoch" not in row or "membership_generation" not in row):
            continue
        elapsed = row.get("elapsed_seconds")
        if not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed):
            continue
        reset = (current is None or row.get("settings_history") != current.get("settings_history")
                 or row.get("run_id") != current.get("run_id")
                 or ("worker_occupancy" in current and "worker_occupancy" in row
                     and current["worker_occupancy"]["session_start_ns"] != row["worker_occupancy"]["session_start_ns"])
                 or elapsed < current["elapsed_seconds"]
                 or original != ("verification" in current)
                 or row.get("qualification_policy") != current.get("qualification_policy"))
        if not reset:
            if original:
                try:
                    verification_window(current, row)
                except (ValueError, TypeError):
                    reset = True
            else:
                reset = any(bands[key] < current["qualified_entries_by_band"][key] for key in bands)
        if reset and current is not previous and current is not None and "verification" in current:
            draw_report()
        current, received = row, time.monotonic()
        if reset:
            first = previous = current
            samples.clear()
        else:
            samples.append(queue_snapshot(row))
        if reset or current["elapsed_seconds"] - previous["elapsed_seconds"] >= interval:
            draw_report()
            previous = current
    if current is not None and current is not previous:
        draw_report()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        monitor(sys.stdin.buffer, sys.stdout)
    except KeyboardInterrupt:
        pass
