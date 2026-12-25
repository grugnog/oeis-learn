"""Coordinator-owned observations of candidate origins and verified outcomes."""

import hashlib
import json
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from time import monotonic_ns

from . import DISCOVERY_ALLOCATIONS, OPTIONAL_AUDIT_CAPACITY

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


def proposal(run, cursor, prompt, origin, model_version, policy, rng_ref, solver, structure, assignment,
             *, fit_inputs=None):
    """A retry at one run position has one ID even if the result is redelivered."""
    from . import _native

    validate(origin)
    extra = {}
    if fit_inputs is not None:
        # Replaying a fit needs the actual input positions and operator, even
        # if an unrelated completion advances the search RNG in another order.
        from .tested import encode

        for subset in (fit_inputs["initial_subset"], fit_inputs["subset"]):
            if (not subset or subset != sorted(set(subset))
                    or any(type(i) is not int or not 0 <= i < len(prompt["terms"]) for i in subset)):
                raise ValueError("invalid fit subset")
        retry = fit_inputs["retry"]
        if (fit_inputs["subset"] != (retry["subset"] if retry else fit_inputs["initial_subset"])
                or bool(origin.get("retry")) != bool(retry)
                or fit_inputs["structure"] != structure and assignment is not None
                   and _native.tokens(fit_inputs["structure"]) != _native.tokens(structure)):
            raise ValueError("inconsistent fit inputs")
        data = encode([prompt, model_version, origin, solver, policy, fit_inputs])
        expected = "fit-inputs/v1/" + hashlib.sha256(data).hexdigest()
        if rng_ref is not None and rng_ref != expected:
            raise ValueError("incompatible fit input reference")
        rng_ref = expected
        extra["fit_inputs"] = fit_inputs
    if (not run or type(cursor) is not int or cursor < 0 or type(model_version) is not int
            or model_version < 0 or not policy or not rng_ref or not solver):
        raise ValueError("incomplete proposal identity")
    identity = _native.identity_bytes("proposal/v1", [run.encode(), str(cursor).encode()])
    # Detach provenance from mutable fit buffers before the next worker message.
    return json.loads(json.dumps(dict(id=_native.identity_digest(bytes(identity)),
                                      run=run, cursor=cursor, prompt=prompt, origin=origin,
                                      model_version=model_version, policy=policy, rng_ref=rng_ref,
                                      solver=solver, structure=structure, assignment=assignment, **extra),
                                 allow_nan=False))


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
    if "edits" in tags:
        from . import _native

        parent, edits = tags["edit_parent"], tags["edits"]
        if not ref or ref != reference(ref["entry"], parent["structure"], parent["assignment"]):
            raise ValueError("wrong edit parent")
        steps = [(edit["kind"], edit["seed"]) for edit in edits]
        if _native.edit_chain(parent["structure"], steps) != [edit["structure"] for edit in edits]:
            raise ValueError("changed edit ancestry")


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


class SolverProfile:
    """Follow a solver reply only as far as its direct and recipient audits.

    The report containing the reply owns the observations. No timing data
    travels with the job, archived program or checkpoint.
    """

    limits_ms = (1, 10, 50, 100, 250, 500, 1000, 2000, 3000, 5000, 10000, 30000)
    limits_ns = tuple(ms * 1_000_000 for ms in limits_ms)
    limit = 8192

    def __init__(self):
        self.interval = 0
        self.pending = {}
        self.matched = set()
        self.counts = defaultdict(Counter)

    def complete(self, cursor, elapsed, outcome):
        key = self.interval, bisect_left(self.limits_ns, elapsed)
        counts = self.counts[key]
        counts[outcome] += 1
        counts["service_ns"] += elapsed
        if outcome == "fitted":
            counts["fitted_ns"] += elapsed
            if len(self.pending) >= self.limit:
                self.retire(next(iter(self.pending)), censored=True)
            self.pending[cursor] = key

    def retire(self, cursor, *, censored=False):
        self.matched.discard(cursor)
        key = self.pending.pop(cursor, None)
        if key is not None and censored:
            self.counts[key]["censored"] += 1

    def current_visible(self, cursor):
        if cursor in self.pending and cursor not in self.matched:
            self.counts[self.pending[cursor]]["full_visible"] += 1
            self.matched.add(cursor)

    def evaluation(self, db, proposals, reply, receipts):
        """Count each settled recipient for its solver fit across slice boundaries."""
        for proposal in proposals:
            cursor = proposal["cursor"]
            if proposal["solver"] != "solver" or cursor not in self.pending:
                continue
            entry = proposal["prompt"]["entry"]
            origins = (reply.get("correction") or {}).get("origins", {})
            if entry in origins and all(origins[entry]["match_mask"]):
                self.current_visible(cursor)
            counts = self.counts[self.pending[cursor]]
            for recipient, verdict in receipts.items():
                direct = recipient == entry
                if direct:
                    self.current_visible(cursor)
                stage = "admit" if direct else "cross_admit"
                counts[stage + ".published"] += 1
                if db.execute("SELECT 1 FROM current_support WHERE verdict=?", (verdict,)).fetchone():
                    counts[stage + ".eligible"] += 1
                    first = db.execute("""SELECT 1 FROM membership_events WHERE verdict=?
                        AND proposal=? AND kind='first_current'""", (verdict, proposal["id"])).fetchone()
                    counts[stage + ".first"] += int(bool(first))
            if reply.get("status") in ("finished", "parked"):
                self.retire(cursor, censored=reply["status"] == "parked")

    def recipient(self, producer, recipient):
        if producer in self.pending:
            self.pending[recipient] = self.pending[producer]

    def visible(self, cursor, full):
        if full and cursor in self.pending:
            self.counts[self.pending[cursor]]["full_visible"] += 1
        else:
            self.pending.pop(cursor, None)

    def published(self, cursor, stage, eligible, first):
        key = self.pending.pop(cursor, None)
        if key is not None:
            counts = self.counts[key]
            counts[stage + ".published"] += 1
            if eligible:
                counts[stage + ".eligible"] += 1
                if first:
                    counts[stage + ".first"] += 1

    def report(self):
        rows = [[interval, bucket, counts] for (interval, bucket), counts in self.counts.items()]
        self.counts.clear()
        report = dict(report=self.interval, limits_ms=self.limits_ms, rows=rows)
        self.interval += 1
        return report


class QualificationProfile:
    """Observe the actual owner of sampled training rows without inspecting stored evidence."""

    def __init__(self, counters):
        self.counters = counters
        self.installed = {}
        self.draws = {"admit": Counter(), "cross_admit": Counter()}
        self.interval = 0
        self.pending = 0
        self.saturated = {}
        self.last_report = None

    def publication(self, tags, old, current, first_for_entry, known):
        stage = "cross_admit" if tags["route"] == CROSS else "admit"
        if current is None:
            self.counters[stage + ".ineligible"] += 1
            return
        self.counters[stage + ".eligible"] += 1
        # A changed representative can install a new row equal in value to
        # the old one. An unchanged publication never takes sampling credit.
        if old is current:
            outcome = "unchanged"
        else:
            if old is not None:
                self.installed.pop(id(old), None)
                outcome = "replacement"
            elif first_for_entry:
                outcome = "reactivated" if known else "first"
            else:
                outcome = "alternative"
            self.installed[id(current)] = (stage, self.interval)
        self.counters[stage + "." + outcome] += 1

    def observe(self, examples):
        for entry, row in examples:
            owner = self.installed.get(id(row))
            if owner is not None:
                stage, interval = owner
                self.draws[stage][interval] += 1
            yield entry, row

    def capacity(self, delta, reserved):
        self.pending += delta
        general_limit = OPTIONAL_AUDIT_CAPACITY - DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]
        now = monotonic_ns()
        for key, full in (("recipient.capacity_full_ns", self.pending >= OPTIONAL_AUDIT_CAPACITY),
                          ("recipient.general_full_ns", self.pending - reserved >= general_limit)):
            if full:
                self.saturated.setdefault(key, now)
            elif key in self.saturated:
                self.counters[key] += now - self.saturated.pop(key)

    def report(self):
        now = monotonic_ns()
        if self.last_report is not None:
            self.counters["recipient.capacity_sample_ns"] += now - self.last_report
        self.last_report = now
        for key, start in self.saturated.items():
            self.counters[key] += now - start
            self.saturated[key] = now
        # The controller selects its warm-up boundary after seeing reports.
        # Only export counts by installation interval, never row identities.
        result = dict(report=self.interval, **self.draws)
        self.interval += 1
        self.draws = {stage: Counter() for stage in self.draws}
        return result


class DiscoveryEvents:
    """First-ever IDs are independent of the current set of eligible bindings."""

    def __init__(self, saved=None):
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

    def record(self, entry, band, tags, source, *, retry=False):
        from .qualification import BANDS
        previous = self.best.get(entry)
        improved = previous in (None, "unknown") or BANDS.index(band) > BANDS.index(previous)
        if improved:
            self.best[entry] = band
        if retry:
            self.events["retries"] += 1
        if previous is not None:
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


def admission_events(*, historical, admitted, active, improved):
    """Several facts may coincide, but only the first admission earns first credit."""
    if not historical:
        yield "first_historical"
    if not admitted:
        yield "first_current"
    elif not active:
        yield "restoration"
    elif improved:
        yield "improvement"
    else:
        yield "alternative"


def recipient_route(proposal, entry):
    attempted = proposal["origin"].get("attempted_entry", proposal["prompt"]["entry"])
    return proposal["origin"]["route"] if attempted == entry else CROSS


def related_origin(row, target, generation, parent, milestones):
    tags = origin("transfer_refit", milestones.get(target), parent)
    tags["retrieval"] = dict(source=row["entry"], target=target, binding=row["binding"],
                             version=row["model_version"], generation=generation, rank=row["rank"],
                             scores=row["scores"], channels=row["signals"], selection=row["selection"])
    return tags


class CurrentDiscovery:
    """Read each immutable admission once and attribute only its first receipt."""

    def __init__(self, db):
        self.db = db
        self.cursor = 0
        self.events = Counter()
        self.membership = Counter()
        self.breakdown = {k: Counter() for k in ("by_route", "by_strategy", "indirect", "earlier", "by_band", "full_by_source")}

    def report(self):
        from .qualification import current_band

        for rowid, entry, kind, solver, origin_entry, encoded, length in self.db.execute("""
                SELECT m.rowid, v.entry, m.kind, p.solver, p.entry,
                       CASE WHEN m.kind='first_current' THEN p.tags END,
                       CASE WHEN m.kind='first_current' THEN json_extract(v.result,'$.matched') END
                FROM membership_events m JOIN recipient_verdicts v ON m.verdict=v.id
                JOIN origin_summary p ON m.proposal=p.proposal
                WHERE m.rowid>? ORDER BY m.rowid""", (self.cursor,)):
            self.cursor = rowid
            self.membership[kind] += 1
            if solver in ("reattest", "review") and kind in ("first_current", "first_historical"):
                self.events["inherited" if solver == "reattest" else "catch_up"] += kind == "first_current"
                continue
            self.events[kind] += 1
            if kind != "first_current":
                continue
            tags = json.loads(encoded)
            if length >= 100:
                op = tags["operation"]
                source = (op if op in ("model", "independent") else "archive_transfer"
                          if op.startswith("transfer_") else "unattributed" if op == "unknown" else "edit")
                self.breakdown["full_by_source"][source] += 1
            self.breakdown["by_band"][current_band(length)] += 1
            self.breakdown["by_route"][tags["route"] if origin_entry == entry else CROSS] += 1
            self.breakdown["by_strategy"][tags["operation"]] += 1
            self.breakdown["indirect"].update(set(tags["parents"]))
            self.breakdown["earlier"].update(set(tags.get("earlier") or ()))
            self.events["retried"] += bool(tags.get("retry"))
            self.events["coordinated"] += bool(tags.get("edits"))
        counts = {k: self.events[k] for k in (
            "first_historical", "first_current", "retried", "restoration", "withdrawal",
            "improvement", "alternative", "repeat", "inherited", "catch_up", "coordinated")}
        counts.update(self.db.execute("SELECT key,n FROM qualification_changes"))
        counts.update({k: dict(v) for k, v in self.breakdown.items()})
        counts["structures"], counts["repeat"] = self.db.execute("SELECT shapes,repeats FROM discovery_totals").fetchone()
        self.membership["repeat"] = counts["repeat"]
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='evaluation_counts'").fetchone():
            counts["behaviors"], = self.db.execute(
                "SELECT coalesce(max(n),0) FROM evaluation_counts WHERE key='behaviors'").fetchone()
        return counts
