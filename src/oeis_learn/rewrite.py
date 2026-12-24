"""Simplify a bound program, optionally compare both versions, then qualify the selection."""

import hashlib
import json

from . import _native, qualification
from .qualification import POLICY

COMPARISON_POLICY = "frozen-comparison/v2"


def rule_version(rules):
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
    if any(rule not in _native.REWRITE_RULES for rule in lineage["rules"]):
        raise ValueError("unknown rewrite rule in " + repr(rules))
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
        policy = encode(["full-comparison/v1", group.snapshot, group.policy,
                         history["version"], history["rules"]]).decode()
        self._window = reader.comparison_window(
            entry, proposal["prompt"]["revision"], group.index.prompt(entry),
            json.dumps(history["original"]), json.dumps(history["proposed"]),
            policy, list(supplemental), checkpoint)

    def advance(self, limit):
        return json.loads(self._window.advance(limit))

    def checkpoint(self):
        return self._window.checkpoint()


FULL_COMPARISON = "full-comparison/v1"


def _comparison_pairs(group, delta):
    """A changed binding is responsible for its own prompt and every visible hit.

    Each proposal keeps a link even when two exact bound pairs share execution.
    Retain a compact ordinal in the lease instead of the cross product.
    """
    hits = set(delta["survivors"])
    for proposal in group.proposals:
        history = proposal["rewrite"]
        candidate = history.get("proposed")
        if candidate and candidate == group.binding and candidate != history["original"]:
            for entry in sorted(hits | {proposal["prompt"]["entry"]}):
                yield proposal, entry


def _comparison_seal(group, delta, state):
    from .tested import encode

    # Proposal IDs bind immutable origins through the parent lease. Include
    # complete pair identities here as a second check on an imported cursor.
    inputs = [FULL_COMPARISON, _native.identity_digest(group.identity),
              [(p["id"], p["prompt"]["entry"], p["rewrite"]["preconditions"]["original"])
               for p in group.proposals], delta["survivors"]]
    return hashlib.sha256(encode([inputs, state])).hexdigest()


def _compare_slice(reader, group, proposal, entry, saved, allowance, cache):
    """Only reuse fully settled records under the freshly authenticated context."""
    pair = FullComparison(reader, group, proposal, entry, checkpoint=saved)
    prior = json.loads(pair.checkpoint())[1]
    history = proposal["rewrite"]
    key = [prior["identity"], prior["source"], group.snapshot, group.policy,
           history["version"], history["rules"], history["guest_sha256"],
           history["original"], history["proposed"], group.index.prompt(entry)]
    if cache is not None and saved is None:
        hit = cache.get(FULL_COMPARISON, key)
        if hit is not None:
            try:
                restored = FullComparison(reader, group, proposal, entry, checkpoint=hit)
                record = restored.advance(1) if json.loads(hit)[1]["complete"] else None
                if record and record["complete"] and record["disposition"] != "inconclusive":
                    return record, "reused", 0, None
            except (ValueError, KeyError, IndexError, TypeError):
                pass
            cache.reject(FULL_COMPARISON, key, hit)
    result = pair.advance(allowance)
    advanced = result["published"] + result["supplemental"] - prior["published"] - prior["supplemental"]
    if not result["complete"]:
        return result, "pending", advanced, pair.checkpoint()
    if cache is not None and result["disposition"] != "inconclusive":
        cache.put(FULL_COMPARISON, key, pair.checkpoint())
    return result, "fresh", advanced, None


def advance_comparison(reader, group, delta, state, limit, *, cache=None):
    """Advance at most limit input pairs. Emit each finished pair once.

    Commit comparisons and checkpoint together. A rejected pair does not
    truncate the remaining comparison windows. The caller restores originals
    and restarts universal matching before publishing a failed selection.
    """
    from itertools import islice

    from .tested import encode

    if type(limit) is not int or limit < 1:
        raise ValueError("empty comparison allowance")
    cursor, accepted, pending = 0, True, None
    if state is not None:
        state = dict(state)
        if state.pop("seal", None) != _comparison_seal(group, delta, state):
            raise ValueError("incompatible comparison checkpoint")
        cursor, accepted, pending = state["cursor"], state["accepted"], state["pending"]
    rows, positions, reused = [], 0, 0
    checkpoint = None
    for proposal, entry in islice(_comparison_pairs(group, delta), cursor, None):
        if positions >= limit or len(rows) >= limit:
            checkpoint = dict(cursor=cursor, accepted=accepted, pending=pending)
            break
        history = proposal["rewrite"]
        try:
            result, status, count, continuation = _compare_slice(
                reader, group, proposal, entry, pending, limit - positions, cache)
        except (ValueError, OSError) as exc:
            # Unavailable or moving inputs can never certify a rewrite.
            if "checkpoint" in str(exc):
                raise
            status, count, continuation = "unavailable", 0, None
            result = dict(complete=False, disposition="inconclusive", detail=str(exc),
                          first_difference=None, first_inconclusive=None, first_recovery=None)
        positions += count
        if continuation is not None:
            checkpoint = dict(cursor=cursor, accepted=accepted, pending=continuation)
            break
        accepted &= result["disposition"] in ("agreement", "improvement")
        reused += status == "reused"
        replay = {k: history[k] for k in ("original", "proposed", "trace", "version", "guest_sha256")}
        replay.update(policy=FULL_COMPARISON, snapshot=group.snapshot, evaluation_policy=group.policy)
        row = dict(proposal=proposal["id"], entry=entry, status=status, evidence=result,
                   replay=replay, rules=history["rules"])
        key = [FULL_COMPARISON, row["proposal"], entry, group.policy,
               result.get("identity"), replay["version"], row["rules"]]
        rows.append(dict(row, key=hashlib.sha256(encode(key)).hexdigest()))
        cursor += 1
        pending = None
    if checkpoint is not None:
        checkpoint["seal"] = _comparison_seal(group, delta, checkpoint)
    return dict(complete=checkpoint is None, accepted=checkpoint is None and accepted,
                checkpoint=checkpoint, comparisons=rows, positions=positions, reused=reused)
