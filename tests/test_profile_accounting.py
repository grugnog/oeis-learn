import pytest


def test_window_and_metrics(profile_cli):
    r = profile_cli.report
    assert r.clip((-1, 10), (0, 5)) == (0, 5)
    assert r.clip((0, 5), (5, 10)) is None
    assert r.clock_fit([(100, 0, 2), (110, 10, 12), (120, 20, 22)])["offset_ns"] == -99
    with pytest.raises(ValueError):
        r.clock_fit([(100, 0, 1), (110, 100, 101), (120, 20, 21)])
    assert r.ratio(0, 2, "jobs/s")["value"] == 0
    assert r.ratio(1, 0, "jobs/s")["reason"]
    with pytest.raises(ValueError):
        r.histogram_delta([1, 0], [0, 1])
    d = r.histogram_delta([2, 1, 0], [52, 49, 2], censored=1)
    assert d["n"] == 100 and d["p50_ns"] == [0, 1] and d["p95_ns"] == [2, 2]
    assert d["p99_ns"] == [3, None] and d["censored"] == 1
