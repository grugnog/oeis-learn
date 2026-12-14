"""Coordinator-owned observations of candidate origins and verified outcomes."""

import hashlib
import json
import re

OPERATIONS = ("model", "independent", "expression_mutation", "constant_refit",
              "transfer_refit", "transfer_mutation", "unknown", "stateful_mutation")
CROSS = "cross_target"
COUNTERS = ("submitted", "submitted_20", "scored_20", "hits_20", "first_full",
            "first_full_original", "first_full_cross_target", "first_full_unknown",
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


def validate_history(history):
    if not isinstance(history, dict) or set(history) - set(OPERATIONS):
        raise ValueError("invalid visible history")
    for event in history.values():
        if (event["milestone"] not in ("new_position", "best_exact")
                or not 0 < event["exact"] < event["visible"] <= 20 or event["cursor"] < 1):
            raise ValueError("invalid visible milestone")


def validate(tags):
    op, route = tags["operation"], tags["route"]
    if op not in OPERATIONS or route not in ("original", CROSS, "unknown"):
        raise ValueError("invalid proposal operation or route")
    if "audit_lane" in tags and (route != CROSS or tags["audit_lane"] not in ("general", "reserved")):
        raise ValueError("invalid recipient audit lane")
    parents = tags["parents"]
    if not isinstance(parents, list) or parents != sorted(set(parents)) or set(parents) - {*OPERATIONS, CROSS}:
        raise ValueError("invalid parent contributors")
    ref = tags["parent"]
    if ref is not None and (not re.fullmatch(r"A[0-9]{6}", ref["entry"])
                            or not re.fullmatch(r"[a-f0-9]{64}", ref["structure_binding_sha256"])):
        raise ValueError("invalid parent reference")
    history = tags["earlier"]
    if history is not None:
        validate_history(history)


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
        self.earlier_examples = dict(prior.get("example_earlier_full_ids", {}))
        if not prior:
            unknown = self.rows["unknown"]
            unknown["first_full"] = self.routes["unknown"] = saved.get("solved_full", 0)
            unknown["first_full_unknown"] = unknown["first_full"]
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
            row["first_full_" + route] += 1
            contributors = {op, *tags["parents"]}
            for parent in tags["parents"]:
                self.rows[parent]["parent_full"] += 1
            if route == CROSS:
                contributors.add(CROSS)
            for strategy in contributors:
                self.rows[strategy]["contributed_full"] += 1
                self.examples[strategy] = min(entry, self.examples.get(strategy, entry))
            for earlier in tags["earlier"] or {}:
                self.rows[earlier]["earlier_full"] += 1
                self.earlier_examples[earlier] = min(entry, self.earlier_examples.get(earlier, entry))

    def summary(self):
        return dict(start_generation=self.start, by_strategy={k: v.copy() for k, v in self.rows.items()},
                    first_full_by_route=self.routes.copy(), example_full_ids=self.examples.copy(),
                    example_earlier_full_ids=self.earlier_examples.copy())


class DiscoveryEvents:
    """First-ever IDs are independent of the current set of eligible bindings."""

    def __init__(self, saved=None):
        from collections import Counter
        saved = saved or {}
        self.best = dict(saved.get("best", {}))
        self.events = Counter(saved.get("events", {}))
        self.first = {k: Counter(saved.get(k, {})) for k in
                      ("first_by_band", "first_by_route", "first_by_source")}

    def inherit(self, entry, band):
        from .qualification import BANDS
        prior = self.best.get(entry, "unknown")
        if prior == "unknown" or (band != "unknown" and BANDS.index(band) > BANDS.index(prior)):
            self.best[entry] = band

    def seed_archive(self, db, generation):
        # A retired legacy winner remains a first-ever solve.
        for entry, in db.execute("SELECT DISTINCT entry FROM discoveries WHERE generation<=?", (generation,)):
            self.best.setdefault(entry, "unknown")

    def record(self, entry, band, tags, source, *, retry=False, rebuilt=False):
        from .qualification import BANDS
        previous = self.best.get(entry)
        improved = previous in (None, "unknown") or BANDS.index(band) > BANDS.index(previous)
        if improved:
            self.best[entry] = band
        if retry:
            self.events["retries"] += 1
        if rebuilt:
            self.events["requalified"] += 1
        elif previous is not None:
            self.events["promotions" if improved and previous != "unknown" else "repeats"] += 1
        else:
            if not source:
                op = tags["operation"]
                if op in ("model", "independent"):
                    source = op
                elif op.startswith("transfer_"):
                    source = "archive_transfer"
                elif op != "unknown":
                    source = "edit"
            self.events["first_ids"] += 1
            self.first["first_by_band"][band] += 1
            self.first["first_by_route"][tags["route"]] += 1
            self.first["first_by_source"][source or "unknown"] += 1

    def summary(self):
        return {**{name: self.events[name] for name in
                   ("first_ids", "promotions", "repeats", "retries", "requalified", "conversions")},
                **{k: dict(v) for k, v in self.first.items()}}

    def snapshot(self):
        return dict(best=self.best.copy(), events=dict(self.events),
                    **{k: dict(v) for k, v in self.first.items()})
