"""Only prior successful visible executions can seed comparison in the CPU trial."""

import json
from copy import deepcopy

import pytest

from oeis_learn import _native

pytestmark = pytest.mark.skipif(
    not hasattr(_native, "admit"), reason="requires the native admission trial"
)


@pytest.mark.parametrize(
    "variant", ["exact", "different_prompt", "legacy_budget", "evicted"]
)
def test_visible_to_comparison(catalog, variant):
    from assessment.cache_trial.admission import audit

    root = catalog({"A000001": [(i, i) for i in range(-7, 33)]})
    reader = _native.CatalogReader(str(root))
    structure = "(program (return (add $index (int 0))))"
    prompt = json.loads(reader.prompt("A000001"))
    job = {
        "prompt": prompt,
        "fit": {"structure": structure, "assignment": []},
        "executable": json.loads(_native.frozen_package(structure, [])),
    }
    terms = deepcopy(prompt["terms"])
    if variant == "different_prompt":
        terms[-1][1] = "377"
    if variant == "legacy_budget":
        job["executable"]["rules"]["fuel"] = 10_000_000
    _native.clear_tested()
    try:
        _native.visible_batch([(structure, terms)], True)
        if variant == "evicted":
            _native.clear_tested()
        outcome = []
        events = []
        counts = []
        before = json.loads(_native.tested_stats())["visible"]
        for enabled in (False, True):
            _native.clear_indexed()
            observed = []
            outcome.append(
                audit(
                    reader,
                    job,
                    lambda *args, seen=observed: seen.append(args),
                    use_visible=enabled,
                )
            )
            events.append(observed)
            counts.append(_native.indexed_work())
        assert outcome[0] == outcome[1]
        evidence, errors = outcome[0]
        assert not errors
        assert evidence["rewrite"]["comparison"]["executed"] == 40
        assert evidence["qualification"]["executed"] == 40
        assert events[0] == events[1] and events[0]
        assert before == json.loads(_native.tested_stats())["visible"]
        assert counts[0] == (40, 80)
        extra = len(terms) if variant == "exact" else 0
        assert counts[1] == (40 + extra, 80 - extra)
    finally:
        _native.clear_indexed()
        _native.clear_tested()
