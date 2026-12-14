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
        # Absent legacy source buckets start at zero. A missing count in an
        # existing bucket is ambiguous and must never hide a reset.
        sources = row["proposal_sources"]
        if any("submitted" not in v for v in sources.values()):
            raise ValueError("missing source submission count")
        return {k: v["submitted"] for k, v in sources.items()}

    proposals = sum(difference(submitted(start), submitted(end)).values())
    if ("discovery_clock" in start) != ("discovery_clock" in end):
        raise ValueError("different clock periods")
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
    elif "random" in start and "random" in end:
        a, b = start["random"], end["random"]
        if any(a.get(k) != b.get(k) for k in ("from_generation", "scope", "period")):
            raise ValueError("different historical clock periods")
        active = delta(a["active_seconds"], b["active_seconds"])
        stalls, scope = None, "historical trial clock including saves"
        first = delta(start["sequences_solved"], end["sequences_solved"])

        def totals(row, field):
            return {k: v[field] for k, v in row["strategy_metrics"]["by_strategy"].items()}

        short_ops = difference(totals(start, "first_short"), totals(end, "first_short"))
        full_ops = difference(totals(start, "first_full"), totals(end, "first_full"))
        short = sum(short_ops.values())
        if first != short + sum(full_ops.values()):
            raise ValueError("first events disagree with historical totals")
        events = dict(first_short_by_operation=short_ops, first_full_by_operation=full_ops,
                      first_by_band={"20-99": short, "100+ (historical)": first - short})
        if all("qualified_entries_by_band" in r for r in (start, end)):
            bands = difference(start["qualified_entries_by_band"], end["qualified_entries_by_band"])
            if sum(bands.values()) == first and bands.get("20-99", 0) == short:
                events["first_by_band"] = bands
        sources = [r["proposal_sources"] for r in (start, end)]
        known = difference(*[{k: v.get("first_full_solves", 0) for k, v in source.items()
                             if k != "unattributed"} for source in sources])
        events["first_by_source"] = dict(known, unknown=first - sum(known.values()))
        routes = [r["strategy_metrics"].get("first_full_by_route", {}) for r in (start, end)]
        events["first_by_route"] = difference(*routes)
        events["first_by_route"]["unknown"] = first - sum(
            n for k, n in events["first_by_route"].items() if k != "unknown")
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
