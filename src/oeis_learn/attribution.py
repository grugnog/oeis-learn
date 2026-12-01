"""Coordinator-owned observations of candidate origins and verified outcomes."""

import hashlib
import json

OPERATIONS = ("model", "independent", "expression_mutation", "constant_refit",
              "transfer_refit", "transfer_mutation", "unknown")
CROSS = "cross_target"
COUNTERS = ("submitted", "submitted_20", "scored_20", "hits_20", "first_full",
            "first_short", "parent_full", "earlier_full", "contributed_full",
            "structures", "alternatives", "full_coverage")


def reference(entry, structure, binding):
    data = json.dumps([structure, binding], separators=(",", ":")).encode()
    return {"entry": entry, "structure_binding_sha256": hashlib.sha256(data).hexdigest()}


def origin(operation, earlier=None, parent=None):
    contributors = set()
    if parent:
        previous = parent.get("origin", {})
        contributors.update(previous.get("parents", ()))
        contributors.add(previous.get("operation", "unknown"))
        if previous.get("route") == CROSS:
            contributors.add(CROSS)
    return dict(operation=operation, route="original", parents=sorted(contributors),
                parent=parent["reference"] if parent else None, earlier=earlier or {})


def historical(source=None):
    tags = origin(source if source in ("model", "independent") else "unknown")
    tags.update(route="unknown", earlier=None)
    return tags


def validate(tags):
    op, route = tags["operation"], tags["route"]
    if op not in OPERATIONS or route not in ("original", CROSS, "unknown"):
        raise ValueError("invalid proposal operation or route")
    parents = tags["parents"]
    if not isinstance(parents, list) or parents != sorted(set(parents)) or set(parents) - {*OPERATIONS, CROSS}:
        raise ValueError("invalid parent contributors")
    ref = tags["parent"]
    if ref is not None and (not isinstance(ref["entry"], str) or len(ref["structure_binding_sha256"]) != 64):
        raise ValueError("invalid parent reference")
    history = tags["earlier"]
    if history is not None and (not isinstance(history, dict) or set(history) - set(OPERATIONS)):
        raise ValueError("invalid visible history")


class Attribution:
    def __init__(self, saved, generation):
        prior = saved.get("strategy_metrics", {})
        self.start = prior.get("start_generation", generation + 1)
        self.rows = {op: dict.fromkeys(COUNTERS, 0) for op in (*OPERATIONS, CROSS)}
        for op, values in prior.get("by_strategy", {}).items():
            self.rows[op].update(values)
        self.routes = dict(original=0, cross_target=0, unknown=0)
        self.routes.update(prior.get("first_full_by_route", {}))
        self.examples = dict(prior.get("example_full_ids", {}))
        if not prior:
            unknown = self.rows["unknown"]
            unknown["first_full"] = self.routes["unknown"] = saved.get("solved_full", 0)
            unknown["first_short"] = saved.get("solved_short", 0)
            unknown["structures"] = saved.get("verified_structures", 0)
            unknown["alternatives"] = max(0, unknown["structures"] - saved.get("sequences_solved", 0))
        self.milestones = {}
        self.coverage = {}

    def partial(self, entry, op, score, cursor, reason):
        history = self.milestones.get(entry, {})
        if reason and op not in history:
            # Buffered jobs hold the previous dictionary as an immutable snapshot.
            self.milestones[entry] = {**history, op: dict(cursor=cursor, exact=score["exact"],
                                      visible=len(score["match_mask"]), milestone=reason)}

    def passed(self, entry, tags, *, full, first, accepted):
        op, route = tags["operation"], tags["route"]
        row = self.rows[op]
        if full:
            bit = 1 << OPERATIONS.index(op)
            previous = self.coverage.get(entry, 0)
            if not previous & bit:
                self.coverage[entry] = previous | bit
                row["full_coverage"] += 1
        if not accepted:
            return
        row["structures"] += 1
        if not first:
            row["alternatives"] += 1
            return
        row["first_full" if full else "first_short"] += 1
        if full:
            self.routes[route] += 1
            contributors = {op, *tags["parents"]}
            for parent in tags["parents"]:
                self.rows[parent]["parent_full"] += 1
            if route == CROSS:
                contributors.add(CROSS)
            for strategy in contributors:
                self.rows[strategy]["contributed_full"] += 1
                self.examples.setdefault(strategy, entry)
            for earlier in tags["earlier"] or {}:
                self.rows[earlier]["earlier_full"] += 1

    def summary(self):
        return dict(start_generation=self.start, by_strategy={k: v.copy() for k, v in self.rows.items()},
                    first_full_by_route=self.routes.copy(), example_full_ids=self.examples.copy())
