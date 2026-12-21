"""Use the original submission order. Only successful visible answers can flow forward."""

import json
from copy import deepcopy

import pytest

from assessment.short import admission
from oeis_learn import _native


@pytest.fixture
def capture(catalog):
    root = catalog({"A000001": [(i, i) for i in range(-23, 57, 2)]})
    reader = _native.CatalogReader(str(root))
    structure = "(program (return (add $index (int 0))))"
    job = {
        "prompt": json.loads(reader.prompt("A000001")),
        "fit": {"structure": structure, "assignment": [], "ground": structure},
        "executable": json.loads(_native.frozen_package(structure, [])),
    }
    return root, job


def replay(root, jobs, **options):
    cases = {"jobs": jobs, "revision": "pinned-fixture"}
    return admission.run(cases, 1, catalog=root, **options)


def test_replay_uses_only_prior_visible_positions(capture):
    root, job = capture
    result = replay(
        root,
        [("admit", job), ("visible", job), ("cross_admit", job)],
        repeats=2,
    )
    n = len(job["prompt"]["terms"])
    assert result["work"]["compared"] == result["work"]["qualified"] == 80
    assert result["work"]["reused"] == n
    assert result["work"]["negative_reused"] == 12
    assert result["work"]["admit"] == result["work"]["cross_admit"] == 1
    assert result["profile_cpu_ns"]["compare"] > 0
    assert result["profile_cpu_ns"]["catalog"] > 0
    assert result["profile_cpu_ns"]["json"] > 0
    assert [r["scoped"] for r in result["arms"]] == [False, True, True, False]
    for row in result["arms"]:
        assert row["executions"] == 80 + (0 if row["scoped"] else n)
        assert row["cpu_ns"] > 0
    assert "A000001" not in json.dumps(result)


def test_scope_rejects_old_budget_and_resets_between_regions(capture):
    root, job = capture
    old = deepcopy(job)
    old["executable"]["rules"]["fuel"] = 10_000_000
    cases = {
        "revision": "pinned-fixture",
        "jobs": [("visible", job), ("admit", old), ("admit", job)],
        "order": [1, 2, 1],
    }
    work = admission.run(cases, 1, catalog=root, repeats=1)["work"]
    assert work["reused"] == 0 and work["legacy_positions"] == 40
    assert work["compared"] == work["qualified"] == 80
    cases["revision"] = "other"
    with pytest.raises(ValueError, match="catalog"):
        admission.run(cases, 1, catalog=root, repeats=1)


def test_refuses_visible_held_out_terms(capture):
    root, job = capture
    job["prompt"]["terms"].append(["17", "17"])
    with pytest.raises(ValueError, match="visible"):
        replay(root, [("visible", job), ("admit", job)], repeats=1)


def test_reordered_execution_aborts_comparison(monkeypatch, capture):
    root, job = capture
    execute = _native.execute

    def reordered(ground, indices):
        return execute(ground, list(reversed(indices)))

    monkeypatch.setattr(_native, "execute", reordered)
    with pytest.raises(ValueError, match="position"):
        replay(root, [("visible", job), ("admit", job)], repeats=1)


def test_failed_visible_score_never_seeds_comparison(catalog):
    root = catalog({"A000001": [(i, i + 1) for i in range(40)]})
    reader = _native.CatalogReader(str(root))
    structure = "(program (return (add $index (int 0))))"
    job = {
        "prompt": json.loads(reader.prompt("A000001")),
        "fit": {"structure": structure, "assignment": []},
        "executable": json.loads(_native.frozen_package(structure, [])),
    }
    work = replay(root, [("visible", job), ("admit", job)], repeats=1)["work"]
    assert work["reused"] == 0 and work["compared"] == 40 and work["qualified"] == 1


def test_no_reuse_across_worker_partitions(capture):
    root, job = capture
    cases = {"revision": "pinned-fixture", "jobs": [("visible", job), ("admit", job)]}
    work = admission.run(cases, 2, catalog=root, repeats=1)["work"]
    assert work["reused"] == 0 and work["compared"] == 40


def test_transient_execution_never_becomes_evidence(monkeypatch, capture):
    root, job = capture

    def interrupted(ground, indices):
        return json.dumps([{"index": i, "outcome": "worker_failure"} for i in indices])

    monkeypatch.setattr(_native, "execute", interrupted)
    with pytest.raises(ValueError, match="execution failed"):
        replay(root, [("visible", job), ("admit", job)], repeats=1)
