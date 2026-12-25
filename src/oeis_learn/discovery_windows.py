"""Counter differences for a single uninterrupted settings period (stdlib only)."""

CURRENT_BANDS = ("20-99", "100-999", "1000-9999", "10000-99999", "100000+")
SERVICE_CLASSES = ("fresh", "group", "visible", "check", "rare", "maintenance", "compare")
VERIFICATION_COUNTERS = ("new_verdicts", "new_eligible", *("service_" + key for key in SERVICE_CLASSES),
                         "pairs", "positions", "checked", "sparse", "reused", "retries", "guest_calls",
                         "recipient_pages", "recipient_page_bytes", "recipient_opens", "first_historical", "first_current",
                         "restoration", "withdrawal", "improvement", "alternative", "repeat",
                         "losses", "reclassifications", "extension_calls", "extension_reused",
                         "extension_failures", "programs", "work_added", "work_removed",
                         "work_parked", "work_reactivated", "work_discarded_parked")

SETTINGS = ("run_id", "catalog_revision", "source_revision", "fast_workers", "solver_workers",
            "check_workers", "proposal_batch_size", "training_batch_size", "solver_fit_seconds",
            "discovery_policy", "independent_draw_rate", "settings_history", "qualification_policy",
            "catalog_snapshot", "policy_epoch")


def verification_window(start, end):
    """Signed current membership changes and monotone verification work.

    A loss or migration can reduce a band total. A falling cumulative work
    counter instead invalidates the interval, even if another counter grew.
    """
    for row in (start, end):
        if (set(row.get("qualified_entries_by_band", ())) != set(CURRENT_BANDS)
                or not isinstance(row.get("verification"), dict)):
            raise ValueError("different qualification schema")
    if any(start.get(key) != end.get(key) for key in (
            "run_id", "catalog_revision", "catalog_snapshot", "policy_epoch", "qualification_policy",
            "settings_history")):
        raise ValueError("different qualification period")
    seconds = end["elapsed_seconds"] - start["elapsed_seconds"]
    if seconds < 0 or end.get("membership_generation", 0) < start.get("membership_generation", 0):
        raise ValueError("qualification counter reset")
    before, after = start["verification"], end["verification"]
    result = {}
    for key in VERIFICATION_COUNTERS:
        if before.get(key) is None or after.get(key) is None:
            continue
        result[key] = after[key] - before[key]
        if result[key] < 0:
            raise ValueError(f"counter reset for {key}")
    # Outstanding work is a gauge. Completion and cancellation decrease it.
    for key in set(before) | set(after):
        if key.startswith("pending_") or key in ("pending", "ready", "blocked", "parked", "leased", "runnable"):
            result[key] = after.get(key, 0) - before.get(key, 0)
    a, b = start["qualified_entries_by_band"], end["qualified_entries_by_band"]
    changes = {band: b[band] - a[band] for band in CURRENT_BANDS}
    return dict(result, seconds=seconds, changes=changes, net=sum(changes.values()),
                pairs_per_second=result["pairs"] / seconds if "pairs" in result and seconds else None)


def window(start, end):
    """Summarize two cumulative endpoints without crediting inherited work."""
    if not start.get("run_id") or any(start.get(k) != end.get(k) for k in SETTINGS):
        raise ValueError("different run or settings period")

    def delta(a, b):
        if b < a:
            raise ValueError("counter reset")
        return b - a

    def difference(a, b):
        return {key: delta(a.get(key, 0), b.get(key, 0)) for key in sorted(a.keys() | b.keys())}

    def submitted(row):
        sources = row["proposal_sources"]
        if any("submitted" not in v for v in sources.values()):
            raise ValueError("missing source submission count")
        return {k: v["submitted"] for k, v in sources.items()}

    proposals = sum(difference(submitted(start), submitted(end)).values())
    steps = delta(start["training_metrics"]["optimizer_steps"], end["training_metrics"]["optimizer_steps"])
    elapsed = delta(start["elapsed_seconds"], end["elapsed_seconds"])
    if "discovery_clock" in start and "discovery_clock" in end:
        a, b = start["discovery_clock"], end["discovery_clock"]
        if (a["from_generation"], a["scope"]) != (b["from_generation"], b["scope"]):
            raise ValueError("different clock periods")
        active = delta(a["active_seconds"], b["active_seconds"])
        stalls = delta(a["save_stalls"], b["save_stalls"])
        scope = b["scope"]
        if "current_discovery" in start or "current_discovery" in end:
            pair = allocation_window(start, end)["events"]
            events = dict(first_ids=pair["first_current"], first_by_route=pair["by_route"],
                          first_by_source=pair["by_strategy"], first_by_band=pair["by_band"],
                          alternatives=pair["alternative"], retries=pair["retried"])
        else:
            left, right = start["discovery_events"], end["discovery_events"]
            events = {k: difference(left[k], v) if isinstance(v, dict) else delta(left[k], v)
                      for k, v in right.items()}
        first = events["first_ids"]
        short = events["first_by_band"].get("20-99", 0)
    else:
        raise ValueError("missing or incompatible active clock")
    for name in ("first_by_route", "first_by_source", "first_by_band"):
        if sum(events[name].values()) != first or any(n < 0 for n in events[name].values()):
            raise ValueError("inconsistent first qualification attribution")
    result = dict(start_generation=start["save_generation"], end_generation=end["save_generation"],
                  first_ids=first, first_short=short, proposals=proposals, optimizer_steps=steps,
                  elapsed_seconds=elapsed, active_seconds=active, clock_scope=scope,
                  save_stalls=stalls, events=events, undefined={})
    for name, numerator, denominator in [
        ("proposals_per_second", proposals, active), ("steps_per_second", steps, active),
        ("per_million", first * 1_000_000, proposals), ("per_step", first, steps),
        ("per_active_hour", first * 3600, active),
    ]:
        result[name] = numerator / denominator if denominator else None
        if not denominator:
            result["undefined"][name] = "zero denominator"
    return result


def occupancy_window(start, end):
    """Fraction of available slot time, including pool growth and replacement."""
    left, right = (row.get("worker_occupancy", {}) for row in (start, end))
    if (start.get("run_id") != end.get("run_id") or "session_start_ns" not in left
            or left["session_start_ns"] != right.get("session_start_ns")):
        return {}
    pools = {}
    for lane, b in right["pools"].items():
        a = left["pools"].get(lane)
        if not a:
            continue
        capacity, assigned, service = (b[k] - a[k] for k in ("capacity_ns", "assigned_ns", "service_ns"))
        if capacity > 0 and 0 <= assigned <= capacity:
            # A late receipt can correct a provisional start or finish across
            # a sample boundary. Hide impossible fractions instead of clipping.
            pools[lane] = dict(assigned=assigned / capacity,
                               service=service / capacity if 0 <= service <= assigned else None)
    return pools


def failure_window(start, end):
    """New outcomes per cause, when both endpoints cover the same counters."""
    a, b = (row.get("worker_failure_causes") for row in (start, end))
    if (not a or not b or start.get("run_id") != end.get("run_id")
            or a.get("from_generation") != b.get("from_generation")
            or end["elapsed_seconds"] <= start["elapsed_seconds"]
            or any(b.get(k, 0) < v for k, v in a.items())):
        return {}
    return {k: v - a.get(k, 0) for k, v in b.items() if k != "from_generation" and v}


def benchmark_window(before, after):
    """Use the same denominator and counter checks for live and published windows."""
    try:
        result = window(before, after)
        for field in ("decoded_tokens", "worker_failures", "proposal_deferral_seconds"):
            result[field] = after[field] - before[field]
            if result[field] < 0:
                raise ValueError(f"counter reset for {field}")
        seconds = result["active_seconds"]
        result["tokens_per_second"] = result["decoded_tokens"] / seconds if seconds else None
        if "current_discovery" in before or "current_discovery" in after:
            result["current"] = allocation_window(before, after)
        return result
    except (KeyError, TypeError) as exc:
        raise ValueError("incomplete benchmark counters") from exc


def benchmark(state, start, end):
    """Compare two immutable recovery points in the same run."""
    import json
    from contextlib import closing
    from .archive_reader import immutable_image
    from .checkpoint_pages import readable
    from .state import RecoveryPoints

    if start >= end:
        raise ValueError("expected a start generation earlier than the end")
    points = RecoveryPoints(state)

    def summary(generation):
        record, _ = points.record(generation, require_learner=False)
        with readable(points.root / record["work"]) as path, closing(immutable_image(path)) as db:
            row, = db.execute("SELECT summary FROM training_status").fetchone()
            return points.reconcile_clock(record, json.loads(row))

    before, after = summary(start), summary(end)
    return benchmark_window(before, after)


def allocation_window(start, end):
    """Pair actual active time, including routine stalls, with terminal fit attempts."""
    if any(start.get(k) != end.get(k) for k in SETTINGS):
        raise ValueError("different proposal period")

    def change(a, b):
        if isinstance(b, dict):
            return {key: change(a.get(key, 0), b.get(key, 0)) for key in sorted(a.keys() | b.keys())}
        if b < a:
            raise ValueError("discovery counter reset")
        return b - a

    before, after = start["discovery_clock"], end["discovery_clock"]
    if any(before[key] != after[key] for key in ("from_generation", "scope")):
        raise ValueError("different active clock period")
    active = change(before["active_seconds"], after["active_seconds"])
    stalls = change(before["save_stalls"], after["save_stalls"])
    events = change(start["current_discovery"], end["current_discovery"])
    counts = change(start["allocation"]["counts"], end["allocation"]["counts"])
    first = events["first_current"]
    if any(sum(events[k].values()) != first for k in ("by_route", "by_strategy")):
        raise ValueError("unreconciled first current entries")
    attempts = counts.get("fit_attempts", 0)
    return dict(events=events, counts=counts, active_seconds=active, save_stalls=stalls,
                per_active_hour=first * 3600 / active if active else None,
                per_1000_fits=first * 1000 / attempts if attempts else None)


def coordinator_state(work, stages, draining, storage_blocked):
    """State at this observation. Suspended debt is never a successful drain."""
    if storage_blocked:
        return "storage full"
    active = any(stages.values()) or work.get("leased") or work.get("pending_visible")
    ready = work["pending"] > work["parked"]
    if draining and (active or ready or work.get("pending_repairs")):
        return "draining"
    if work.get("pending_repairs"):
        return "repairing"
    if active:
        return "working"
    if ready:
        return "waiting for capacity"
    if work["parked"]:
        return "suspended"
    return "drained" if draining else "idle"
