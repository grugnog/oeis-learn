"""Compare a bound rewrite independently, then qualify the selected executable."""

import hashlib
import json
import time

from . import _native, qualification
from .assessment import encoded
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


def compare_bound(reader, entry, revision, lineage, guest, cache, compare_pair, *, select=None):
    """Reuse only an exact, settled comparison. Coverage is per attempt."""
    key, indices = comparison_key(reader, entry, revision, lineage)
    inputs = lineage["inputs"]
    left, right = lineage["original"], lineage["proposed"]
    comparison = cache.get("comparison", key) if cache else None
    reused = (comparison is not None and valid_comparison(comparison, indices)
              and comparison["stop_reason"] != "worker_failure")
    if comparison is not None and not reused:
        cache.reject("comparison", key, comparison)
    if select and not select(key, reused):
        if reused:
            raise ValueError("cannot skip existing evidence")
        return "unchecked"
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


def review(*args, **kwargs):
    return _review(compare_bound, *args, **kwargs)


def _review(
    compare,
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
    reuse_normalization=False,
    timings=None,
):
    if timings is not None:
        started = time.monotonic()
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
    candidate = original
    proposed = executable
    if timings is not None:
        normalize_start = time.monotonic()
    if interrupted is None:
        try:
            # A trace is insufficient to exclude new opportunities. Only
            # reuse a result for this exact original, fit and ordered rule set.
            norm_key = [lineage["version"], lineage["rules"], structure, assignment]
            norm = cache.get("normalization", norm_key) if reuse_normalization else None
            if norm is None:
                norm = json.loads(_native.normalize(structure, enabled, assignment))
                if reuse_normalization:
                    cache.put("normalization", norm_key, norm)
            if timings is not None:
                timings["normalization"] += time.monotonic() - normalize_start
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
    reasons = ["untrusted"]
    if assignment:
        reasons.append("binding")
    if set(lineage["trace"]) & {"commute", "compact"}:
        reasons.append("resource_regression")
    coverage = dict(rate=100, mode="fresh", reasons=reasons, published=0, supplemental=0)
    lineage.update(guest_sha256=guest_id, coverage=coverage, retry=False)
    if timings is not None:
        prepare_end = time.monotonic()
        timings["preparation"] += prepare_end - started - timings["normalization"]
    source = reader.reuse_identity(entry, revision)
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
            disposition = compare(reader, entry, revision, lineage, guest, cache,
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
    if timings is not None:
        timings["comparison"] += time.monotonic() - prepare_end
        timings["qualification_start"] = time.monotonic()
    result, key, next_index = qualification.check_selected(
        reader, prompt, chosen["executable"], guest, guest_id, POLICY, report, cache, source
    )
    if source != reader.reuse_identity(entry, revision):
        result = qualification.moving_source(result)
    observations = json.loads(_native.threshold_observations(validated_ground, prompt["terms"]))
    if observations:
        digest = hashlib.sha256(encoded(prompt)).hexdigest()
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
                    qualification.validate(dict(result, possible_extension=value),
                                           entry, revision, prompt["terms"])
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
        if source != reader.reuse_identity(entry, revision):
            evidence["qualification"] = qualification.moving_source(result)
        elif extension is not None and extension["prediction"] is not None:
            return dict(evidence, qualification=dict(result, possible_extension=extension["prediction"]))
    return evidence


def withdrawal_rules(implicated, *, legacy=False):
    disabled = sorted(set(implicated))
    if not disabled or set(disabled) - set(_native.REWRITE_RULES):
        raise ValueError("missing or unknown withdrawal rule")
    registry = _native.DEFAULT_REWRITE_RULES if legacy else _native.REWRITE_RULES
    rules = [r for r in registry if r not in disabled]
    return dict(version=rule_version(rules), disabled=disabled, rate=100, rules=rules)


def withdrawal_policy(attempts, version, implicated):
    """Fail closed for missing trace evidence on a suspect version."""
    disabled = set(implicated)
    if not disabled:
        raise ValueError("missing implicated rules")
    affected = set()
    for row in attempts:
        if row.get("version") not in (None, version):
            continue
        trace = row.get("trace")
        if trace is None or disabled.intersection(trace):
            affected.add(row["id"])
    return dict(version=version, disabled=sorted(disabled), rate=100,
                rules=[r for r in _native.REWRITE_RULES if r not in disabled],
                affected=sorted(affected))
