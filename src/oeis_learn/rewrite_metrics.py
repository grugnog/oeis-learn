"""Count newly archived rewrite decisions, independently of qualification."""

from collections import Counter, defaultdict

FAILURES = ("rejected", "inconclusive")
LIMITS = {"fuel_exhausted", "memory_exhausted"}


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


def _counts():
    return Counter(attempts=0, comparisons=0, rejected=0, inconclusive=0)


class RewriteMetrics:
    def __init__(self):
        self.totals = _counts()
        self.totals.update(fresh=0, reused=0, agreement=0, improvement=0, retryable=0, identical=0, unchecked=0)
        self.alerts = Counter(numeric_disagreement=0, resource_exhaustion=0)
        self.reasons = Counter()
        self.rules = defaultdict(_counts)
        self.rule_reasons = defaultdict(Counter)

    def observe(self, rewrite):
        disposition = rewrite["disposition"]
        self.totals[disposition] += 1
        if disposition in ("identical", "unchecked"):
            return

        compared = bool(rewrite.get("comparison"))
        self.totals["attempts"] += 1
        self.totals["comparisons"] += int(compared)
        if compared:
            mode = (rewrite.get("coverage") or {}).get("mode")
            self.totals[mode if mode in ("fresh", "reused") else "unknown_mode"] += 1
        if rewrite.get("retry"):
            self.totals["retryable"] += 1

        failed = disposition in FAILURES
        if failed:
            reason = failure_reason(rewrite)
            self.reasons[reason] += 1
            if reason == "numeric_disagreement":
                self.alerts[reason] += 1
            pair = (rewrite.get("comparison") or {}).get("first_difference") or ()
            if any(side["outcome"] in LIMITS for side in pair):
                self.alerts["resource_exhaustion"] += 1

        # Count each rule once per affected decision. A trace alone cannot establish causality.
        for rule in set(rewrite.get("trace") or ["unattributed"]):
            counts = self.rules[rule]
            counts["attempts"] += 1
            counts["comparisons"] += int(compared)
            if failed:
                counts[disposition] += 1
                self.rule_reasons[rule][reason] += 1

    def observe_full(self, row):
        """One denominator per completed binding/recipient comparison."""
        result = row["evidence"]
        witness = result.get("first_difference") or result.get("first_inconclusive")
        comparison = None
        if result["complete"]:
            pair = [witness["original"], witness["replacement"]] if witness else None
            comparison = dict(first_difference=pair)
            self.totals.update(published=result["published"], supplemental=result["supplemental"])
        elif row["status"] != "unavailable" or result["disposition"] != "inconclusive":
            raise ValueError("comparison has not settled")
        self.observe(dict(disposition=result["disposition"], comparison=comparison,
                          trace=row["replay"]["trace"], coverage=dict(mode=row["status"]),
                          detail=result.get("detail", "")))

    def snapshot(self, generation):
        return dict(
            self.totals, generation=generation, alerts=dict(self.alerts), by_reason=dict(self.reasons),
            by_rule={rule: dict(counts, by_reason=dict(self.rule_reasons.get(rule, {})))
                     for rule, counts in sorted(self.rules.items())},
        )
