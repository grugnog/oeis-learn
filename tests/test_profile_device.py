import pytest

from fixtures.profile import events


def test_trace_union_and_loss(profile_cli):
    r = profile_cli.report
    result = r.timeline(events(), 0, 100_000_000)
    assert (result["busy_ns"], result["concurrent_ns"], result["idle_ns"]) == (60_000_000, 10_000_000, 40_000_000)
    assert result["gaps"][0]["start_ns"] == 60_000_000
    assert sum(v["busy_ns"] for v in result["activity"]) == 60_000_000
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
    # The public Kineto thread number can be unrelated to the Chrome OS TID.
    events[4]["args"]["Fwd thread id"] = 1
    events.extend([dict(cat="fwdbwd", ph=ph, tid=2, id=4, ts=t) for ph,t in (("s",10),("f",12))])
    path.write_text(json.dumps({"traceEvents":events}))
    assert profile_cli.report.kineto(path, window)["training"]["autograd_links"] == 1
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
        scalar, size, _ = roof.replay(dict(row, shape=[], stride=[]), "cpu")
        scalar()
        assert size > 0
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

def test_scoped_zero_id_roc_region(tmp_path, profile_cli):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(tmp_path / "device_results.db")) as db:
        db.executescript("""
            CREATE TABLE rocpd_string(id,string,guid);
            CREATE TABLE rocpd_event(id,category_id,guid,thread_id,stack_id,parent_stack_id,correlation_id);
            CREATE TABLE rocpd_region(start,end,name_id,event_id,guid);
            CREATE TABLE rocpd_info_kernel_symbol(id,display_name,kernel_name,guid);
            CREATE TABLE rocpd_kernel_dispatch(start,end,kernel_id,event_id,guid);
            CREATE TABLE rocpd_memory_copy(start,end,name_id,size,event_id,guid);
            INSERT INTO rocpd_string VALUES (1,'HIP_API',1),(2,'hipLaunchKernel',1),
                (3,'oeis.anchor.0',1),(4,'oeis.anchor.1',1),(5,'oeis.anchor.2',1);
            INSERT INTO rocpd_region VALUES (0,1,3,NULL,1),(50,51,4,NULL,1),(100,101,5,NULL,1),(1,30,2,1,1);
            INSERT INTO rocpd_event VALUES (1,1,1,7,13,0,0),(2,2,1,7,50,13,0);
            INSERT INTO rocpd_info_kernel_symbol VALUES (1,NULL,'matrix',1);
            INSERT INTO rocpd_kernel_dispatch VALUES (15,65,1,2,1);
        """)
    gate = dict(start_ns=1000, end_ns=1100, anchors=[[1000,1000],[1050,1050],[1100,1100]])
    result = profile_cli.report.rocm(tmp_path, gate)
    assert result["linked"] == 1 and result["launch_delay_ns"]["min"] == -15
    assert result["busy_ns"] == result["idle_ns"] == 50
