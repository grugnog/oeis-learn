"""Exercise profiler receipts. CI also traces an installed run with rocprofv3."""
import json
from pathlib import Path
import runpy

import pytest


def test_marker_interval_requires_both_calls_in_the_traced_process(tmp_path):
    profile = runpy.run_path(str(Path(__file__).parents[1] / "scripts/profile-hip.py"))
    check = profile["check_window"]
    receipt = dict(start_ns=1, end_ns=1_000_000_001, pid=42, seconds=1, resume_status=0, pause_status=0)
    (tmp_path / "target.pid").write_text("42")
    path = tmp_path / "window.json"
    path.write_text(json.dumps(receipt))
    check(tmp_path, 1)
    for change in (dict(pid=1), dict(seconds=3), dict(resume_status=1), dict(pause_status=1), dict(end_ns=10)):
        path.write_text(json.dumps(dict(receipt, **change)))
        with pytest.raises(ValueError, match="ROCm"):
            check(tmp_path, 1)


@pytest.fixture
def profile():
    import importlib.util

    script = Path(__file__).parents[1] / "scripts/profile-hip.py"
    spec = importlib.util.spec_from_file_location("profile_hip", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_hip_api_ext_copies_and_overlapping_regions(profile, tmp_path):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(tmp_path / "trial_results.db")) as db:
        db.executescript("""
            CREATE TABLE rocpd_event(id,category_id,guid);
            CREATE TABLE rocpd_region(start,end,name_id,event_id,guid);
            CREATE TABLE rocpd_string(id,string,guid);
            CREATE TABLE rocpd_info_kernel_symbol(id,display_name,kernel_name,guid);
            CREATE TABLE rocpd_kernel_dispatch(start,end,kernel_id,guid);
            CREATE TABLE rocpd_memory_copy(start,end,name_id,size,guid);
            INSERT INTO rocpd_string VALUES (1,'HIP_RUNTIME_API_EXT','abc'),(2,'hipMemcpy','abc'),
                (3,'HostToDevice','abc'),(4,'oeis.prefill batch=2','abc'),(1,'HIP_API','unrelated');
            INSERT INTO rocpd_event VALUES (5,1,'abc');
            INSERT INTO rocpd_region VALUES (5,15,2,5,'abc'),(11,14,4,NULL,'abc');
            INSERT INTO rocpd_info_kernel_symbol VALUES (4,NULL,'gemm','abc');
            INSERT INTO rocpd_kernel_dispatch VALUES (10,30,4,'abc'),(20,32,4,'abc'),(50,60,4,'abc');
            INSERT INTO rocpd_memory_copy VALUES (27,40,3,512,'abc');
        """)
        result = profile.report.rocm(tmp_path, dict(start_ns=0, end_ns=100))
        assert result["hip_api"] == result["markers"] == 1
        assert result["top_kernels_by_summed_ns"] == [("gemm", 42)]
        assert result["kernel_ns"] == 32 and result["busy_fraction"] == .4
        assert result["overlap_ns"] == result["api_device_overlap_ns"] == 5
        assert result["copy_bytes"] == {"HostToDevice": 512}
        assert result["longest_gaps_ns"] == [(10, 40, 50)]
        with pytest.raises(ValueError, match="beyond"):
            profile.report.rocm(tmp_path, dict(start_ns=0, end_ns=10))
        db.executescript("DELETE FROM rocpd_kernel_dispatch;")
        with pytest.raises(ValueError, match="Missing HIP"):
            profile.report.rocm(tmp_path)


def test_python_trace_separates_background_and_rejects_empty(profile, tmp_path):
    stacks = tmp_path / "stacks.json"
    data = dict(shared=dict(frames=[dict(name="training"), dict(name="relay")]),
                profiles=[dict(name="Process 4 Thread 4", samples=[[0]]),
                          dict(name="Process 4 Thread 5", samples=[[1], [1]])])
    stacks.write_text(json.dumps(data))
    result = profile.report.stacks(stacks, {"4": "coordinator"})
    assert result["thread_samples"] == 3
    assert result["top_leaves"]["coordinator"] == [(("training", None, None), 1)]
    data["profiles"] = []
    stacks.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Empty"):
        profile.report.stacks(stacks, {})


def test_roofline_chooses_observed_hot_calls_work_and_tail(profile, tmp_path):
    import profile_roofline as roof

    shapes = [dict(shape=[n, 32], flops=n*32*32*2, calls=c, grad=False)
              for n, c in [(1, 1), (4, 10), (128, 2), (8, 4)]]
    assert roof.select(shapes) == [shapes[1], shapes[2], shapes[0]]
    path = tmp_path / "trial_counter_collection.csv"
    path.write_text("Counter_Name,Dispatch_Id,Counter_Value\nSQ_WAVES,1,nan\nSQ_WAVES,,2\n")
    with pytest.raises(ValueError, match="No valid dispatch"):
        roof.counter_values(tmp_path, "SQ_WAVES")
    with path.open("a") as stream:
        stream.write("SQ_WAVES,3,7\n")
    assert roof.counter_values(tmp_path, "SQ_WAVES") == [7]


def test_clone_inputs_and_mounts(profile, tmp_path, monkeypatch):
    from argparse import Namespace

    state, catalog, out, clone = [tmp_path / name for name in ("state", "catalog", "out", "clone")]
    history = state / "history"
    history.mkdir(parents=True)
    required = ["archive.sqlite", "archive.sqlite-wal", "generation-00000002.pt", "model-00000002.pt",
                "history/lineage.sqlite", "history/lineage.sqlite-shm", "history/tested-v2.sqlite",
                "visible-index.sqlite"]
    for name in required + ["model-00000001.pt", "writer.lock", "unrelated"]:
        (state / name).touch()
    config = dict(state=str(state), catalog=str(catalog), history=str(history))
    (state / "launch.json").write_text(json.dumps(config))
    selected, files = profile.source_files(state)
    assert selected == catalog and {str(p.relative_to(state)) for p in files} == set(required)
    args = Namespace(device="hip", output=out, system_seconds=5, python_seconds=5,
                     rocm_seconds=5, warmup_seconds=0, pmc=[], render_node="/dev/dri/renderD128")
    monkeypatch.setattr(profile, "find_spy", lambda: Path("/nix/store/pkg/bin/py-spy"))
    for var in ("OEIS_AUTO_WORKERS", "OEIS_FAST_WORKERS", "OEIS_CHECK_WORKERS", "OEIS_SOLVER_WORKERS"):
        monkeypatch.delenv(var, raising=False)
    for kind in ("system", "python", "rocm"):
        cmd, _ = profile.invocation(args, kind, clone, catalog, "revision", "image")
        assert str(state) not in " ".join(cmd) and "--auto-workers" in cmd
        assert f"type=bind,src={catalog},dst=/catalog,readonly" in cmd
        assert f"type=bind,src={clone},dst=/state" in cmd
        assert ("--cap-add=SYS_PTRACE" in cmd) == (kind == "python")
        assert ("type=bind,src=/nix/store,dst=/nix/store,readonly" in cmd) == (kind == "python")
    for kind in ("python", "rocm"):
        cmd, _ = profile.invocation(args, kind, clone, catalog, "revision", "image", [2, 12, 14])
        assert "--auto-workers" not in cmd
        assert cmd[-6:] == ["--fast-workers", "2", "--solver-workers", "12", "--check-workers", "14"]
    (state / "archive.sqlite-shm").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="regular files"):
        profile.source_files(state)


def test_stopped_cpu_profile_retains_success_on_missing_spy(profile, tmp_path, catalog, monkeypatch):
    import fcntl
    import hashlib
    import sys
    import zipfile
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(100)]})
    state, out = tmp_path / "source", tmp_path / "benchmark"
    with Run(root, state, "cpu", seed=11, archive_transfer=True, cross_target_matching=True) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()

    def hashes():
        return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in state.rglob("*") if p.is_file()}

    before = hashes()
    monkeypatch.setattr(sys, "argv", [profile.__file__, "--state", str(state), "--catalog", str(root),
                                     "--device", "cpu", "--output", str(out), "--warmup-seconds", "0",
                                     "--system-seconds", "1", "--python-seconds", "1", "--ordinary-timing", "off"])
    monkeypatch.setattr(profile.shutil, "which", lambda _: None)
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    monkeypatch.setenv("OEIS_AUTO_WORKERS", "0")
    for name in ("FAST", "SOLVER", "CHECK"):
        monkeypatch.setenv("OEIS_" + name + "_WORKERS", "1")
    with (state / "writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="Stop training"):
            profile.main()
        assert not out.exists()
    profile.main()
    profile.main()
    assert hashes() == before
    summary = json.loads((out / "summary.json").read_text())
    assert not summary["errors"]
    assert summary["passes"]["python"]["status"] == "limited"
    assert len(summary["history"]["system"]) == 1
    ordinary = summary["results"]["system"]
    assert ordinary["after"]["generation"] > ordinary["before"]["generation"] == 1
    assert ordinary["training"]["optimizer_steps"] > 0
    assert ordinary["training"]["active_seconds"] >= 1
    assert set(ordinary["training"]["occupancy"]) == {"fast", "solver", "check"}
    assert "In service" in (out / "review.md").read_text()
    assert ordinary["resources"]["measure"]["cores"]["n"] > 0
    lines = (out / "attempts/system/0001/system/progress.jsonl").read_text()
    assert "coordinator_timing" not in lines and "worker_handoffs" not in lines
    with zipfile.ZipFile(out / "review.zip") as archive:
        assert "review.md" in archive.namelist()
        assert not any(".sqlite" in name or name.endswith(".pt") for name in archive.namelist())


def test_image_pin_requires_checkout_revision_and_bare_podman_id(profile, monkeypatch):
    digest = "a" * 64
    monkeypatch.setenv("OEIS_HIP_IMAGE", "sha256:" + digest)

    def inspect(*cmd):
        assert cmd == ("podman", "image", "inspect", digest)
        return json.dumps([{"Id": "sha256:" + digest,
                            "Config": {"Labels": {"org.opencontainers.image.revision": "current"}}}])

    monkeypatch.setattr(profile, "output", inspect)
    assert profile.image_id("current") == digest
    with pytest.raises(ValueError, match="checkout"):
        profile.image_id("older")


def test_ordinary_samples_preserve_gaps_and_missing_sensors(profile, tmp_path):
    import io
    import os

    stream = io.StringIO()
    samples = profile.report.Samples(stream, tmp_path, "missing-device")
    roles = {str(os.getpid()): "coordinator"}
    samples.take("measure", roles, 2.)
    samples.take("measure", roles, 11.)
    first, second = map(json.loads, stream.getvalue().splitlines())
    assert first["threads"] is None
    assert second["threads"] and second["report_gap_s"] == 11
    assert "gpu_busy_percent" not in second["metrics"]
    assert second["metrics"]["coordinator.rss_sum_bytes"] > 0


def test_sampler_trace_counts_completion_dependencies_separately_from_final_copy():
    from assessment.sampler_validation import summarize_trace

    def event(name, start, duration, category, **args):
        return dict(name=name, ts=start, dur=duration, cat=category, ph="X",
                    pid=1, tid=5, args=args)

    trace = [
        event("oeis.sample", 10, 110, "user_annotation"),
        event("oeis.prefill", 10, 5, "user_annotation"),
        event("hipStreamSynchronize", 11, 1, "cuda_runtime"),
        event("oeis.decode_live.8", 16, 1, "user_annotation"),
        event("hipLaunchKernel", 20, 1, "cuda_runtime", correlation=9),
        event("kernel", 21, 2, "kernel", correlation=9),
        event("hipGraphLaunch", 22, 1, "cuda_runtime", correlation=15),
        event("graph node", 23, 1, "kernel", correlation=15),
        event("oeis.decode_choice", 24, 1, "user_annotation"),
        event("oeis.decode_choice", 27, 1, "user_annotation"),
        event("oeis.decode_boundary", 30, 10, "user_annotation"),
        event("hipMemcpyWithStream", 31, 1, "cuda_runtime", correlation=10),
        event("hipStreamSynchronize", 36, 1, "cuda_runtime"),
        event("Memcpy DtoH", 46, 1, "gpu_memcpy", correlation=10, bytes=128),
        event("oeis.decode_live.1", 40, 1, "user_annotation"),
        event("hipEventSynchronize", 42, 1, "cuda_runtime"),
        event("hipLaunchKernel", 43, 1, "cuda_runtime", correlation=11),
        event("kernel", 44, 2, "kernel", correlation=11),
        event("oeis.decode_choice", 47, 1, "user_annotation"),
        event("oeis.decode_boundary", 50, 10, "user_annotation"),
        event("hipStreamSynchronize", 55, 1, "cuda_runtime"),
        event("oeis.decode_final_history", 80, 20, "user_annotation"),
        event("hipMemcpyAsync", 82, 1, "cuda_runtime", correlation=13),
        event("hipStreamSynchronize", 85, 1, "cuda_runtime"),
        event("Memcpy DtoH", 83, 1, "gpu_memcpy", correlation=13, bytes=512),
        event("oeis.harness_fence", 121, 3, "user_annotation"),
        event("hipDeviceSynchronize", 122, 1, "cuda_runtime"),
    ]
    receipt = summarize_trace(trace)
    assert receipt["graph_launches"] == 1 and "dispatch" not in receipt
    assert receipt["waits"] == 3 and receipt["completion_waits"] == 2 and receipt["hidden_waits"] == 1
    assert receipt["synchronizations"]["setup"] == 1
    assert receipt["synchronizations"]["final_history"] == 1
    assert receipt["synchronizations"]["harness_fence"] == 1
    assert receipt["copies"]["completion"]["DtoH"] == {"count": 1, "bytes": 128}
    assert receipt["copies"]["final_history"]["DtoH"] == {"count": 1, "bytes": 512}
    assert receipt["by_live_rows"]["8"]["kernels"] == 1
    assert receipt["by_live_rows"]["8"]["DtoH_bytes"] == 128
    assert receipt["by_live_rows"]["1"]["kernels"] == 1
    assert receipt["terminal_checks"] == 1 and receipt["choice_groups"] == {"1": 1, "2": 1}


@pytest.mark.parametrize("backend", ["reference", "device"])
def test_first_decoder_work_after_compaction_is_timed_at_one_row(backend, monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace

    import torch

    from oeis_learn import writer as module
    from oeis_learn.timing import CoordinatorTiming

    writer = module.Writer().eval()
    writer.backend = backend
    writer.timing = CoordinatorTiming(True)
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    writer.timing.counters["sample_batches"] = 0
    clock, marks = [0], []
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic_ns=lambda: clock[0]))

    @contextmanager
    def trace(name):
        marks.append(name)
        yield

    writer.timing.trace = trace
    decode = writer.decode_step

    def measure(token, cache):
        if token.shape[0] == 1:
            assert [name for name in marks if name.startswith("decode_live.")][-1] == "decode_live.1"
            clock[0] += 101
        return decode(token, cache)

    monkeypatch.setattr(writer, "decode_step", measure)
    planned = [
        ["body", "body", "big_local", "body"], ["return", "return", "body", "return"],
        ["index", "index", "return", "index"], ["eos", "eos", "index", "eos"], ["eos"],
    ]
    picks = iter(planned)

    def draw(probabilities, count):
        chosen = torch.tensor([module.VOCAB.index(word) for word in next(picks)])
        assert torch.all(probabilities.gather(1, chosen[:, None]) > 0)
        return chosen[:, None]

    monkeypatch.setattr(torch, "multinomial", draw)
    assert len(writer.sample(torch.zeros(4, 3, 64), torch.zeros(4, 3, dtype=torch.bool), [4, 4, 128, 4])) == 4
    counts = writer.timing.counters
    assert counts["decode_rows_1_steps"] == 1
    assert counts["decode_rows_1_host_ns"] == 101 and counts["decode_rows_4_host_ns"] == 0
    assert counts["decode_rows_1_compacted_bytes"] > 0


def test_hidden_copy_waits_split_four_scheduled_choices():
    from assessment.sampler_validation import summarize_trace

    def event(name, at, duration=0.1, category="user_annotation"):
        return dict(name=name, ts=at, dur=duration, cat=category, tid=1, ph="X")

    events = [event("oeis.sample", 0, 100), event("oeis.decode_live.8", 1)]
    for i in range(4):
        at = 8 * i + 4
        events += [event("oeis.decode_choice", at),
                   event("hipMemcpyWithStream", at + 2, category="cuda_runtime"),
                   event("hipStreamSynchronize", at + 3, category="cuda_runtime")]
    events.append(event("oeis.decode_boundary", 29, 8))
    captured = summarize_trace(events)
    assert captured["choice_groups"] == {"1": 4}
    assert captured["max_group"] == 1 and captured["terminal_checks"] == 1
    assert captured["hidden_waits"] == 3 and captured["completion_waits"] == 1


def test_hip_api_copy_arguments_cover_transfers_without_gpu_activity():
    from assessment.sampler_validation import summarize_trace

    def event(name, at, duration=0.1, category="user_annotation", **args):
        return dict(name=name, ts=at, dur=duration, cat=category, ph="X", pid=1, tid=5, args=args)

    events = [
        event("oeis.sample", 0, 100),
        event("oeis.decode_live.8", 1),
        event("oeis.decode_mask_upload", 3, 3),
        event("hipMemcpyWithStream", 4, category="cuda_runtime", correlation=1, kind="1", bytes=296),
        event("oeis.decode_choice", 10),
        event("oeis.decode_choice_readback", 11, 3),
        event("hipMemcpyWithStream", 12, category="cuda_runtime", correlation=2, kind="2", bytes=64),
        event("oeis.decode_final_history", 20, 3),
        event("hipMemcpyWithStream", 21, category="cuda_runtime", correlation=3, kind="2", bytes=512),
        event("Memcpy DtoH (Device -> Host)", 21.5, category="gpu_memcpy", correlation=3, bytes=512),
        event("hipMemcpyWithStream", 110, category="cuda_runtime", correlation=4, kind="1", bytes=4096),
    ]
    receipt = summarize_trace(events)
    expected = {"legality_upload": {"HtoD": {"count": 1, "bytes": 296}},
                "completion": {"DtoH": {"count": 1, "bytes": 64}},
                "final_history": {"DtoH": {"count": 1, "bytes": 512}}}
    assert receipt["copies"] == expected
    assert receipt["transfers_by_width"] == {phase: {"8": copies} for phase, copies in expected.items()}
    assert receipt["completion_waits"] == receipt["hidden_waits"] == 1


def test_trace_counts_only_the_sampler_host_and_its_correlated_work():
    from assessment.sampler_validation import summarize_trace

    def event(name, at, length=0.1, category="user_annotation", lane=(4, 7), **args):
        return dict(name=name, ts=at, dur=length, cat=category, pid=lane[0], tid=lane[1], ph="X", args=args)

    events = [
        event("oeis.sample", 0, 90),
        event("oeis.sample", 5, 50, "gpu_user_annotation", (0, 1)),
        event("oeis.decode_live.8", 6),
        event("oeis.decode_live.1", 7, category="gpu_user_annotation", lane=(0, 1)),
        *[event("oeis.decode_choice", at) for at in (10, 20, 30, 40)],
        event("hipEventSynchronize", 25, category="cuda_runtime", lane=(4, 9)),
        event("hipStreamSynchronize", 35, category="cuda_runtime", lane=(5, 7)),
        event("oeis.decode_boundary", 50, 10),
        event("hipMemcpyAsync", 52, category="cuda_runtime", correlation=28),
        event("hipEventSynchronize", 55, category="cuda_runtime"),
        event("Memcpy DtoH", 93, category="gpu_memcpy", lane=(0, 1), correlation=28, bytes=128),
        event("Memcpy DtoH", 56, category="gpu_memcpy", lane=(0, 2), correlation=29, bytes=4096),
    ]
    receipt = summarize_trace(events)
    assert receipt["sample_ranges"] == 1 and receipt["waits"] == 1 and receipt["choice_groups"] == {"4": 1}
    assert receipt["copies"]["completion"]["DtoH"] == {"count": 1, "bytes": 128}
    assert receipt["transfers_by_width"]["completion"]["8"]["DtoH"]["bytes"] == 128
    events.append(event("hipEventSynchronize", 25, category="cuda_runtime"))
    assert summarize_trace(events)["choice_groups"] == {"2": 2}


def test_profile_thread_reuse_and_coverage(profile):
    r = profile.report
    first = dict(start=1, running_ns=10, runnable_ns=0, state="R")
    last = dict(start=1, running_ns=50, runnable_ns=30, state="S")
    assert r.scheduler(first, dict(last, start=2), 100) is None
    assert r.scheduler(first, last, 100)["unclassified_ns"] == 30
    assert r.scheduler(first, dict(last, wait="futex_wait"), 100)["blocked_estimate_ns"] == 30
    assert r.site("unknown+0x42") == "unresolved"
    assert r.site("oeis_core::fit::affine") == "fitting"

def test_native_namespace_and_unresolved(profile_cli):
    import os
    import profile_capture
    pid = str(os.getpid())
    sample = dict(start=profile_cli.report.process(pid)[0], namespace=Path("/proc/self/ns/pid").stat().st_ino,
                  role="coordinator")
    assert profile_capture.host_roles({pid:sample}, [pid]) == {pid:"coordinator"}
    assert not profile_capture.host_roles({pid:dict(sample, start="0")}, [pid])
    sites = profile_cli.report.native_sites([" 12 500 oeis_core::fit::work", " 13 800 [unknown]",
                                              "PERF_RECORD_LOST"], {"12":"solver"})
    assert sites["sampled_ns"] == 1300 and sites["lost_records"] == 1
    assert sites["by_role_ns"]["solver"]["fitting"] == 500

def test_review_from_outside_checkout(profile_cli, tmp_path):
    import subprocess
    import sys
    import profile_review as review
    info = dict(modes=["native"], revision="b"*40, device="cpu", source_verified=True, results={},
                passes={"native":dict(status="limited", number=1, reason="perf unavailable")})
    review.export(tmp_path, info)
    args = [sys.executable, "-IS", profile_cli.__file__, "--review", "review.zip", "--output", "fresh"]
    def run(*more):
        return subprocess.run([*args, *more], cwd=tmp_path, env={"PATH":""}, capture_output=True)
    assert run("--device", "cpu").returncode and not (tmp_path/"fresh").exists()
    result = run()
    assert result.returncode == 0, result.stderr
    assert (tmp_path/"fresh/summary.json").exists()
    assert run().returncode
