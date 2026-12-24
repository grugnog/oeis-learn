from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

from oeis_learn.tested import TestedStore as Store


def test_collision_concurrency_eviction_and_restart(tmp_path):
    path = tmp_path / "tested.sqlite"

    def open_store():
        return Store(path, fingerprint=lambda key: b"x" * 16, entries=1, budget=256)

    simultaneous = Barrier(4)

    def insert(i):
        simultaneous.wait(timeout=10)
        with closing(open_store()) as cache:
            return cache.put("fit", ["same"], {"winner": 7})

    with ThreadPoolExecutor(max_workers=4) as pool:
        winners = list(pool.map(insert, range(8)))
    assert winners == [{"winner": 7}] * 8
    with closing(open_store()) as cache:
        cache.put("fit", ["other"], False)
        assert cache.get("fit", ["other"]) is False
        assert cache.get("fit", ["same"]) == winners[0]
        cache.put("fit", ["same"], {"winner": 9})
        assert cache.get("fit", ["same"]) is None
        assert cache.get("fit", ["other"]) is False
        cache.put("fit", ["large"], "a" * 512)
        assert cache.get("fit", ["large"]) is None
        assert any(
            "SEARCH" in row[3]
            for row in cache.db.execute(
                "EXPLAIN QUERY PLAN SELECT identity,value FROM completed WHERE fingerprint=?", (b"x" * 16,)
            )
        )


def test_historical_pair_lookup_checks_policy_and_both_bindings(tmp_path):
    with closing(Store(tmp_path / "cache", fingerprint=lambda key: b"collision", entries=0)) as cache:
        key = ["frozen-comparison/v1", ["left", "0"], ["right", "1"], ["-2", "5"]]
        cache.put("comparison", key, {"disposition": "rejected"})
        for i, value in enumerate(["changed", ["left", "1"], ["right", "0"], ["5", "-2"]]):
            other = key.copy()
            other[i] = value
            assert cache.get("comparison", other) is None
        assert cache.get("comparison", key)["disposition"] == "rejected"


def test_fit_key_covers_full_visible_context_and_chosen_positions():
    from oeis_learn import _native
    from oeis_learn.workers import native_stage
    import json
    source = "(program (return (param.get p0)))"
    _native.clear_tested()
    for n in ("8", "8", "9"):
        job = dict(structure=source, prompt={"terms": [["-1", "7"], ["1", n]]}, subset=[0])
        assert native_stage(None, "fast", [job])[0]["assignment"] == ["7"]
    stats = json.loads(_native.tested_stats())["fit"]
    assert stats["misses"] == 2 and stats["hits"] == 1


def test_late_rejection_never_deletes_concurrent_repair(tmp_path):
    opts = dict(fingerprint=lambda _: b"same", entries=1)
    path = tmp_path/"store"
    with closing(Store(path, **opts)) as a, closing(Store(path, **opts)) as b:
        stale = a.put("qualification", "one", {"matched":-1})
        b.reject("qualification", "one", stale)
        b.put("qualification", "one", {"matched":4})
        a.reject("qualification", "one", stale)
        assert a.get("qualification", "one") == {"matched":4}


def test_structural_verdict_separates_every_dependency(tmp_path):
    import copy
    import json
    from oeis_learn import rewrite

    class Reader:
        def comparison_inputs(self, entry, revision):
            return json.dumps(dict(indices=["0", "1"], source_id="a", domain="finite",
                                   published=2, supplemental=0))

    side = dict(structure="x", assignment=["4"], executable=dict(wasm=[1], rules={"fuel": 40}))
    pair = dict(version="typed-rewrite/v5", rules=["add-zero", "strict-cost"], original=side,
                proposed=dict(side, structure="y"), guest_sha256="guest")
    key, _ = rewrite.comparison_key(Reader(), "A000001", "r", pair)
    path = tmp_path / "cache.sqlite"
    def opened():
        return closing(Store(path, fingerprint=lambda _: b"x"))
    with opened() as cache:
        cache.put("comparison", key, {"result": "rejected"})
    with opened() as cache:
        assert cache.get("comparison", key)["result"] == "rejected"
        for path, replacement in [
            ((0,), "other-policy"), ((1,), "typed-rewrite/v4"), ((2,), key[2][::-1]),
            ((3, "assignment"), ["5"]), ((4, "assignment"), ["7"]),
            ((3, "structure"), "z"), ((4, "structure"), "x"),
            ((3, "executable", "rules", "fuel"), 100), ((5,), "another-guest"),
            ((6, "source_id"), "b"), ((6, "domain"), "infinite"),
            ((6, "published"), 1), ((7,), ["1", "0"]),
        ]:
            other = copy.deepcopy(key)
            item = other
            for step in path[:-1]:
                item = item[step]
            item[path[-1]] = replacement
            assert cache.get("comparison", other) is None

def test_structural_cache_orders_fits_interruption_and_policy(catalog, tmp_path, structural_rules):
    import json
    from oeis_learn import _native, rewrite

    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(25)]})))
    prompt = json.loads(reader.prompt("A000001"))
    src = "(program (return (add (param.get p0) (sub $index (param.get p0)))))"
    guest = _native.guest_bytes()
    path = tmp_path / "combined"
    reduced = [name for name in structural_rules if name != "copy-leaf"]
    requests = [(value, rules) for value in ["-4", "2147483648"] for rules in [structural_rules, reduced]]
    interrupted = []

    def request(cache, value, rules, **kw):
        pkg = json.loads(_native.frozen_package(src, [value]))
        return rewrite.review(reader, prompt, src, [value], pkg, guest, rules=rules, cache=cache, compare=True, **kw)

    def fail(*args):
        raise TimeoutError("worker interrupted")

    with closing(Store(path)) as cache:
        first = request(cache, *requests[0], compare_pair=fail, selected=interrupted.append)
        assert first["rewrite"]["retry"] and first["structure"] == src
    prior = {}
    for mode, batch in [("fresh", requests), ("reused", reversed(requests))]:
        with closing(Store(path)) as cache:
            for value, rules in batch:
                result = request(cache, value, rules)
                attempt = result["rewrite"]
                assert attempt["coverage"]["mode"] == mode and attempt["coverage"]["rate"] == 100
                assert attempt["comparison"]["numeric"] == 25
                assert result["structure"] == "(program (return $index))" and result["assignment"] == []
                key = value, tuple(rules)
                check = attempt["comparison"], attempt["trace"], result["qualification"]
                assert check == prior.setdefault(key, check)
    with closing(Store(path)) as cache:
        restored = request(cache, *requests[0], interrupted=interrupted[0]["rewrite"])
        assert restored["rewrite"]["retry"] and restored["structure"] == src
        assert request(cache, *requests[0])["rewrite"]["coverage"]["mode"] == "reused"


def test_live_cache_in_state_history(catalog, tmp_path):
    from pathlib import Path
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source = tmp_path / "state"
    with Run(root, source, "cpu") as run:
        assert Path(run.workers.tested_path) == source / "history/tested-v2.sqlite"
        with closing(Store(run.workers.tested_path)) as store:
            store.put("example", [], 1)


def test_profile_store_costs(tmp_path, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    with closing(Store(tmp_path/"cache", entries=1)) as cache:
        for key in (1, 2):
            cache.put("fit", key, [1])
        assert cache.get("fit", 1) == [1]
        assert cache.get("fit", 1) == [1]
        assert cache.observed["evictions"] >= 1
        for key in ("init_lock_ns", "read_ns", "write_ns", "validation_ns"):
            assert cache.observed[key] > 0


def test_namespace_costs_are_diagnostic_only(tmp_path, monkeypatch):
    for detailed in ("0", "1"):
        monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
        monkeypatch.setenv("OEIS_HANDOFF_METRICS", detailed)
        path = tmp_path / detailed
        with closing(Store(path, entries=0)) as cache:
            for stage in ("qualification", "comparison"):
                cache.put(stage, "private", [1])
                assert cache.get(stage, "private") == [1]
                for field in ("write_bytes", "read_bytes", "validation_cpu_ns", "write_wall_ns"):
                    assert (cache.observed[stage+"."+field] > 0) == (detailed == "1")
            assert "private" not in str(cache.observed)


def test_sql_timing_follows_profile_level(tmp_path, monkeypatch):
    monkeypatch.delenv("OEIS_PHASE_TIMING", raising=False)
    monkeypatch.delenv("OEIS_HANDOFF_METRICS", raising=False)
    path = tmp_path / "store"
    with closing(Store(path)) as cache:
        cache.put("qualification", "a", 1)
        assert cache.observed is None

    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    with closing(Store(path)) as cache:
        assert cache.get("qualification", "a") == 1
        assert "read_ns" in cache.observed
        assert "qualification.read_cpu_ns" not in cache.observed

    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    with closing(Store(path)) as cache:
        cache.put("qualification", "b", 2)
        assert cache.observed["qualification.write_calls"] == 1
        assert cache.observed["qualification.write_bytes"] > 0
        assert "qualification.write_cpu_ns" in cache.observed
        assert cache.observed["write_offcpu_ns"] == max(
            0, cache.observed["write_ns"] - cache.observed["qualification.write_cpu_ns"]
        )
        assert "write_offcpu_ns" in cache.observed
