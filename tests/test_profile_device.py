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

def test_training_clock_and_correlations(tmp_path, profile_cli):
    import json
    def record(cat, name, t, args=None):
        return dict(cat=cat, name=name, ph="X", ts=t, dur=1, tid=2, args=args or {})
    events = [record("user_annotation", f"oeis.anchor.{n}", n*100) for n in range(3)]
    events += [record("cpu_op", "aten::linear", 10, {"Sequence number": 1}),
               record("cpu_op", "backward", 12, {"Sequence number": 1, "Fwd thread id": 2}),
               record("cuda_runtime", "launch", 20, {"correlation": 8}),
               record("kernel", "gemm", 25, {"correlation": 8})]
    path = tmp_path/"training.json"
    window = dict(start_ns=2, end_ns=200000, anchors=[[k, k+2] for k in [0,100000,200000]],
                  updates=[], partial=False)
    path.write_text(json.dumps({"traceEvents":events}))
    result = profile_cli.report.kineto(path, window)
    assert result["linked"] == 1 and result["training"]["autograd_links"] == 1
    path.write_text(json.dumps({"traceEvents":events[1:]}))
    with pytest.raises(ValueError, match="marker"):
        profile_cli.report.kineto(path, window)
    path.write_text('{"traceEvents": [{"name":"truncated"')
    with pytest.raises(ValueError):
        list(profile_cli.report.chrome_events(path))
