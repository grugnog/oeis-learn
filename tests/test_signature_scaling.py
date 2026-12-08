import json
import time
from contextlib import closing

import pytest

from oeis_learn import _native
from oeis_learn.tested import TestedStore as Store


@pytest.mark.parametrize("history", [10000, 100000])
def test_fixed_probe_stream(tmp_path, history, capsys):
    path = tmp_path / "cache.sqlite"
    with closing(Store(path)) as cache:
        cache.db.execute("BEGIN")
        for i in range(history):
            cache.put("history", i, i)
        cache.db.commit()
    key = "(program (return (add $index (param.get p0))))"
    stream = [[["0", "2"], ["1", "3"]], [["0", "2"], ["1", "4"]]]
    _native.clear_tested()
    with closing(Store(path)) as cache:
        for i, terms in enumerate(stream):
            assert cache.get("fit", terms) is None
            (outcome,) = json.loads(_native.fit_batch([(key, terms)], False))
            cache.put("fit", terms, outcome)
            assert (outcome["outcome"] == "fitted") == (i == 0)
        for _ in range(4):
            json.loads(_native.fit_batch([(key, t) for t in stream], False))
    with closing(Store(path)) as cache:
        start = time.monotonic()
        for i in range(600):
            assert cache.get("history", i) == i
        cold_rate = 600 / (time.monotonic() - start)
        start = time.monotonic()
        for _ in range(200):
            for t in stream:
                assert cache.get("fit", t) is not None
            assert cache.get("fit", ["absent"]) is None
        fit = json.loads(_native.tested_stats())["fit"]
        assert fit["misses"] == 2 and fit["hits"] == 8
        assert cache.stats["fit.rows_examined"] == 2
        warm_rate = 600 / (time.monotonic() - start)
        package = "(program (return (add $index (int 1))))"
        for _ in range(3):
            _native.visible_batch([(package, t) for t in stream])
        visible = json.loads(_native.tested_stats())["visible"]
        assert visible["misses"] == 2 and visible["avoided_calls"] == 8
        with capsys.disabled():
            print(
                f"history={history} cold/s={cold_rate:.0f} warm/s={warm_rate:.0f} "
                f"fit_calls={fit['misses']} fits_avoided={fit['avoided_calls']} "
                f"visible_calls=4 visible_calls_avoided={visible['avoided_calls']} "
                f"fingerprint_rows={cache.stats['fit.rows_examined']} unrelated_rows=0"
            )
