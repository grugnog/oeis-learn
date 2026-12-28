"""Native visible edit parents and ordered visible-parents/v1 checkpoints."""

import json
import math
from itertools import batched

from . import _native, training_snapshot

_encode = json.JSONEncoder(separators=(",", ":"), allow_nan=False).encode


def perfect_score(length):
    return dict(exact=length, match_mask=[True] * length, errors=[0.0] * length,
                mean_error=0.0, error_ratio=["0", "1"])


def _read_refit(binding, proposal, original):
    """Recover an earlier selection without inventing a rule version or slot map."""
    history = proposal["rewrite"]
    # Before precondition receipts the original assignment was the only
    # recorded premise. The fitter must re-establish the rest on a refit.
    return dict(proposal=proposal["id"], structure=original["structure"],
                selected={k: binding[k] for k in ("structure", "assignment")},
                slot_map=history.get("slot_map"),
                preconditions=history.get("preconditions") or dict(assignment=original["assignment"]),
                trace=history.get("trace", []), version=history.get("version"))


def with_lineage(binding, proposal):
    """Keep the pre-rewrite request for a refit, without copying its WASM."""
    original = proposal["rewrite"].get("original")
    if not original or (original["structure"], original["assignment"]) == (
            binding["structure"], binding["assignment"]):
        return binding
    return dict(binding, refit=_read_refit(binding, proposal, original))


def selection_history(raw, proposal, reader, *, binding=None, donor=False):
    history = json.loads(raw)
    if history and "evidence_ordinal" in history:
        if donor and history.get("trace") == [] and history.get("refit") is False:
            return None
        if reader is None:
            raise ValueError("missing installed selection reader")
        if binding is not None and reader.layout in ("sqlite", "parquet"):
            return reader.selection(history["evidence_ordinal"], proposal, binding)
        record, = reader.page([history["evidence_ordinal"]])
        if not record[3] or record[3][1] != proposal:
            raise ValueError("wrong installed selection identity")
        return record[1]["history"]
    return history


def live_donor_parent(view, db, entry, structure, reader=None):
    """Read the surviving origin without exposing held-out outcomes to edits."""
    from .attribution import recipient_route

    binding, proposal = view.donor(entry, structure)
    proposal["origin"]["route"] = recipient_route(proposal, entry)
    return donor_parent(dict(entry=entry, binding=binding, supporting_proposal=proposal), db, reader)


def donor_parent(row, db, reader=None):
    """Use the actual support even if another run was linked earlier in sort order."""
    from .attribution import reference

    proposal = row["supporting_proposal"]
    if proposal["solver"] in ("reattest", "review"):
        prior = db.execute("SELECT history FROM selection_history WHERE proposal=?",
                           (proposal["id"],)).fetchone()
        if prior and prior[0]:
            history = selection_history(prior[0], proposal["id"], reader, binding=row["binding"],
                                        donor=proposal["solver"] == "reattest")
            proposal = dict(proposal, rewrite=history or proposal["rewrite"])
    selected = with_lineage(row["binding"], proposal)
    return dict(origin=proposal["origin"], proposal=proposal["id"],
                reference=reference(row["entry"], selected["structure"], selected["assignment"]),
                refit=selected.get("refit"))


def refit_request(parent, structure, tags):
    """Mutations are new structures. Only a refit reopens the parent request."""
    if "proposal" in parent:
        tags["parent_proposal"] = parent["proposal"]
    if refit := parent.get("refit"):
        tags["refit"] = refit
        return refit["structure"]
    return structure


def validate_refit(origin, structure):
    from .attribution import reference

    refit = origin.get("refit")
    if not refit:
        return
    selected = refit["selected"]
    parent = origin["parent"]
    slots = refit["slot_map"]
    assignment = refit["preconditions"]["assignment"]
    if (origin["operation"] not in ("constant_refit", "transfer_refit")
            or structure != refit["structure"] or not parent
            or parent != reference(parent["entry"], selected["structure"], selected["assignment"])
            or slots is not None and (
                any(type(i) is not int or not 0 <= i < len(assignment) for i in slots)
                or [assignment[i] for i in slots] != selected["assignment"])):
        raise ValueError("incompatible refit lineage")
    _native.validate_assignment(structure, assignment)


def remember(pools, entry, fit, score, tags, previous_best=0, encoder=None):
    """Keep complementary positions even when this is a weaker overall parent."""
    pool = pools.get(entry)
    if pool is None:
        pools[entry] = pool = Parents()
    elif pool.perfect and score["exact"] < len(score["match_mask"]):
        return None
    parent = dict(structure=fit["structure"], assignment=fit["assignment"], score=score,
                  origin={key: tags[key] for key in ("operation", "route", "parents")})
    if "refit" in fit:
        parent["refit"] = fit["refit"]
    return pool.add(parent, previous_best, encoder)


def perfect_encoder():
    """One probe fixes structure, binding and origin. Only the visible length
    can differ across its perfect scores. Never retain this encoding across
    probes or place it in a worker message or checkpoint.
    """
    records = {}

    def encode(p):
        length = p["score"]["exact"]
        if length not in records:
            records[length] = _encode(p)
        return records[length]

    return encode


class Parents(_native.ParentPool):
    """Rust owns the winners and ordered witnesses. Edits decode one record."""

    __slots__ = ()

    @classmethod
    def from_checkpoint(cls, length, candidates, positions, ties):
        # Check original Python types before conversion to unsigned indices.
        if (any(type(pos) is not int or pos < 0 or type(ref) is not int or ref < 0
                for pos, ref in positions)
                or any(type(ref) is not int or ref < 0 for ref in ties)):
            raise ValueError("incompatible visible parent references")
        for candidate in candidates:
            _native.validate_assignment(candidate["structure"], candidate["assignment"])
            score = candidate["score"]
            mask, errors = score["match_mask"], score["errors"]
            if (
                not length or len(mask) != length or len(errors) != length
                or type(score["exact"]) is not int or score["exact"] != sum(mask)
                or any(type(m) is not bool for m in mask)
                or any(not 0 <= e <= 1 or (m and e != 0) for m, e in zip(mask, errors))
                or not math.isclose(score["mean_error"], sum(errors) / length, rel_tol=1e-12)
            ):
                raise ValueError("incompatible parent score")
        pool = cls()
        # Use the same exact error comparison for restored and newly ranked parents.
        pool.restore(candidates, [tuple(pair) for pair in positions], ties, _encode)
        return pool

    def add(self, candidate, previous_best=0, encoder=None):
        return self.update(candidate, previous_best, encoder or _encode)

    def choose(self, rng):
        return json.loads(rng.choice(self.choice_records()))


def capture(pools, timing):
    with timing.span("pack_parents"):
        rows = (p.row(entry) for entry, p in pools.items())
        blocks = [training_snapshot.compress(("[" + ",".join(batch) + "]").encode())
                  for batch in batched(rows, training_snapshot.BLOCK_SIZE)]
    if timing.enabled:
        timing.counters["parent_entries"] += len(pools)
        timing.counters["parent_block_bytes"] += sum(map(len, blocks))
    return {"parent_format": training_snapshot.PARENT_FORMAT, "parent_blocks": blocks}


def batches(search, timing):
    if search.get("parent_format") != training_snapshot.PARENT_FORMAT or "parents" in search or "tied_parents" in search:
        raise ValueError("incompatible visible parent encoding")
    if timing.enabled:
        timing.counters.setdefault("recovery_parent_entries", 0)
        timing.counters.setdefault("recovery_parent_block_bytes", 0)
    for block in search["parent_blocks"]:
        with timing.span("unpack_parents"):
            batch = {}
            for entry, candidates, positions, ties in training_snapshot.unpack([block]):
                if entry in batch:
                    raise ValueError("incompatible visible parent references")
                batch[entry] = candidates, positions, ties
        if timing.enabled:
            timing.counters["recovery_parent_entries"] += len(batch)
            timing.counters["recovery_parent_block_bytes"] += len(block)
        yield batch
