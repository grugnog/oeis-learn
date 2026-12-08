import json
from contextlib import closing

from oeis_learn import _native
from oeis_learn.run import Run
from oeis_learn.rewrite import review
from oeis_learn.tested import TestedStore


def test_shared_qualification_separate_comparisons_and_source_repair(catalog, tmp_path):
    root = catalog({"A000001": [(i,i) for i in range(130)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    path = tmp_path / "cache.sqlite"
    guest = _native.guest_bytes()
    def attempt(cache, op):
        structure = f"(program (return ({op} $index (int 0))))"
        return review(reader, prompt, structure, [], json.loads(_native.frozen_package(structure, [])), guest, cache=cache)
    with closing(TestedStore(path)) as cache:
        for op in ["add","sub","add"]:
            assert attempt(cache, op)["qualification"]["matched"] == 130
        assert cache.stats["qualification.misses"] == 1
        assert cache.stats["comparison.misses"] == 2
        assert cache.stats["comparison.avoided_calls"] == 260
    with closing(TestedStore(path)) as cache:
        assert attempt(cache, "add")["qualification"]["eligible"]
        assert cache.stats["qualification.durable_hits"] == 1
        obj, = (root/"git-bfiles").iterdir()
        obj.rename(root/"saved")
        assert attempt(cache,"add")["qualification"]["stop_reason"] == "source_unavailable"
        (root/"saved").rename(obj)
        assert attempt(cache, "add")["qualification"]["eligible"]


def test_worker_reuses_pass_after_restart_without_duplicate_training(catalog,tmp_path):
    root = catalog({"A000001": [(i,i) for i in range(24)]})
    state = tmp_path/"state"
    for number in range(2):
        with Run(root,state,"cpu",solver_workers=1,check_workers=1) as run:
            run.submit(json.loads(run.reader.prompt("A000001")), "(program (return $index))")
            run.drain(learn=False)
            assert len(run.archive.training_rows["A000001"]) == 1
            if number:
                assert run.workers.tested_metrics["qualification.avoided_calls"] == 24
