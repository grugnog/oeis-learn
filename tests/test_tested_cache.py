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


def test_detachable_read_only_seed_checks_exact_identity(tmp_path):
    source = tmp_path / "completed.sqlite"
    current = tmp_path / "history" / "tested.sqlite"
    common = dict(fingerprint=lambda key: b"same")
    with closing(Store(source, **common)) as cache:
        cache.put("compare", ["old","limits"], False)
    original = source.read_bytes()
    with closing(Store(current, seed=source, **common)) as cache:
        assert cache.get("compare", ["old","limits"]) is False
        assert cache.get("compare", ["changed","limits"]) is None
        cache.put("compare", ["new"], True)
    assert source.read_bytes() == original
    source.rename(tmp_path / "offline")
    with closing(Store(current, seed=source, **common)) as cache:
        assert cache.get("compare", ["new"]) is True
        assert cache.get("compare", ["old","limits"]) is None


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


def test_seed_conflict_is_repaired_once_even_without_hot_entries(tmp_path):
    seed, path = tmp_path / "seed", tmp_path / "local"
    opts = dict(fingerprint=lambda key: b"collision", entries=0)
    with closing(Store(seed, **opts)) as prior:
        for k in ("disagree", "damaged", "other"):
            prior.put("fit", k, 1)
        prior.db.execute("UPDATE completed SET value=x'FF' WHERE CAST(identity AS TEXT) LIKE '%damaged%'")
    before = seed.read_bytes()
    with closing(Store(path, **opts)) as first:
        first.put("fit", "disagree", 2)
    with closing(Store(path, seed=seed, **opts)) as second, closing(Store(path, seed=seed, **opts)) as observer:
        for key in ("disagree", "damaged"):
            assert second.get("fit", key) is None
            second.put("fit", key, 3)
            assert observer.get("fit", key) == 3
            assert second.get("fit", key) == 3
        assert second.get("fit", "other") == 1
    with closing(Store(path, seed=seed, **opts)) as again:
        assert [again.get("fit", k) for k in ("disagree", "damaged", "other")] == [3, 3, 1]
    assert before == seed.read_bytes()


def test_late_rejection_never_deletes_concurrent_repair(tmp_path):
    opts = dict(fingerprint=lambda _: b"same", entries=1)
    path = tmp_path/"store"
    with closing(Store(path, **opts)) as a, closing(Store(path, **opts)) as b:
        stale = a.put("qualification", "one", {"matched":-1})
        b.reject("qualification", "one", stale)
        b.put("qualification", "one", {"matched":4})
        a.reject("qualification", "one", stale)
        assert a.get("qualification", "one") == {"matched":4}
