"""Compare a bound rewrite independently, then qualify the selected executable."""
import hashlib
import json

from . import _native
from .assessment import encoded
from .qualification import POLICY

COMPARISON_POLICY = "frozen-comparison/v1"


def review(reader, prompt, structure, assignment, executable, guest, *, rules=None, report=None, selected=None, cache=None):
    entry, revision = prompt["entry"], prompt["revision"]
    norm = json.loads(_native.normalize(structure, rules, assignment))
    proposed = json.loads(_native.frozen_package(norm["structure"], norm["assignment"]))
    proposed["rules"] = executable["rules"]
    original = dict(structure=structure, assignment=assignment, executable=executable)
    candidate = dict(structure=norm["structure"], assignment=norm["assignment"], executable=proposed)
    lineage = dict(version=norm["version"], rules=norm["rules"], trace=norm["trace"], slot_map=norm["slot_map"],
                   original=original, proposed=candidate, policy=COMPARISON_POLICY)
    guest_id = hashlib.sha256(guest).hexdigest() if cache else None
    chosen = candidate
    if executable == proposed:
        disposition = "identical"
    else:
        try:
            inputs = json.loads(reader.comparison_inputs(entry, revision))
            indices = inputs.pop("indices")
            key = [COMPARISON_POLICY, norm["version"], norm["rules"], original, candidate, guest_id, inputs]
            comparison = cache.get("comparison", key) if cache else None
            if comparison is None:
                comparison = json.loads(_native.compare_frozen(json.dumps(executable), json.dumps(proposed), guest, indices))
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
    if selected and chosen != original:
        selected(dict(fit=dict(structure=chosen["structure"], assignment=chosen["assignment"]),
                      executable=chosen["executable"], rewrite=lineage))
    source = reader.reuse_identity(entry, revision) if cache else None
    key = [POLICY, prompt, source, guest_id, chosen["executable"]]
    result = cache.get("qualification", key) if source else None
    if result is None:
        result = json.loads(reader.qualify(entry, revision, json.dumps(chosen["executable"]), guest, report,
                                          prompt=prompt["terms"]))
        if cache:
            retry = result["stop_reason"] in ("source_unavailable", "source_conflict", "worker_interrupted", "worker_failure")
            if retry:
                cache.stats["qualification.transient"] += 1
            elif source and source == reader.reuse_identity(entry, revision):
                cache.put("qualification", key, result)
    else:
        cache.stats["qualification.avoided_calls"] += result["executed"]
    ground = _native.validate_assignment(structure, assignment)
    observations = json.loads(_native.threshold_observations(ground, prompt["terms"]))
    if observations:
        digest = hashlib.sha256(encoded(prompt)).hexdigest()
        for observation in observations:
            observation["visible_prompt_sha256"] = digest
    return dict(**chosen, entry=entry, revision=revision, rewrite=lineage, prompt=prompt["terms"],
                target=json.loads(_native.tokens(chosen["structure"])), qualification=result, kind=result["band"],
                reserved_count=result["held_out"], checked_indices=result["checked_indices"],
                threshold_observations=observations)
