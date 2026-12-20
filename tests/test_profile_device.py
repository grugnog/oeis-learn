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
            CREATE TABLE rocpd_memory_copy(start,end,name_id,size,event_id,guid,src_agent_id,dst_agent_id);
            CREATE TABLE rocpd_info_agent(id,guid,type);
            INSERT INTO rocpd_info_agent VALUES (10,1,'CPU'),(11,1,'GPU'),(10,2,'GPU');
            INSERT INTO rocpd_string VALUES (1,'HIP_API',1),(2,'hipLaunchKernel',1),
                (3,'oeis.anchor.0',1),(4,'oeis.anchor.1',1),(5,'oeis.anchor.2',1);
            INSERT INTO rocpd_region VALUES (0,1,3,NULL,1),(50,51,4,NULL,1),(100,101,5,NULL,1),(1,30,2,1,1);
            INSERT INTO rocpd_event VALUES (1,1,1,7,13,0,0),(2,2,1,7,50,13,0);
            INSERT INTO rocpd_info_kernel_symbol VALUES (1,NULL,'matrix',1);
            INSERT INTO rocpd_kernel_dispatch VALUES (15,65,1,2,1);
            INSERT INTO rocpd_memory_copy VALUES (30,40,2,32,NULL,1,10,11);
        """)
    gate = dict(start_ns=1000, end_ns=1100, anchors=[[1000,1000],[1050,1050],[1100,1100]])
    result = profile_cli.report.rocm(tmp_path, gate, sealed=True)
    assert result["linked"] == 1 and result["launch_delay_ns"]["min"] == -15
    assert result["busy_ns"] == result["idle_ns"] == 50
    assert result["copy_bytes"] == {"h2d":32}
    # A sealed WAL must be observed without creating or touching a shared
    # memory index in the original capture.
    dbpath = tmp_path / "device_results.db"
    with closing(sqlite3.connect(dbpath)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("UPDATE rocpd_memory_copy SET size=96")
        db.commit()
        before = {p.name:p.read_bytes() for p in tmp_path.iterdir()}
        assert profile_cli.report.rocm(tmp_path, gate, sealed=True)["copy_bytes"] == {"h2d":96}
        assert before == {p.name:p.read_bytes() for p in tmp_path.iterdir()}


def test_gap_link_fence_and_launch_ownership(profile_cli):
    report = profile_cli.report
    ms = 10**6
    def event(kind, name, a, b, **kw):
        return dict(kind=kind, name=name, start=a*ms, end=b*ms, issuer=1, **kw)
    rows = [
        event("kernel", "secret_kernel", 0, 5),
        event("host", "oeis.backward batch=23", 5, 30),
        event("api", "hipStreamSynchronize", 3, 17),
        event("api", "hipEventSynchronize", 12, 20),
        event("api", "hipLaunchKernel", 24, 25, stack=7, key=0),
        event("kernel", "gemm_secret", 28, 32, parent=7, key=0),
        event("copy", "MEMORY_COPY_HOST_TO_DEVICE", 30, 33, size=40),
    ]
    trace = report.timeline(rows, 0, 33*ms)
    gap, = trace["gaps"]
    assert gap["next_api_ns"] == 24*ms and gap["next_return_ns"] == 25*ms
    assert gap["next_rule"] == "issuer_parent" and gap["next_phase"] == "backward"
    assert gap["fence_ns"] == 15*ms and trace["counts"]["fence_ns"] == 17*ms
    assert trace["phase_summed_ns"] == {"backward": 4*ms, "unresolved": 8*ms}
    assert trace["kernel_summed_ns"]["gemm"] == 4*ms
    assert sum(trace["kernel_symbols_ns"].values()) == 9*ms
    assert "secret" not in str(trace)
    assert trace["batch_launches"][23]["backward"] == 4*ms
    assert report.timeline(rows+[rows[4]], 0, 33*ms)["gaps"][0]["next_api_ns"] is None
    assert report.timeline(rows+[dict(rows[5], parent=8)], 0, 33*ms)["gaps"][0]["next_api_ns"] is None
    assert report.timeline([dict(rows[1], issuer=7), *rows[2:]], 0, 33*ms)["gaps"][0]["next_phase"] == "unresolved"


def test_kineto_memory_gate_and_device(profile_cli, tmp_path):
    import json
    import profile_review as review
    events = [dict(cat="user_annotation", name=f"oeis.anchor.{n}", ph="X", ts=n*100, dur=1, tid=1)
              for n in range(3)]
    for t, size, device in [(0, 100, 0), (50, 20, 1), (80, -10, 1), (90, 5, 0), (180, 3000, 1)]:
        events.append(dict(name="[memory]", ts=t, args={"Bytes": size, "Device Type": device}))
    path = tmp_path / "memory.json"
    path.write_text(json.dumps({"traceEvents":events}))
    window = dict(start_ns=2, end_ns=150000, anchors=[[k,k] for k in [0,100000,200000]],
                  updates=[], partial=False)
    result = profile_cli.report.kineto(path, window)
    info = result["training"]
    assert (info["allocations"], info["allocated_bytes"]) == (2, 25)
    assert info["memory"]["gpu"] == dict(allocations=1, frees=1, allocated_bytes=20, freed_bytes=10)
    assert info["memory"]["cpu"]["allocated_bytes"] == 5
    result["copy_bytes"] = {"MEMORY_COPY_HOST_TO_DEVICE": 33, "private": 50}
    data = dict(modes=["training"], revision="a"*40, device="hip", source_verified=True,
                passes={"training": dict(status="completed",number=1)}, results={"training":dict(gpu=result)})
    m, t = review.portable(data)
    review.pack(tmp_path, m, t)
    _, loaded = review.read(tmp_path / "review.zip")
    gpu, stats = loaded["diagnostics"]
    assert gpu["copy_bytes"] == {"h2d":33,"unknown":50}
    assert stats["memory"] == info["memory"]


@pytest.mark.serial
def test_pressure_design_and_missing_write_traffic(profile_cli, tmp_path):
    import profile_roofline as roof
    import profile_review as review
    import time
    shapes = [dict(seconds=0.000006, status="complete", index=i, operator="projection", shape=[2, 8], stride=[8, 1],
                   dtype="float32", bias=True, grad=bool(i), calls=10, outputs=4, flops=128) for i in range(2)]
    rows = roof.contention(shapes, "cpu", lambda: None, time.monotonic()+30, None)
    assert len(rows) == 12
    for i in range(2):
        group = [row for row in rows if row["index"] == i]
        assert [r["load"] for r in group] == ["idle","compute","copy","copy","compute","idle"]
        assert all(r["seconds"] > 0 and r["status"] == "complete" for r in group)
        assert all(r["load_rate"] > 0 for r in group if r["load"] != "idle")
    for shape in shapes:
        shape.update(direction="training" if shape["grad"] else "forward", ideal_bytes=500, work=128)
    payload = dict(controls=rows, shapes=shapes, shape_digest="e"*64, references=[], counters=[])
    meta = dict(modes=["calibration"], revision="a"*40, device="hip", source_verified=True,
                passes={"calibration":dict(status="completed", number=1)}, results={"calibration":dict(roofline=payload)})
    review.pack(tmp_path, *review.portable(meta))
    _, saved = review.read(tmp_path/"review.zip")
    assert len([r for r in saved["capacity"] if r["kind"] == "control"]) == 12
    assert roof.contention(shapes, "cpu", lambda: None, 0, None)[0]["status"] == "truncated"
    references = [dict(kind="reference", name=n, rate=1000, dtype=d, status="complete", pressure=False)
                  for n,d in (("device",None),("gemm","float32"))]
    counter = dict(kind="counter", name="FETCH_SIZE", index=0, status="complete", unit="KiB", values=[1])
    rows = [*references, counter, dict(counter, name="WRITE_SIZE",values=[0]),
            dict(shapes[0],kind="operator", work=128, ideal_bytes=100, seconds=1)]
    assert review.capacities(rows)[-1]["limits"]["measured_fraction"] is None
    rows[-2]["values"] = [1]
    assert review.capacities(rows)[-1]["limits"]["measured_bytes"] == 2048


def test_read_only_telemetry_and_missing_limits(profile_cli, tmp_path):
    policy = tmp_path/"devices/system/cpu/cpufreq/policy0"
    policy.mkdir(parents=True)
    (policy / "scaling_cur_freq").write_text("2500000")
    package = tmp_path/"class/powercap/power:0"
    package.mkdir(parents=True)
    (package/"name").write_text("package-0")
    (package/"constraint_0_power_limit_uw").write_text("60000000")
    gpu = tmp_path/"hwmon/hwmon0"
    gpu.mkdir(parents=True)
    (gpu/"power1_cap").write_text("35000000")
    (gpu/"freq1_input").write_text("unavailable")
    values = profile_cli.report.clocks(tmp_path, tmp_path)
    assert values["power1_cap"] == 35000000 and values["power_package0_limit0_uw"] == 60000000
    assert values["cpu_mean_khz"] == 2500000 and "freq1_input" not in values
    assert profile_cli.report.clocks(None, tmp_path/"missing") == {}
