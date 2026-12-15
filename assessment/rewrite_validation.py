"""Opt-in, disposable validation of the complete installed simplifier registry."""

import hashlib
import json
import time
import zipfile
from collections import Counter


# One directed input per registered switch, in native order. An earlier rewrite
# can mask a later one, so check each witness both selectively and in combination.
CASES = {
    "compare": "(return (select (eq (int 0) (int 1)) $index (int 0)))",
    "branch": "(if (true) (then ) (else )) (return $index)",
    "select": "(return (select (true) $index (int 0)))",
    "add-zero": "(return (add $index (int 0)))",
    "multiply": "(return (mul $index (int 1)))",
    "cancel": "(return (sub $index $index))",
    "commute": "(return (add (int 1) $index))",
    "cast-round-trip": "(return (to_bigint (to_control (int 1))))",
    "dead-store": "(local $b0 bigint) (set $b0 $index) (return $index)",
    "identity-store": "(local $b0 bigint) (set $b0 (get $b0)) (return $index)",
    "dead-loop": "(local $c0 control) (loop $c0 (control 1) ) (return $index)",
    "compact": "(local $b0 bigint) (return $index)",
    "loop-liveness": ("(local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) "
                      "(set $b0 (add (get $b0) (int 1)))) (return $index)"),
    "empty-branch": "(if (lt $index (int 0)) (then ) (else )) (return $index)",
    "empty-loop": "(local $c0 control) (loop $c0 (to_control $index) ) (return $index)",
    "typed-default": "(local $b0 bigint) (return (get $b0))",
    "control-literal": "(return (to_bigint (control 1)))",
    "control-small": "(return (to_bigint (increment (control 0))))",
    "range-proof": "(return (select (le (int 1) (to_bigint (increment (control 1)))) $index (int 0)))",
    "literal-neutral": "(return (add $index (to_bigint (control 0))))",
    "cancel-pair": "(return (sub (add $index (int 1)) (add (int 1) (int 1))))",
    "factor-product": "(return (sub (mul $index $index) (mul (add $index $index) $index)))",
    "bounded-terms": "(return (add (add (sub $index (int 1)) $index) (int 1)))",
    "copy-leaf": "(local $b0 bigint) (set $b0 $index) (return (get $b0))",
    "redundant-set": ("(local $b0 bigint) (set $b0 $index) (if (lt $index (int 0)) "
                      "(then (set $b0 $index)) (else )) (return (get $b0))"),
    "sink-once": "(local $b0 bigint) (set $b0 (add $index (int 1))) (return (get $b0))",
    # A016813, audit 905e4dedb6ac. Unrestricted literal folding expands this target.
    "strict-cost": ("(return (to_bigint (to_control (to_bigint (increment (to_control (mul "
                    "(add $index $index) (to_bigint (increment (to_control (to_bigint (control 1))))))))))))"),
}
ALL_RULES = dict(version="typed-rewrite/v5", rules=list(CASES), rate=100)


def configure(run):
    """Apply only in validation processes, before dispatching even restored work."""
    from oeis_learn import _native

    if run.withdrawal or run.workers.rewrite_rules is not None:
        raise ValueError("all-rules validation requires a default-policy save")
    if list(_native.REWRITE_RULES) != ALL_RULES["rules"]:
        raise ValueError("installed rewrite registry differs from the reviewed rule list")
    run.workers.rewrite_rules = list(_native.REWRITE_RULES)


def targeted_rules(name):
    from oeis_learn import _native

    if name == "strict-cost":
        return [*_native.DEFAULT_REWRITE_RULES, "control-literal", name]
    if name == "literal-neutral":
        return ["add-zero", name]
    if name == "copy-leaf":
        return ["dead-store", name]
    return [name]


def check_switches():
    from oeis_learn import _native

    indices = ["-1", "0", "1", "7"]
    combined = Counter()
    guard = {}
    guest = _native.guest_bytes()
    for name, body in CASES.items():
        source = f"(program {body})"
        original = _native.frozen_package(source, [])
        for rules in (targeted_rules(name), ALL_RULES["rules"]):
            result = json.loads(_native.normalize(source, rules, []))
            if result["rules"] != rules:
                raise ValueError(f"unexpected switch order for {name}")
            if rules == ALL_RULES["rules"]:
                if result["version"] != ALL_RULES["version"]:
                    raise ValueError("unexpected all-rules rewrite version")
                combined.update(set(result["trace"]))
            elif name == "strict-cost":
                baseline = json.loads(_native.normalize(source, None, []))
                unrestricted = json.loads(_native.normalize(source, rules[:-1], []))
                before = len(json.loads(_native.tokens(baseline["structure"])))
                expanded = len(json.loads(_native.tokens(unrestricted["structure"])))
                guard = dict(baseline=before, unrestricted=expanded,
                             guarded=len(json.loads(_native.tokens(result["structure"]))))
                if expanded <= before or result["structure"] != baseline["structure"]:
                    raise ValueError("strict-cost failed to prevent expansion")
            elif name not in result["trace"]:
                raise ValueError(f"directed input failed to exercise {name}")
            proposed = _native.frozen_package(result["structure"], result["assignment"])
            evidence = json.loads(_native.compare_frozen(original, proposed, guest, indices))
            if evidence["disposition"] != "agreement" or evidence["executed"] != len(indices):
                raise ValueError(f"directed comparison failed for {name}: {evidence}")
    return dict(targeted=list(CASES), indices=indices, strict_cost_tokens=guard, combined_traces=dict(combined),
                combined_without_trace=[name for name in CASES if name not in combined])


class Measurements:
    """Separate experimental admissions from restored work and from the directed inputs."""

    def __init__(self):
        from oeis_learn.rewrite_metrics import RewriteMetrics

        self.metrics = RewriteMetrics()
        self.traces = Counter()
        self.audits = 0
        self.positions = 0
        self.failures = []

    def observe(self, evidence, identity):
        rewrite = evidence["rewrite"]
        decision = rewrite["disposition"]
        if (rewrite["version"] != ALL_RULES["version"] or rewrite["rules"] != ALL_RULES["rules"]
                or rewrite["coverage"]["rate"] != ALL_RULES["rate"] or decision == "unchecked"):
            raise ValueError(f"inconsistent all-rules comparison for {identity}")
        self.metrics.observe(rewrite)
        self.traces.update(set(rewrite["trace"]))
        self.audits += 1
        self.positions += rewrite.get("comparison", {}).get("executed", 0)
        if decision in ("rejected", "inconclusive"):
            if evidence["executable"] != rewrite["original"]["executable"]:
                raise ValueError(f"failed simplification selected the wrong executable for {identity}")
            self.failures.append(dict(entry=evidence["entry"], identity=identity, rewrite=rewrite))

    def export(self, path):
        from oeis_learn import _native
        from oeis_learn.rewrite_failures import case_identity, encoded, write_cases

        guest = _native.guest_bytes()
        digest = hashlib.sha256(guest).hexdigest()

        def rows():
            for failure in self.failures:
                rewrite = failure["rewrite"]
                if rewrite["guest_sha256"] != digest:
                    raise ValueError("unexpected guest in disposable rewrite evidence")
                key, replayable = case_identity(rewrite)
                event = dict(case_id=key, entry=failure["entry"], audit_id=failure["identity"])
                yield event, rewrite, replayable

        with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as archive:
            manifest = write_cases(archive, rows(), {digest: guest})
            manifest.update(scope="disposable validation", rewrite_policy=ALL_RULES)
            archive.writestr("manifest.json", encoded(manifest))
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        return dict(name=path.name, sha256=checksum,
                    replayable=manifest["replayable"], diagnostic_only=manifest["diagnostic_only"])

    def summary(self, failure_output=None):
        stats = self.metrics.snapshot(None)
        del stats["generation"]
        if self.failures and failure_output:
            stats["evidence"] = self.export(failure_output)
        return dict(stats, audits=self.audits, positions=self.positions, traces=dict(self.traces),
                    without_trace=[name for name in CASES if name not in self.traces])


def review_panel(catalog, originals):
    """Check the saved bindings under the installed guest, without refitting or training."""
    from oeis_learn import _native
    from oeis_learn.rewrite import review
    from .validation_progress import report

    if not originals:
        raise ValueError("no archived originals for all-rules validation")
    reader = _native.CatalogReader(str(catalog))
    guest = _native.guest_bytes()
    stats = Measurements()
    start = last = time.monotonic()
    report("Checking original fits with all rules", total=len(originals))
    for identity, (entry, original) in sorted(originals.items()):
        prompt = json.loads(reader.prompt(entry))
        evidence = review(reader, prompt, **original, guest=guest, rules=ALL_RULES["rules"])
        stats.observe(evidence, identity)
        if time.monotonic() - last >= 15:
            report("Checking original fits with all rules", started=start, done=stats.audits, total=len(originals))
            last = time.monotonic()
    report(f"All rules on {stats.audits} archived fits, {stats.positions:,} compared positions, "
           f"{len(stats.failures)} fallbacks")
    return stats
