import json
import time
from contextlib import closing

import pytest

from oeis_learn import _native
from oeis_learn.tested import TestedStore


@pytest.mark.parametrize("history",[10000,100000])
def test_fixed_probe_stream(tmp_path, history):
    path = tmp_path / "cache.sqlite"
    with closing(TestedStore(path)) as cache:
        cache.db.execute("BEGIN")
        for i in range(history):
            cache.put("history", i, i)
        cache.db.commit()
    key = "(program (return (add $index (param.get p0))))"
    stream = [[["0","2"],["1","3"]], [["0","2"],["1","4"]]]
    _native.clear_tested()
    with closing(TestedStore(path)) as cache:
        for i, terms in enumerate(stream):
            assert cache.get("fit", terms) is None
            outcome, = json.loads(_native.fit_batch([(key,terms)],False))
            cache.put("fit",terms,outcome)
            assert (outcome["outcome"]=="fitted") == (i==0)
        for _ in range(4):
            json.loads(_native.fit_batch([(key,t) for t in stream],False))
    with closing(TestedStore(path)) as cache:
        start = time.monotonic()
        for _ in range(200):
            for t in stream:
                assert cache.get("fit",t) is not None
            assert cache.get("fit",["absent"]) is None
        fit = json.loads(_native.tested_stats())["fit"]
        assert fit["misses"] == 2 and fit["hits"] == 8
        assert cache.stats["fit.rows_examined"] == 2
        print(history, "lookups/s", 600/(time.monotonic()-start), "actual fits", fit["misses"], dict(cache.stats))
