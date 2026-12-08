import json

import pytest

from oeis_learn import _native
from oeis_learn.rewrite import review


def test_binding_scoped_rewrite_and_finite_comparison(catalog):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(30)]})))
    prompt = json.loads(reader.prompt("A000001"))
    structure = "(program (return (add $index (param.get p0))))"
    for value in ("0", "1"):
        package = json.loads(_native.frozen_package(structure, [value]))
        d = review(reader, prompt, structure, [value], package, _native.guest_bytes(), rules=["add-zero"])
        if value == "0":
            assert d["structure"] == "(program (return $index))" and d["assignment"] == []
            assert d["rewrite"]["comparison"]["numeric"] == 30
            assert d["qualification"]["eligible"]
        else:
            assert d["structure"] == structure and d["rewrite"]["disposition"] == "identical"
    with pytest.raises(ValueError, match="unknown rewrite rule"):
        _native.normalize(structure, ["absent"])


def test_counterexample_selects_original_after_independent_comparison(catalog, monkeypatch):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i if i != 123 else -1) for i in range(510)]})))
    prompt = json.loads(reader.prompt("A000001"))
    original = "(program (return $index))"
    candidate = "(program (return (select (eq $index (param.get p0)) (int 0) $index)))"
    propose = _native.normalize
    def substitute(structure, rules, assignment):
        n = json.loads(propose(structure, rules, assignment))
        n.update(structure=candidate, assignment=["500"])
        return json.dumps(n)
    monkeypatch.setattr(_native, "normalize", substitute)
    for source, binding, disposition in [(original, [], "rejected"), (candidate, ["500"], "identical")]:
        package = json.loads(_native.frozen_package(source, binding))
        d = review(reader, prompt, source, binding, package, _native.guest_bytes())
        assert d["rewrite"]["disposition"] == disposition
        assert d["qualification"]["matched"] == 123
        if disposition == "rejected":
            assert d["structure"] == original
            assert d["rewrite"]["comparison"]["first_difference"][0]["index"] == "500"


def test_resource_improvement_earns_independent_qualification(catalog):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(24)]})))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (local $c0 control) (loop $c0 (to_control (param.get p0)) ) (return $index))"
    assignment = ["1000000"]
    package = json.loads(_native.frozen_package(source, assignment))
    package["rules"]["fuel"] = 100000
    d = review(reader, prompt, source, assignment, package, _native.guest_bytes())
    assert d["rewrite"]["disposition"] == "improvement"
    assert d["rewrite"]["comparison"]["improvements"] == 24
    assert d["qualification"]["matched"] == 24 and d["qualification"]["eligible"]
