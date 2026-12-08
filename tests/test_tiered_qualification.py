"""Public API checks against the exact two pinned regression b-files."""
import hashlib
import json
from math import isqrt

import pytest

from oeis_learn import _native


def beatty_term(n):
    return (123 * n + isqrt(5 * (55 * n) ** 2)) // 2


def compile_program(source):
    package, _ = json.loads(_native.visible_batch([(source, [("0", "0")])]))[0]
    return json.dumps(package)


def reference_program(entry):
    if entry == "A055642":
        digits = "(int 1)"
        for length in range(2, 6):
            digits = f"(select (le (int {10 ** (length - 1)}) $index) (int {length}) {digits})"
        return f"(program (return {digits}))"

    # For 1 <= n <= 10,000, the successive changes of the correction fall
    # at multiples of 123: floor(k * phi**10) = 123*k - 1 for k <= 82.
    # Determine floor(n/123) by long division in the guest's integer language.
    body = ["(local $rem bigint)", "(local $quot bigint)", "(set $rem $index)"]
    for bit in reversed(range(7)):
        step = 123 * (1 << bit)
        body.append(f"(if (le (int {step}) (get $rem)) "
                    f"(then (set $rem (sub (get $rem) (int {step}))) "
                    f"(set $quot (add (get $quot) (int {1 << bit})))) (else))")
    body.append("(return (select (eq $index (int 0)) (int 0) "
                "(sub (sub (mul (int 123) $index) (int 1)) (get $quot))))")
    return "(program " + " ".join(body) + ")"


@pytest.mark.parametrize(
    "entry,term,oid,shortcut,failing_index,expected,actual",
    [
        (
            "A055642",
            lambda n: len(str(n)),
            "25db98a312992d131ca31c629d0a615cda7dc6f712b5b028ba02f668029ecd2b",
            "(program (return (select (le $index (int 9)) (int 1) (int 2))))",
            100, 3, 2,
        ),
        (
            "A004925",
            beatty_term,
            "1de47872c13e1ba06cd6701d31324e9062db974d9915eec319495a4f47035b98",
            "(program (return (select (eq $index (int 0)) (int 0) (sub (mul (int 123) $index) (int 1)))))",
            123, 15127, 15128,
        ),
    ],
)
def test_qualification_uses_original_and_stops_at_first_mismatch(
    catalog, entry, term, oid, shortcut, failing_index, expected, actual,
):
    root = catalog({entry: [(n, term(n)) for n in range(10_001)]})
    assert hashlib.sha256((root / "git-bfiles" / oid).read_bytes()).hexdigest() == oid
    reader = _native.CatalogReader(str(root))
    executable = compile_program(shortcut)
    verdict = json.loads(reader.qualify(entry, reader.revision, executable, _native.guest_bytes()))
    assert verdict["band"] == "100-999"
    assert verdict["stop_reason"] == "mismatch"
    assert verdict["eligible"] is False
    assert verdict["matched"] == failing_index
    assert verdict["executed"] == failing_index + 1
    assert verdict["checked_indices"] == list(map(str, range(failing_index + 1)))
    failure = verdict["first_failure"]
    assert (failure["index"], failure["expected"], failure["actual"]) == (
        str(failing_index), str(expected), str(actual),
    )
    reference = compile_program(reference_program(entry))
    complete = json.loads(reader.qualify(entry, reader.revision, reference, _native.guest_bytes()))
    assert complete["matched"] == complete["executed"] == 10_001
    assert complete["band"] == "1000-10001"
    assert complete["eligible"] and complete["source_end"] and complete["stop_reason"] == "source_end"


@pytest.mark.parametrize(
    "source,expected_stop,eligible",
    [("bfile", "source_end", True), ("main", "source_limited", False), ("missing", "source_unavailable", False)],
)
def test_qualification_distinguishes_sources(catalog, source, expected_stop, eligible):
    entry = "A000001"
    root = catalog({entry: [(n, n) for n in range(-5, 25)]}, source=source)
    reader = _native.CatalogReader(str(root))
    result = json.loads(reader.qualify(
        entry, reader.revision, compile_program("(program (return $index))"), _native.guest_bytes(),
    ))
    assert result["stop_reason"] == expected_stop
    assert result["eligible"] is eligible
    if source != "missing":
        assert result["matched"] == result["executed"] == 30
        assert result["band"] == "20-99"
        assert result["checked_indices"] == list(map(str, range(-5, 25)))
