"""Evidence identities, independent model checks and predecessor recovery."""

import hashlib
import json
import math
import pickle
import re
import tempfile
import zlib
from contextlib import closing
from pathlib import Path

import torch

from . import _native
from .archive_reader import open_reader, publication
from .learning import Learner, targets
from .state import RecoveryPoints, check_model_receipt


def binding_identity(structure, assignment, executable, guest):
    """Return canonical binding bytes only after checking the supplied artifact."""
    if isinstance(executable, dict):
        executable = json.dumps(executable)
    return _native.binding_identity(structure, assignment, executable, guest)


def evaluation_identity(selected, snapshot, policy):
    """Share a selection across origins within one visible snapshot and policy."""
    return _native.evaluation_identity(selected, snapshot, policy)


def identity_digest(content, *, stored=None):
    """Address immutable bytes. Supply the stored bytes on every digest hit."""
    return _native.identity_digest(content, stored)


@torch.no_grad()
def score_model(state, generation, checkpoint):
    """Run the fixed A001477 probe used in the retained model receipts."""
    try:
        return _score_model(state, generation, checkpoint)
    except (AttributeError, KeyError, TypeError, EOFError, pickle.UnpicklingError) as exc:
        raise ValueError("invalid compact model or publication receipt") from exc


def _score_model(state, generation, checkpoint):
    torch.set_num_threads(1)
    if checkpoint is None and (state / "recovery").is_dir():
        points = RecoveryPoints(state)
        record, _ = points.record(generation, require_learner=False)
        learner, weight_digest, status = points.scoring_model(record)
        if learner is None:
            raise ValueError("generation has no published learner")
        if status.get("catalog_snapshot") != record["inputs"]["configuration"]["snapshot"]:
            raise ValueError("inconsistent model catalog snapshot")
        path = points.scoring_path(record)
        digest = record["learner"] if path.name == record["learner"] else points.digest(path)
        return dict(generation=record["generation"], checkpoint_digest=record["work"],
                    catalog_revision=status["catalog_revision"], run_id=status["run_id"],
                    source_revision=status.get("source_revision"), model_version=learner.writer.version,
                    compact_weights_sha256=weight_digest, file=path.name, sha256=digest,
                    score=_probe(learner, status["catalog_revision"]))
    if checkpoint is None:
        with closing(open_reader(state)) as db:
            db.execute("BEGIN")
            expected, summary, _ = publication(db, generation)
        path = state / f"model-{generation:08d}.pt"
        weight_digest = summary["compact_weights_sha256"]
    else:
        if not re.fullmatch("[0-9a-f]{64}", checkpoint):
            raise ValueError("expected a full checkpoint digest")
        path = state / "models" / (checkpoint + ".pt")
        rows = json.loads((state / "models.json").read_bytes())
        matches = [r for r in rows if r["checkpoint_digest"] == checkpoint]
        if len(matches) != 1 or matches[0]["file"] != path.name:
            raise ValueError("expected one preserved model receipt for this checkpoint")
        expected = matches[0].copy()
        for field in ("score", "file", "sha256"):
            expected.pop(field)
        weight_digest = expected.pop("compact_weights_sha256")
    if path.is_symlink():
        raise ValueError("refusing a redirected model")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if checkpoint and digest != matches[0]["sha256"]:
            raise ValueError("preserved model file digest mismatch")
        stream.seek(0)
        model = torch.load(stream, weights_only=True, map_location="cpu")
    check_model_receipt(model, expected, weight_digest)
    learner = Learner(torch.device("cpu"))
    learner.load_compact(model)
    return dict(expected, compact_weights_sha256=weight_digest, file=path.name, sha256=digest,
                score=_probe(learner, expected["catalog_revision"]))


def _probe(learner, revision):
    prompt = dict(entry="A001477", revision=revision,
                  terms=[[str(i), str(i)] for i in range(20)])
    memory, padding = learner.encode([prompt])
    inputs, labels = targets([json.loads(_native.tokens("(program (return $index))"))], "cpu")
    logits = learner.writer(inputs, memory, padding)
    loss = torch.nn.functional.cross_entropy(logits.flatten(0, 1), labels.flatten()).item()
    if not math.isfinite(loss):
        raise ValueError("non-finite model score")
    score = dict(entry=prompt["entry"], tokens=labels.numel(), loss=loss,
                 correct=logits.argmax(-1).eq(labels).sum().item())
    return score


def restore_evidence(state, destination, digest):
    """Restore only the predecessor archive and lineage, without opening either."""
    directory = state / "cold"
    data = (directory / "manifest.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("cold evidence manifest digest mismatch")
    manifest = json.loads(data)
    if destination.exists() or destination.is_symlink():
        raise ValueError("evidence destination must be new")
    files = {"source/archive.sqlite": "archive.sqlite",
             "source.history/lineage.sqlite": "history/lineage.sqlite"}
    size = 0
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)
        (root / "history").mkdir()
        for source, name in files.items():
            blocks = manifest.get(source)
            if not isinstance(blocks, list) or not blocks:
                raise ValueError(f"missing evidence for {source}")
            with (root / name).open("xb") as output:
                for key in blocks:
                    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
                        raise ValueError("invalid evidence block digest")
                    try:
                        block = zlib.decompress((directory / (key + ".z")).read_bytes())
                    except zlib.error as exc:
                        raise ValueError(f"corrupt cold evidence {key}") from exc
                    if hashlib.sha256(block).hexdigest() != key:
                        raise ValueError(f"cold evidence digest mismatch for {key}")
                    size += output.write(block)
        root.rename(destination)
    return dict(destination=str(destination), restored_bytes=size, manifest_sha256=digest)


ORIGINAL_POLICY = "oeis-original-pairs/v4"


def receipt_key(domain, *fields):
    return identity_digest(bytes(_native.identity_bytes(domain, fields)))


def coverage_seal(evaluation, policy, entry, prompt, result, fuel):
    """Commit the verifier's authenticated record before any cache or handoff."""
    from . import matching
    from .tested import encode

    ordered = {k: v for k, v in result.items() if k not in ("coverage_seal", "extension_observation")}
    return receipt_key("verified-source/v1", evaluation.encode(), policy.encode(), ORIGINAL_POLICY.encode(),
                       bytes(_native.prompt_identity(entry, matching.SPLIT, prompt)), encode(fuel), encode(ordered))


def _sparse(result, count):
    """Probes describe only their own ordinal, including failed attempts."""
    from .qualification import integer_key, increasing_indices

    probes = result.get("sparse", [])
    if not isinstance(probes, list):
        raise ValueError("inconsistent sparse coverage")
    seen = {}
    for sample in probes:
        if not isinstance(sample, dict) or sample.keys() != {
            "ordinal", "index", "expected", "actual", "error", "matched",
        }:
            raise ValueError("incomplete sparse observation")
        i, error, actual = sample["ordinal"], sample["error"], sample["actual"]
        if type(i) is not int or not 0 < i < count or i in seen:
            raise ValueError("inconsistent sparse ordinal")
        seen[i] = sample["index"]
        integer_key(sample["expected"])
        if error is None:
            integer_key(actual)
        elif error not in ("invalid_operation", "fuel_exhausted", "memory_exhausted") or actual is not None:
            raise ValueError("inconsistent sparse outcome")
        if sample["matched"] is not (actual == sample["expected"]):
            raise ValueError("inconsistent sparse observation")
        if error in (None, "invalid_operation"):
            failure = result["first_failure"]
            if not sample["matched"] and (i < result["matched"] or not failure):
                raise ValueError("sparse counterexample contradicts ordered coverage")
            if failure and i == result["matched"] and any(sample.get(k) != v for k, v in failure.items()):
                raise ValueError("inconsistent first sparse counterexample")
    if not increasing_indices([seen[i] for i in sorted(seen)]):
        raise ValueError("inconsistent sparse indices")


def _prefix_tiers(start):
    return sum(start >= threshold for threshold in (20, 1000, 10000))


def _coverage(result, entry, revision, visible, fuel, *, escalating=True):
    """Cross-check the native source proof and ordinal ranges before use."""
    receipt = result.get("coverage")
    if not isinstance(receipt, dict):
        raise ValueError("missing source coverage")
    count, start = receipt.get("count"), receipt.get("prompt_start")
    k, n, reason = result["matched"], result["executed"], result["stop_reason"]
    if (not isinstance(result["source_id"], str)
            or receipt.get("entry") != entry or receipt.get("revision") != revision
            or receipt.get("parser") != "oeis-signed-pairs/v1"
            or receipt.get("source_id") != result["source_id"]
            or receipt.get("verified_end") is not result["source_id"].startswith("sha256:")
            or any(not isinstance(receipt.get(name), str)
                   or not re.fullmatch("sha256:[a-f0-9]{64}", receipt[name])
                   for name in ("context", "pair_digest", "chain"))
            or type(count) is not int or type(start) is not int or not 0 <= start < count < 2**63
            or type(receipt.get("visible_count")) is not int
            or receipt["visible_count"] != visible or visible != min(20, (count - start) // 2)
            or n > count or (reason in ("source_end", "source_limited") and n != count)
            or k - min(visible, max(0, k - start)) != result["held_out"]):
        raise ValueError("inconsistent ordered source coverage")
    _sparse(result, count)
    previous = 0
    retries = result.get("retries")
    allowance = result.get("allowance", 0)
    if (type(allowance) is not int or not 0 <= allowance <= 3 or not isinstance(retries, list)
            or type(fuel) is not int or not 0 <= fuel < 2**64):
        raise ValueError("invalid retry policy")
    for retry in retries:
        if not isinstance(retry, dict) or retry.keys() != {"start", "end", "attempts"}:
            raise ValueError("incomplete retry range")
        start, end, attempts = retry["start"], retry["end"], retry["attempts"]
        if type(start) is not int or type(end) is not int or not previous <= start < end <= n:
            raise ValueError("inconsistent execution retry range")
        # prefix-fuel/v1. The least prefix in a run determines whether
        # every member can use the reported tier, including after resume.
        tiers = allowance + (_prefix_tiers(start) if escalating else 0)
        if not isinstance(attempts, list) or not 2 <= len(attempts) <= 1 + tiers:
            raise ValueError("inconsistent execution retry tier")
        final = "invalid_operation" if end == n and reason == "invalid_operation" else "value"
        if final == "invalid_operation" and start != end - 1:
            raise ValueError("inconsistent execution retry outcome")
        for tier, item in enumerate(attempts):
            limit = fuel * 4**tier
            status = final if tier == len(attempts) - 1 else "fuel_exhausted"
            if (not isinstance(item, list) or len(item) != 2 or type(item[0]) is not int
                    or not 0 < limit < 2**64 or item != [limit, status]):
                raise ValueError("inconsistent execution retry range")
        previous = end


def verdict_receipt(evaluation, rules, entry, prompt, result, *, policy, revision, fuel):
    """A claim names one execution and source. The observation is separate.

    The ordered prefix is [0, executed) in the authenticated original,
    including the failed pair if present. No list of indices or hidden
    values is needed in a claim, and a different outcome cannot create a
    second independent claim.
    """
    from . import matching, qualification, rewrite
    from .tested import RecipientResults, encode

    if (not RecipientResults._settled(result) or type(result["executed"]) is not int
            or not 0 <= result["executed"] < 2**63 or not 0 < len(prompt) <= 20
            or not qualification.increasing_indices([i for i, _ in prompt])):
        raise ValueError("incomplete or inconsistent recipient evidence")
    source, reason = result["source_id"], result["stop_reason"]
    _, mode, selected, split = json.loads(policy)
    if split != matching.SPLIT or rules != [rewrite.rule_version(selected), selected]:
        raise ValueError("incompatible ordered coverage policy")
    _coverage(result, entry, revision, len(prompt), fuel, escalating=mode == "prefix-fuel/v1")
    if result.get("coverage_seal") != coverage_seal(evaluation, policy, entry, prompt, result, fuel):
        raise ValueError("incompatible ordered coverage seal")
    limited = ((source.startswith("git:") and len(source) > 4)
               or bool(re.fullmatch("main-sha256:[a-f0-9]{64}", source)))
    if not limited and not re.fullmatch(r"sha256:[a-f0-9]{64}", source):
        raise ValueError("unknown recipient source")
    k, h = result["matched"], result["held_out"]
    failure = result["first_failure"]
    if reason in ("source_end", "source_limited"):
        if (limited != (reason == "source_limited") or k - h != len(prompt)
                or failure is not None):
            raise ValueError("inconsistent source end or held-out coverage")
    else:
        # A pre-offset failure can precede the entire visible prompt.
        bounds = [failure["index"], prompt[0][0]] if k == h else [prompt[-1][0], failure["index"]]
        if (k - h not in (0, len(prompt)) or type(failure["ordinal"]) is not int
                or not qualification.increasing_indices(bounds)):
            raise ValueError("inconsistent failure coverage")
        qualification.integer_key(failure["index"])
        qualification.integer_key(failure["expected"])
        if reason == "mismatch":
            qualification.integer_key(failure["actual"])
            if failure["expected"] == failure["actual"] or failure["error"] is not None:
                raise ValueError("inconsistent mismatch")
        elif failure["error"] != reason or failure["actual"] is not None:
            raise ValueError("inconsistent invalid operation")
    visible = bytes(_native.prompt_identity(entry, matching.SPLIT, prompt))
    claim = receipt_key("verdict/v1", evaluation.encode(), encode(rules), visible,
                        source.encode(), ORIGINAL_POLICY.encode())
    return claim, receipt_key("ordered-coverage/v1", claim.encode(), encode(result))


def reassess(reader, entry, prompt, binding, previous, *, previous_prompt, previous_binding,
             guest, history, old_reader=None, revoked=False):
    """Classify one authenticated archival check without running the candidate.

    A proven common prefix is useful to review but cannot retain a superseded
    end claim. The caller preserves the historical verdict and its lineage.
    """
    from . import qualification
    from .learning import evidence_weight

    def decision(reason, status="pending", prefix=0, coverage=None, check=None, checkpoint=None):
        return dict(status=status, reason=reason, prefix=prefix, coverage=coverage, check=check,
                    checkpoint=checkpoint)

    if revoked:
        return decision("revoked_proof")
    if not history or not history.get("original"):
        return decision("missing_history")
    if not prompt or not previous_prompt or tuple(map(tuple, prompt)) != tuple(map(tuple, previous_prompt)):
        return decision("changed_split")
    if guest != _native.guest_bytes() or history.get("guest_sha256") != identity_digest(guest):
        return decision("changed_guest")
    if previous_binding != binding:
        return decision("changed_execution")
    try:
        original = history["original"]
        binding_identity(original["structure"], original["assignment"], original["executable"], guest)
        key = bytes(binding_identity(binding["structure"], binding["assignment"], binding["executable"], guest))
        if binding not in (original, history.get("proposed")):
            return decision("missing_selection")
        if "coverage" in previous:
            from .tested import RecipientResults

            prior = previous["coverage"]
            if not RecipientResults._settled(previous):
                return decision("unfinished_check")
            _coverage(previous, entry, prior["revision"], len(prompt),
                      binding["executable"]["rules"]["fuel"])
        else:
            qualification.validate(previous, entry, previous["revision"], previous_prompt)
    except (KeyError, TypeError, ValueError, OverflowError):
        return decision("incompatible_history")

    try:
        coverage, prefix, checkpoint = qualification.authenticated_prefix(
            reader, entry, prompt, previous, key, old_reader)
    except (OSError, ValueError):
        return decision("source_unavailable", "unavailable")
    if not coverage["verified_end"]:
        return decision("main_only", "limited", coverage=coverage)
    count = coverage["count"]
    if coverage["source_id"] != previous["source_id"]:
        reason = "extension" if prefix == previous["matched"] and count > prefix else "changed_source"
    elif "coverage" in previous and previous["coverage"]["pair_digest"] != coverage["pair_digest"]:
        return decision("changed_pairs", coverage=coverage)
    elif previous["stop_reason"] == "cap":
        reason = "legacy_cap"
    elif not previous["source_end"] or prefix != count or previous["matched"] != count:
        reason = "incomplete_coverage"
    else:
        reason = None
    if reason:
        # An operator grant authorizes the old receipt, never new work.
        # Resume a base lease only through attempts it could authorize
        # itself. A complete re-attestation keeps all its retry history.
        if checkpoint and previous.get("allowance"):
            for retry in previous["retries"]:
                start = retry["start"]
                if start >= prefix:
                    break
                if len(retry["attempts"]) > 1 + _prefix_tiers(start):
                    try:
                        current, prefix, checkpoint = qualification.authenticated_prefix(
                            reader, entry, prompt, dict(previous, matched=start), key, old_reader)
                    except (OSError, ValueError):
                        return decision("source_unavailable", "unavailable")
                    if current != coverage:
                        return decision("source_unavailable", "unavailable")
                    break
        return decision(reason, prefix=prefix, coverage=coverage, checkpoint=checkpoint)
    h = count - len(prompt)
    if count < 20 or h < 1:
        return decision("below_minimum", "limited", prefix, coverage)
    check = dict(source_id=coverage["source_id"], matched=count, held_out=h, executed=count,
                 first_failure=None, first_unresolved=None, source_end=True, stop_reason="source_end",
                 eligible=True, weight=evidence_weight(h), coverage=coverage,
                 retries=previous.get("retries", []))
    for field in ("allowance", "sparse"):
        if field in previous:
            check[field] = previous[field]
    return decision("verified_end", "reusable", prefix, coverage, check)
