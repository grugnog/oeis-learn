"""Coordinator-owned observations of candidate origins and verified outcomes."""

import hashlib
import json
import re
from bisect import bisect_left
from collections import Counter, defaultdict


OPERATIONS = ("model", "independent", "expression_mutation", "constant_refit",
              "transfer_refit", "transfer_mutation", "unknown", "stateful_mutation")
CROSS = "cross_target"
COUNTERS = ("submitted", "submitted_20", "scored_20", "hits_20")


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
        raise ValueError("experimental edit receipts require the producing revision")


class Attribution:
    """Visible proposal statistics. Membership events supply discovery credit."""

    def __init__(self, saved, generation):
        prior = saved.get("strategy_metrics", {})
        self.start = prior.get("start_generation", generation + 1)
        rows = prior.get("by_strategy", {})
        self.rows = {op: {name: rows.get(op, {}).get(name, 0) for name in COUNTERS} for op in OPERATIONS}
        self.milestones = {}

    def partial(self, entry, op, score, cursor, reason):
        history = self.milestones.get(entry, {})
        if reason and op not in history:
            # Buffered jobs hold the previous dictionary as an immutable snapshot.
            self.milestones[entry] = {**history, op: dict(cursor=cursor, exact=score["exact"],
                                      visible=len(score["match_mask"]), milestone=reason)}

    def summary(self):
        return dict(start_generation=self.start, by_strategy={k: v.copy() for k, v in self.rows.items()})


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

    def report(self):
        rows = [[interval, bucket, counts] for (interval, bucket), counts in self.counts.items()]
        self.counts.clear()
        report = dict(report=self.interval, limits_ms=self.limits_ms, rows=rows)
        self.interval += 1
        return report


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
