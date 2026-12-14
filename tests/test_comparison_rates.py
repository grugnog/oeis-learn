"""No trust or cost signal may silently relax the existing full-rate path."""
import json

import pytest

from oeis_learn import _native
from oeis_learn.rewrite import review


@pytest.mark.parametrize("rules", [None, ["add-zero"], ["add-zero", "compact"]])
def test_changed_binding_requires_full_check_even_with_no_gain(catalog, rules):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(30)]})))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (param.get p0))))"
    calls = []

    def compare(*args):
        calls.append(args[-1])
        return _native.compare_frozen(*args)

    for x in ["0", "1", "0"]:
        pkg = json.loads(_native.frozen_package(source, [x]))
        result = review(reader, prompt, source, [x], pkg, _native.guest_bytes(),
                        rules=rules, compare_pair=compare)
        if x == "0":
            assert result["rewrite"]["comparison"]["executed"] == 30
            assert result["qualification"]["eligible"]
        else:
            assert result["assignment"] == ["1"]
            assert not result["qualification"]["eligible"]
    assert calls == [[str(i) for i in range(30)]] * 2


def test_every_ordered_rule_has_an_audited_guard():
    guards = dict(_native.REWRITE_GUARDS)
    assert list(guards) == list(_native.REWRITE_RULES)
    assert all(guards.values())


def test_known_compaction_loss_keeps_original_on_a_gapped_window(catalog):
    from pathlib import Path

    fixture = Path(__file__).resolve().parents[1] / "crates/oeis-core/tests/g52-boundaries.jsonl"
    witness = next(r for r in map(json.loads, fixture.read_text().splitlines())
                   if r["entry"] == "A096053")
    indices = [*range(20), int(witness["index"])]
    reader = _native.CatalogReader(str(catalog({"A096053": [(i, 0) for i in indices]})))
    prompt = json.loads(reader.prompt("A096053"))
    source = witness["original"]
    pkg = json.loads(_native.frozen_package(source, []))
    result = review(reader, prompt, source, [], pkg, _native.guest_bytes(), rules=["compact"])
    assert result["structure"] == source
    assert result["rewrite"]["disposition"] == "rejected"
    assert result["rewrite"]["comparison"]["executed"] == len(indices)
    assert result["qualification"]["stop_reason"] == "mismatch"


@pytest.mark.parametrize("trusted,seconds", [(True, 100), (False, 70)])
def test_no_savings_or_missing_trust_keeps_full_comparison(catalog, trusted, seconds):
    from assessment.study import paired

    # Independent costs and safety guards. No lower production rate is configured.
    trial = paired([100] * 3, [seconds] * 3, lower=True, guards_ok=trusted)
    assert not trial["material"]
    assert (trial["median_gain"] > trial["margin"]) != trusted
    source = "(program (return (add $index (int 0))))"
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(35)]})))
    prompt = json.loads(reader.prompt("A000001"))
    pkg = json.loads(_native.frozen_package(source, []))
    result = review(reader, prompt, source, [], pkg, _native.guest_bytes())
    assert result["rewrite"]["comparison"]["executed"] == 35
