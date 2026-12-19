import pytest

from fixtures.profile import events


def test_trace_union_and_loss(profile_cli):
    r = profile_cli.report
    result = r.timeline(events(), 0, 100_000_000)
    assert (result["busy_ns"], result["concurrent_ns"], result["idle_ns"]) == (60_000_000, 10_000_000, 40_000_000)
    assert result["gaps"][0]["start_ns"] == 60_000_000
    assert r.timeline(events(), 0, 100_000_000, lost=True)["idle_ns"] is None
    assert r.timeline([], 0, 100)["unknown_ns"] == 100
    assert r.timeline(events(), 10, 90)["busy_ns"] == 80
    api = dict(kind="api", name="hipLaunch", start=0, end=20, key=0, issuer=7, stack=42)
    kernel = dict(kind="kernel", name="gemm", start=10, end=30, key=0, issuer=7, parent=42)
    got = r.timeline([api, kernel, dict(api, issuer=8)], 0, 100)
    assert got["linked"] == 1 and got["launch_delay_ns"]["min"] == -10
    got = r.timeline([api, kernel, api], 0, 100)
    assert got["linked"] == 0
    assert r.timeline([dict(kernel, start=i*20_000_000, end=i*20_000_000+20)
                       for i in range(45)], 0, 900_000_000)["significant_gaps"] == 45
