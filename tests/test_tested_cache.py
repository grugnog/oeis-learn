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
