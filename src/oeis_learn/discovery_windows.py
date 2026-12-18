"""Counter differences for a single uninterrupted settings period (stdlib only)."""

SETTINGS = ("run_id", "catalog_revision", "source_revision", "fast_workers", "solver_workers",
            "check_workers", "proposal_batch_size", "training_batch_size", "solver_fit_seconds",
            "discovery_policy", "independent_draw_rate", "settings_history", "qualification_policy")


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
        return result
    except (KeyError, TypeError) as exc:
        raise ValueError("incomplete benchmark counters") from exc


def benchmark(state, start, end):
    """Compare completed checkpoints from a single read transaction."""
    from contextlib import closing
    from .archive_reader import open_reader, publication

    if start >= end:
        raise ValueError("expected a start generation earlier than the end")
    with closing(open_reader(state)) as db:
        db.execute("BEGIN")
        before, after = (publication(db, n)[1] for n in (start, end))
    return benchmark_window(before, after)
