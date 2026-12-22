"""Qualification uses a frozen assignment cohort and independently selected executables."""

import json
from copy import deepcopy

import pytest

from assessment.solver import qualification as q
from oeis_learn import _native


SQUARE = "(program (return (mul (param.get p0) (param.get p0))))"
BRANCH = "(program (return (select (le $index (int 0)) (param.get p0) (param.get p1))))"


def _sample(catalog):
    root = catalog(
        {
            "A000001": [(n, 4) for n in range(-19, 33)],
            "A000002": [(n, 5 if n == -10 else 4) for n in range(-19, 33)],
        }
    )
    reader = _native.CatalogReader(str(root))
    first, second = (json.loads(reader.prompt(f"A00000{i}")) for i in (1, 2))
    base = dict(**first, structure=SQUARE, parent=None, subset=[0], skipped=False)
    requests = [
        dict(base, id=0, attempts={"fast": 0}, skipped=True, secret="private"),
        dict(base, id=1, attempts={"fast": 1, "solver": 2}, subset=list(range(20))),
        dict(base, id=2, attempts={"solver": 4}, structure="(program (return $index))"),
        dict(
            base,
            id=3,
            attempts={"fast": 5},
            subset=list(range(20)),
            entry=second["entry"],
            terms=second["terms"],
        ),
        dict(
            base,
            id=4,
            attempts={"fast": 6, "solver": 7},
            parent=3,
            entry=second["entry"],
            terms=second["terms"],
        ),
    ]
    data = dict(
        opening="opening",
        revision=reader.revision,
        fitting=dict(
            assignment_ids=[4, 2, 1],
            requests=requests,
            dispatch_order=[{"job": i} for i in [0, 1, 5, 6, 7, 4, 7, 2]],
        ),
    )
    return root, data


def test_only_assigned_visible_requests_in_dispatch_order(catalog):
    root, data = _sample(catalog)
    selected = q._cohort(data, _native.CatalogReader(str(root)))
    assert [c["entry"] for c in selected] == ["A000002", "A000001"]
    assert [c["retry"] for c in selected] == [True, False]
    assert [c["subset"] for c in selected] == [[0], list(range(20))]
    assert all(len(c["terms"]) == 20 and not c["known"] for c in selected)
    assert all(not {"secret", "attempts", "binding", "parent"}.intersection(c) for c in selected)
    for ids in ([4, 2], [1, 2, 4], [4, 2, 1, 4], [0, 2, 1], [True, 2, 4]):
        bad = deepcopy(data)
        bad["fitting"]["assignment_ids"] = ids
        with pytest.raises(ValueError):
            q._cohort(bad, _native.CatalogReader(str(root)))
    data["fitting"]["requests"][1]["terms"] += [["17", "4"]]
    with pytest.raises(ValueError):
        q._cohort(data, _native.CatalogReader(str(root)))


def test_different_constants_need_independent_qualification(catalog):
    root, data = _sample(catalog)
    reader = _native.CatalogReader(str(root))
    case = dict(q._cohort(data, reader)[1], structure=BRANCH)
    fit = dict(id=case["id"], status="verified", full=True)
    # Both answers match all visible positions, but the branch switches on the next index.
    good = q._audit(reader, case, dict(fit, binding=["4", "4"]))
    bad = q._audit(reader, case, dict(fit, binding=["4", "5"]))
    assert good["eligible"] and not bad["eligible"]
    assert good["held_out"] == 32 and bad["matched"] == 20
    with pytest.raises(ValueError, match="visible"):
        q._audit(reader, case, dict(fit, binding=["4", "5"], full=False))
    with pytest.raises(ValueError, match="visible"):
        q._audit(reader, dict(case, structure=SQUARE), dict(fit, binding=["5"]))


def test_paired_differences_only_count_the_requested_subset():
    eligible = {"reference": {0, 1, 4}, "cv100_z3": {1, 2, 5}}
    assert q._paired(range(4), eligible) == dict(
        both=1, reference_only=1, candidate_only=1, neither=1
    )
    assert q._paired([2, 3], eligible) == dict(
        both=0, reference_only=0, candidate_only=1, neither=1
    )


def test_empty_parameterized_cohort_is_inconclusive(tmp_path, catalog):
    root, data = _sample(catalog)
    for request in data["fitting"]["requests"]:
        request["structure"] = "(program (return $index))"
    metrics = q.run(data, root, tmp_path / "private")
    q.validate(metrics, {"metrics": {"assignments": 3, "retries": 1}})
    assert metrics["status"] == "inconclusive" and metrics["n"] == 0
    assert metrics["without_parameters"] == 3
    for arm in metrics["arms"].values():
        assert arm["eligible_per_assigned"] is None and arm["eligible_per_full"] is None


def test_real_engines_and_reuse_of_sealed_visible_work(tmp_path, catalog, monkeypatch):
    pytest.importorskip("cvc5")
    from assessment.solver import replay

    if not hasattr(_native, "trial_fit"):
        pytest.skip("trial extension required")
    root, data = _sample(catalog)
    private = tmp_path / "private"
    capture = {"metrics": {"assignments": 3, "retries": 1}}
    metrics = q.run(data, root, private)
    q.validate(json.loads(json.dumps(metrics)), capture)
    assert metrics["n"] == 2 and metrics["without_parameters"] == metrics["retries"] == 1
    assert metrics["paired"] == dict(both=1, reference_only=0, candidate_only=0, neither=1)
    assert metrics["reference_calls"] == metrics["paired"]
    assert metrics["arms"]["cv100_z3"]["calls"]["cvc5"] == 2
    assert metrics["arms"]["reference"]["calls"]["z3"] == 2
    for arm in metrics["arms"].values():
        assert arm["verified"] == 2 and arm["full"] == arm["eligible"] == 1
        assert arm["eligible_per_assigned"] == 0.5 and arm["eligible_per_full"] == 1
    assert all(s not in json.dumps(metrics) for s in ("A000", "(program ", "terms", "private"))
    monkeypatch.setattr(replay._Worker, "start", lambda *_: pytest.fail("unexpected solver launch"))
    assert q.run(data, root, private) == metrics
    for path, bad in [
        (("retries",), 2),
        (("n",), 3),
        (("paired", "both"), 0),
        (("reference_calls", "both"), 0),
        (("changed_bindings", "reference_only"), 1),
        (("arms", "cv100_z3", "eligible_per_full"), 0),
        (("arms", "cv100_z3", "eligible_per_full"), True),
        (("arms", "reference", "full"), True),
        (("arms", "reference", "outcomes", "verified"), 1),
    ]:
        altered = deepcopy(metrics)
        target = altered
        for k in path[:-1]:
            target = target[k]
        target[path[-1]] = bad
        with pytest.raises(ValueError):
            q.validate(altered, capture)
    with pytest.raises(ValueError, match="incompatible"):
        q.run(dict(data, opening="other"), root, private)
    path = next(private.rglob("000000.json"))
    receipt = json.loads(path.read_text())
    receipt["rows"][0]["full"] = True
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="receipt"):
        q.run(data, root, private)
