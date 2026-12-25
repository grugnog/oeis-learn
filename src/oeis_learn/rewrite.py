"""Simplify a bound program, optionally compare both versions, then qualify the selection."""

import hashlib
import json

from . import _native, qualification
from .qualification import POLICY

COMPARISON_POLICY = "frozen-comparison/v2"


def rule_version(rules):
    if any(rule not in _native.REWRITE_RULES for rule in rules):
        if not set(rules).issubset(_native.DISCOVERY_REWRITE_RULES):
            raise ValueError("unknown rewrite rule in " + repr(rules))
        return _native.DISCOVERY_REWRITE_VERSION
    if any(rule in _native.STRUCTURAL_REWRITE_RULES for rule in rules):
        return _native.STRUCTURAL_REWRITE_VERSION
    return _native.REWRITE_VERSION


def comparison_key(reader, entry, revision, lineage):
    inputs = json.loads(reader.comparison_inputs(entry, revision))
    indices = inputs.pop("indices")
    lineage["inputs"] = inputs
    if not indices or inputs["published"] + inputs["supplemental"] != len(indices):
        raise ValueError("missing or inconsistent comparison inputs")
    left, right = lineage["original"], lineage["proposed"]
    key = [COMPARISON_POLICY, lineage["version"], lineage["rules"], left, right,
           lineage["guest_sha256"], inputs, indices]
    return key, indices


def valid_comparison(result, indices):
    """Check internal consistency before an exact hit can settle a decision."""
    try:
        disposition, stop = result["disposition"], result["stop_reason"]
        count = result["executed"]
        first = result["first_difference"]
        counts = [result[k] for k in ("numeric", "equal_errors", "improvements")]
        if (type(count) is not int or not 0 < count <= len(indices)
                or any(type(n) is not int or n < 0 for n in counts)
                or count != sum(counts) + int(first is not None)
                or len(result["recoveries"]) != result["improvements"]):
            return False
        if result["recoveries"]:
            positions = iter(indices[:sum(counts)])
            for recovery in result["recoveries"]:
                if recovery["outcome"] != "value" or recovery["index"] not in positions:
                    return False
                qualification.integer_key(recovery["value"])
        if first is None:
            expected = "improvement" if result["improvements"] else "agreement"
            return stop == "complete" and count == len(indices) and disposition == expected
        if [side["index"] for side in first] != [indices[count - 1]] * 2:
            return False
        a, b = [side["outcome"] for side in first]
        limits = {"fuel_exhausted", "memory_exhausted"}
        if "worker_failure" in (a, b):
            return (stop, disposition) == ("worker_failure", "inconclusive")
        if a in limits and b in limits:
            return (stop, disposition) == ("dual_exhaustion", "inconclusive")
        if not {a, b} <= limits | {"value", "invalid_operation"}:
            return False
        if a == b and (a == "invalid_operation" or first[0]["value"] == first[1]["value"]):
            return False
        return (stop, disposition) == ("difference", "rejected") and not (a in limits and b == "value")
    except (TypeError, ValueError, KeyError, IndexError):
        return False


def compare_bound(reader, entry, revision, lineage, guest, cache, compare_pair):
    """Reuse only an exact, settled comparison. Coverage is per attempt."""
    key, indices = comparison_key(reader, entry, revision, lineage)
    inputs = lineage["inputs"]
    left, right = lineage["original"], lineage["proposed"]
    comparison = cache.get("comparison", key) if cache else None
    reused = (comparison is not None and valid_comparison(comparison, indices)
              and comparison["stop_reason"] != "worker_failure")
    if comparison is not None and not reused:
        cache.reject("comparison", key, comparison)
    if not reused:
        comparison = json.loads(compare_pair(
            json.dumps(left["executable"]), json.dumps(right["executable"]), guest, indices
        ))
        if not valid_comparison(comparison, indices):
            raise ValueError("inconsistent comparison evidence")
    disposition = comparison["disposition"]
    count = comparison["executed"]
    stop = comparison["stop_reason"]
    published = min(count, inputs["published"])
    lineage["comparison"] = comparison
    lineage["coverage"].update(mode="reused" if reused else "fresh",
                               published=published, supplemental=count - published)
    if cache:
        if reused:
            cache.stats["comparison.avoided_calls"] += 2 * count
        elif stop != "worker_failure":
            cache.put("comparison", key, comparison)
    return disposition


def select_bound(
    prompt, structure, assignment, executable, guest, *, reader=None, rules=None,
    selected=None, cache=None, interrupted=None, validated_ground=None,
    compare=False, compare_pair=None, detail=None,
):
    """Choose once for a bound original. Ordinary selection needs no verifier."""
    if compare and reader is None:
        raise ValueError("comparison requires an authorized source")
    entry, revision = prompt["entry"], prompt["revision"]
    if validated_ground is None:
        bound = json.loads(_native.frozen_package(structure, assignment))
        if (bound["wasm"], bound["literals"]) != (executable["wasm"], executable["literals"]):
            raise ValueError("incompatible original frozen executable")
        validated_ground = _native.validate_assignment(structure, assignment)
    original = dict(structure=structure, assignment=assignment, executable=executable)
    enabled = list(_native.REWRITE_RULES if rules is None else rules)
    lineage = dict(version=rule_version(enabled), rules=enabled,
                   original=original, trace=[], policy=COMPARISON_POLICY)
    if detail:
        detail.finish("prepare")
    candidate = original
    proposed = executable
    if interrupted is None:
        try:
            norm = json.loads(_native.normalize(structure, enabled, assignment))
            lineage.update({k: norm[k] for k in ("version", "rules", "trace", "slot_map")})
            if "declined" in norm:
                lineage["declined"] = norm["declined"]
            if (norm["structure"], norm["assignment"]) != (structure, assignment):
                proposed = json.loads(_native.frozen_package(norm["structure"], norm["assignment"]))
                proposed["rules"] = executable["rules"]
            candidate = dict(structure=norm["structure"], assignment=norm["assignment"], executable=proposed)
            lineage["proposed"] = candidate
        except (ValueError, OverflowError) as exc:
            interrupted = dict(lineage, detail=f"rewrite preparation: {exc}")
    guest_id = hashlib.sha256(guest).hexdigest()
    coverage = dict(rate=100 if compare else 0, mode="skipped", reasons=[], published=0, supplemental=0)
    lineage.update(guest_sha256=guest_id, coverage=coverage, retry=False)
    source = reader.reuse_identity(entry, revision) if reader is not None else None
    comparing = compare and executable != proposed and interrupted is None
    if detail:
        detail.finish("simplification")
    if interrupted is not None:
        # A worker may have already emitted the prepared pair. Preserve that
        # evidence, including the rule version used before the interruption.
        lineage.update(interrupted)
        lineage["retry"] = True
        disposition = "inconclusive"
    elif executable == proposed:
        disposition = "identical"
        coverage.update(mode="identical", reasons=["identical_executable"])
    elif not compare:
        # Only equivalence is unchecked. The selected program still needs its own qualification.
        disposition = "unchecked"
        coverage["reasons"].append("disabled")
    else:
        reasons = ["untrusted"]
        if assignment:
            reasons.append("binding")
        if set(lineage["trace"]) & {"commute", "compact"}:
            reasons.append("resource_regression")
        coverage.update(mode="fresh", reasons=reasons)
        if selected:
            selected(dict(
                comparing=True, fit=dict(structure=structure, assignment=assignment),
                executable=executable,
                rewrite=dict(lineage, disposition="inconclusive", retry=True,
                             detail="comparison worker interrupted"),
            ))
        try:
            disposition = compare_bound(reader, entry, revision, lineage, guest, cache,
                                        compare_pair or _native.compare_frozen)
            lineage["retry"] = lineage.get("comparison", {}).get("stop_reason") == "worker_failure"
            current = reader.reuse_identity(entry, revision)
            if current != source:
                raise ValueError("catalog changed during comparison")
        except (ValueError, OSError) as exc:
            disposition = "inconclusive"
            lineage.update(detail=str(exc), retry=True)
        if cache and lineage["retry"]:
            cache.stats["comparison.transient"] += 1
    if detail:
        if comparing:
            detail.finish("comparison")
        mode = lineage["coverage"]["mode"] if comparing else "skipped"
        detail.totals[detail.prefix + "comparison." + mode] += 1
    chosen = candidate if disposition in ("agreement", "improvement", "identical", "unchecked") else original
    lineage["disposition"] = disposition
    if selected and (comparing or chosen != original):
        selected(
            dict(
                fit=dict(structure=chosen["structure"], assignment=chosen["assignment"]),
                executable=chosen["executable"],
                rewrite=lineage,
            )
        )
    return chosen, lineage, validated_ground, source


def review(
    reader,
    prompt,
    structure,
    assignment,
    executable,
    guest,
    *,
    rules=None,
    report=None,
    selected=None,
    cache=None,
    interrupted=None,
    validated_ground=None,
    compare=False,
    compare_pair=None,
    detail=None,
):
    chosen, lineage, validated_ground, source = select_bound(
        prompt, structure, assignment, executable, guest, reader=reader, rules=rules,
        selected=selected, cache=cache, interrupted=interrupted, validated_ground=validated_ground,
        compare=compare, compare_pair=compare_pair, detail=detail,
    )
    entry, revision = prompt["entry"], prompt["revision"]
    guest_id = lineage["guest_sha256"]
    result, key, next_index = qualification.check_selected(
        reader, prompt, chosen["executable"], guest, guest_id, POLICY, report, cache, source
    )
    if detail:
        detail.finish("qualification")
    observations = json.loads(_native.threshold_observations(validated_ground, prompt["terms"]))
    if observations:
        digest = hashlib.sha256((json.dumps(prompt, separators=(",", ":")) + "\n").encode()).hexdigest()
        for observation in observations:
            observation["visible_prompt_sha256"] = digest
    evidence = dict(
        **chosen,
        dependency=source,
        entry=entry,
        revision=revision,
        rewrite=lineage,
        prompt=prompt["terms"],
        target=json.loads(_native.tokens(chosen["structure"])),
        qualification=result,
        kind=result["band"],
        reserved_count=result["held_out"],
        checked_indices=result["checked_indices"],
        threshold_observations=observations,
    )
    if qualification.full_match(result) and result["matched"] < qualification.TERM_CAP:
        extension_key = ["oeis-next-index/v2", next_index, *key] if key else None
        extension = cache.get("extension", extension_key) if key else None
        if extension is not None:
            try:
                value = extension["prediction"]
                if value is not None:
                    # check_selected issues a key only after validating this same index list.
                    qualification.validate(dict(result, possible_extension=value),
                                           entry, revision, prompt["terms"], indices_validated=True)
                    if value["index"] != next_index:
                        extension = None
                if source != reader.reuse_identity(entry, revision):
                    extension = None
            except (ValueError, TypeError, KeyError):
                extension = None
        if extension is None:
            if selected:
                selected(dict(completed_audit=evidence))
            try:
                value = qualification.probe_extension(reader, result, json.dumps(chosen["executable"]), guest)
            except ValueError:
                # A transient probe failure leaves the published audit intact and retryable.
                if cache:
                    cache.stats["extension.transient"] += 1
            else:
                extension = {"prediction": value}
                if key and source == reader.reuse_identity(entry, revision):
                    cache.put("extension", extension_key, extension)
            # Recheck after the probe and any write. Hits were checked at lookup.
            if source != reader.reuse_identity(entry, revision):
                evidence["qualification"] = qualification.moving_source(result)
                return evidence
        if extension is not None and extension["prediction"] is not None:
            return dict(evidence, qualification=dict(result, possible_extension=extension["prediction"]))
    return evidence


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
                or history.get("guest_sha256") != hashlib.sha256(_native.guest_bytes()).hexdigest()
                or not history.get("proposed")):
            raise ValueError("incompatible comparison lineage")
        policy = encode([FULL_COMPARISON, group.snapshot, group.policy,
                         history["version"], history["rules"]]).decode()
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
           history["original"], history["proposed"], group.index.prompt(entry)]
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
            if "checkpoint" in str(exc):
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
