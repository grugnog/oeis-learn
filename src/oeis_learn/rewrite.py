"""Compare a bound rewrite independently, then qualify the selected executable."""
import hashlib
import json

from . import _native

COMPARISON_POLICY = "frozen-comparison/v1"


def review(reader, prompt, structure, assignment, executable, guest, *, rules=None, report=None, selected=None):
    entry, revision = prompt["entry"], prompt["revision"]
    norm = json.loads(_native.normalize(structure, rules, assignment))
    proposed = json.loads(_native.frozen_package(norm["structure"], norm["assignment"]))
    proposed["rules"] = executable["rules"]
    original = dict(structure=structure, assignment=assignment, executable=executable)
    candidate = dict(structure=norm["structure"], assignment=norm["assignment"], executable=proposed)
    lineage = dict(version=norm["version"], rules=norm["rules"], trace=norm["trace"], slot_map=norm["slot_map"],
                   original=original, proposed=candidate, policy=COMPARISON_POLICY)
    chosen = candidate
    if executable == proposed:
        disposition = "identical"
    else:
        try:
            inputs = json.loads(reader.comparison_inputs(entry, revision))
            indices = inputs.pop("indices")
            comparison = json.loads(_native.compare_frozen(json.dumps(executable), json.dumps(proposed), guest, indices))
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
    result = json.loads(reader.qualify(entry, revision, json.dumps(chosen["executable"]), guest, report,
                                      prompt=prompt["terms"]))
    ground = _native.validate_assignment(structure, assignment)
    observations = json.loads(_native.threshold_observations(ground, prompt["terms"]))
    if observations:
        digest = hashlib.sha256(json.dumps(prompt, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        for observation in observations:
            observation["visible_prompt_sha256"] = digest
    return dict(**chosen, entry=entry, revision=revision, rewrite=lineage, prompt=prompt["terms"],
                target=json.loads(_native.tokens(chosen["structure"])), qualification=result, kind=result["band"],
                reserved_count=result["held_out"], checked_indices=result["checked_indices"],
                threshold_observations=observations)
