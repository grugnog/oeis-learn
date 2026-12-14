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
            return cache.put("fit", ["same"], {"winner": i})

    with ThreadPoolExecutor(max_workers=4) as pool:
        winners = list(pool.map(insert, range(8)))
    assert all(w == winners[0] for w in winners)
    with closing(open_store()) as cache:
        cache.put("fit", ["other"], False)
        assert cache.get("fit", ["other"]) is False
        assert cache.get("fit", ["same"]) == winners[0]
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
