import json
from contextlib import closing

from oeis_learn import _native
from oeis_learn.rewrite import review
from oeis_learn.run import Run
from oeis_learn.tested import TestedStore as Store


def test_shared_qualification_separate_comparisons_and_source_repair(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(130)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    path = tmp_path / "cache.sqlite"
    guest = _native.guest_bytes()

    def attempt(cache, op):
        structure = f"(program (return ({op} $index (int 0))))"
        return review(
            reader,
            prompt,
            structure,
            [],
            json.loads(_native.frozen_package(structure, [])),
            guest,
            cache=cache,
        )

    with closing(Store(path)) as cache:
        for op in ["add", "sub", "add"]:
            assert attempt(cache, op)["qualification"]["matched"] == 130
        assert cache.stats["qualification.misses"] == 1
        assert cache.stats["comparison.misses"] == 2
        assert cache.stats["comparison.avoided_calls"] == 260
    with closing(Store(path)) as cache:
        assert attempt(cache, "add")["qualification"]["eligible"]
        assert cache.stats["qualification.durable_hits"] == 1
        (obj,) = (root / "git-bfiles").iterdir()
        obj.rename(root / "saved")
        assert attempt(cache, "add")["qualification"]["stop_reason"] == "source_unavailable"
        (root / "saved").rename(obj)
        assert attempt(cache, "add")["qualification"]["eligible"]


def test_worker_reuses_pass_after_restart_without_duplicate_training(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    for number in range(2):
        with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
            run.submit(json.loads(run.reader.prompt("A000001")), "(program (return $index))")
            run.drain(learn=False)
            assert len(run.archive.training_rows["A000001"]) == 1
            if number:
                assert run.workers.tested_metrics["qualification.avoided_calls"] == 24


def test_changing_each_stage_context_causes_a_miss(catalog, tmp_path, monkeypatch):
    from oeis_learn import rewrite

    root = catalog({entry: [(i, i) for i in range(30)] for entry in ("A000001", "A000002")})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    guest = bytes(_native.guest_bytes())
    source = "(program (return (add $index (param.get p0))))"

    def run(cache, *, p=prompt, value="0", g=guest, fuel=None):
        exe = json.loads(_native.frozen_package(source, [value]))
        if fuel:
            exe["rules"]["fuel"] = fuel
        return review(reader, p, source, [value], exe, g, cache=cache)

    with closing(Store(tmp_path / "cache.sqlite")) as cache:
        run(cache)
        run(cache, p=json.loads(reader.prompt("A000002")))
        run(cache, value="2")
        # A custom section changes the guest identity while preserving its behavior.
        run(cache, g=guest + b"\x00\x02\x01x")
        run(cache, fuel=1000000)
        import pytest

        with pytest.raises(ValueError, match="prompt"):
            run(cache, p=dict(prompt, terms=[["0", "2"], *prompt["terms"][1:]]))
        assert cache.stats["qualification.misses"] == 6
        with monkeypatch.context() as patch:
            patch.setattr(rewrite, "COMPARISON_POLICY", "comparison-test/v2")
            before = cache.stats["comparison.misses"]
            run(cache)
            assert cache.stats["comparison.misses"] == before + 1
        with monkeypatch.context() as patch:
            from oeis_learn.qualification import PREVIOUS_POLICY

            patch.setattr(rewrite, "POLICY", PREVIOUS_POLICY)
            previous = run(cache)
            assert previous["qualification"]["policy"] == PREVIOUS_POLICY
        import sqlite3

        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.execute(
                "UPDATE entries SET metadata=json_set(metadata,'$.domain','infinite') WHERE aid='A000001'"
            )
        before = cache.stats["qualification.misses"], cache.stats["comparison.misses"]
        run(cache)
        assert (cache.stats["qualification.misses"], cache.stats["comparison.misses"]) == (
            before[0] + 1,
            before[1] + 1,
        )
