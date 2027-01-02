"""Count newly archived rewrite decisions, independently of qualification."""

from collections import Counter

FAILURES = ("rejected", "inconclusive")
LIMITS = {"fuel_exhausted", "memory_exhausted"}


# Counts describe observed effects. A limit can obscure a language error
# without providing a counterexample to the rule.
IMPACTS = {
    "semantic": ("numeric_disagreement", "invalid_change"),
    "lost": ("fuel_triggered", "memory_triggered"),
    "recovered": ("fuel_resolved", "memory_resolved"),
    "hidden": ("fuel_to_invalid", "memory_to_invalid", "invalid_to_fuel", "invalid_to_memory"),
    "unresolved": ("dual_fuel", "dual_memory", "mixed_limits"),
    "interrupted": ("worker_failure",),
}


def failure_reason(rewrite):
    """Bound the counters to outcome labels. Keep free-form details in history."""
    comparison = rewrite.get("comparison") or {}
    pair = comparison.get("first_difference")
    if pair:
        left, right = (side["outcome"] for side in pair)
        if "worker_failure" in (left, right):
            return "worker_failure"
        if left == right == "value":
            return "numeric_disagreement"
        if left in LIMITS and right in LIMITS:
            return "dual_exhaustion"
        return f"{left}_to_{right}"
    detail = rewrite.get("detail", "")
    if detail.startswith("rewrite preparation:"):
        return "preparation_error"
    if detail == "comparison worker interrupted":
        return "worker_interrupted"
    if detail == "catalog changed during comparison":
        return "source_changed"
    return "comparison_unavailable"


# The current publisher commits these increments with the lease and its
# comparison receipts. Retrying a slice or rolling back a save cannot add
# observations to a process-local total. The empty rule denotes all traces.
def record(db, channel, rows):
    if not rows:
        return
    totals = Counter()
    for row in rows:
        result = row["evidence"]
        values = Counter()
        if row["scope"] == "visible":
            values["visible_events"] = 1
            values["visible_" + result["disposition"]] += 1
            values["visible_" + row["status"]] += 1
            values["supplemental"] += result["supplemental"]
        else:
            values[row["status"]] += 1
            values[result["disposition"]] += 1
            values["comparisons"] += int(result["complete"])
            values["published"] += result.get("published", 0)
        for kind, item in result.get("effects", {}).items():
            values["effects." + kind] += item["count"]
            values["windows." + kind] += 1
            if row["status"] == "reused":
                values["reused_effects." + kind] += item["count"]
        # Count each participating rule once. Shared traces are associations,
        # never independent evidence against each rule in the trace.
        for rule in {"", *row["replay"]["trace"]}:
            for name, n in values.items():
                totals[rule, name] += n
    db.executemany("""INSERT INTO rewrite_counts VALUES(?,?,?,?)
        ON CONFLICT(channel,rule,metric) DO UPDATE SET n=n+excluded.n""",
        ((channel, rule, name, n) for (rule, name), n in totals.items() if n))


def report(db):
    def empty():
        return dict(comparisons=0, fresh=0, reused=0, unavailable=0, published=0, visible_events=0,
                    effects={}, windows={}, reused_effects={})

    result = {k: dict(empty(), by_rule={}) for k in ("training", "maintenance")}
    for channel, rule, metric, n in db.execute("SELECT channel,rule,metric,n FROM rewrite_counts"):
        summary = result[channel]
        if rule:
            summary = summary["by_rule"].setdefault(rule, empty())
        key, _, subkey = metric.partition(".")
        if subkey:
            summary[key][subkey] = n
        else:
            summary[key] = n
    current = db.execute("SELECT 1 FROM sqlite_schema WHERE name='evaluation_counts'").fetchone()
    for channel, summary in result.items():
        # A direct occurrence has no comparison row. Use the transaction's
        # selection counter and keep old images without that counter unknown.
        if current:
            row = db.execute("SELECT n FROM evaluation_counts WHERE key=?",
                             (f"rewrite.{channel}.selection_unchecked",)).fetchone()
            summary["unchecked"] = row[0] if row else 0
        for counters in (summary, *summary["by_rule"].values()):
            counters["impact"] = {name: sum(counters["effects"].get(k, 0) for k in keys)
                                  for name, keys in IMPACTS.items()}
    return result
