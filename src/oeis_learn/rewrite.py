"""Simplify a bound program, optionally compare both versions, then qualify the selection."""

import hashlib
import json

from . import _native, qualification
from ._native import rewrite_version as rule_version

TRIAL_VERSION = "typed-rewrite/v7"


def select_bound(structure, assignment, executable, guest, *, rules):
    """Normalize one frozen binding. The evaluator owns every comparison and check."""
    bound = json.loads(_native.frozen_package(structure, assignment))
    if (bound["wasm"], bound["literals"]) != (executable["wasm"], executable["literals"]):
        raise ValueError("incompatible original frozen executable")
    original = dict(structure=structure, assignment=assignment, executable=executable)
    enabled = list(rules)
    # Preserve the serialized selection header for idempotent redelivery of
    # current proposals. Only FullComparison receipts can certify agreement.
    coverage = dict(rate=0, mode="skipped", reasons=[], published=0, supplemental=0)
    lineage = dict(version=rule_version(enabled), rules=enabled, original=original, trace=[],
                   policy="frozen-comparison/v2", guest_sha256=hashlib.sha256(guest).hexdigest(),
                   coverage=coverage, retry=False)
    try:
        norm = json.loads(_native.normalize(structure, enabled, assignment))
        lineage.update({k: norm[k] for k in ("version", "rules", "trace", "slot_map")})
        if "declined" in norm:
            lineage["declined"] = norm["declined"]
        proposed = executable
        if (norm["structure"], norm["assignment"]) != (structure, assignment):
            proposed = json.loads(_native.frozen_package(norm["structure"], norm["assignment"]))
            proposed["rules"] = executable["rules"]
    except (ValueError, OverflowError) as exc:
        lineage.update(disposition="inconclusive", detail=f"rewrite preparation: {exc}", retry=True)
        return original, lineage
    candidate = dict(structure=norm["structure"], assignment=norm["assignment"], executable=proposed)
    lineage["proposed"] = candidate
    if executable == proposed:
        lineage["disposition"] = "identical"
        coverage.update(mode="identical", reasons=["identical_executable"])
    else:
        lineage["disposition"] = "unchecked"
        coverage["reasons"].append("disabled")
    return candidate, lineage


class FullComparison:
    """An independent, resumable audit of one bound rewrite on one source.

    The caller stores checkpoint() alongside its lease before acknowledging
    a slice. Neither an intermediate agreement nor a supplemental observation
    changes the selection or earns a recipient verdict.
    """

    def __init__(self, reader, group, proposal, entry, *, supplemental=(), checkpoint=None):
        from .tested import encode

        history = proposal["rewrite"]
        if (proposal not in group.proposals or history.get("selected") != group.binding
                or history.get("guest_sha256") != _native.GUEST_SHA256
                or history.get("proposed") != group.binding
                or history["version"] != rule_version(history["rules"])
                or not set(history["trace"]).issubset(history["rules"])):
            raise ValueError("incompatible comparison lineage")
        context = [FULL_COMPARISON, group.snapshot, group.policy, history["version"], history["rules"]]
        # Keep the exact input of an inherited comparison cursor. The
        # earlier policy already binds both programs and the execution rules.
        if history["version"] == TRIAL_VERSION:
            context.extend([history["trace"], history["preconditions"], history["slot_map"]])
        policy = encode(context).decode()
        prompt = group.index.prompt(entry)
        if not prompt:
            raise ValueError("unavailable comparison prompt")
        self._window = reader.comparison_window(
            entry, proposal["prompt"]["revision"], prompt,
            json.dumps(history["original"]), json.dumps(history["proposed"]),
            policy, list(supplemental), checkpoint)

    def advance(self, limit):
        return json.loads(self._window.advance(limit))

    def checkpoint(self):
        return self._window.checkpoint()

    def completed(self, checkpoint):
        return json.loads(self._window.completed(checkpoint))


FULL_COMPARISON = "full-comparison/v2"


def changed(proposal):
    history = proposal["rewrite"]
    return history["selected"] != history["original"]


def _receipt(group, proposal, entry, status, result, scope):
    from .tested import encode

    history = proposal["rewrite"]
    replay = {k: history[k] for k in ("original", "proposed", "trace", "version", "guest_sha256")}
    replay.update(policy=FULL_COMPARISON, snapshot=group.snapshot, evaluation_policy=group.policy)
    key = [FULL_COMPARISON, scope, proposal["id"], entry, group.policy,
           result.get("identity"), replay["version"], history["rules"]]
    if history["version"] == TRIAL_VERSION:
        replay.update(preconditions=history["preconditions"], slot_map=history["slot_map"])
        key.extend([history["trace"], replay["preconditions"], replay["slot_map"]])
    return dict(proposal=proposal["id"], entry=entry, status=status, evidence=result,
                replay=replay, rules=history["rules"], scope=scope,
                key=hashlib.sha256(encode(key)).hexdigest())


def visible_probes(group, delta, answers, full, *, gate=True):
    """Gate feedback immediately, counting only additional probes as supplemental."""
    demanded = {a["index"] for a in answers if a["outcome"] != "worker_failure"}
    extra = demanded.copy()
    if full:
        origins = {p["origin"].get("attempted_entry", p["prompt"]["entry"])
                   for p in group.proposals if changed(p)}
        common = origins if len(origins) == 1 else ()
        for entry in (*common, *delta["survivors"]):
            extra.difference_update(i for i, _ in group.index.prompt(entry) or ())
            if not extra:
                break

    def ordered(values):
        negatives = sorted((i for i in values if i.startswith("-")),
                           key=lambda i: (len(i), i), reverse=True)
        positives = sorted((i for i in values if not i.startswith("-")), key=qualification.integer_key)
        return negatives + positives

    # Maintenance has no feedback path. For training a later full window
    # cannot guard a mutation which might already be scheduled.
    indices = ordered(extra) + (ordered(demanded - extra) if gate else [])
    if indices:
        return dict(indices=indices, offset=0, supplemental=len(extra), effects={}, early={}, full=full)


DUAL_LIMITS = {"dual_fuel", "dual_memory", "mixed_limits"}
RECOVERIES = {"fuel_resolved", "memory_resolved"}


def effect_disposition(kind):
    if kind in DUAL_LIMITS or kind == "worker_failure":
        return "inconclusive"
    return "improvement" if kind in RECOVERIES else "rejected"


def advance_probes(group, pending, limit):
    """Share the extra calls by original, including on a resumed lease."""
    originals = {}
    for proposal in group.proposals:
        if changed(proposal):
            history = proposal["rewrite"]
            originals.setdefault(history["preconditions"]["original"], []).append(proposal)
    indices, start = pending["indices"], pending["offset"]
    split = pending["supplemental"]
    keys = tuple(originals)
    stop = min(start + limit, len(keys) * len(indices))
    offset = start
    while offset < stop:
        number, first = divmod(offset, len(indices))
        key = keys[number]
        original = originals[key][0]["rewrite"]["original"]
        early = first >= split
        end = min(first + stop - offset, len(indices) if early else split)
        chunk = indices[first:end]
        result = json.loads(group.work.visible_effects(json.dumps(original), chunk, first - split if early else first))
        if result:
            totals = pending["early" if early else "effects"].setdefault(key, {})
            for kind, effect in result.items():
                if kind in totals:
                    totals[kind]["count"] += effect["count"]
                else:
                    totals[kind] = effect
        offset += len(chunk)
    pending["offset"] = stop
    if stop < len(originals) * len(indices):
        return None, stop - start
    pending["witnesses"] = _probe_rows(originals, pending["early"], indices[split:], group, early=True)
    return _probe_rows(originals, pending["effects"], indices[:split], group), stop - start


def _probe_rows(originals, observations, indices, group, *, early=False):
    rows = []
    if not indices:
        return rows
    for key in originals:
        effects = observations.get(key, {})
        if early and not effects:
            continue
        first = {}
        for kind, item in effects.items():
            mode = effect_disposition(kind)
            if mode not in first or first[mode]["ordinal"] > item["first"]["ordinal"]:
                first[mode] = item["first"]
        result = dict(complete=True, effects=effects, published=0, supplemental=len(indices),
                      identity=hashlib.sha256(json.dumps(indices).encode()).hexdigest(),
                      first_difference=first.get("rejected"), first_inconclusive=first.get("inconclusive"),
                      first_recovery=first.get("improvement"),
                      disposition=next((k for k in ("rejected", "inconclusive", "improvement") if k in first),
                                       "agreement"))
        for proposal in originals[key]:
            rows.append(_receipt(group, proposal, proposal["prompt"]["entry"], "fresh", result, "visible"))
    return rows


def _comparison_pairs(group, delta, cursor):
    """Seek to the next pair directly. Sorted hits need no per-yield union."""
    from bisect import bisect_left

    hits = delta["survivors"]
    start, offset = cursor
    for number in range(start, len(group.proposals)):
        proposal = group.proposals[number]
        if not changed(proposal):
            continue
        origin = proposal["origin"].get("attempted_entry", proposal["prompt"]["entry"])
        include = not delta.get("origins_compared")
        pos = bisect_left(hits, origin) if include else 0
        extra = include and (pos == len(hits) or hits[pos] != origin)
        for i in range(offset if number == start else 0, len(hits) + extra):
            entry = origin if extra and i == pos else hits[i - int(extra and i > pos)]
            yield [number, i], proposal, entry


def _comparison_seal(group, delta, state):
    from .tested import encode

    # Proposal IDs bind immutable origins through the parent lease. Include
    # complete pair identities here as a second check on an imported cursor.
    inputs = [FULL_COMPARISON, _native.identity_digest(group.identity),
              [(p["id"], p["origin"].get("attempted_entry", p["prompt"]["entry"]),
                p["rewrite"]["preconditions"]["original"])
               for p in group.proposals], delta.get("window", delta["survivors"]),
              delta.get("origins_compared", False)]
    trials = [(p["id"], p["origin"], history["version"], history["trace"], history["preconditions"],
               history.get("slot_map")) for p in group.proposals
              if (history := p["rewrite"])["version"] == TRIAL_VERSION]
    if trials:
        inputs.append(trials)
    return hashlib.sha256(encode([inputs, state])).hexdigest()


def _compare_slice(reader, group, proposal, entry, saved, allowance, cache):
    """Only reuse fully settled records under the freshly authenticated context."""
    pair = FullComparison(reader, group, proposal, entry, checkpoint=saved)
    # Construction authenticated a supplied cursor. Reuse it without
    # serializing and sealing the same progress again for every slice.
    prior = json.loads(saved if saved is not None else pair.checkpoint())[1]
    history = proposal["rewrite"]
    key = [prior["identity"], prior["source"], group.snapshot, group.policy,
           history["version"], history["rules"], history["guest_sha256"],
           history["original"], history["proposed"], group.index.prompt(entry),
           history["trace"], history["preconditions"], history.get("slot_map")]
    if cache is not None and saved is None:
        hit = cache.get(FULL_COMPARISON, key)
        if hit is not None:
            try:
                record = pair.completed(hit)
                if record is not None:
                    return record, "reused", 0, None
            except (ValueError, KeyError, IndexError, TypeError):
                pass
            cache.reject(FULL_COMPARISON, key, hit)
    result = pair.advance(allowance)
    advanced = result["published"] + result["supplemental"] - prior["published"] - prior["supplemental"]
    if not result["complete"]:
        if "worker_failure" in result.get("effects", {}):
            return result, "unavailable", advanced, None
        return result, "pending", advanced, pair.checkpoint()
    limited = not result["source"]["verified_end"] and not result["first_inconclusive"]
    if cache is not None and (result["disposition"] != "inconclusive" or limited):
        cache.put(FULL_COMPARISON, key, pair.checkpoint())
    return result, "fresh", advanced, None


def advance_comparison(reader, group, delta, state, limit, *, cache=None):
    """Advance at most limit input pairs. Emit each finished pair once.

    Commit comparisons and checkpoint together. A rejected pair does not
    truncate the remaining comparison windows. The caller restores originals
    and restarts universal matching before publishing a failed selection.
    """
    if type(limit) is not int or limit < 1:
        raise ValueError("empty comparison allowance")
    cursor, accepted, pending = [0, 0], True, None
    if state is not None:
        state = dict(state)
        if state.pop("seal", None) != _comparison_seal(group, delta, state):
            raise ValueError("incompatible comparison checkpoint")
        cursor, accepted, pending = state["cursor"], state["accepted"], state["pending"]
    rows, positions, reused = [], 0, 0
    checkpoint = None
    for cursor, proposal, entry in _comparison_pairs(group, delta, cursor):
        if positions >= limit or len(rows) >= limit:
            checkpoint = dict(cursor=cursor, accepted=accepted, pending=pending)
            break
        try:
            result, status, count, continuation = _compare_slice(
                reader, group, proposal, entry, pending, limit - positions, cache)
        except (ValueError, OSError) as exc:
            # Unavailable or moving inputs can never certify a rewrite.
            if "checkpoint" in str(exc) or "lineage" in str(exc):
                raise
            status, count, continuation = "unavailable", 0, None
            # Keep replayable witnesses even if the source disappeared mid-slice.
            prior = json.loads(pending)[1] if pending else {}
            result = dict(prior, complete=False, disposition="inconclusive", detail=str(exc))
            for key in ("first_difference", "first_inconclusive", "first_recovery"):
                result.setdefault(key, None)
        positions += count
        if continuation is not None:
            # A partial agreement cannot select a rewrite. Only an actual
            # witness or a limited source makes fallback irreversible.
            if result["first_difference"] or result["first_inconclusive"] or not result["source"]["verified_end"]:
                accepted = False
            checkpoint = dict(cursor=cursor, accepted=accepted, pending=continuation)
            break
        accepted &= result["complete"] and result["disposition"] in ("agreement", "improvement")
        reused += status == "reused"
        rows.append(_receipt(group, proposal, entry, status, result, "published"))
        pending = None
    if checkpoint is not None:
        checkpoint["seal"] = _comparison_seal(group, delta, checkpoint)
    return dict(complete=checkpoint is None, accepted=checkpoint is None and accepted,
                checkpoint=checkpoint, comparisons=rows, positions=positions, reused=reused)
