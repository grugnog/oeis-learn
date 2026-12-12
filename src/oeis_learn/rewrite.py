"""Compare a bound rewrite independently, then qualify the selected executable."""

import hashlib
import json

from . import _native, qualification
from .assessment import encoded
from .qualification import POLICY

COMPARISON_POLICY = "frozen-comparison/v1"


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
    guest_id = hashlib.sha256(guest).hexdigest() if cache else None
    chosen = candidate
    comparing = executable != proposed and interrupted is None
    if interrupted is not None:
        lineage = dict(interrupted)
        disposition = "inconclusive"
        chosen = original
    elif executable == proposed:
        disposition = "identical"
    else:
        if selected:
            selected(
                dict(
                    comparing=True,
                    fit=dict(structure=structure, assignment=assignment),
                    executable=executable,
                    rewrite=dict(lineage, disposition="inconclusive", detail="comparison worker interrupted"),
                )
            )
        try:
            inputs = json.loads(reader.comparison_inputs(entry, revision))
            indices = inputs.pop("indices")
            key = [
                COMPARISON_POLICY,
                norm["version"],
                norm["rules"],
                original,
                candidate,
                guest_id,
                inputs,
                indices,
            ]
            comparison = cache.get("comparison", key) if cache else None
            if comparison is None:
                comparison = json.loads(
                    (compare_pair or _native.compare_frozen)(
                        json.dumps(executable), json.dumps(proposed), guest, indices
                    )
                )
                if cache:
                    if comparison["disposition"] != "inconclusive":
                        cache.put("comparison", key, comparison)
                    else:
                        cache.stats["comparison.transient"] += 1
            else:
                cache.stats["comparison.avoided_calls"] += 2 * comparison["executed"]
            lineage.update(inputs=inputs, comparison=comparison)
            disposition = comparison["disposition"]
        except ValueError as exc:
            disposition = "inconclusive"
            lineage["detail"] = str(exc)
        if disposition in ("inconclusive", "rejected"):
            chosen = original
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
