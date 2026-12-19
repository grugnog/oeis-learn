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

@pytest.mark.parametrize("operator", ["projection", "attention", "normalization", "embedding", "adamw"])
def test_calibration_gradients(profile_cli, operator):
    import profile_roofline as roof
    import torch
    row = dict(operator=operator, grad=True, dtype="float32", shape=[2, 3, 8], stride=[24, 8, 1],
               heads=2, outputs=8, bias=True, vocab=32, calls=4, padding=1, flops=100)
    if operator == "embedding":
        row.update(shape=[2, 3], stride=[3, 1])
    torch.manual_seed(10)
    op, traffic, params = roof.replay(row, "cpu")
    assert traffic > 0
    before = params[0].detach().clone()
    op()
    assert any(p.grad is not None for p in params)
    if operator == "adamw":
        assert not torch.equal(params[0], before)
    assert roof.trials(op, lambda: None, 0)["status"] == "truncated"
    with pytest.raises(ValueError):
        roof.replay(dict(row, stride=[1 << 40, 1]), "cpu")


def test_two_limits_and_missing_traffic(profile_cli):
    import profile_review as review
    result = review.roofline(work=100, ideal=50, seconds=1, compute=1000, bandwidth=100)
    assert result["roof"] == 200 and result["ideal_intensity"] == 2
    assert result["measured_fraction"] is None and result["ideal_fraction"] == .5
    assert review.roofline(100, 50, .1, 1000, 100, measured=60)["above_reference"]
    assert review.roofline(0, 50, .5, 0, 100)["bytes_s"] == 100
