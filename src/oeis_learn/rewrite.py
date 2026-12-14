"""Compare a bound rewrite independently, then qualify the selected executable."""

import hashlib
import json

from . import _native, qualification
from .assessment import encoded
from .qualification import POLICY

COMPARISON_POLICY = "frozen-comparison/v2"


def compare_bound(reader, entry, revision, lineage, guest, cache, compare_pair):
    """Reuse only an exact, settled comparison. Coverage is per attempt."""
    inputs = json.loads(reader.comparison_inputs(entry, revision))
    indices = inputs.pop("indices")
    lineage["inputs"] = inputs
    if not indices or inputs["published"] + inputs["supplemental"] != len(indices):
        raise ValueError("missing or inconsistent comparison inputs")
    left, right = lineage["original"], lineage["proposed"]
    key = [COMPARISON_POLICY, lineage["version"], lineage["rules"], left, right,
           lineage["guest_sha256"], inputs, indices]
    comparison = cache.get("comparison", key) if cache else None
    reused = comparison is not None
    if not reused:
        comparison = json.loads(compare_pair(
            json.dumps(left["executable"]), json.dumps(right["executable"]), guest, indices
        ))
    disposition = comparison["disposition"]
    count = comparison["executed"]
    first = comparison["first_difference"]
    stop = comparison["stop_reason"]
    if (not 0 < count <= len(indices)
            or count != comparison["numeric"] + comparison["equal_errors"]
            + comparison["improvements"] + int(first is not None)
            or (first is not None and [a["index"] for a in first] != [indices[count-1]] * 2)
            or (disposition, stop) not in {
                ("agreement", "complete"), ("improvement", "complete"),
                ("rejected", "difference"), ("inconclusive", "dual_exhaustion"),
                ("inconclusive", "worker_failure")}
            or (stop == "complete") != (first is None)
            or (stop == "complete" and count != len(indices))):
        raise ValueError("inconsistent comparison evidence")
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
    compare_pair=None,
):
    entry, revision = prompt["entry"], prompt["revision"]
    if validated_ground is None:
        bound = json.loads(_native.frozen_package(structure, assignment))
        if (bound["wasm"], bound["literals"]) != (executable["wasm"], executable["literals"]):
            raise ValueError("incompatible original frozen executable")
        validated_ground = _native.validate_assignment(structure, assignment)
    original = dict(structure=structure, assignment=assignment, executable=executable)
    lineage = dict(version=_native.REWRITE_VERSION, rules=list(_native.REWRITE_RULES) if rules is None else rules,
                   original=original, trace=[], policy=COMPARISON_POLICY)
    if any(rule not in _native.REWRITE_RULES for rule in lineage["rules"]):
        raise ValueError("unknown rewrite rule in " + repr(rules))
    candidate = original
    proposed = executable
    if interrupted is None:
        try:
            norm = json.loads(_native.normalize(structure, rules, assignment))
            lineage.update({k: norm[k] for k in ("version", "rules", "trace", "slot_map")})
            if (norm["structure"], norm["assignment"]) != (structure, assignment):
                proposed = json.loads(_native.frozen_package(norm["structure"], norm["assignment"]))
                proposed["rules"] = executable["rules"]
            candidate = dict(structure=norm["structure"], assignment=norm["assignment"], executable=proposed)
            lineage["proposed"] = candidate
        except (ValueError, OverflowError) as exc:
            interrupted = dict(lineage, detail=f"rewrite preparation: {exc}")
    guest_id = hashlib.sha256(guest).hexdigest()
    reasons = ["untrusted"]
    if assignment:
        reasons.append("binding")
    if set(lineage["trace"]) & {"commute", "compact"}:
        reasons.append("resource_regression")
    coverage = dict(rate=100, mode="fresh", reasons=reasons, published=0, supplemental=0)
    lineage.update(guest_sha256=guest_id, coverage=coverage, retry=False)
    comparing = executable != proposed and interrupted is None
    if interrupted is not None:
        # A worker may have already emitted the prepared pair. Preserve that
        # evidence, including the rule version used before the interruption.
        lineage.update(interrupted)
        lineage["retry"] = True
        disposition = "inconclusive"
    elif executable == proposed:
        disposition = "identical"
        coverage.update(mode="identical", reasons=["identical_executable"])
    else:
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
            lineage["retry"] = lineage["comparison"]["stop_reason"] == "worker_failure"
        except (ValueError, OSError) as exc:
            disposition = "inconclusive"
            lineage.update(detail=str(exc), retry=True)
        if cache and lineage["retry"]:
            cache.stats["comparison.transient"] += 1
    chosen = candidate if disposition in ("agreement", "improvement", "identical") else original
    lineage["disposition"] = disposition
    if selected and (comparing or chosen != original):
        selected(
            dict(
                fit=dict(structure=chosen["structure"], assignment=chosen["assignment"]),
                executable=chosen["executable"],
                rewrite=lineage,
            )
        )
    source = reader.reuse_identity(entry, revision) if cache else None
    key = [POLICY, prompt, source, guest_id, chosen["executable"]]
    result = cache.get("qualification", key) if source else None
    if result is not None and source != reader.reuse_identity(entry, revision):
        result = None
        source = None
    if result is None:
        result = json.loads(
            reader.qualify(
                entry,
                revision,
                json.dumps(chosen["executable"]),
                guest,
                report,
                policy=POLICY,
                prompt=prompt["terms"],
            )
        )
        if cache:
            retry = result["stop_reason"] in (
                "source_unavailable",
                "source_conflict",
                "worker_interrupted",
                "worker_failure",
            )
            if retry:
                cache.stats["qualification.transient"] += 1
            elif source:
                if source == reader.reuse_identity(entry, revision):
                    cache.put("qualification", key, result)
                else:
                    source = None
    else:
        cache.stats["qualification.avoided_calls"] += result["executed"]
    observations = json.loads(_native.threshold_observations(validated_ground, prompt["terms"]))
    if observations:
        digest = hashlib.sha256(encoded(prompt)).hexdigest()
        for observation in observations:
            observation["visible_prompt_sha256"] = digest
    evidence = dict(
        **chosen,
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
        extension_key = ["oeis-next-index/v1", *key]
        extension = cache.get("extension", extension_key) if source else None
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
                if source and source == reader.reuse_identity(entry, revision):
                    cache.put("extension", extension_key, extension)
        if extension is not None and extension["prediction"] is not None:
            return dict(evidence, qualification=dict(result, possible_extension=extension["prediction"]))
    return evidence
