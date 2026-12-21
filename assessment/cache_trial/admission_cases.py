"""Deterministic CPU admission cases with independently calculated answers.

These are sensitivity checks. Their frequency and term lengths do not
estimate the discovery workload. Only the prompt travels with each job.
"""

import hashlib
import json
from dataclasses import dataclass

from oeis_learn import _native

from ..trial_fixtures import fixture_catalog, projection_digest

_IDENTITY = "(program (return (add $index (int 0))))"
_WIDE = "(program (return (add (mul $index (param.get p0)) (int 0))))"
_LOOP = (
    "(program (local $b0 bigint) (local $c0 control) "
    "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
    "(return (add (get $b0) (int 0))))"
)


@dataclass(frozen=True)
class _Case:
    indices: range
    structure: str = _IDENTITY
    scale: int = 1
    mismatch: int | None = None

    def terms(self):
        return [
            (i, self.scale * i + (pos == self.mismatch))
            for pos, i in enumerate(self.indices)
        ]


_CASES = {
    "signed20": _Case(range(-13, 7)),
    "shift20": _Case(range(-3, 17)),
    "far20": _Case(range(300, 320)),
    "sparse100": _Case(range(-123, 177, 3)),
    "wide100": _Case(range(-50, 50), _WIDE, -(2**256 + 1)),
    "loop100": _Case(range(100), _LOOP),
    "early100": _Case(range(40, 140), mismatch=0),
    "dense1000": _Case(range(-500, 500)),
    "late1000": _Case(range(-500, 500), mismatch=999),
    "full10001": _Case(range(10_001)),
    # Same checked length, an extra source term and a different origin.
    "cap10001": _Case(range(-100, 9_902)),
}


def panel(tmp_path, *, full=True):
    """Return a private catalog path and audit_job inputs indexed by case name."""
    entries = {
        name: f"A{number:06d}"
        for number, (name, case) in enumerate(_CASES.items(), 1)
        if full or len(case.indices) <= 100
    }
    root = fixture_catalog(tmp_path)(
        {entry: _CASES[name].terms() for name, entry in entries.items()}
    )
    reader = _native.CatalogReader(str(root))
    jobs = {}
    for cursor, (name, entry) in enumerate(entries.items(), 1):
        case = _CASES[name]
        binding = [str(case.scale)] if case.scale != 1 else []
        jobs[name] = {
            "cursor": cursor,
            "prompt": json.loads(reader.prompt(entry)),
            "fit": {"structure": case.structure, "assignment": binding},
            "executable": json.loads(_native.frozen_package(case.structure, binding)),
        }
    return root, jobs


def check(name, evidence):
    """Check comparison and independent qualification after collection."""
    case = _CASES[name]
    terms = case.terms()
    window = min(10_001, len(terms))
    visible = min(20, len(terms) // 2)
    first = case.mismatch
    matched = window if first is None else first
    executed = matched + (first is not None)
    checked = [str(i) for i, _ in terms[:executed]]
    if first is None:
        stop = "cap" if len(terms) > window else "source_end"
        failure = None
    else:
        stop = "mismatch"
        i, expected = terms[first]
        failure = {
            "index": str(i),
            "expected": str(expected),
            "actual": str(i * case.scale),
            "error": None,
        }

    attempt = evidence["rewrite"]
    assert attempt["disposition"] == "agreement"
    assert (
        attempt["comparison"]["executed"] == attempt["comparison"]["numeric"] == window
    )
    assert attempt["coverage"]["published"] == window
    assert attempt["coverage"]["supplemental"] == 0
    ordered = [
        "ordered-inputs/v1",
        "unknown",
        window,
        list(map(str, case.indices[:window])),
    ]
    identity = hashlib.sha256(json.dumps(ordered, separators=(",", ":")).encode())
    assert attempt["inputs"]["identity"] == identity.hexdigest()
    assert evidence["prompt"] == [[str(i), str(v)] for i, v in terms[:visible]]
    q = evidence["qualification"]
    assert q["source_id"] == attempt["inputs"]["source_id"] == projection_digest(terms)
    assert q["checked_indices"] == evidence["checked_indices"] == checked
    assert q["matched"] == matched and q["executed"] == executed
    assert q["held_out"] == max(0, matched - visible)
    assert q["stop_reason"] == stop and q["source_end"] == (stop == "source_end")
    assert q["eligible"] == (first is None and matched >= 20 and matched > visible)
    assert q["first_failure"] == failure
    if stop == "source_end" and window < 10_001 and case.indices.step == 1:
        following = case.indices.stop
        assert q["possible_extension"] == {
            "index": str(following),
            "value": str(following * case.scale),
        }
    else:
        assert "possible_extension" not in q
    band = None
    for start, label in [(20, "20-99"), (100, "100-999"), (1000, "1000-10001")]:
        if matched >= start:
            band = label
    assert q["band"] == evidence["kind"] == band


def pair_checks():
    """Adverse pairs that a correct simplifier should never have to propose."""
    guest = _native.guest_bytes()
    identity = "(program (return $index))"
    counts = {}

    def compare(name, left, right, positions, *, fuel=None):
        def package(program):
            raw = _native.frozen_package(program, [])
            if fuel is None:
                return raw
            exe = json.loads(raw)
            exe["rules"]["fuel"] = fuel
            return json.dumps(exe)

        result = json.loads(
            _native.compare_frozen(
                package(left), package(right), guest, [str(i) for i in positions]
            )
        )
        counts[name] = result["executed"]
        return result

    indices = range(-57, 43)
    for name, pos in [("early", 0), ("late", 99)]:
        i = indices[pos]
        wrong = f"(program (return (select (eq $index (int {i})) (int 0) $index)))"
        result = compare(name, identity, wrong, indices)
        assert result["disposition"] == "rejected" and result["numeric"] == pos
        assert result["executed"] == pos + 1
        assert result["first_difference"] == [
            {"index": str(i), "outcome": "value", "value": str(value)}
            for value in (i, 0)
        ]

    # Exhaust only on index zero. A recovery there must not mask a later loss.
    costly = (
        "(program (local $b0 bigint) (local $c0 control) "
        "(if (eq $index (int 0)) (then (loop $c0 (control 9000) "
        "(set $b0 (add (get $b0) (int 1))))) (else )) (return (get $b0)))"
    )
    for name, positions in [("recovered", [0]), ("recovered_then_lost", [0, 1, 2])]:
        result = compare(name, costly, identity, positions, fuel=20_000)
        assert result["recoveries"] == [
            {"index": "0", "outcome": "value", "value": "0"}
        ]
        if len(positions) == 1:
            assert result["disposition"] == "improvement"
        else:
            assert result["disposition"] == "rejected" and result["executed"] == 2
            assert [a["value"] for a in result["first_difference"]] == ["0", "1"]
    exhausted = compare("dual", costly, _IDENTITY, [0, 1], fuel=1)
    assert exhausted["stop_reason"] == "dual_exhaustion"
    assert exhausted["disposition"] == "inconclusive" and exhausted["executed"] == 1
    return counts
