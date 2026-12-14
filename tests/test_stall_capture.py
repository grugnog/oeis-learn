import importlib
import json
import os
import runpy
import struct
import subprocess
import sys
import tarfile
import time
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path

import pytest


@pytest.fixture
def probes(monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    return importlib.import_module("stall_capture"), runpy.run_path(str(scripts / "profile-hip.py"))


def progress(ns):
    return dict(run_id="test", active_workers=[], elapsed_seconds=ns / 1e9,
                coordinator_timing={"monotonic_ns": ns})


def test_task_deltas_use_each_threads_ticks_and_incarnation(probes, tmp_path, monkeypatch):
    stall, _ = probes
    def task(tid, ns_tid, ticks, start, state):
        path = tmp_path / str(tid)
        path.mkdir(exist_ok=True)
        fields = [state] + ["0"] * 19
        fields[11], fields[12], fields[19] = str(ticks), "9", str(start)
        (path / "stat").write_text(f"{tid} (worker ) name) " + " ".join(fields))
        (path / "status").write_text(f"NSpid:\t{tid}\t{ns_tid}\n")
        (path / "wchan").write_text("futex_do_wait" if state == "S" else "0")
        (path / "schedstat").write_text(f"100 {ticks * 3} 1")

    task(500, 2, 100, 4, "S")
    task(505, 7, 10, 8, "R")
    task(506, 8, 900, 10, "R")
    clock = iter([0, 500_000_000, 1_000_000_000])
    monkeypatch.setattr(stall.time, "monotonic_ns", lambda: next(clock))
    step = iter([60, 110])
    def tick(_):
        task(505, 7, next(step), 8, "R")
        task(506, 8, 2, 9000, "S")  # TID reused, incomparable across the first interval.
    monkeypatch.setattr(stall.time, "sleep", tick)
    windows = stall.cpu_windows(tmp_path, 500, 4)
    assert [[t["host_tid"] for t in w["threads"]] for w in windows] == [[505, 500], [505, 500, 506]]
    for window in windows:
        hot, main = window["threads"][:2]
        assert (hot["comm"], hot["container_tid"], hot["cpu_delta_ticks"]) == ("worker ) name", 7, 50)
        assert hot["cpu_percent"] == pytest.approx(100 * 50 / os.sysconf("SC_CLK_TCK") / .5)
        assert (main["wchan"], main["cpu_percent"], hot["runnable_wait_delta_ns"]) == ("futex_do_wait", 0, 150)


def test_hardware_support_and_missing_readings_are_distinct(probes, tmp_path):
    stall, _ = probes
    chip = tmp_path / "class/hwmon/hwmon1"
    chip.mkdir(parents=True)
    temp = chip / "temp1_input"
    temp.write_text("60750")
    (chip / "name").write_text("k10temp")
    (chip / "temp1_label").write_text("Tctl")
    gpu = tmp_path / "gpu"
    gpu.mkdir()
    inventory, sample = stall.sensor_inventory(gpu, tmp_path)
    assert inventory["groups"]["fan_rpm"] == []
    assert inventory["labels_and_limits"][str(chip / "temp1_label")] == "Tctl"
    assert sample()["readings"][str(temp)] == 60750
    temp.unlink()
    assert sample()["readings"][str(temp)] is None
    assert sample()["amdgpu_metrics"] is None
    raw = bytearray(264)
    struct.pack_into("<HBB", raw, 0, len(raw), 3, 0)
    struct.pack_into("<7I", raw, 228, 2, 3, 5, 7, 11, 0xffffffff, 17)
    metrics = gpu / "gpu_metrics"
    metrics.write_bytes(raw)
    counters = sample()["amdgpu_metrics"]["throttle_residency"]
    assert (counters["thm_core"], counters["thm_gfx"], counters["thm_soc"]) == (11, None, 17)
    for unsupported in (raw[:231], struct.pack("<HBB", 264, 3, 1) + raw[4:]):
        metrics.write_bytes(unsupported)
        captured = sample()["amdgpu_metrics"]
        assert "throttle_residency" not in captured and captured["raw_hex"] == unsupported.hex()


def test_external_watchdog_handles_split_logs_and_starved_process(probes, tmp_path, monkeypatch):
    stall, profile = probes
    clock = [0]
    monkeypatch.setattr(stall.time, "monotonic_ns", lambda: clock[0])
    path = tmp_path / "console"
    with path.open("wb", buffering=0) as writer, path.open("rb") as reader:
        beats = stall.Heartbeats(reader, dict(stamp="open", progress=progress(0)), profile["progress_record"])
        record = ("warm " + json.dumps(progress(5_000_000_000))).encode()
        writer.write(record[:30])
        clock[0] = 5_000_000_000
        beats.poll()
        assert beats.before["timestamp"] == "open"
        writer.write(record[30:] + b"\n")
        clock[0] = 15_000_000_000
        beats.poll()
        assert beats.before["timestamp"] == "warm" and beats.trigger is None
        clock[0] += 500_000_000
        beats.poll()
        assert beats.trigger["source"] == "host_report_gap"
        writer.write(b"late Timeout (0:00:10)!\n")
        beats.poll()
        assert beats.watchdog_time == "late" and beats.after is None


def test_native_preflight_requires_a_main_thread_backtrace(probes, tmp_path, monkeypatch):
    stall, profile = probes
    impl = profile["preflight"].__globals__

    @contextmanager
    def toy(common, command, cidfile, logfile, *, target):
        yield "toy"

    monkeypatch.setitem(impl, "container", toy)
    monkeypatch.setitem(impl, "wait_for", lambda *_args, **_kwargs: {"pid": 2})
    # A stack for some other thread is insufficient even if the unwinder exits zero.
    monkeypatch.setattr(stall, "native_stacks", lambda *_: dict(returncode=0, container_tids_with_stacks=[7]))
    with pytest.raises(ValueError, match="attach preflight failed"):
        profile["preflight"]([], "image", tmp_path, tmp_path, (), native="eu-stack")
    assert (tmp_path / "preflight/native.json").is_file()


def test_stall_cli_packages_the_diagnostic_outcome(probes, tmp_path, monkeypatch):
    _, profile = probes

    def live(args, report, source, catalog, work_parent, kinds):
        assert args.mode == "stall" and args.system_seconds == 300 and not kinds
        (report / "stall").mkdir()
        (report / "stall/event.json").write_text('{"outcome": "no_stall_observed"}')

    monkeypatch.setitem(profile["main"].__globals__, "run_live", live)
    monkeypatch.setattr(sys, "argv", ["profile-hip.py", "--mode", "stall", "--system-seconds", "300",
                                      "--output-dir", str(tmp_path)])
    profile["main"]()
    archive, = tmp_path.glob("*.tar.gz")
    with tarfile.open(archive) as bundle:
        result, = (p for p in bundle.getnames() if p.endswith("/result.json"))
        assert json.load(bundle.extractfile(result)) == {"complete": True, "stall_outcome": "no_stall_observed"}


@pytest.mark.parametrize("scenario,outcome", [
    ("normal", "no_stall_observed"), ("stall", "captured"), ("missing_frame", "partial"),
    ("denied", "partial"), ("already_over", "resumed_before_sampling"),
    ("quick_recovery", "resumed_before_attach"), ("overlap", "progress_during_attach"),
])
def test_diagnostic_window(probes, tmp_path, monkeypatch, scenario, outcome):
    stall, profile = probes
    impl = profile["stall_window"].__globals__
    before = dict(stamp="start", progress=progress(time.monotonic_ns()))
    log = tmp_path / "system-console.log"
    first = "start " + json.dumps(before["progress"]) + "\n"
    log.write_text(first if scenario == "normal" else first + "gap Timeout (0:00:10)!\n")
    attach = []

    @contextmanager
    def window(cid, coord, gpu, report, *, hardware, since):
        assert since == "start"
        yield Future()

    def resume(stamp):
        with log.open("a") as stream:
            stream.write("next " + json.dumps(progress(stamp)) + "\n")

    if scenario == "already_over":
        resume(time.monotonic_ns())

    def cpu(*args):
        hot = dict(host_tid=55, container_tid=7, cpu_delta_ticks=50)
        if scenario == "quick_recovery":
            resume(time.monotonic_ns())
        return [dict(threads=[hot]), dict(threads=[dict(hot, host_tid=56, container_tid=8)])]

    def podman(cmd, *, stdout, stderr, timeout):
        attach.append(cmd)
        assert cmd[-2:] == ["-p", "2"]
        if scenario == "denied":
            print("Operation not permitted", file=stdout)
        else:
            tids = [2, 8] if scenario == "missing_frame" else [2, 7, 8]
            for tid in tids:
                print(f"TID {tid}:\n#0  0xfed named_function - /lib/example.so\n#1  0xabc caller", file=stdout)
            if scenario == "missing_frame":
                print("TID 7:\n#0  0xabc", file=stdout)
        resume(time.monotonic_ns() + (0 if scenario == "overlap" else 1_000_000_000))
        return subprocess.CompletedProcess(cmd, 2 if scenario == "denied" else 1)

    monkeypatch.setitem(impl, "system_window", window)
    monkeypatch.setitem(impl, "process_stats", lambda *_: {"start_ticks": 1})
    monkeypatch.setattr(stall, "cpu_windows", cpu)
    monkeypatch.setattr(stall, "sensor_inventory", lambda *_: ({}, lambda: {}))
    monkeypatch.setattr(stall, "kernel_log", lambda *_: {"returncode": 0})
    monkeypatch.setattr(stall.subprocess, "run", podman)
    profile["stall_window"]("container", before, (2, 50, 1), tmp_path, tmp_path, .1, "eu-stack")
    dest = tmp_path / "stall"
    event = json.loads((dest / "event.json").read_text())
    assert event["outcome"] == outcome
    assert event.get("cause") == (None if scenario == "normal" else "unexplained")
    assert bool(attach) == (scenario not in ("normal", "already_over", "quick_recovery"))
    if scenario != "normal":
        assert event["trigger"]["source"] == "learner_watchdog"
        assert event["following_report_seen"]
        assert (dest / "after.json").is_file()
        assert (dest / "thread-cpu.json").is_file() == (scenario != "already_over")
