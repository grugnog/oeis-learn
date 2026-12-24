import json
from collections import Counter
from contextlib import closing

import pytest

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
            compare=True,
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
        return review(reader, p, source, [value], exe, g, cache=cache, compare=True)

    with closing(Store(tmp_path / "cache.sqlite")) as cache:
        run(cache)
        run(cache, p=json.loads(reader.prompt("A000002")))
        run(cache, value="2")
        # A custom section changes the guest identity while preserving its behavior.
        run(cache, g=guest + b"\x00\x02\x01x")
        run(cache, fuel=1000000)
        with pytest.raises(ValueError, match="prompt"):
            run(cache, p=dict(prompt, terms=[["0", "2"], *prompt["terms"][1:]]))
        assert cache.stats["qualification.misses"] == 6
        with monkeypatch.context() as patch:
            patch.setattr(rewrite, "COMPARISON_POLICY", "comparison-test/v2")
            before = cache.stats["comparison.misses"]
            run(cache)
            assert cache.stats["comparison.misses"] == before + 1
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


def test_traced_indexed_visible_then_untraced_admission(catalog, tmp_path, monkeypatch):
    from oeis_learn import workers
    from oeis_learn.matching import prepare_index

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    index, _ = prepare_index(str(root), tmp_path, reader.revision, lambda: False)
    structure = "(program (return $index))"
    job = dict(cursor=1, prompt=json.loads(reader.prompt("A000001")),
               fit=dict(structure=structure, assignment=[], ground=structure),
               executable=json.loads(_native.frozen_package(structure, [])))
    messages = iter([("visible", [dict(job, index_path=index, probe_serial=1)], True),
                     ("visible", [job], False), ("admit", [job], False)])
    replies = []
    class Pipe:
        def recv(self):
            try:
                return next(messages)
            except StopIteration:
                raise EOFError from None
        def send(self, reply):
            replies.append(reply)
        def close(self):
            pass
    monkeypatch.setattr(workers.signal, "signal", lambda *_: None)
    workers.worker(Pipe(), str(root), workers.native_stage)
    results = [data[0] for event, data, _ in replies if event == "done"]
    assert len(results) == 3 and all(r is not None for r in results)
    assert results[2][0]["qualification"]["eligible"]
    finishes = [timing for event, _, timing in replies if event == "done"]
    assert finishes[0][0] > 0 and finishes[0][1] >= 0
    # Ordinary replies carry end timestamps, without diagnostic probe counts.
    assert all(type(stamp) is int and stamp > 0 for stamp in finishes[1:])
    delivered = Counter()
    for event, data, _ in replies:
        if event == "tested_metrics":
            delivered.update(data)
    stats = json.loads(_native.tested_stats())
    assert delivered["visible.completed_calls"] > 0
    assert delivered == Counter({f"{stage}.{name}": count for stage, values in stats.items()
                                 for name, count in values.items() if count})


def test_repeated_loop_witness_survives_restart(catalog, tmp_path, monkeypatch):
    from oeis_learn.workers import archived_witness, audit_job
    root = catalog({"A000001": [(i, 1) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    structure = "(program (local $b0 bigint) (local $c0 control) (loop $c0 (control 1) (set $b0 (add (get $b0) (int 1)))) (return (get $b0)))"
    job = dict(prompt=json.loads(reader.prompt("A000001")), fit=dict(structure=structure, assignment=[]),
               executable=json.loads(_native.frozen_package(structure, [])))
    called = []
    witness = _native.stateful_witness
    def count(*args, **kwargs):
        called.append(args)
        return witness(*args, **kwargs)
    monkeypatch.setattr(_native, "stateful_witness", count)
    results = []
    for _ in range(2):
        with Run(root, tmp_path / "loop-state", "cpu") as run, closing(Store(tmp_path / "loop.sqlite")) as cache:
            for _ in range(2):
                evidence, _ = audit_job(reader, job, cache=cache)
                run.verified(evidence)
                results.append(evidence["loop_witness"])
            assert len(run.archive.training_rows["A000001"]) == 1
    assert len(called) == 1 and results == [results[0]] * 4
    with Run(root, tmp_path / "loop-state", "cpu") as run:
        from random import Random
        run.submit(job["prompt"], "(program (return (int 1)))")
        run.drain(learn=False)
        assert len(run.archive.training_rows["A000001"]) == 2
        list(run.archive.sample_examples(Random(1), 1))
        assert run.archive.loop_pools["A000001"] and not run.workers.depth("stateful")
        frozen = job["executable"]
        exhausted = dict(frozen["rules"], fuel=1)
        archived = dict(structure=structure, assignment=job["fit"]["assignment"], wasm=bytes(frozen["wasm"]),
                        literals=frozen["literals"], indices=[p[0] for p in job["prompt"]["terms"]],
                        guest=_native.guest_bytes(), rules=exhausted)
        assert archived_witness(archived, None) is None
        with pytest.raises(ValueError, match="misaligned_binding"):
            archived_witness(dict(archived, wasm=b"bad"), None)


def test_archived_slots_must_match_frozen_literals():
    structure = "(program (return (add (param.get p0) (param.get p0))))"
    frozen = json.loads(_native.frozen_package(structure, ["7"]))
    wasm = bytes(frozen["wasm"])
    _native.validate_frozen(structure, ["7"], wasm, frozen["literals"])
    with pytest.raises(ValueError, match="misaligned_binding"):
        _native.validate_frozen(structure, ["8"], wasm, frozen["literals"])


def test_corrupt_stage_rechecks_only_that_stage(catalog, tmp_path):
    from oeis_learn.tested import encode
    root = catalog({"A000001": [(i, i) for i in range(-5, 25)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    s = "(program (return (add $index (int 0))))"
    exe = json.loads(_native.frozen_package(s, []))
    path = tmp_path / "stages.sqlite"
    def audit(store):
        return review(reader, prompt, s, [], exe, _native.guest_bytes(), compare=True, cache=store)
    with closing(Store(path, fingerprint=lambda _: b"x")) as store:
        expected = audit(store)["qualification"]
        assert expected["possible_extension"]["index"] == "25"
        keys = {json.loads(k)[1]: k for k in store.hot}
    for stage in ("comparison", "qualification", "extension"):
        with closing(Store(path, fingerprint=lambda _: b"x")) as store:
            store.db.execute("UPDATE completed SET value=? WHERE identity=?", (encode({"bad": True}), keys[stage]))
            assert audit(store)["qualification"] == expected
            assert store.stats[stage+".conflicts"] == 1
            for other in keys.keys() - {stage}:
                assert store.stats[other+".durable_hits"] == 1
    assert "25" in json.loads(keys["extension"])[2]
    assert list(map(str, range(-5, 25))) in json.loads(keys["qualification"])[2]


def test_unsettled_pair_cannot_serve_as_an_exact_cached_hit(catalog, tmp_path):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(24)]})))
    prompt = json.loads(reader.prompt("A000001"))
    s = "(program (return (add $index (int 0))))"
    exe = json.loads(_native.frozen_package(s, []))

    class Stale(Store):
        def get(self, stage, key):
            if stage == "comparison":
                return {"disposition": "inconclusive"}
            return super().get(stage, key)

    with closing(Stale(tmp_path / "cache")) as cache:
        result = review(reader, prompt, s, [], exe, _native.guest_bytes(), compare=True, cache=cache)
    assert result["rewrite"]["coverage"]["mode"] == "fresh"
    assert result["rewrite"]["disposition"] == "agreement"
    assert result["qualification"]["eligible"]
