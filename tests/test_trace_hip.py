import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import sqlite3
import subprocess
import sys
import tarfile
import time

import pytest


@pytest.mark.parametrize(("failure", "exit_code", "starts_training"), [
    ("", 0, True), ("abort", 134, False), ("preflight", 1, False), ("training", 1, True),
])
def test_trace_checks_preflight_and_training_separately(tmp_path, failure, exit_code, starts_training):
    state = tmp_path / "training state"
    catalog = tmp_path / "catalog"
    state.mkdir()
    catalog.mkdir()
    podman = tmp_path / "podman"
    podman.write_text('''#!/usr/bin/env python3
import json, os, sqlite3, sys
from pathlib import Path

args = sys.argv[1:]
state = Path(os.environ["OEIS_RUN"])
with (state / "calls.jsonl").open("a") as log:
    print(json.dumps(args), file=log)
dest = Path(args[args.index("--output-directory") + 1])
assert f"ROCPROF_TMPDIR={dest}" in args
writable = state / dest.relative_to("/state")
(writable / ".rocprofv3").mkdir()
if os.environ["FAILURE"] == "abort":
    sys.exit(134)
host = writable / "hostname"
host.mkdir()
with sqlite3.connect(host / "2_results.db") as db:
    db.execute("CREATE TABLE rocpd_kernel_dispatch (id INTEGER)")
    if os.environ["FAILURE"] != dest.name:
        db.execute("INSERT INTO rocpd_kernel_dispatch VALUES (1)")
''')
    podman.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / "scripts" / "trace-hip.sh"
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", OEIS_CATALOG=str(catalog),
               OEIS_RUN=str(state), FAILURE=failure)
    env.pop("OEIS_CHECK_WORKERS", None)
    env.pop("OEIS_TRAINING_BATCH_SIZE", None)
    env.pop("OEIS_FAST_WORKERS", None)
    if failure == "training":
        env.update(OEIS_TRAINING_BATCH_SIZE="16", OEIS_FAST_WORKERS="4", OEIS_CHECK_WORKERS="4")
    result = subprocess.run([script, "720"], env=env, capture_output=True, text=True)
    assert result.returncode == exit_code, result.stderr
    calls = [json.loads(line) for line in (state / "calls.jsonl").read_text().splitlines()]
    assert [call[call.index("--") + 1] for call in calls] == (
        ["python3", "oeis-learn"] if starts_training else ["python3"])
    if starts_training:
        train = calls[1]
        assert train[train.index("--collection-period") + 1] == "720:8:1"
        assert train[train.index("--run-seconds") + 1] == "840"
        assert train[train.index("--check-workers") + 1] == ("4" if failure == "training" else "12")
        assert train[train.index("--training-batch-size") + 1] == ("16" if failure == "training" else "32")
        assert train[train.index("--fast-workers") + 1] == ("4" if failure == "training" else "2")
    if exit_code == 0:
        assert "/training/hostname/2_results.db  GPU kernel dispatches = 1" in result.stdout
    elif exit_code == 1:
        assert "No GPU kernel dispatches" in result.stderr.splitlines()[-1]
        assert result.stderr.rstrip().endswith("/" + failure)


@pytest.mark.parametrize(("pin_status", "cached", "wrong_revision"), [
    (None, False, False), (None, True, False),
    (1, False, False), (1, True, False), (1, True, True), (0, False, False),
    (0, True, True), (125, False, False),
])
def test_profile_resolves_local_image_before_building(monkeypatch, capsys, tmp_path, pin_status, cached, wrong_revision):
    revision = "a" * 40
    pin = "b" * 64
    tag = f"oeis-learn:perf-{revision[:12]}"
    installed = {tag} if cached else set()
    if pin_status == 0:
        installed.add(pin)
    builds, inspected = [], []

    def podman(args, **options):
        args = list(args)
        assert args[0] == "podman"
        code, result = 0, ""
        if args[1:3] == ["image", "exists"]:
            code = pin_status if args[3] == pin else int(args[3] not in installed)
        elif args[1] == "build":
            assert args[2:6] == ["--build-arg", f"OEIS_CODE_REVISION={revision}", "-t", tag]
            assert args[-1] == str(tmp_path)
            builds.append(tag)
            installed.add(tag)
        else:
            assert args[1:3] == ["image", "inspect"]
            ref = args[-1]
            inspected.append(ref)
            code = 0 if ref in installed else 125
            result = f"resolved-id {'older' if wrong_revision else revision}"
        proc = subprocess.CompletedProcess(args, code, stdout=result)
        if options.get("check"):
            proc.check_returncode()
        return proc

    image_id = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/profile-hip.py"))["image_id"]
    if pin_status is None:
        monkeypatch.delenv("OEIS_HIP_IMAGE", raising=False)
    else:
        monkeypatch.setenv("OEIS_HIP_IMAGE", pin)
    monkeypatch.setattr(subprocess, "run", podman)
    if pin_status == 125:
        with pytest.raises(subprocess.CalledProcessError) as exc:
            image_id(revision, tmp_path)
        assert exc.value.cmd[1:3] == ["image", "exists"]
    elif wrong_revision:
        with pytest.raises(ValueError, match=revision):
            image_id(revision, tmp_path)
    else:
        assert image_id(revision, tmp_path) == "resolved-id"
    assert builds == ([tag] if pin_status in (None, 1) and not cached else [])
    assert inspected == {None: [tag], 0: [pin], 1: [tag], 125: []}[pin_status]
    if pin_status == 1:
        assert tag in capsys.readouterr().err


@pytest.fixture
def profile_script():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/profile-hip.py"))


@pytest.fixture
def ordinary_report(tmp_path):
    """A completed ordinary window from before the per-process summary fix."""
    report = tmp_path / "oeis-perf-original"
    report.mkdir()

    def save(name, obj):
        (report / name).write_text(json.dumps(obj))

    rows = []
    for i in (0, 10, 20):
        rows.append(dict(
            run_id="r", elapsed_seconds=100 + i, decoded_tokens=i * 10, save_generation=95 + i // 20,
            training_metrics=dict(examples=i, optimizer_steps=i, result_cpu_seconds=i,
                                  proposal_cpu_seconds=i, feature_prep_cpu_seconds=i),
            proposal_sources={"model": {"submitted": i * 2}}, matching_metrics={"checks_completed": i},
            solved_full=i // 20, worker_failures=0, proposal_deferral_seconds=0,
            pending_by_stage={"fast": 99, "stateful": 1},
            active_workers=[{"stage": "fast", "cursor": 42}, {"pid": 5, "stage": "stateful"}],
        ))
    save("system-start.json", {"stamp": "start", "progress": rows[0]})
    save("system-end.json", {"stamp": "end", "progress": rows[-1]})
    (report / "system-progress.jsonl").write_text("".join(json.dumps({"progress": row}) + "\n" for row in rows))
    samples = []
    for i in range(0, 21, 2):
        samples.append(dict(monotonic_ns=i*10**9, cpu_ticks=[100*i, 0, 0, 100*i, 0, 0, 0, 0],
                            gpu={"gpu_busy_percent": 75}, memory_kib={"MemAvailable": 2048}, cgroup=None,
                            tasks=[dict(pid=pid, hpid=1000+pid, start_ticks=20, cpu_ticks=i*25, rss_bytes=32768)
                                   for pid in (2, 5, 7)]))
    (report / "system.jsonl").write_text("".join(json.dumps(s) + "\n" for s in samples))
    save("coordinator.json", {"container_pid": 2, "host_pid": 1002})
    save("environment.json", {"revision": "a"*40, "image": "b"*64, "cpu_tick_hz": 100})
    save("before.json", {"run_id": "r", "save_generation": 95, "checkpoint_digest": "c"*64})
    save("result.json", {"complete": False, "error": "'pid'"})
    return report


def test_recover_historical_worker_assignments(profile_script, ordinary_report):
    summary = profile_script["system_summary"](ordinary_report)
    assert summary["active_seconds"] == 20
    assert summary["publications"] == summary["full_ids"] == 1
    assert summary["decoded_tokens_per_second"] == 10
    assert summary["assigned_workers_by_stage"]["fast"]["mean"] == 1
    assert summary["worker_assignments_without_pid"] == 3
    assert summary["observed_cpu_cores"] == {"coordinator": .25, "solver": .25, "unclassified": .25}


def write_warm_trace(session, kind):
    dest = session / kind
    dest.mkdir(parents=True, exist_ok=True)
    if kind == "python":
        (dest / "stacks.json").write_text(json.dumps({
            "profiles": [{"name": "worker", "samples": [[0]]}], "shared": {"frames": [{"name": "run"}]},
        }))
    else:
        with sqlite3.connect(dest / "workload.db") as db:
            db.executescript("""
                CREATE TABLE rocpd_kernel_dispatch (guid, kernel_id, start, end);
                INSERT INTO rocpd_kernel_dispatch VALUES ('device', 1, 0, 123);
                CREATE TABLE rocpd_info_kernel_symbol (id, guid, display_name, kernel_name);
                INSERT INTO rocpd_info_kernel_symbol VALUES (1, 'device', 'add', null);
                CREATE TABLE rocpd_memory_copy (id);
                CREATE TABLE rocpd_string (id, guid, string);
                INSERT INTO rocpd_string VALUES (1, 'device', 'HIP_RUNTIME_API');
                CREATE TABLE rocpd_event (guid, category_id);
                INSERT INTO rocpd_event VALUES ('device', 1);
            """)


def test_rocm_counts_legacy_and_extended_hip_api_domains(profile_script, tmp_path):
    write_warm_trace(tmp_path, "rocm")
    db_path, = (tmp_path / "rocm").glob("*.db")
    with sqlite3.connect(db_path) as db:
        for index, domain in enumerate(("HIP_COMPILER_API", "HIP_RUNTIME_API_EXT", "HIP_COMPILER_API_EXT",
                                        "KERNEL_DISPATCH", "MARKER_CONTROL_API", "HIP_MEMORY_COPY"), 2):
            db.execute("INSERT INTO rocpd_string VALUES (?, 'device', ?)", (index, domain))
            db.execute("INSERT INTO rocpd_event VALUES ('device', ?)", (index,))
    result = profile_script["trace_counts"]("rocm", tmp_path / "rocm")
    assert result["hip_api"] == 4
    assert result["kernels"] == 1
    assert result["copies"] == 0


@pytest.mark.parametrize("use_archive", [False, True])
def test_recover_system_offline(tmp_path, ordinary_report, use_archive):
    archive = tmp_path / "old.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(ordinary_report, arcname=ordinary_report.name)
    source = archive if use_archive else ordinary_report
    previous_bytes = archive.read_bytes()
    output_dir = tmp_path / "output"
    script = Path(__file__).resolve().parents[1] / "scripts/profile-hip.py"
    result = subprocess.run([sys.executable, script, "--recover", source, "--mode", "system",
                             "--output-dir", output_dir], env=dict(os.environ, PATH=""), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "Recovered 20 seconds" in result.stdout
    bundle, = output_dir.glob("*.tar.gz")
    with tarfile.open(bundle) as tar:
        root = tar.getnames()[0]
        assert json.load(tar.extractfile(f"{root}/system-summary.json"))["full_ids"] == 1
        assert json.load(tar.extractfile(f"{root}/original-result.json"))["complete"] is False
        assert json.load(tar.extractfile(f"{root}/result.json")) == {"complete": True}
        assert tar.extractfile(f"{root}/system.jsonl").read() == (ordinary_report / "system.jsonl").read_bytes()
    assert not (ordinary_report / "system-summary.json").exists()
    assert previous_bytes == archive.read_bytes()


@pytest.mark.parametrize("valid", [(), ("python",), ("rocm",), ("python", "rocm")])
def test_only_missing_live_traces_are_retried(profile_script, ordinary_report, tmp_path, monkeypatch, valid):
    write_warm_trace(ordinary_report / "preflight", "python")
    write_warm_trace(ordinary_report / "preflight", "rocm")
    for kind in valid:
        write_warm_trace(ordinary_report, kind)
    for kind in set(("python", "rocm")) - set(valid):
        # A receipt without raw data cannot supply a trace.
        (ordinary_report / kind).mkdir()
        (ordinary_report / kind / "counts.json").write_text('{"samples": 1}')

    output_dir = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--recover", str(ordinary_report),
                                      "--output-dir", str(output_dir)])
    calls = []

    def live(args, dest, source, catalog, work_parent, kinds, measured, before):
        assert args.mode == "traces"
        assert args.cold_index  # The historical collector always rebuilt on its disposable copy.
        assert measured["image"] == "b" * 64 and before["checkpoint_digest"] == "c" * 64
        calls.append(tuple(kinds))
        for kind in kinds:
            write_warm_trace(dest, kind)

    monkeypatch.setitem(profile_script["main"].__globals__, "run_live", live)
    profile_script["main"]()
    missing = tuple(kind for kind in ("python", "rocm") if kind not in valid)
    assert calls == ([missing] if missing else [])
    report, = [p for p in output_dir.iterdir() if p.is_dir()]
    locations = json.loads((report / "recovery.json").read_text())["accepted_traces"]
    assert set(locations) == {"python", "rocm"}
    for kind, location in locations.items():
        assert (report / location / "counts.json").is_file()
        assert (location == kind) == (kind in valid)
    assert not (ordinary_report / "system-summary.json").exists()


def test_recovery_rejects_mixed_progress_endpoints(profile_script, ordinary_report):
    end = ordinary_report / "system-end.json"
    record = json.loads(end.read_text())
    record["progress"]["run_id"] = "different-run"
    end.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="endpoints"):
        profile_script["system_summary"](ordinary_report)


def test_podman_split_records_preserve_json_and_restore_missing_rows(profile_script, ordinary_report):
    stamp = "2026-12-05T19:10:01.246792000Z"
    # Include multibyte text and a legitimate timestamp away from a split.
    row = dict(run_id="r", elapsed_seconds=110, active_workers=[{"pid": 122, "stage": "cross_admit"}],
               note=stamp + " " + "é" * 7000 + "x" * 4000)
    raw = json.dumps(row, ensure_ascii=False).encode()
    chunks = [raw[n:n + 8192] for n in range(0, len(raw), 8192)]
    wire = (stamp.encode() + b" " + (stamp.encode() + b" ").join(chunks)).decode()
    assert profile_script["progress_record"](wire)["progress"] == row

    path = ordinary_report / "system-progress.jsonl"
    records = [json.loads(s) for s in path.read_text().splitlines()]
    for rec, t in zip(records, ("00", "10", "20")):
        rec["timestamp"] = f"2026-12-05T19:10:{t}.000000000Z"
    path.write_text("".join(json.dumps(r) + "\n" for r in (records[0], records[-1])))
    text = records[1]["timestamp"] + " " + json.dumps(records[1]["progress"])
    (ordinary_report / "trainer.log").write_text(text + "\n" + text + "\n")
    summary = profile_script["system_summary"](ordinary_report, recover=True)
    assert summary["live_reports"] == 3
    assert summary["additional_reports_recovered"] == 1


def test_rocm_control_waits_for_warm_trigger_and_closes_once(tmp_path, profile_script):
    # Exercise the real preflight loop and both collector signals without GPU hardware.
    stub = """
import ctypes, sys, types
calls = []
class Probe:
    roctxProfilerResume = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint64)(lambda tid: calls.append(("on", tid)) or 0)
    roctxProfilerPause = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint64)(lambda tid: calls.append(("off", tid)) or 0)
ctypes.CDLL = lambda _: Probe()
class Tensor:
    def add_(self, value):
        return self
    def cpu(self):
        return self
sys.modules["torch"] = types.SimpleNamespace(ones=lambda *a, **kw: Tensor(), __version__="test",
    version=types.SimpleNamespace(hip="test"), cuda=types.SimpleNamespace(get_device_name=lambda index: "test"))
"""
    workload = profile_script["PREFLIGHT"] + "\nprint(json.dumps(calls))"
    command = profile_script["rocm_command"](tmp_path / "rocm", "measured-image", 1, ["-c", workload])
    assert command[command.index("--entrypoint")+1:command.index("--entrypoint")+3] == ["rocprofv3", "measured-image"]
    assert {"--selected-regions", "--marker-trace", "--disable-signal-handlers"} <= set(command)
    pos = command.index("--")
    argv = command[pos+1:]
    argv[0], argv[3], argv[4] = sys.executable, stub + argv[3], str(tmp_path / "rocm")
    dest = tmp_path / "rocm"
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
        try:
            deadline = time.monotonic() + 10
            while not (dest / "target.pid").exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            assert (dest / "target.pid").read_text() == str(proc.pid)
            assert not (dest / "window.json").exists()
            proc.send_signal(signal.SIGUSR2)
            while not (dest / "window.json").exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            assert profile_script["check_rocm_window"](dest) == 1
            proc.send_signal(signal.SIGINT)
            result, errors = proc.communicate(timeout=5)
            assert proc.returncode == 0, errors
            ready, calls = map(json.loads, result.splitlines())
            assert ready["pid"] == proc.pid and calls == [["on", 0], ["off", 0]]
        finally:
            if proc.poll() is None:
                proc.kill()


def test_signal_exit_still_fails_after_trace_files_are_written(profile_script, tmp_path, monkeypatch):
    cidfile, target, log = (tmp_path / name for name in ("copy.cid", "target.pid", "workload.log"))
    cidfile.write_text("owned-copy")
    target.write_text("2")
    received = []
    impl = profile_script["container"].__wrapped__.__globals__
    monkeypatch.setitem(impl, "signal_target", lambda *args: received.append(args))
    monkeypatch.setitem(impl, "run", lambda *args, **kw: None)
    monkeypatch.setitem(impl, "output", lambda *args, **kw: "true" if "inspect" in args else "143")
    with pytest.raises(profile_script["WorkloadExit"], match="Workload exited with 143") as failure:
        with profile_script["container"](["podman", "run"], ["image"], cidfile, log, target=target):
            write_warm_trace(tmp_path, "rocm")
    assert failure.value.code == 143 and failure.value.stop_requested
    assert received == [("owned-copy", 2, signal.SIGINT)]
    assert log.is_file() and not cidfile.exists()
    assert profile_script["trace_counts"]("rocm", tmp_path / "rocm")["kernels"] == 1


def test_ordinary_run_has_no_profiler_at_launch(profile_script, tmp_path, monkeypatch, ordinary_report):
    output_dir = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--mode", "all", "--output-dir", str(output_dir)])
    calls = []

    def live(args, dest, source, catalog, work_parent, kinds, measured=None, before=None):
        calls.append((args.mode, tuple(kinds)))
        if args.mode == "system":
            shutil.copytree(ordinary_report, dest, dirs_exist_ok=True)
        else:
            for kind in kinds:
                write_warm_trace(dest, kind)
    monkeypatch.setitem(profile_script["main"].__globals__, "run_live", live)
    profile_script["main"]()
    assert calls == [("system", ()), ("traces", ("python", "rocm"))]


def test_incomplete_rocm_window_with_raw_dispatches_is_retried(profile_script, tmp_path):
    write_warm_trace(tmp_path, "rocm")
    (tmp_path / "rocm/target.pid").write_text("2")
    assert profile_script["existing_traces"](tmp_path) == {}
    (tmp_path / "rocm/window.json").write_text(json.dumps(dict(pid=2, seconds=10, start_ns=0, end_ns=10**10,
                                                              resume_status=0, pause_status=1)))
    assert profile_script["existing_traces"](tmp_path) == {}


def test_retry_requires_recorded_image_and_save_before_training(profile_script, tmp_path, monkeypatch):
    from argparse import Namespace

    image, revision = "b" * 64, "a" * 40
    report = tmp_path / "report"
    report.mkdir()
    saved = dict(run_id="main", catalog_revision="catalog", save_generation=95, checkpoint_digest="c" * 64,
                 discovery_policy="baseline", fast_workers=2, solver_workers=16, check_workers=8,
                 solver_fit_seconds=30, proposal_batch_size=64, training_batch_size=32, independent_draw_rate=1.0,
                 archive_transfer=True, cross_target_matching=True)
    impl = profile_script["profile"].__globals__
    monkeypatch.setitem(impl, "output", lambda *args, **kw: "d" * 40 if args[0] == "git" else "version")
    monkeypatch.setitem(impl, "image_exists", lambda reference: reference == image)
    inspections = []
    monkeypatch.setitem(impl, "inspect_image", lambda ref, rev: inspections.append((ref, rev)) or ref)
    monkeypatch.setitem(impl, "image_id", lambda rev: pytest.fail("attempted to rebuild the measured image"))
    monkeypatch.setitem(impl, "preflight", lambda *args, **kwargs: ([], "py-spy"))
    monkeypatch.setitem(impl, "snapshot", lambda *args: None)
    monkeypatch.setitem(impl, "status", lambda *args: dict(saved, checkpoint_digest="e"*64))
    monkeypatch.setitem(impl, "container", lambda *args, **kw: pytest.fail("started training on a different save"))
    args = Namespace(mode="traces", cold_index=True)
    measured = dict(revision=revision, image=image)
    with pytest.raises(ValueError, match="copied save differs"):
        impl["profile"](args, report, tmp_path, tmp_path, tmp_path, tmp_path, tmp_path, ["python"], measured, saved)
    assert inspections == [(image, revision)]


def test_ordinary_timing_uses_window_deltas_and_complete_gaps(profile_script, ordinary_report):
    progress = ordinary_report / "system-progress.jsonl"
    rows = [json.loads(line) for line in progress.read_text().splitlines()]
    for i, row in enumerate(rows):
        t = 1000 + 30*i
        row["progress"]["training_metrics"]["released_pages"] = 100 + 2*i
        row["progress"]["coordinator_timing"] = dict(
            session_start_ns=50, monotonic_ns=t, input_gaps=7+i,
            full_gc=dict(collections=12+i, wall_ns=300+9*i, cpu_ns=200+8*i, collected=18+i, uncollectable=0),
            counters=dict(assignments=100+i, dispatch_slots=200+4*i, lane_count_slots=90+2*i,
                          reply_messages=40+5*i, drain_slots=75+10*i, empty_reply_queues=12+3*i,
                          wakeups=10, results_on_wakeup=3),
            phase_ns={"prepare_input": [100+4*i, 50+2*i], "catalog_read": [100+10*i, 80+8*i],
                      "worker_dispatch": [100+5*i, 80+2*i]},
            input_gap_phase_ns={"prepare_input": [20+3*i, 11+i]},
            longest_input_gap=dict(start_ns=t-12, end_ns=t-3, wall_ns=9))
    progress.write_text("".join(json.dumps(r) + "\n" for r in rows))
    for endpoint, row in zip(("start", "end"), (rows[0], rows[-1])):
        (ordinary_report / f"system-{endpoint}.json").write_text(json.dumps(row))
    timing = profile_script["system_summary"](ordinary_report)["coordinator_timing"]
    assert timing["input_gaps"] == 2
    assert timing["full_gc"] == dict(collections=2, wall_ns=18, cpu_ns=16, collected=2, uncollectable=0)
    assert timing["mean_input_gap_wall_ns"] == 3
    assert timing["released_pages"] == 4 and timing["catalog_wall_ns_per_released_page"] == 5
    assert timing["phase_ns"]["prepare_input"] == [8, 4]
    assert timing["input_gap_phase_ns"]["prepare_input"] == [6, 2]
    polling = timing["worker_polling"]
    assert polling["total_slots_per_assignment"] == 6
    assert polling["drain_slots_per_reply"] == 2 and polling["empty_queues_per_reply"] == .6
    assert polling["results_per_wakeup"] is None
    assert polling["phases"]["worker_dispatch"]["thread_cpu_seconds"] == 4e-9
    assert timing["longest_input_gap"]["start_ns"] == 1018


def test_handoff_percentiles_use_only_work_inside_window(profile_script):
    initial = dict(counts={"fast.arrived": 200}, histograms={"fast.queue_ns": {"1": 64, "3": 1}},
                   distinct_recipients={"selected": 10, "skipped": 20})
    final = dict(counts={"fast.arrived": 203}, histograms={"fast.queue_ns": {"1": 64, "3": 3, "5": 1},
                 "fast.batch_items": {"3": 1}}, distinct_recipients={"selected": 12, "skipped": 20})
    result = profile_script["handoff_summary"](initial, final)
    assert result["counts"] == {"fast.arrived": 3}
    assert result["percentile_upper_bounds"]["fast.queue_ns"] == dict(samples=3, p50=7, p95=31, p99=31)
    assert result["percentile_upper_bounds"]["fast.batch_items"]["p50"] == 3


def test_native_mode_runs_one_stack_pass_without_a_gpu_profiler(profile_script, tmp_path, monkeypatch):
    calls = []
    def live(args, report, source, catalog, work_parent, kinds):
        calls.append((args.mode, args.native_stacks, tuple(kinds)))
    monkeypatch.setitem(profile_script["main"].__globals__, "run_live", live)
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--mode", "native", "--output-dir", str(tmp_path)])
    profile_script["main"]()
    assert calls == [("native", True, ("python",))]


def test_calibration_trains_on_the_original_four_frozen_draws(tmp_path, monkeypatch):
    import random
    import torch
    from oeis_learn import _native
    from oeis_learn.learning import Learner, compact_model

    device = torch.device("cpu")
    state = Learner(device).capture()
    model = compact_model(state, dict(model_version=state["version"], catalog_revision="g95-test"))
    target = json.loads(_native.tokens("(program (return $index))"))
    rows = [[f"A{i:06d}", [["0", str(i)]], target, 80] for i in range(1, 33)]
    (tmp_path / "training.json").write_text(json.dumps(rows))

    batches = []
    original = Learner.inputs
    def record(self, prompts, **kwargs):
        assert torch.initial_seed() == 95
        assert all(p["revision"] == "g95-test" for p in prompts)
        batches.append([p["entry"] for p in prompts])
        return original(self, prompts, **kwargs)
    monkeypatch.setattr(Learner, "inputs", record)
    script = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/profile-roofline.py"))
    script["replay_training"](tmp_path, model, device)
    entries = [row[0] for row in rows]
    rng = random.Random(95)
    assert batches == [entries, [entry for _ in range(4) for entry in rng.sample(entries, 8)]]


def test_counter_smoke_selects_observed_one_row_tail():
    select = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/profile-roofline.py"))["select_shapes"]
    tail = dict(phase="decoder_tail", shape=[1, 1, 64], weight=[64, 64], flops=8192, calls=3)
    prefill = dict(tail, shape=[64, 20, 64], calls=1, flops=2_000_000)
    assert select([prefill, tail]) == [tail, prefill]
    with pytest.raises(ValueError, match="one-row"):
        select([prefill])


def test_hardware_counter_requires_matching_rows_and_success(tmp_path, monkeypatch):
    script = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/profile-roofline.py"))
    def command(args, **opts):
        folder = tmp_path / Path(args[args.index("--output-directory") + 1]).name
        (folder / "1_counter_collection.csv").write_text(
            "Counter_Name,Counter_Value,Agent_Id,Dispatch_Id\nX,0.0,1,1\nSQ_WAVES,64,1,2\n")
        return subprocess.CompletedProcess(args, 0 if folder.name != "failed" else 1)
    monkeypatch.setattr(subprocess, "run", command)
    collect = script["collect_counter"]
    assert collect(["podman"], "image", tmp_path, "available", "X")["min_value"] == 0.0
    assert collect(["podman"], "image", tmp_path, "absent", "Z")["status"] == "unavailable"
    assert collect(["podman"], "image", tmp_path, "failed", "X")["status"] == "unavailable"
    assert collect(["podman"], "image", tmp_path, "waves", "SQ_WAVES", 16)["mean_waves_per_cu_per_dispatch"] == 4


def test_stopped_snapshot_reuses_only_a_standalone_visible_index(profile_script, catalog, tmp_path):
    from oeis_learn.matching import prepare_index

    root = catalog({"A000001": [(0, 0), (1, 1)]})
    source = tmp_path / "source"
    source.mkdir()
    for name in ("archive.sqlite", "archive.sqlite-wal", "generation-00000001.pt"):
        (source / name).write_text(name)

    def copy(name, *, cold=False):
        dest = tmp_path / name
        dest.mkdir()
        reason = profile_script["snapshot"](source, dest, cold)
        assert (dest / "archive.sqlite-wal").read_bytes() == (source / "archive.sqlite-wal").read_bytes()
        return dest, reason

    assert copy("missing")[1] == "absent"
    path, metadata = prepare_index(str(root), source, "pinned-fixture", lambda: False)
    index = Path(path)
    dest, reason = copy("warm")
    assert reason == "copied" and not index.samefile(dest / index.name)
    assert prepare_index(str(root), dest, "pinned-fixture", lambda: True)[1] == metadata
    dest, reason = copy("cold", cold=True)
    assert reason == "requested_cold" and not (dest / index.name).exists()
    sidecar = source / (index.name + "-wal")
    sidecar.touch()
    dest, reason = copy("sidecar")
    assert reason == "has_sqlite_sidecars" and not (dest / index.name).exists()
    sidecar.unlink()
    with sqlite3.connect(index) as db:
        db.execute("UPDATE metadata SET revision='older'")
    dest, reason = copy("stale")
    assert reason == "copied"
    assert prepare_index(str(root), dest, "pinned-fixture", lambda: False)[1]["revision"] == "pinned-fixture"
    with sqlite3.connect(index) as db:
        assert db.execute("SELECT revision FROM metadata").fetchone() == ("older",)


def test_full_benchmark_keeps_throughput_clean_and_resumes_without_gpu(profile_script, ordinary_report, tmp_path, monkeypatch):
    scripts = Path(profile_script["__file__"]).parent
    monkeypatch.syspath_prepend(str(scripts))
    monkeypatch.setenv("HOME", str(tmp_path))
    output_dir = tmp_path / "full"
    calls = []

    def live(args, report, source, catalog, work_parent, kinds, measured=None, before=None):
        calls.append(args.mode)
        if args.mode == "system":
            assert args.watch_pauses and not args.handoffs and not args.native_stacks and not kinds
            shutil.copytree(ordinary_report, report, dirs_exist_ok=True)
            env = json.loads((report / "environment.json").read_text())
            (report / "environment.json").write_text(json.dumps(dict(env, gpu_device="lab", options=vars(args))))
            (report / "ordinary-outcome.json").write_text('{"complete":true}')
            (report / "retention.json").write_text('{"unavailable":"No archived IDs at the opening publication."}')
        else:
            assert args.handoffs and args.measure_handoffs and args.native_stacks and args.split_stacks
            assert tuple(kinds) == ("python", "rocm")
            (report / "environment.json").write_text(json.dumps(measured))
            (report / "before.json").write_text(json.dumps(before))
            dest = report / "handoffs"
            dest.mkdir()
            (dest / "system-summary.json").write_text(json.dumps(dict(active_seconds=120,
                worker_handoffs=dict(counts=dict(indexed_probes_sampled=10, indexed_evaluations_sampled=3)))))
            for kind in kinds:
                write_warm_trace(report, kind)
            (report / "python/collection.json").write_text('{"native":false}')
            snapshots = report / "native-snapshots"
            snapshots.mkdir()
            frames = []
            for pid, role in ((2, "coordinator"), (5, "solver")):
                (snapshots / f"{pid}.txt").write_text(f"TID {pid}:\n#0  0xa0 f\n#1  0xa1 g\n")
                frames.append(dict(pid=pid, role=role, file=f"{pid}.txt", returncode=1, container_tids_with_stacks=[pid]))
            (snapshots / "receipts.json").write_text(json.dumps(frames))

    monkeypatch.setitem(profile_script["main"].__globals__, "run_live", live)
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--output-dir", str(output_dir)])
    profile_script["main"]()
    report, = (p for p in output_dir.iterdir() if p.is_dir())
    def load(root, name):
        return json.loads((root / name).read_text())
    review = load(report, "benchmark-review.json")
    assert review["collection"]["complete"]
    assert review["indexed_cache"] == dict(sampled_probes=10, native_evaluations=3, sampled_hit_fraction=.7)
    assert review["hardware_calibration"]["status"] == "unavailable"
    assert review["retention"] is None
    assert "unavailable" in review["rates"]  # historical fixture lacks per-generation GC counters
    assert set(review["trace_locations"]) == {"rocm", "python"}
    resumed = tmp_path / "resumed"
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--recover", str(report.with_suffix(".tar.gz")),
                                      "--output-dir", str(resumed)])
    profile_script["main"]()
    recovered, = (p for p in resumed.iterdir() if p.is_dir())
    assert load(recovered, "benchmark-review.json")["indexed_cache"] == review["indexed_cache"]
    assert calls == ["system", "traces"]
    # An earlier ordinary shutdown failure survives otherwise-complete trace recovery.
    (report / "ordinary-outcome.json").write_text('{"complete":false,"workload_exit_code":139}')
    incomplete = tmp_path / "incomplete"
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--recover", str(report), "--output-dir", str(incomplete)])
    with pytest.raises(ValueError, match="clean shutdown"):
        profile_script["main"]()
    partial, = (p for p in incomplete.iterdir() if p.is_dir())
    review = load(partial, "benchmark-review.json")
    assert not review["collection"]["complete"] and review["ordinary_run"]["workload_exit_code"] == 139
    assert partial.with_suffix(".tar.gz").is_file()
    assert calls == ["system", "traces"]


def test_weighted_benchmark_rates_and_exclusions():
    rates = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/benchmark_review.py"))["window_rates"]
    def row(t, proposals, gc, gen):
        return dict(elapsed_seconds=t, proposal_sources={"model": {"submitted": proposals}},
                    decoded_tokens=t*2, training_metrics={"optimizer_steps": t},
                    solved_full=int(t > 3), save_generation=gen,
                    coordinator_timing=dict(session_start_ns=11, full_gc=dict(collections=gc),
                                            phase_ns={"sample": [2000*t, 0], "decode_step": [2000*t, 0]}))
    rows = [row(0, 0, 0, 1), row(2, 10, 0, 1), row(7, 60, 0, 1), row(17, 60, 1, 1), row(21, 70, 1, 2)]
    report = rates(rows)
    assert report["whole"]["submissions_per_second"] == 70/21
    assert report["excluding_pause_intervals"]["submissions_per_second"] == 60/7
    assert report["whole"]["sampling_us_per_token"] == 2
    assert report["whole"]["full_ids_per_million_submissions"] == 1e6/70
    assert [r["reasons"] for r in report["excluded_intervals"]] == [["collections", "report_gap"], ["publications"]]
    assert rates(rows[2:])["excluding_pause_intervals"]["submissions_per_second"] is None
    with pytest.raises(ValueError, match="backwards"):
        rates([rows[1], rows[0]])


def test_ending_bundle_readback(profile_script, tmp_path):
    import hashlib

    bundle = tmp_path / "generation-00000096.pt"
    bundle.write_bytes(b"published")
    after = dict(save_generation=96, checkpoint_digest=hashlib.sha256(bundle.read_bytes()).hexdigest())
    assert profile_script["verify_ending_bundle"](tmp_path, after)["bytes"] == 9
    bundle.write_bytes(b"damaged")
    with pytest.raises(ValueError, match="digest"):
        profile_script["verify_ending_bundle"](tmp_path, after)


@pytest.mark.parametrize("cleanup_pending", [False, True])
def test_full_trace_failure_preserves_ordinary_data_and_only_calibrates_an_idle_device(
        profile_script, ordinary_report, tmp_path, monkeypatch, cleanup_pending):
    monkeypatch.syspath_prepend(str(Path(profile_script["__file__"]).parent))
    output_dir = tmp_path / "results"
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--mode", "full", "--output-dir", str(output_dir)])
    impl = profile_script["main"].__globals__
    def live(args, dest, *rest):
        if args.mode == "system":
            shutil.copytree(ordinary_report, dest, dirs_exist_ok=True)
            (dest / "ordinary-outcome.json").write_text('{"complete":true}')
        else:
            if cleanup_pending:
                (dest / "cleanup-pending.json").write_text('{"cidfiles":["trainer.cid"]}')
            raise profile_script["WorkloadExit"]("139", dest / "trainer.log", True)
    calibration = []
    monkeypatch.setitem(impl, "run_live", live)
    monkeypatch.setitem(impl, "roofline", lambda *args: calibration.append(True))
    with pytest.raises(profile_script["WorkloadExit"]):
        profile_script["main"]()
    report, = (p for p in output_dir.iterdir() if p.is_dir())
    review = json.loads((report / "benchmark-review.json").read_text())
    assert review["ordinary_run"]["complete"] and review["collection"]["workload_exit_code"] == 139
    attempt, = review["diagnostic_attempts"].values()
    assert attempt["workload_exit_code"] == 139 and attempt["stop_requested"]
    assert bool(calibration) == (not cleanup_pending)
    assert report.with_suffix(".tar.gz").is_file()


def test_retry_bad_counter_inventory_reuses_matching_calibration(profile_script, tmp_path, monkeypatch):
    from argparse import Namespace

    inputs, report = tmp_path / "inputs", tmp_path / "report"
    inputs.mkdir()
    old = report / "hardware-old/oeis-roofline-old"
    old.mkdir(parents=True)
    for path in [*(inputs / p for p in ("model.pt", "inputs-hip.pt", "training.json", "publication.json")),
                 tmp_path / "input-digests.json", tmp_path / "writer.lock"]:
        path.touch()
    identity = dict(image="image", revision="code", publication={"generation": 95}, input_digests={"model.pt": "a"},
                    render_node="/dev/dri/renderD128")
    (old / "manifest.json").write_text(json.dumps(dict(identity, complete=True, enumerator_exit=2)))
    for name in ("observed-shapes.json", "selected-shapes.json", "calibration.json"):
        (old / name).write_text("[]")
    (report / "roofline-status.json").write_text(json.dumps(dict(status="collected", inputs=str(inputs),
        manifest=str((old / "manifest.json").relative_to(report)))))
    script = runpy.run_path(str(Path(profile_script["__file__"]).with_name("profile-roofline.py")))
    calls = []
    def run(*args):
        calls.append(args)
        assert args[-2:] == ("--reuse-calibration", old)
        dest = args[args.index("--output-dir") + 1] / "oeis-roofline-new"
        dest.mkdir()
        result = dict(identity, calibration_version=2, enumerator_exit=0, complete=True, counters={})
        script["reuse_calibration"](old, dest, result)
        assert (dest / "calibration.json").read_text() == "[]"
        (dest / "manifest.json").write_text(json.dumps(result))
    monkeypatch.setitem(profile_script["roofline"].__globals__, "run", run)
    for _ in range(2):
        profile_script["roofline"](Namespace(roofline_inputs=str(inputs)), report, tmp_path)
    assert len(calls) == 1
    with pytest.raises(ValueError, match="different image"):
        script["reuse_calibration"](old, report, dict(identity, image="other"))


def test_full_preflight_records_python_failure_and_still_checks_rocm(profile_script, tmp_path, monkeypatch):
    from contextlib import nullcontext

    impl = profile_script["preflight"].__globals__
    monkeypatch.setattr(shutil, "which", lambda _: "/nix/store/spy/bin/py-spy")
    monkeypatch.setitem(impl, "rocm_command", lambda *a: ["rocm"])
    monkeypatch.setitem(impl, "container", lambda *a, **kw: nullcontext("trainer"))
    monkeypatch.setitem(impl, "wait_for", lambda *a, **kw: {"pid": 2})
    monkeypatch.setitem(impl, "output", lambda *a, **kw: "version")
    def unavailable(cid, pid, seconds, dest, spy, *, native):
        assert not native
        raise ValueError("No python processes found")
    monkeypatch.setitem(impl, "python_trace", unavailable)
    windows = []
    monkeypatch.setitem(impl, "rocm_window", lambda cid, pid, seconds, dest: windows.append(pid))
    monkeypatch.setitem(impl, "trace_counts", lambda *args: {"kernels": 8})
    errors = {}
    attach, spy = impl["preflight"](["--cap-add=SYS_PTRACE", "--volume", "/nix/store:/nix/store:ro"],
                                    "image", tmp_path, tmp_path, ("python", "rocm"), stack_errors=errors)
    assert spy is None and attach == [] and errors == {"python": "No python processes found"}
    assert windows == [2]
    assert json.loads((tmp_path / "preflight/results.json").read_text())["rocm"]["kernels"] == 8
