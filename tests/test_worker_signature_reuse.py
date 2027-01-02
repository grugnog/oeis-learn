"""Independent cache dependencies for comparisons, recipients and successors."""

import json
from contextlib import closing

import pytest

from fixtures.admission import fitted, indexed, proposal
from fixtures.drivers import drain_run
from oeis_learn import _native, qualification, rewrite
from oeis_learn.tested import TestedStore as Store, encode

ENTRY = "A000001"
PADDED = "(program (return (add $index (int 0))))"


def check(store, root, index, snapshot, source=PADDED):
    group = fitted(index, snapshot, proposal(structure=source))
    delta = group.advance(20)
    verifier = qualification.OriginalVerifier(root, snapshot, store)
    comparison = rewrite.advance_comparison(verifier.reader, group, delta, None, 256, cache=store)
    result = verifier.start(group).advance(256)
    qualification.observe_extensions(store, group, result["checks"])
    return comparison, result


def test_shared_qualification_separate_comparisons_and_source_repair(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(130)]})
    index, snapshot = indexed(root, tmp_path / "visible")
    path = tmp_path / "cache.sqlite"
    with closing(Store(path)) as store:
        for op, reused in [("add", False), ("sub", True), ("add", True)]:
            comparison, result = check(store, root, index, snapshot, f"(program (return ({op} $index (int 0))))")
            assert comparison["accepted"]
            assert result["checks"][ENTRY]["matched"] == 130
            assert bool(result["reused"]) is reused
        assert store.stats["recipient.misses"] == 1
        assert store.stats[rewrite.FULL_COMPARISON + ".misses"] == 2
        assert comparison["positions"] == 0 and comparison["reused"] == 1

    with closing(Store(path)) as store:
        assert check(store, root, index, snapshot)[1]["checks"][ENTRY]["eligible"]
        assert store.stats["recipient.durable_hits"] == 1
        obj, = (root / "git-bfiles").iterdir()
        obj.rename(root / "saved")
        comparison, result = check(store, root, index, snapshot)
        assert not comparison["accepted"] and not result["reused"]
        assert result["checks"][ENTRY]["stop_reason"] == "source_unavailable"
        (root / "saved").rename(obj)
        assert check(store, root, index, snapshot)[1]["checks"][ENTRY]["eligible"]


def test_worker_reuses_pass_after_restart_without_duplicate_training(catalog, tmp_path):
    from oeis_learn.run import Run

    root = catalog({ENTRY: [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    for number in range(2):
        with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
            # Force a second worker visit to exercise the persisted worker
            # cache. The ordinary shared screen satisfies this before dispatch.
            run.archive.share_screens = False
            run.submit(json.loads(run.reader.prompt(ENTRY)), "(program (return $index))")
            drain_run(run, learn=False)
            assert len(run.archive.examples[ENTRY]) == 1
            assert run.archive.stats()["reused"] == number


def test_archived_slots_must_match_frozen_literals():
    structure = "(program (return (add (param.get p0) (param.get p0))))"
    frozen = json.loads(_native.frozen_package(structure, ["7"]))
    wasm = bytes(frozen["wasm"])
    _native.validate_frozen(structure, ["7"], wasm, frozen["literals"])
    with pytest.raises(ValueError, match="misaligned_binding"):
        _native.validate_frozen(structure, ["8"], wasm, frozen["literals"])


def test_corrupt_stage_rechecks_only_that_stage(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(-5, 25)]})
    index, snapshot = indexed(root, tmp_path / "visible")
    path = tmp_path / "stages.sqlite"
    with closing(Store(path, fingerprint=lambda _: b"x")) as store:
        expected = check(store, root, index, snapshot)[1]["checks"]
        assert expected[ENTRY]["extension_observation"]["prediction"]["index"] == "25"
        keys = {json.loads(k)[1]: k for k in store.hot}
        assert keys.keys() == {rewrite.FULL_COMPARISON, "recipient", "successor/v1"}
    for stage, key in keys.items():
        with closing(Store(path, fingerprint=lambda _: b"x")) as store:
            store.db.execute("UPDATE completed SET value=? WHERE identity=?", (encode({"bad": True}), key))
            comparison, result = check(store, root, index, snapshot)
            assert result["checks"] == expected
            assert comparison["accepted"]
            assert store.stats[stage + ".conflicts"] == 1
            for other in keys.keys() - {stage}:
                assert store.stats[other + ".durable_hits"] == 1


def test_unsettled_pair_cannot_serve_as_an_exact_cached_hit(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(40)]})
    index, snapshot = indexed(root, tmp_path / "visible")
    path = tmp_path / "store"
    with closing(Store(path)) as store:
        expected = check(store, root, index, snapshot)[1]["checks"][ENTRY]
        key, = [json.loads(k)[2] for k in store.hot if json.loads(k)[1] == "recipient"]
        saved = store.get("recipient", key)
        store.reject("recipient", key, saved)
        store.put("recipient", key, dict(saved, first_unresolved=39))
    with closing(Store(path)) as store:
        comparison, result = check(store, root, index, snapshot)
        assert comparison["reused"] == 1 and not result["reused"]
        assert result["checks"][ENTRY] == expected and result["positions"] == 40
        assert store.stats["recipient.invalid"] == 1
