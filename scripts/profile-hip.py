#!/usr/bin/env python3
"""Profile a disposable continuation of the latest stopped HIP save.

Run scripts/profile-hip.py --mode full from the workstation checkout. After five minutes of
warm search, sample ordinary training for at least twenty minutes and through
one hourly save. On a separate warmed copy, sample Python stacks for 60 seconds and ROCm for ten seconds.
Recovery, preflight, profiling and the final save are outside the ordinary throughput
interval. Return the printed .tar.gz. Use --mode system or --mode traces for independent invocations.
If a run stopped after the ordinary window, pass --recover REPORT (directory or .tar.gz).
This rebuilds the summary from its saved samples and collects only missing live traces
from the same starting save and image. Full captures also sample worker handoffs on the trace copy,
write benchmark-review.json and run hardware calibration when frozen G95 inputs are available. Add --mode system for offline recovery only.
Recovery writes a new report and archive. trace-retry-*/ holds each new trace session.
OEIS_RUN, OEIS_CATALOG and OEIS_RENDER_NODE use the run-hip.sh conventions.
The collector uses OEIS_HIP_IMAGE when present in local Podman storage. Otherwise
it reuses or builds the checkout's image. Recovery uses the original run's exact local image.
A disposable copy normally includes the stopped visible index. Use --cold-index to
measure a rebuild. visible-index.json records what the copied learner actually used.
Missing host tools can be obtained with Nix.

system-summary.json uses ordinary live reports and host samples. Each CPU core is
one CPU-second per wall second. Worker roles come from reported assignments.
system.jsonl preserves host and container PIDs, process start ticks, main-thread
run and runnable-wait time, and cumulative I/O bytes. GPU readings are device-wide.
hwmon temperature is in millidegrees Celsius, power in microwatts and fan speed
in RPM. Unavailable sensors are null. phases.jsonl carries Unix and monotonic
timestamps. The raw Python stacks and ROCm database are in separate directories.
New learner images report exclusive coordinator phase times in [wall, main-thread CPU]
nanoseconds. system-summary.json includes window deltas and the phases between optimizer
return and the first input transfer. A ten-second gap between heartbeats dumps Python
stacks to trainer.log. Short ROCm windows also mark these two host-side boundaries.

Use --mode stall for a separate diagnostic copy. After warmup it waits up to
--system-seconds (default 1800) for the ten-second watchdog, measures per-thread
CPU twice, then collects native stacks. stall/ holds the event and sensor inventory.
"""

import fcntl
import argparse
import fcntl
import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from threading import Event

REPO = Path(__file__).resolve().parents[1]
INTERVAL = 2
TRACE_DIR = "/tmp/oeis-profile"
TRACE_KINDS = ("python", "rocm")
DURATIONS = dict(warmup_seconds=300, python_seconds=60, rocm_seconds=10, startup_seconds=3600, handoff_seconds=120)
LOG_STAMP = re.compile(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z ")
CAPTURE_ERRORS = (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError)
PREFLIGHT = """
import json, os, signal, time, torch
stopped = False
def request_stop(*_):
    global stopped
    stopped = True
signal.signal(signal.SIGINT, request_stop)
x = torch.ones(1024, device="cuda")
print(json.dumps(dict(pid=os.getpid(), torch=str(torch.__version__), hip=torch.version.hip,
                      gpu=torch.cuda.get_device_name(0))), flush=True)
while not stopped:
    x.add_(1).cpu()
    time.sleep(.005)
"""
ROCM_RUNNER = """
import ctypes, json, os, signal, sys, threading, time
from pathlib import Path
out = Path(sys.argv.pop(1))
seconds = int(sys.argv.pop(1))
api = ctypes.CDLL(None)
try:
    resume, pause = api.roctxProfilerResume, api.roctxProfilerPause
except AttributeError:
    api = ctypes.CDLL("librocprofiler-sdk-roctx.so.1")
    resume, pause = api.roctxProfilerResume, api.roctxProfilerPause
resume.argtypes = pause.argtypes = [ctypes.c_uint64]
start = threading.Event()
os.environ["OEIS_ROCTX_WINDOW"] = "0"
signal.signal(signal.SIGUSR2, lambda *_: start.set())
def record():
    start.wait()
    begin = time.monotonic_ns()
    resumed = resume(0)
    os.environ["OEIS_ROCTX_WINDOW"] = "1" if resumed == 0 else "0"
    try:
        time.sleep(seconds)
    finally:
        os.environ["OEIS_ROCTX_WINDOW"] = "0"
        paused = pause(0)
    pending = out / "window.tmp"
    pending.write_text(json.dumps(dict(start_ns=begin, end_ns=time.monotonic_ns(), pid=os.getpid(),
                                      seconds=seconds, resume_status=resumed, pause_status=paused)))
    pending.replace(out / "window.json")
threading.Thread(target=record, daemon=True).start()
(out / "target.pid").write_text(str(os.getpid()))
if sys.argv[1] == "-c":
    exec(sys.argv[2])
else:
    from oeis_learn.cli import main
    sys.argv = sys.argv[1:]
    sys.exit(main())
"""


def run(*args, **options):
    return subprocess.run(args, check=True, text=True, **options)


def output(*args, **options):
    return run(*args, stdout=subprocess.PIPE, **options).stdout.strip()


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def line(stream, **data):
    print(json.dumps(data, separators=(",", ":")), file=stream, flush=True)


def clock():
    return dict(unix_ns=time.time_ns(), monotonic_ns=time.monotonic_ns())


def mark(out, phase):
    cpu = os.times()
    with (out / "phases.jsonl").open("a") as f:
        line(f, **clock(), phase=phase, collector_cpu_seconds=cpu.user + cpu.system,
             completed_child_cpu_seconds=cpu.children_user + cpu.children_system)
    print(time.strftime("%H:%M:%S", time.gmtime()), "UTC", phase, flush=True)


def capture_manifest(report, work, started):
    def saved(name):
        path = report / name
        return json.loads(path.read_text()) if path.is_file() else {}

    env = saved("environment.json")
    def identity(name):
        row = saved(name)
        return {k: row.get(k) for k in ("run_id", "save_generation", "checkpoint_digest", "catalog_revision", "model_version")}

    counts = {}
    for name in ("system.jsonl", "system-progress.jsonl", "lifecycle.jsonl", "phases.jsonl"):
        path = report / name
        if path.is_file():
            with path.open("rb") as stream:
                counts[name] = sum(1 for _ in stream)
    missed = {}
    terminal = None
    for filename in ("trainer.log", "python/attach.log"):
        path = report / filename
        if path.is_file():
            matches = []
            with path.open(errors="replace") as stream:
                for row in stream:
                    if filename == "trainer.log" and '"coordinator_timing"' in row:
                        record = progress_record(row)
                        if record and record["progress"].get("coordinator_timing"):
                            terminal = record["progress"]["coordinator_timing"]
                    if len(matches) < 32 and re.search(r"\b(dropped|lost)\s+\d+\s+(records|samples|events)\b", row, re.I):
                        matches.append(row.strip()[:300])
            missed[filename] = matches[:32]
    write(report / "capture-manifest.json", dict(start=started, end=clock(), clone=str(work / "state"),
          learner=env.get("revision"), collector=env.get("collector_revision"), image=env.get("image"),
          options=env.get("options"), opening=identity("before.json"), ending=identity("after.json"),
          visible_index=saved("visible-index.json"), record_counts=counts,
          profiler_counts={k: saved(f"{k}/counts.json") for k in TRACE_KINDS if (report / k / "counts.json").is_file()},
          profiler_drop_messages=missed, profiler_total_dropped=None,
          last_coordinator_timing=terminal,
          unavailable_sensor_groups=saved("sensor-inventory.json").get("unavailable_groups")))


def tools_ready(mode, kinds):
    packages = []
    if mode not in ("traces", "native") and not all(shutil.which(t) for t in ("mpstat", "iostat")):
        packages.append("nixpkgs#sysstat")
    if "python" in kinds and not shutil.which("py-spy"):
        packages.append("nixpkgs#py-spy")
    if packages:
        if not shutil.which("nix"):
            raise ValueError(f"Install the missing tools or provide nix shell for {', '.join(packages)}.")
        os.environ["PATH"] = output("nix", "shell", *packages, "-c", "printenv", "PATH")


def image_exists(reference):
    probe = subprocess.run(["podman", "image", "exists", reference])
    if probe.returncode == 1:
        return False
    probe.check_returncode()
    return True


def image_id(revision, checkout=REPO):
    tag = f"oeis-learn:perf-{revision[:12]}"
    reference = os.environ.get("OEIS_HIP_IMAGE") or tag
    if not image_exists(reference):
        if reference != tag:
            print(f"OEIS_HIP_IMAGE {reference} is absent from local Podman storage. Using {tag}.",
                  file=sys.stderr, flush=True)
        if reference == tag or not image_exists(tag):
            run("podman", "build", "--build-arg", f"OEIS_CODE_REVISION={revision}", "-t", tag, str(checkout))
        reference = tag
    return inspect_image(reference, revision)


def inspect_image(reference, revision):
    fmt = '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
    parts = output("podman", "image", "inspect", "--format", fmt, reference).split()
    if len(parts) != 2 or parts[1] != revision:
        raise ValueError(f"Image {reference} must be built from checkout {revision}.")
    return parts[0]


def mount(source, destination, readonly=True):
    return ["--volume", f"{source}:{destination}:{'ro' if readonly else 'rw'}"]


def snapshot(source, dest, cold_index=False):
    # Run recovery against independent files, including SQLite's stopped WAL if present.
    files = [source / "archive.sqlite", *sorted(source.glob("generation-*.pt"))]
    if len(files) < 2:
        raise ValueError("The selected state has no complete generation bundle.")
    sidecars = ("-wal", "-shm", "-journal")
    for suffix in sidecars:
        path = source / ("archive.sqlite" + suffix)
        if path.exists():
            files.append(path)
    index = source / "visible-index.sqlite"
    if cold_index:
        index_copy = "requested_cold"
    elif not index.is_file():
        index_copy = "absent"
    elif any((source / (index.name + suffix)).exists() for suffix in sidecars):
        index_copy = "has_sqlite_sidecars"
    else:
        files.append(index)
        index_copy = "copied"
    print(f"Copying {sum(p.stat().st_size for p in files) / 2**30:.1f} GiB of state, using reflinks where available.", flush=True)
    run("cp", "--dereference", "--reflink=auto", "--sparse=always", "--", *files, dest)
    return index_copy


def settings(saved):
    args = []
    for key in ("fast_workers", "solver_workers", "check_workers",
                "solver_fit_seconds", "proposal_batch_size", "training_batch_size"):
        args += ["--" + key.replace("_", "-"), str(saved[key])]
    for key in ("archive_transfer", "cross_target_matching"):
        if saved[key]:
            args.append("--" + key.replace("_", "-"))
    return args


def status(image, state):
    data = json.loads(output("podman", "run", "--rm", "--network=none", "--userns=keep-id",
                             *mount(state, "/state", False), image, "status", "--state", "/state"))
    if not data.get("save_generation") or not re.fullmatch("[0-9a-f]{64}", data.get("checkpoint_digest", "")):
        raise ValueError("Expected a complete starting or ending publication.")
    return data


def verify_ending_bundle(state, after):
    path = state / f"generation-{after['save_generation']:08d}.pt"
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != after["checkpoint_digest"]:
        raise ValueError(f"Ending checkpoint bytes disagree with the published digest for {path.name}.")
    return dict(file=path.name, bytes=path.stat().st_size, sha256=digest)


def signal_target(cid, pid, sig):
    run("podman", "exec", cid, "python3", "-c", "import os,sys; os.kill(int(sys.argv[1]), int(sys.argv[2]))",
        str(pid), str(int(sig)))


class WorkloadExit(RuntimeError):
    def __init__(self, code, logfile, stop_requested):
        super().__init__(f"Workload exited with {code}. See {logfile}.")
        self.code = int(code)
        self.stop_requested = stop_requested


@contextmanager
def container(common, command, cidfile, logfile, *, target=None):
    # Keep this invocation's ID until removal succeeds, including on cancellation.
    try:
        run(*common, "--cidfile", str(cidfile), *command, stdout=subprocess.DEVNULL)
        yield cidfile.read_text().strip()
    finally:
        if cidfile.exists() and (cid := cidfile.read_text().strip()):
            running = output("podman", "inspect", "--format", "{{.State.Running}}", cid) == "true"
            if running:
                if target and (pid := number(target)):
                    signal_target(cid, pid, signal.SIGINT)
                else:
                    run("podman", "kill", "--signal", "INT", cid, stdout=subprocess.DEVNULL)
            # A large archive may need minutes for the final save. Never force-remove a writer.
            code = output("podman", "wait", cid, timeout=1800)
            with logfile.open("w") as f:
                run("podman", "logs", "--timestamps", cid, stdout=f, stderr=subprocess.STDOUT)
            run("podman", "rm", cid, stdout=subprocess.DEVNULL)
            cidfile.unlink(missing_ok=True)
            if code != "0":
                raise WorkloadExit(code, logfile, running)


def processes(cid):
    listing = output("podman", "top", cid, "pid", "hpid", "ppid", timeout=15)
    return [tuple(map(int, row.split())) for row in listing.splitlines()[1:]]


def coordinator(cid, pid=None):
    for proc in processes(cid):
        if proc[0] == pid:
            return proc
        if pid is None and proc[2] == 1:
            cmd = (read_text(Path(f"/proc/{proc[1]}/cmdline")) or "").split("\0")
            if any(Path(arg).name == "oeis-learn" and cmd[i+1:i+2] == ["run"] for i, arg in enumerate(cmd)):
                return proc
    raise ValueError("Could not identify the oeis-learn run coordinator under the container init process.")


def live_progress(row):
    return isinstance(row, dict) and all(key in row for key in ("active_workers", "run_id", "elapsed_seconds"))


def progress_record(line):
    stamp, _, body = line.partition(" ")
    data = body.encode()
    # Podman prefixes each 8 KiB partial record, even in the middle of a JSON key.
    # Only remove prefixes at the original byte boundaries, before decoding JSON.
    for offset in range(8192, len(data), 8192):
        if match := LOG_STAMP.match(data, offset):
            data = data[:offset] + data[match.end():]
    try:
        row = json.loads(data)
    except ValueError:
        return None
    if live_progress(row):
        return dict(timestamp=stamp, progress=row)


def latest(cid):
    # Podman's timestamp anchors the trainer record to the host sensor clock.
    log = output("podman", "logs", "--timestamps", "--tail", "6", cid, stderr=subprocess.STDOUT, timeout=20)
    for row in reversed(log.splitlines()):
        if rec := progress_record(row):
            return dict(stamp=rec["timestamp"], **clock(), progress=rec["progress"])
    return None


def wait_for(cid, read, seconds, description, accept=bool, interval=5):
    deadline = time.monotonic() + seconds
    while True:
        data = read(cid)
        if accept(data):
            return data
        if time.monotonic() >= deadline or output("podman", "inspect", "--format", "{{.State.Running}}", cid, timeout=20) != "true":
            raise RuntimeError(f"Trainer or preflight stopped or timed out waiting for {description}.")
        time.sleep(interval)


def advancing(start, end):
    return (end and end["run_id"] == start["run_id"] and end["decoded_tokens"] > start["decoded_tokens"]
            and end["training_metrics"]["optimizer_steps"] > start["training_metrics"]["optimizer_steps"]
            and end["proposal_sources"]["model"]["submitted"] > start["proposal_sources"]["model"]["submitted"])


def python_trace(cid, pid, seconds, dest, spy, native=False):
    dest.mkdir()
    # Both the target and the attach helper can write here in their private container.
    target = f"{TRACE_DIR}/python"
    run("podman", "exec", cid, "mkdir", "-p", target)
    run("podman", "exec", cid, "chmod", "1777", target)
    args = [spy, "record", *(["--native"] if native else []), "--pid", str(pid), "--rate", "20", "--duration", str(seconds),
            "--subprocesses", "--threads", "--idle", "--format", "speedscope", "-o", f"{target}/stacks.json"]
    with (dest / "attach.log").open("w") as f:
        started = clock()
        run("podman", "exec", "--user", "0", cid,
            "timeout", "--kill-after=5", str(seconds + 120), *args,
            stdout=f, stderr=subprocess.STDOUT, timeout=seconds + 180)
    ended = clock()
    run("podman", "cp", f"{cid}:{target}/.", str(dest), timeout=180)
    write(dest / "collection.json", dict(start=started, end=ended, native=native, rate_hz=20,
                                         seconds=seconds, container_pid=pid))
    return trace_counts("python", dest)


def rocm_arguments(directory, seconds, command):
    # The learner owns SIGINT so it can finish and publish before rocprofv3 flushes at exit.
    return ["--disable-signal-handlers", "--selected-regions", "--hip-trace", "--kernel-trace",
            "--memory-copy-trace", "--marker-trace", "--output-format", "rocpd", "--output-directory", str(directory),
            "--", "python3", "-u", "-c", ROCM_RUNNER, str(directory), str(seconds), *command]


def rocm_command(dest, image, seconds, command):
    dest.mkdir()
    return [*mount(dest, "/trace", False), "-e", "ROCPROF_TMPDIR=/trace", "--entrypoint", "rocprofv3", image,
            *rocm_arguments("/trace", seconds, command)]


def rocm_window(cid, pid, seconds, dest):
    if pid != number(dest / "target.pid"):
        raise ValueError("The profiler target differs from the live process.")
    signal_target(cid, pid, signal.SIGUSR2)
    wait_for(cid, lambda _: (dest / "window.json").is_file(), seconds + 60, "the bounded ROCm trace", interval=1)
    if check_rocm_window(dest) != seconds:
        raise ValueError("The ROCm window has the wrong requested duration.")


def check_rocm_window(dest):
    window = json.loads((dest / "window.json").read_text())
    seconds = window["seconds"]
    duration = (window["end_ns"] - window["start_ns"]) / 1e9
    if (window["pid"] != number(dest / "target.pid") or window["resume_status"] or window["pause_status"]
            or seconds < 1 or not seconds <= duration <= seconds + 5):
        raise ValueError("The ROCm window did not cover the requested interval in the target process.")
    return seconds


def trace_counts(kind, dest):
    if kind == "python":
        data = json.loads((dest / "stacks.json").read_text())
        if not isinstance(data, dict) or not isinstance(data.get("profiles"), list):
            raise ValueError(f"Invalid Python stack trace in {dest}.")
        threads = [{"thread": p.get("name"), "samples": len(p.get("samples", []))} for p in data.get("profiles", [])]
        samples = sum(p["samples"] for p in threads)
        if not data.get("shared", {}).get("frames") or not samples:
            raise ValueError(f"Empty Python stack trace in {dest}.")
        return {"thread_samples": samples, "by_thread": threads}
    counts = Counter()
    kernel_ns = Counter()
    if (dest / "target.pid").exists():
        check_rocm_window(dest)
    for path in dest.rglob("*.db"):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            counts["kernels"] += db.execute("SELECT count(*) FROM rocpd_kernel_dispatch").fetchone()[0]
            counts["hip_api"] += db.execute("""
                SELECT count(*) FROM rocpd_event e JOIN rocpd_string s ON s.id=e.category_id AND s.guid=e.guid
                WHERE s.string GLOB 'HIP*API' OR s.string GLOB 'HIP*API_EXT'
            """).fetchone()[0]
            counts["copies"] += db.execute("SELECT count(*) FROM rocpd_memory_copy").fetchone()[0]
            for name, duration in db.execute("""
                SELECT coalesce(k.display_name, k.kernel_name, '<unnamed>'), sum(d.end-d.start)
                FROM rocpd_kernel_dispatch d LEFT JOIN rocpd_info_kernel_symbol k ON k.id=d.kernel_id AND k.guid=d.guid
                GROUP BY 1
            """):
                kernel_ns[name] += duration
    if not counts["kernels"] or not counts["hip_api"]:
        raise ValueError(f"No HIP API or GPU kernel activity in {dest}. See the workload log.")
    return dict(counts, top_kernels_by_summed_duration_ns=kernel_ns.most_common(15))


def read_text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def number(path):
    value = read_text(path)
    return int(value) if value and value.lstrip("-").isdigit() else None


def process_cgroup(hpid):
    rows = (read_text(Path(f"/proc/{hpid}/cgroup")) or "").splitlines()
    return next((Path("/sys/fs/cgroup") / row[3:].lstrip("/") for row in rows
                 if row.startswith("0::/") and row[3:] != "/" and ".." not in Path(row[3:]).parts), None)


@contextmanager
def lifecycle(report, gpu):
    from stall_capture import sensor_inventory

    inventory, sensors = sensor_inventory(gpu)
    inventory["unavailable_groups"] = [group for group, paths in inventory["groups"].items() if not paths]
    write(report / "sensor-inventory.json", inventory)
    stop = Event()

    def collect():
        cg = None
        with (report / "lifecycle.jsonl").open("w") as stream:
            while True:
                if cg is None and (path := read_text(report / "learner-cgroup.txt")):
                    cg = Path(path)
                disk = {}
                for row in (read_text(Path("/proc/diskstats")) or "").splitlines():
                    fields = row.split()
                    if len(fields) >= 14 and not fields[2].startswith(("loop", "ram")):
                        disk[fields[2]] = [int(fields[5]) * 512, int(fields[9]) * 512]
                mem = (read_text(Path("/proc/meminfo")) or "").splitlines()
                cpu = (read_text(Path("/proc/stat")) or "").splitlines()
                line(stream, **clock(), host_disk_read_write_bytes=disk,
                     host_cpu_ticks=[int(n) for n in cpu[0].split()[1:9]] if cpu else None,
                     memory_kib={r.split(":")[0]: int(r.split()[1]) for r in mem if r.startswith(("Dirty:", "Writeback:"))},
                     pressure={k: read_text(Path("/proc/pressure") / k) for k in ("cpu", "memory", "io")},
                     learner_cgroup={k: read_text(cg / k) for k in ("cpu.stat", "io.stat", "cpu.pressure",
                                    "memory.pressure", "io.pressure")} if cg and cg.is_dir() else None,
                     hardware=sensors())
                if stop.wait(INTERVAL):
                    break

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(collect)
        try:
            yield
        finally:
            stop.set()
            future.result()


def process_stats(pid, hpid):
    proc = Path("/proc") / str(hpid)
    stat = read_text(proc / "stat")
    if not stat:
        return None
    # A process name in parentheses can itself contain spaces or parentheses.
    fields = stat.rsplit(")", 1)[1].split()
    if pid is None:
        ns = re.search(r"^NSpid:\s*(.+)$", read_text(proc / "status") or "", re.M)
        if not ns:
            return None
        pid = int(ns.group(1).split()[-1])
    io = dict(row.split(": ") for row in (read_text(proc / "io") or "").splitlines())
    sched = (read_text(proc / "schedstat") or "").split()
    return dict(pid=pid, hpid=hpid, start_ticks=int(fields[19]), state=fields[0], wchan=read_text(proc / "wchan"),
                cpu_ticks=int(fields[11]) + int(fields[12]), major_faults=int(fields[9]),
                rss_bytes=int(fields[21]) * os.sysconf("SC_PAGE_SIZE"), threads=int(fields[17]),
                main_run_ns=int(sched[0]) if sched else None, main_wait_ns=int(sched[1]) if sched else None,
                read_bytes=int(io["read_bytes"]) if io else None, write_bytes=int(io["write_bytes"]) if io else None)


def system_samples(cid, coord, gpu, dest, stop, hardware=None):
    sensors = {key: gpu / key for key in ("gpu_busy_percent", "mem_busy_percent", "mem_info_vram_used",
               "mem_info_vram_total", "mem_info_gtt_used", "mem_info_gtt_total")}
    hwmon = next(iter(sorted((gpu / "hwmon").glob("hwmon*"))), gpu / "hwmon")
    for name in ("temp1_input", "fan1_input", "power1_average", "power1_input", "freq1_input"):
        sensors[name] = hwmon / name
    cg = process_cgroup(coord[1])
    keys = ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree", "Dirty", "Writeback")
    with dest.open("w") as f:
        while not stop.is_set():
            tick = time.monotonic()
            mem = dict((v[0].rstrip(":"), int(v[1])) for row in Path("/proc/meminfo").read_text().splitlines()
                       if (v := row.split())[0].rstrip(":") in keys)
            # A private cgroup follows replacement workers without launching a monitor in the container.
            members = read_text(cg / "cgroup.procs") if cg else None
            if members and str(coord[1]) in members.split():
                pids = [(None, int(hpid)) for hpid in members.split()]
            else:
                pids = [(pid, hpid) for pid, hpid, _ in processes(cid)]
            tasks = [t for pid, hpid in pids if (t := process_stats(pid, hpid))]
            line(f, **clock(), gpu={k: number(p) for k, p in sensors.items()}, memory_kib=mem,
                 cpu_ticks=list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9])),
                 pressure={k: read_text(Path("/proc/pressure") / k) for k in ("cpu", "io", "memory")},
                 cgroup={k: read_text(cg / k) for k in ("cpu.max", "cpu.stat", "cpuset.cpus.effective",
                         "memory.current", "memory.max", "memory.events", "io.stat")} if cg else None, tasks=tasks,
                 **({"hardware": hardware()} if hardware else {}))
            stop.wait(max(0, INTERVAL - (time.monotonic() - tick)))


@contextmanager
def system_window(cid, coord, gpu, out, *, hardware=None, since=None):
    stop = Event()
    with ExitStack() as stack:
        children = []
        for filename, command in (
            ("mpstat.txt", ["mpstat", "-P", "ALL", str(INTERVAL)]),
            ("iostat.txt", ["iostat", "-d", "-x", "-y", "-t", str(INTERVAL)]),
            ("system-console.log", ["podman", "logs", "--timestamps", "--follow",
                                    *(["--since", since] if since else ["--tail", "16"]), cid]),
        ):
            f = stack.enter_context((out / filename).open("w"))
            p = subprocess.Popen(command, stdout=f, stderr=subprocess.STDOUT)
            children.append(p)
            stack.callback(p.wait)
            stack.callback(p.terminate)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        future = pool.submit(system_samples, cid, coord, gpu, out / "system.jsonl", stop, hardware)
        try:
            yield future
        finally:
            stop.set()
            future.result()
            if any(p.poll() is not None for p in children):
                raise RuntimeError("A system collector exited early. See the host and console logs.")


def distribution(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return dict(samples=len(values), mean=statistics.mean(values), p50=statistics.median(values),
                p95=values[math.ceil(.95 * len(values)) - 1], p99=values[math.ceil(.99 * len(values)) - 1],
                min=values[0], max=values[-1])


def handoff_summary(first, last):
    counts = {k: v - first["counts"].get(k, 0) for k, v in last["counts"].items()}
    intervals = {}
    for name, end in last["histograms"].items():
        start = first["histograms"].get(name, {})
        bins = sorted((int(key), n - start.get(key, 0)) for key, n in end.items())
        n = sum(count for _, count in bins)
        if not n:
            continue
        row = {"samples": n}
        seen = 0
        for bucket, count in bins:
            seen += count
            for p in (50, 95, 99):
                if seen * 100 >= p * n:
                    row.setdefault(f"p{p}", bucket if name.endswith(".batch_items") else (1 << bucket) - 1)
        intervals[name] = row
    return dict(counts=counts, percentile_upper_bounds=intervals,
                distinct_recipients_at_start=first["distinct_recipients"],
                distinct_recipients_at_end=last["distinct_recipients"])


def system_summary(out, *, recover=False):
    a, b = (json.loads((out / f"system-{endpoint}.json").read_text())["progress"] for endpoint in ("start", "end"))
    with (out / "system-progress.jsonl").open() as stream:
        records = [json.loads(s) for s in stream]
    if (len(records) < 2 or records[0]["progress"] != a or records[-1]["progress"] != b or
            any(r["progress"]["run_id"] != a["run_id"] for r in records)):
        raise ValueError("The saved progress stream does not match the ordinary window endpoints.")
    saved_reports = len(records)
    if recover and (out / "trainer.log").exists():
        start, end = records[0]["timestamp"], records[-1]["timestamp"]
        by_time = {r["progress"]["elapsed_seconds"]: r for r in records}
        with (out / "trainer.log").open() as log:
            for item in log:
                if not (rec := progress_record(item)) or not start <= rec["timestamp"] <= end:
                    continue
                row = rec["progress"]
                if row["run_id"] == a["run_id"] and a["elapsed_seconds"] <= row["elapsed_seconds"] <= b["elapsed_seconds"]:
                    by_time[row["elapsed_seconds"]] = rec
        records = [by_time[t] for t in sorted(by_time)]
        with (out / "system-progress-recovered.jsonl").open("w") as stream:
            for rec in records:
                line(stream, **rec)
    rows = [r["progress"] for r in records]
    a, b = rows[0], rows[-1]
    if any(y["elapsed_seconds"] < x["elapsed_seconds"] for x, y in zip(rows, rows[1:])):
        raise ValueError("Ordinary progress is out of order.")
    coord = json.loads((out / "coordinator.json").read_text())
    seconds = b["elapsed_seconds"] - a["elapsed_seconds"]
    samples = [json.loads(s) for s in (out / "system.jsonl").read_text().splitlines()]
    if seconds <= 0 or len(samples) < max(2, int(seconds / INTERVAL * .8)) or not advancing(a, b):
        raise ValueError("Insufficient system samples or no advancing training and decoding in the ordinary window.")
    if seconds > 15 and len(rows) == 2:
        raise ValueError("The ordinary progress stream is missing its intermediate reports.")
    host = [y-x for x, y in zip(samples[0]["cpu_ticks"], samples[-1]["cpu_ticks"])]
    env = json.loads((out / "environment.json").read_text())
    ticks = env.get("cpu_tick_hz", os.sysconf("SC_CLK_TCK"))
    roles = defaultdict(set)
    roles[coord["container_pid"]].add("coordinator")
    lanes = dict(fast="fast", solver="solver", stateful="solver", visible="check", admit="check", cross_admit="check")
    queues, assignments = defaultdict(list), defaultdict(list)
    without_pid = incomplete = 0
    for row in rows:
        busy = Counter()
        workers = row.get("active_workers")
        complete = isinstance(workers, list)
        for worker in workers if isinstance(workers, list) else ():
            stage = worker.get("stage") if isinstance(worker, dict) else None
            if not isinstance(stage, str) or stage not in row["pending_by_stage"]:
                complete = False
                continue
            busy[stage] += 1
            pid = worker.get("pid")
            if type(pid) is not int or pid < 1:
                without_pid += 1
            elif stage in lanes:
                roles[pid].add(lanes[stage])
        incomplete += int(not complete)
        for stage, depth in row["pending_by_stage"].items():
            queues[stage].append(depth)
            if complete:
                assignments[stage].append(busy[stage])
    prev, used = {}, Counter()
    for snap in samples:
        current = {}
        for p in snap["tasks"]:
            key = p["hpid"], p["start_ticks"]
            current[key] = p["cpu_ticks"]
            if key in prev:
                labels = roles[p["pid"]]
                role = next(iter(labels)) if len(labels) == 1 else "unclassified"
                used[role] += current[key] - prev[key]
        prev = current
    sampled_s = (samples[-1]["monotonic_ns"]-samples[0]["monotonic_ns"]) / 1e9
    if sampled_s <= 0 or sampled_s < .8 * seconds or sum(host) <= 0:
        raise ValueError("System samples cover too little of the ordinary interval.")
    model = b["proposal_sources"]["model"]["submitted"] - a["proposal_sources"]["model"]["submitted"]
    submissions = [sum(src["submitted"] for src in row["proposal_sources"].values()) for row in (a, b)]
    coordinator_rss = [p["rss_bytes"] for s in samples for p in s["tasks"] if p["hpid"] == coord["host_pid"]]
    if len(coordinator_rss) < len(samples) * .8:
        raise ValueError("Too few samples included the live coordinator.")
    cgroup_mem = [int(c["memory.current"]) for s in samples if (c := s["cgroup"]) and c["memory.current"]]
    gaps = [y["elapsed_seconds"] - x["elapsed_seconds"] for x, y in zip(rows, rows[1:])]
    saved = [dict(generation=y["save_generation"], previous_report_elapsed=x["elapsed_seconds"],
                  next_report_elapsed=y["elapsed_seconds"]) for x, y in zip(rows, rows[1:])
             if x["save_generation"] != y["save_generation"]]
    info = dict(active_seconds=seconds, system_sample_seconds=sampled_s, system_samples=len(samples), live_reports=len(rows),
                additional_reports_recovered=len(rows)-saved_reports,
                longest_live_report_gap_seconds=max(gaps), publications=b["save_generation"]-a["save_generation"],
                reports_bracketing_publications=saved,
                cpu_tick_hz=ticks, host_busy_percent=100*(sum(host)-host[3]-host[4])/sum(host),
                observed_cpu_cores={k: v/ticks/sampled_s for k,v in used.items()},
                gpu={key: distribution(s["gpu"][key] for s in samples) for key in samples[0]["gpu"]},
                available_memory_kib=distribution(s["memory_kib"]["MemAvailable"] for s in samples),
                coordinator_rss_bytes=distribution(coordinator_rss), cgroup_memory_bytes=distribution(cgroup_mem),
                pending_by_stage={k: distribution(v) for k,v in queues.items()}, model_proposals_per_second=model/seconds,
                assigned_workers_by_stage={k: distribution(assignments[k]) for k in queues},
                worker_assignments_without_pid=without_pid, reports_without_complete_worker_stages=incomplete,
                submissions_per_second=(submissions[1] - submissions[0]) / seconds,
                cross_checks_per_second=(b["matching_metrics"]["checks_completed"]-a["matching_metrics"]["checks_completed"])/seconds,
                decoded_tokens_per_second=(b["decoded_tokens"]-a["decoded_tokens"])/seconds,
                training_examples_per_second=(b["training_metrics"]["examples"]-a["training_metrics"]["examples"])/seconds,
                optimizer_steps_per_second=(b["training_metrics"]["optimizer_steps"]-a["training_metrics"]["optimizer_steps"])/seconds,
                coordinator_cpu_seconds={key: b["training_metrics"][key] - a["training_metrics"][key] for key in
                                         ("result_cpu_seconds", "proposal_cpu_seconds", "feature_prep_cpu_seconds")},
                full_ids=b["solved_full"] - a["solved_full"], worker_failures=b["worker_failures"] - a["worker_failures"],
                proposal_deferral_fraction=(b["proposal_deferral_seconds"]-a["proposal_deferral_seconds"])/seconds)
    def memory_events(sample):
        events = (sample.get("cgroup") or {}).get("memory.events")
        return {k: int(v) for k, v in (row.split() for row in events.splitlines())} if events else None
    opening, ending = (memory_events(sample) for sample in (samples[0], samples[-1]))
    swap = [r["memory_kib"]["SwapTotal"] - r["memory_kib"]["SwapFree"] for r in samples
            if "SwapTotal" in r["memory_kib"] and "SwapFree" in r["memory_kib"]]
    info["memory_pressure"] = dict(coordinator_rss_change_bytes=coordinator_rss[-1] - coordinator_rss[0],
                                   host_swap_used_kib=distribution(swap),
                                   cgroup_events={k: v - opening[k] for k, v in ending.items() if k in opening}
                                   if opening is not None and ending is not None else None)
    first, last = a.get("coordinator_timing"), b.get("coordinator_timing")
    if first and last and first["session_start_ns"] == last["session_start_ns"]:
        timing = {"input_gaps": last["input_gaps"] - first["input_gaps"]}
        if "full_gc" in first and "full_gc" in last:
            timing["full_gc"] = {k: v - first["full_gc"][k] for k, v in last["full_gc"].items()}
        if "counters" in first and "counters" in last:
            timing["counters"] = {k: v - first["counters"].get(k, 0) for k, v in last["counters"].items()}
            timing["startup_archive_samples"] = {k: v for k, v in first["counters"].items() if k.startswith("archive_")}
            counters = timing["counters"]
            decode = {}
            for key, steps in counters.items():
                if (m := re.fullmatch(r"decode_rows_(\d+)_steps", key)) and steps:
                    live = int(m[1])
                    elapsed = counters[f"decode_rows_{live}_host_ns"]
                    decode[m[1]] = dict(steps=steps, tokens=live * steps, wall_ns=elapsed,
                                        host_ns_per_token=elapsed / (live * steps))
            if decode:
                timing["sampled_decode_by_live_rows"] = decode
        for group in ("phase_ns", "input_gap_phase_ns"):
            timing[group] = {phase: [value - before for value, before in zip(pair, first[group].get(phase, (0, 0)))]
                             for phase, pair in last[group].items()}
        if "worker_dispatch" in timing["phase_ns"]:
            counters = timing.get("counters", {})
            def per(key, denominator):
                return counters[key] / counters[denominator] if key in counters and counters.get(denominator) else None
            dispatch = per("dispatch_slots", "assignments")
            recount = per("lane_count_slots", "assignments")
            timing["worker_polling"] = dict(
                dispatch_slots_per_assignment=dispatch, lane_count_slots_per_assignment=recount,
                total_slots_per_assignment=dispatch + recount if dispatch is not None and recount is not None else None,
                drain_slots_per_reply=per("drain_slots", "reply_messages"),
                empty_queues_per_reply=per("empty_reply_queues", "reply_messages"),
                results_per_wakeup=per("results_on_wakeup", "wakeups"),
                phases={p: dict(wall_seconds=v[0] / 1e9, thread_cpu_seconds=v[1] / 1e9,
                                wall_fraction=v[0] / 1e9 / seconds)
                        for p, v in timing["phase_ns"].items() if p in
                        ("worker_dispatch", "worker_select", "worker_drain", "handle_results")})
        timing["mean_input_gap_wall_ns"] = (sum(pair[0] for pair in timing["input_gap_phase_ns"].values())
                                             / timing["input_gaps"] if timing["input_gaps"] else None)
        if all("released_pages" in row["training_metrics"] for row in (a, b)):
            pages = b["training_metrics"]["released_pages"] - a["training_metrics"]["released_pages"]
            timing["released_pages"] = pages
            timing["catalog_wall_ns_per_released_page"] = (timing["phase_ns"].get("catalog_read", [0])[0] / pages
                                                          if pages else None)
        gaps = (r.get("coordinator_timing", {}).get("longest_input_gap") for r in rows)
        timing["longest_input_gap"] = max((g for g in gaps if g and g["start_ns"] >= first["monotonic_ns"]
                                           and g["end_ns"] <= last["monotonic_ns"]),
                                          key=lambda g: g["wall_ns"], default=None)
        info["coordinator_timing"] = timing
        if a.get("worker_handoffs") and b.get("worker_handoffs"):
            info["worker_handoffs"] = handoff_summary(a["worker_handoffs"], b["worker_handoffs"])
            info["queued_excluding_inflight"] = {
                stage: distribution(r["worker_handoffs"]["queued"][stage] for r in rows if r.get("worker_handoffs"))
                for stage in b["worker_handoffs"]["queued"]}
        if "gc_generation_ns" in first and "gc_generation_ns" in last:
            timing["gc_generation_ns"] = {k: [v - base for v, base in zip(pair, first["gc_generation_ns"].get(k, (0, 0)))]
                                          for k, pair in last["gc_generation_ns"].items()}
    if "strategy_metrics" in a and "strategy_metrics" in b:
        opening = a["strategy_metrics"]["by_strategy"]
        info["strategy_deltas"] = {op: {k: v - opening.get(op, {}).get(k, 0) for k, v in counts.items()}
                                   for op, counts in b["strategy_metrics"]["by_strategy"].items()}
    if not info["gpu"]["gpu_busy_percent"] or info["gpu"]["gpu_busy_percent"]["samples"] < len(samples) * .8:
        raise ValueError("The selected render node returned too few GPU utilization samples.")
    return info


def ordinary_rows(begin, end, out):
    lo, hi = (r["progress"]["elapsed_seconds"] for r in (begin, end))
    # Follow during the window so log rotation cannot discard its early reports.
    # The two direct endpoint reads also cover the follower's startup and shutdown.
    raw = out / "system-console.log"
    with raw.open() as log, (out / "system-progress.jsonl").open("w") as f:
        line(f, timestamp=begin["stamp"], progress=begin["progress"])
        for item in log:
            if (rec := progress_record(item)) and lo < rec["progress"]["elapsed_seconds"] < hi:
                line(f, **rec)
        line(f, timestamp=end["stamp"], progress=end["progress"])
    raw.unlink()


def preflight(common, image, report, work, kinds, *, native=None, native_python=False, stack_errors=None):
    mark(report, "preflight")
    pre = report / "preflight"
    pre.mkdir()
    attach, spy = [], None
    if "python" in kinds:
        host_spy = Path(shutil.which("py-spy")).resolve()
        if host_spy.is_relative_to("/nix/store"):
            spy, tool_mount = str(host_spy), mount("/nix/store", "/nix/store")
        else:
            spy, tool_mount = "/opt/oeis-py-spy", mount(host_spy, "/opt/oeis-py-spy")
        if "--cap-add=SYS_PTRACE" not in common:
            attach.append("--cap-add=SYS_PTRACE")
        if tool_mount[1] not in common:
            attach.extend(tool_mount)
    target = None
    if "rocm" in kinds:
        command = rocm_command(pre / "rocm", image, 2, ["-c", PREFLIGHT])
        target = pre / "rocm/target.pid"
    else:
        command = ["--entrypoint", "python3", image, "-u", "-c", PREFLIGHT]
    # Check the same control path and emitted database before copying the large save.
    with container([*common, *attach], command, work / "preflight.cid", pre / "workload.log", target=target) as cid:
        def info_record(cid):
            for row in output("podman", "logs", "--tail", "50", cid, stderr=subprocess.STDOUT).splitlines():
                if row.startswith('{"pid":'):
                    return json.loads(row)
        info = wait_for(cid, info_record, 120, "a working HIP device", interval=1)
        if native:
            from stall_capture import native_stacks
            try:
                receipt = native_stacks(native, cid, info["pid"], pre / "native-stacks.txt")
                write(pre / "native.json", receipt)
                if receipt["returncode"] not in (0, 1) or info["pid"] not in receipt["container_tids_with_stacks"]:
                    raise ValueError("Native attach preflight failed. See preflight/native-stacks.txt and native.json.")
            except CAPTURE_ERRORS as exc:
                if stack_errors is None:
                    raise
                stack_errors["native"] = str(exc)
        if "python" in kinds:
            info["py_spy"] = output(str(host_spy), "--version")
            try:
                info["python"] = python_trace(cid, info["pid"], 2, pre / "python", spy, native=native_python)
            except CAPTURE_ERRORS as exc:
                if stack_errors is None:
                    raise
                stack_errors["python"] = str(exc)
                spy = None
        if "rocm" in kinds:
            info["rocprofv3"] = output("podman", "exec", cid, "rocprofv3", "--version", stderr=subprocess.STDOUT)
            rocm_window(cid, info["pid"], 2, pre / "rocm")
    if "rocm" in kinds:
        info["rocm"] = trace_counts("rocm", pre / "rocm")
    write(pre / "results.json", info)
    return attach, spy


@contextmanager
def passive_pauses(report, begin, coord):
    """Read host thread counters on missed heartbeats without stopping the measured process."""
    from stall_capture import Heartbeats, cpu_windows

    stop = Event()
    def observe():
        events = []
        result = dict(events=events, max_events=3, cpu_tick_hz=os.sysconf("SC_CLK_TCK"))
        try:
            pid, hpid, _ = coord
            start_ticks = process_stats(pid, hpid)["start_ticks"]
            with (report / "system-console.log").open("rb") as stream:
                beats = Heartbeats(stream, begin, progress_record)
                while not stop.is_set() and len(events) < result["max_events"]:
                    beats.poll()
                    if beats.trigger:
                        event = dict(trigger=beats.trigger, preceding_report=beats.before["timestamp"])
                        events.append(event)
                        if not beats.after:
                            event["thread_cpu"] = cpu_windows(Path(f"/proc/{hpid}/task"), hpid, start_ticks)
                        while not beats.after and not stop.wait(.2):
                            beats.poll()
                        event["following_report"] = beats.after["timestamp"] if beats.after else None
                        event["watchdog_time"] = beats.watchdog_time
                        if beats.after:
                            beats = Heartbeats(stream, dict(stamp=beats.after["timestamp"], progress=beats.after["progress"]),
                                               progress_record)
                    stop.wait(.2)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            result["error"] = str(exc)
        finally:
            write(report / "pause-samples.json", result)

    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(observe)
        try:
            yield
        finally:
            stop.set()
            worker.result()


def ordinary(cid, begin, coord, gpu, report, seconds, *, watch_pauses=False):
    automatic = seconds is None
    minimum = 1200 if automatic else seconds
    start = begin["progress"]
    mark(report, "ordinary system measurements start")
    write(report / "system-start.json", begin)
    with ExitStack() as stack:
        sampler = stack.enter_context(system_window(cid, coord, gpu, report, since=begin["stamp"]))
        if watch_pauses:
            stack.enter_context(passive_pauses(report, begin, coord))
        # Let the native learner run between endpoint reads. A failed sampler wakes us early.
        try:
            sampler.result(timeout=minimum)
        except TimeoutError:
            pass
        end = wait_for(cid, latest, 4500 - minimum if automatic else 180, "end of ordinary measurements",
                       lambda r: r and r["progress"]["elapsed_seconds"] >= start["elapsed_seconds"] + minimum
                       and (not automatic or r["progress"]["save_generation"] > start["save_generation"]),
                       interval=15 if automatic else 5)
        if automatic:
            published = end["progress"]
            end = wait_for(cid, latest, 180, "training after the routine save",
                           lambda r: r and advancing(published, r["progress"]))
    mark(report, "ordinary system measurements end")
    write(report / "system-end.json", end)
    ordinary_rows(begin, end, report)
    return end["progress"]


def capture_stalled_threads(cid, coord, start_ticks, native, dest, beats):
    from stall_capture import cpu_windows, native_stacks

    if beats.after:
        return dict(outcome="resumed_before_sampling")
    pid, hpid, _ = coord
    windows = cpu_windows(Path(f"/proc/{hpid}/task"), hpid, start_ticks)
    write(dest / "thread-cpu.json", windows)
    # Both intervals matter if the busy helper changes.
    hot = [next((t for t in w["threads"] if t["host_tid"] != hpid and t["cpu_delta_ticks"] > 0), None)
           for w in windows]
    beats.poll()
    if beats.after:
        return dict(busy_helpers=hot, outcome="resumed_before_attach")
    receipt = native_stacks(native, cid, pid, dest / "native-stacks.txt")
    wanted = {pid, *(t["container_tid"] for t in hot if t)}
    covered = wanted.issubset(receipt["container_tids_with_stacks"])
    outcome = "captured" if covered and receipt["returncode"] in (0, 1) else "partial"
    return dict(busy_helpers=hot, outcome=outcome, native=receipt)


def stall_window(cid, begin, coord, gpu, report, seconds, native):
    from stall_capture import Heartbeats, kernel_log, sensor_inventory

    if "monotonic_ns" not in begin["progress"].get("coordinator_timing", {}):
        raise ValueError("Stall diagnosis needs a learner image with the ten-second phase-timing watchdog.")
    dest = report / "stall"
    dest.mkdir()
    pid, hpid, _ = coord
    identity = process_stats(pid, hpid)
    if not identity:
        raise ValueError("Cannot read the coordinator's host PID.")
    inventory, hardware = sensor_inventory(gpu)
    write(dest / "sensors.json", inventory)
    mark(report, "watch warm search for a missed heartbeat")
    event = dict(armed=clock(), host_pid=hpid, container_pid=pid, start_ticks=identity["start_ticks"],
                 cpu_tick_hz=os.sysconf("SC_CLK_TCK"), deadline_seconds=seconds, outcome="watching")
    write(dest / "event.json", event)
    with (system_window(cid, coord, gpu, report, hardware=hardware, since=begin["stamp"]) as sampler,
          (report / "system-console.log").open("rb") as log):
        beats = Heartbeats(log, begin, progress_record)
        beats.wait("trigger", time.monotonic() + seconds, sampler)
        event["trigger"] = beats.trigger
        if beats.trigger is None:
            event["outcome"] = "no_stall_observed"
        else:
            mark(report, "missed coordinator heartbeat")
            write(dest / "before.json", beats.before)
            event["outcome"] = "sampling_threads"
            write(dest / "event.json", event)
            try:
                event.update(capture_stalled_threads(cid, coord, identity["start_ticks"], native, dest, beats))
            except (OSError, ValueError) as exc:
                event.update(outcome="partial", error=str(exc))
            write(dest / "event.json", event)
            beats.wait("after", time.monotonic() + 30, sampler)
            event["python_watchdog_time"] = beats.watchdog_time
            event["following_report_seen"] = beats.after is not None
            if beats.after:
                write(dest / "after.json", beats.after)
                resumed = beats.after["progress"]["coordinator_timing"]["monotonic_ns"]
                if "native" in event and resumed <= event["native"]["end_ns"]:
                    event["outcome"] = ("resumed_before_attach" if resumed <= event["native"]["start_ns"]
                                        else "progress_during_attach")
            event["kernel_log"] = kernel_log(dest / "kernel.log", beats.trigger["unix_ns"] / 1e9, time.time())
    event["finished"] = clock()
    write(dest / "event.json", event)
    mark(report, "stall diagnosis " + event["outcome"])


def profile(args, report, work, source, catalog, render, gpu, kinds, measured, expected_save):
    checkout = output("git", "-C", str(REPO), "rev-parse", "HEAD")
    if measured:
        revision, reference = measured["revision"], measured["image"]
        if not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", reference) or not image_exists(reference):
            raise ValueError(f"Restore the local Podman image recorded in environment.json ({reference}) to retry traces.")
        image = inspect_image(reference, revision)
        if image.removeprefix("sha256:") != reference.removeprefix("sha256:"):
            raise ValueError("The trace image differs from the recorded ordinary run.")
    else:
        learner = Path(args.learner_checkout).resolve(strict=True) if args.learner_checkout else REPO
        revision = output("git", "-C", str(learner), "rev-parse", "HEAD") if learner != REPO else checkout
        image = image_id(revision, learner)
    common = ["podman", "--runtime=crun", "run", "-d", "--init", "--network=none", "--userns=keep-id",
              "--group-add=keep-groups", "--device", "/dev/kfd", "--device", str(render),
              "-e", f"OEIS_CODE_REVISION={revision}", "-e", f"OEIS_IMAGE_DIGEST={image}"]
    write(report / "environment.json", dict(**clock(), revision=revision, image=image, collector_revision=checkout,
          cpu_tick_hz=os.sysconf("SC_CLK_TCK"), kernel=platform.release(),
          logical_cpus=os.cpu_count(), allowed_cpus=sorted(os.sched_getaffinity(0)), gpu_device=str(gpu.resolve()),
          render_node=str(render),
          source_state=str(source), catalog=str(catalog), system_interval_seconds=INTERVAL, options=vars(args),
          podman=output("podman", "--version"),
          sysstat=output("mpstat", "-V", stderr=subprocess.STDOUT) if args.mode not in ("traces", "native") or getattr(args, "measure_handoffs", False) else None))
    for name, command in (("cpu.txt", ["lscpu"]), ("storage.txt", ["lsblk", "-o", "NAME,TYPE,SIZE,ROTA,MOUNTPOINTS"])):
        if shutil.which(command[0]):
            with (report / name).open("w") as f:
                subprocess.run(command, stdout=f, stderr=subprocess.STDOUT)

    spy, native, errors = None, None, {}
    if args.mode == "stall":
        from stall_capture import native_tool
        native, attach = native_tool(image)
        common += attach
        preflight(common, image, report, work, (), native=native)
    elif kinds:
        split_stacks = getattr(args, "split_stacks", False) and "python" in kinds
        if split_stacks:
            from stall_capture import native_tool
            try:
                native, attach = native_tool(image)
                common += attach
            except CAPTURE_ERRORS as exc:
                errors["native"] = str(exc)
        attach, spy = preflight(common, image, report, work, kinds, native=native,
                                native_python=getattr(args, "native_stacks", False) and not split_stacks,
                                stack_errors=errors if split_stacks else None)
        if errors:
            write(report / "trace-errors.json", errors)
        common += attach

    state = work / "state"
    state.mkdir()
    panel = None
    if getattr(args, "retention_panel", None) and args.mode == "system":
        panel = report / "retention-panel.json"
        shutil.copyfile(args.retention_panel, panel)
    mark(report, "copy stopped save")
    live = Path(os.environ.get("OEIS_HISTORY_DIR", str(source) + ".history"))
    copy = work / "history"
    copy.mkdir()
    with (source / "writer.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Profiling requires a stopped source or a consistent copy") from exc
        index_copy = snapshot(source, state, args.cold_index)
        if live.is_dir():
            run("cp", "-a", "--reflink=auto", "--", str(live) + "/.", copy)
    index = state / "visible-index.sqlite"
    initial_index = index.stat() if index_copy == "copied" else None
    index_receipt = dict(copy=index_copy)
    write(report / "visible-index.json", index_receipt)
    before = status(image, state)
    write(report / "before.json", before)
    options = settings(before)
    if expected_save is not None:
        identity = ("run_id", "catalog_revision", "save_generation", "checkpoint_digest")
        if any(before[k] != expected_save[k] for k in identity) or options != settings(expected_save):
            raise ValueError("The copied save differs from the original report. Select its stopped starting save with OEIS_RUN.")
    system_budget = (args.system_seconds or 4500) if args.mode not in ("traces", "native") else 0
    budget = args.startup_seconds + args.warmup_seconds + system_budget + args.python_seconds + args.rocm_seconds + (args.handoff_seconds if getattr(args, "measure_handoffs", False) else 0) + 900
    argv = ["run", "--catalog", "/catalog", "--state", "/state", "--device", "hip", *options, "--run-seconds", str(budget)]
    target = None
    if "rocm" in kinds:
        command = rocm_command(report / "rocm", image, args.rocm_seconds, ["oeis-learn", *argv])
        target = report / "rocm/target.pid"
    else:
        command = [image, *argv]
    cold = Path(os.environ.get("OEIS_CONVERSION_HISTORY", source.parent / "history"))
    history_options = [*mount(copy, "/history", False), "-e", "OEIS_HISTORY_DIR=/history"]
    if cold.is_dir():
        history_options += [*mount(cold, "/history-origin"), "-e", "OEIS_CONVERSION_HISTORY=/history-origin"]
    cmd = [*mount(catalog, "/catalog"), *mount(state, "/state", False), *history_options, *command]
    common += ["-e", "OEIS_PHASE_TIMING=1", "-e", "PYTHONFAULTHANDLER=1"]
    if getattr(args, "handoffs", False):
        common += ["-e", "OEIS_HANDOFF_METRICS=1"]
    if "rocm" in kinds:
        common += ["-e", "OEIS_TIMING_MARKERS=1"]
    write(report / "learner-command.json", common + cmd)
    mark(report, "recover copied learner")
    with container(common, cmd, work / "trainer.cid", report / "trainer.log", target=target) as cid:
        inspected = subprocess.run(["podman", "inspect", "--format", "{{.State.Pid}}", cid],
                                   capture_output=True, text=True)
        host_init = inspected.stdout.strip()
        if inspected.returncode == 0 and host_init.isdecimal() and (cg := process_cgroup(int(host_init))):
            staging = report / "learner-cgroup.pending"
            staging.write_text(str(cg) + "\n")
            staging.replace(report / "learner-cgroup.txt")
        first = wait_for(cid, latest, args.startup_seconds, "first live progress")
        a = first["progress"]
        if (a["run_id"] != before["run_id"] or a["catalog_revision"] != before["catalog_revision"]
                or a["save_generation"] != before["save_generation"] or a.get("source_revision") != revision
                or settings(a) != options):
            raise ValueError("Live progress differs from the selected save, settings or checkout.")
        coord = coordinator(cid, number(target) if target else None)
        write(report / "first-live.json", first)
        if a["cross_target_matching"]:
            reused = initial_index is not None and os.path.samestat(initial_index, index.stat())
            index_receipt["recovery"] = "reused" if reused else "built"
            index_receipt["seconds"] = a.get("recovery_seconds", {}).get("visible_index")
        else:
            index_receipt["recovery"] = "unused"
        write(report / "visible-index.json", index_receipt)
        write(report / "coordinator.json", dict(container_pid=coord[0], host_pid=coord[1]))
        mark(report, "warm search")
        begin = wait_for(cid, latest, args.warmup_seconds + 180, "warm proposals, decoding and optimizer steps",
                         lambda r: r and r["progress"]["elapsed_seconds"] >= a["elapsed_seconds"] + args.warmup_seconds
                         and advancing(a, r["progress"]))
        last_measured = a
        if args.mode == "stall":
            stall_window(cid, begin, coord, gpu, report, args.system_seconds or 1800, native)
        elif args.mode not in ("traces", "native"):
            last_measured = ordinary(cid, begin, coord, gpu, report, args.system_seconds,
                                     watch_pauses=getattr(args, "watch_pauses", False))
        elif getattr(args, "measure_handoffs", False):
            dest = report / "handoffs"
            dest.mkdir()
            for name in ("coordinator.json", "environment.json"):
                shutil.copyfile(report / name, dest / name)
            try:
                ordinary(cid, begin, coord, gpu, dest, args.handoff_seconds)
                summary = system_summary(dest)
                if "worker_handoffs" not in summary:
                    raise ValueError("The selected image did not produce handoff counters.")
                write(dest / "system-summary.json", summary)
            except CAPTURE_ERRORS as exc:
                errors["handoffs"] = str(exc)
                write(report / "trace-errors.json", errors)
        if getattr(args, "split_stacks", False) and native and "native" not in errors:
            mark(report, "native worker and coordinator snapshots")
            try:
                capture_native_snapshot(cid, coord[0], native, report / "native-snapshots")
            except CAPTURE_ERRORS as exc:
                errors["native"] = str(exc)
                write(report / "trace-errors.json", errors)
        for kind in kinds:
            if kind in errors:
                continue
            # Each profiler receives a separate live interval with fresh progress after the previous phase.
            last = wait_for(cid, latest, 180, "a live report")["progress"]
            wait_for(cid, latest, 180, f"ordinary progress before {kind}", lambda r: r and advancing(last, r["progress"]))
            mark(report, f"{kind} trace start")
            try:
                if kind == "python":
                    counts = python_trace(cid, coord[0], args.python_seconds, report / kind, spy,
                                          native=getattr(args, "native_stacks", False) and not getattr(args, "split_stacks", False))
                    write(report / kind / "counts.json", counts)
                else:
                    rocm_window(cid, coord[0], args.rocm_seconds, report / kind)
            except CAPTURE_ERRORS as exc:
                errors[kind] = str(exc)
                write(report / "trace-errors.json", errors)
                print(f"{kind} trace: {exc}", file=sys.stderr, flush=True)
                if isinstance(exc, subprocess.TimeoutExpired):
                    mark(report, f"{kind} attach timed out. Stopping the copied learner")
                    break
            mark(report, f"{kind} trace end")
        mark(report, "save and stop copied learner")
    after = status(image, state)
    write(report / "after.json", after)
    if (after["run_id"] != before["run_id"] or after["catalog_revision"] != before["catalog_revision"]
            or after["save_generation"] < last_measured["save_generation"] or not advancing(before, after)
            or after["save_generation"] <= before["save_generation"]
            or after["decoded_tokens"] < last_measured["decoded_tokens"]
            or after["training_metrics"]["optimizer_steps"] < last_measured["training_metrics"]["optimizer_steps"]
            or after["source_revision"] != revision or settings(after) != options):
        raise ValueError("The copied learner did not publish an advancing complete save with the sampled settings.")
    if getattr(args, "watch_pauses", False):
        mark(report, "verify final checkpoint bytes")
        bundle = verify_ending_bundle(state, after)
        write(report / "ordinary-outcome.json", dict(complete=True, bundle=bundle, opening_generation=before["save_generation"],
              measured_end_generation=last_measured["save_generation"], ending_generation=after["save_generation"],
              ending_checkpoint=after["checkpoint_digest"]))
    if "rocm" in kinds and "rocm" not in errors:
        write(report / "rocm/counts.json", trace_counts("rocm", report / "rocm"))
    if panel is not None or getattr(args, "watch_pauses", False):
        mark(report, "score opening and ending models on CPU")
        try:
            result = output("podman", "run", "--rm", "--network=none", "--userns=keep-id",
                            *mount(source, "/opening"), *mount(state, "/ending", False),
                            *mount(report, "/report", False), *mount(REPO / "assessment", "/trial/assessment"),
                            "-w", "/trial", "-e", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "python3",
                            image, "-m", "assessment.workstation_retention", *(["--older"] if panel is None else []))
            write(report / "retention.json", json.loads(result))
        except CAPTURE_ERRORS as exc:
            write(report / "retention-error.json", failed_capture(exc))
            if not getattr(args, "watch_pauses", False):
                raise
    if errors:
        raise RuntimeError("Partial capture. Available measurements are saved. See trace-errors.json.")


@contextmanager
def previous_report(path):
    if path is None or Path(path).is_dir():
        yield Path(path).resolve() if path else None
        return
    with tempfile.TemporaryDirectory(prefix="oeis-report-input-") as tmp:
        with tarfile.open(path, "r:gz") as archive:
            archive.extractall(tmp, filter="data")
        roots = list(Path(tmp).iterdir())
        if len(roots) != 1 or not roots[0].is_dir():
            raise ValueError("Expected one report directory inside the archive.")
        yield roots[0]


def native_snapshot_coverage(directory):
    receipt = directory / "receipts.json"
    roles = set()
    if receipt.is_file():
        for row in json.loads(receipt.read_text()):
            if (row["returncode"] in (0, 1) and row["pid"] in row["container_tids_with_stacks"]
                    and (directory / row["file"]).is_file() and (directory / row["file"]).stat().st_size):
                roles.add(row["role"])
    return "coordinator" in roles and len(roles) > 1


def capture_native_snapshot(cid, pid, tool, directory):
    from stall_capture import native_stacks
    directory.mkdir()
    report = wait_for(cid, latest, 30, "active workers for native stacks",
                      lambda row: row and any(w.get("pid") for w in row["progress"]["active_workers"]), interval=1)
    by_role = {"coordinator": pid}
    for worker in report["progress"]["active_workers"]:
        if worker.get("pid"):
            by_role.setdefault(worker["stage"], worker["pid"])
    receipts = []
    for role, target in by_role.items():
        path = directory / f"{target}.txt"
        receipt = native_stacks(tool, cid, target, path)
        receipts.append(dict(receipt, pid=target, role=role, file=path.name, report_stamp=report["stamp"]))
        write(directory / "receipts.json", receipts)
    if not native_snapshot_coverage(directory):
        raise ValueError("Missing coordinator or worker native frames. See native-snapshots/receipts.json.")


def existing_traces(report, native=False):
    locations = {}
    for session in (report, *sorted(report.glob("trace-retry-*"))):
        for kind in TRACE_KINDS:
            dest = session / kind
            if kind in locations or not dest.is_dir():
                continue
            try:
                if kind == "python" and native:
                    receipt = dest / "collection.json"
                    if not receipt.is_file():
                        continue
                    if not json.loads(receipt.read_text()).get("native") and not native_snapshot_coverage(session / "native-snapshots"):
                        continue
                counts = trace_counts(kind, dest)
            except (*CAPTURE_ERRORS, KeyError, TypeError, AttributeError) as error:
                print(f"Incomplete {kind} trace at {dest}: {error}", file=sys.stderr)
                continue
            write(dest / "counts.json", counts)
            locations[kind] = str(dest.relative_to(report))
    return locations


def run_live(args, report, source, catalog, work_parent, kinds, measured=None, expected_save=None):
    tools_ready("system" if getattr(args, "measure_handoffs", False) else args.mode, kinds)
    render = Path(os.environ.get("OEIS_RENDER_NODE") or (measured or {}).get("render_node", "/dev/dri/renderD128")).resolve(strict=True)
    gpu = Path("/sys/class/drm") / render.name / "device"
    if args.mode not in ("traces", "native", "stall") and number(gpu / "gpu_busy_percent") is None:
        raise ValueError(f"Check OEIS_RENDER_NODE. Cannot measure GPU utilization at {gpu}.")
    if not (catalog / "inventory.sqlite").is_file() or not (source / "archive.sqlite").is_file():
        raise ValueError("Select the stopped OEIS state and its catalog.")
    if measured and measured.get("gpu_device") != str(gpu.resolve()):
        raise ValueError("Select the original GPU with OEIS_RENDER_NODE to retry these traces.")
    with (source / "writer.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("The main learner is running. Stop it and wait for its final save first.") from None
        work_parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="oeis-perf-copy-", dir=work_parent))
        print(f"Disposable working directory: {work}", flush=True)
        started = clock()
        try:
            with lifecycle(report, gpu):
                profile(args, report, work, source, catalog, render, gpu, kinds, measured, expected_save)
        finally:
            try:
                capture_manifest(report, work, started)
            finally:
                if pending := list(work.glob("*.cid")):
                    write(report / "cleanup-pending.json", dict(cidfiles=[str(p) for p in pending]))
                    print(f"Container cleanup is incomplete. Its ID and state are preserved in {work}.", file=sys.stderr)
                else:
                    shutil.rmtree(work)


def accepted_handoffs(report, measured, before, seconds):
    for session in sorted(report.glob("trace-retry-*")):
        receipt = session / "handoffs/system-summary.json"
        if not receipt.is_file():
            continue
        env = json.loads((session / "environment.json").read_text())
        saved = json.loads((session / "before.json").read_text())
        summary = json.loads(receipt.read_text())
        if (all(env[k] == measured[k] for k in ("image", "revision", "gpu_device")) and saved == before
                and summary.get("worker_handoffs") and summary["active_seconds"] >= seconds):
            return str(receipt.parent.relative_to(report))
    return None


def complete_traces(args, report, source, catalog, work_parent):
    measured = json.loads((report / "environment.json").read_text())
    before = json.loads((report / "before.json").read_text())
    kinds = TRACE_KINDS if args.mode != "system" else ()
    native = getattr(args, "native_stacks", False)
    found = existing_traces(report, native)
    missing = [kind for kind in kinds if kind not in found]
    recovery = dict(input_report=str(Path(args.recover).resolve()) if args.recover else None,
                    ordinary_revision=measured["revision"], image=measured["image"], generation=before["save_generation"],
                    checkpoint_digest=before["checkpoint_digest"], accepted_traces=found, requested_traces=list(kinds))
    need_handoffs = False
    if args.mode == "full" or (args.mode == "all" and args.handoffs):
        recovery["handoff_window"] = accepted_handoffs(report, measured, before, args.handoff_seconds)
        need_handoffs = recovery["handoff_window"] is None
    write(report / "recovery.json", recovery)
    if not missing and not need_handoffs:
        return
    retry = Path(tempfile.mkdtemp(prefix="trace-retry-", dir=report))
    print("Collecting on a diagnostic copy:", ", ".join([*(["worker handoffs"] if need_handoffs else []), *missing]), flush=True)
    trace_args = argparse.Namespace(**{**vars(args), "mode": "traces", "handoffs": need_handoffs or args.handoffs,
                                       "measure_handoffs": need_handoffs, "split_stacks": args.mode == "full"})
    try:
        run_live(trace_args, retry, source, catalog, work_parent, missing, measured, before)
    except BaseException as exc:
        write(retry / "diagnostic-outcome.json", failed_capture(exc))
        raise
    else:
        write(retry / "diagnostic-outcome.json", dict(complete=True))
    finally:
        if need_handoffs:
            recovery["handoff_window"] = accepted_handoffs(report, measured, before, args.handoff_seconds)
        recovery["accepted_traces"] = existing_traces(report, native)
        write(report / "recovery.json", recovery)
    if (need_handoffs and not recovery.get("handoff_window")) or any(kind not in recovery["accepted_traces"] for kind in missing):
        raise ValueError("Missing live trace evidence. See the trace retry logs.")


def roofline(args, report, source):
    inputs = Path(args.roofline_inputs or Path.home() / "oeis-g95-focused/inputs").resolve()
    receipt = report / "roofline-status.json"
    reuse = []
    if receipt.exists():
        previous = json.loads(receipt.read_text())
        path = report / previous.get("manifest", "")
        if path.is_file() and (not args.roofline_inputs or previous.get("inputs") == str(inputs)):
            manifest = json.loads(path.read_text())
            if (previous["status"] == "collected" and manifest.get("calibration_version") == 2
                    and manifest.get("enumerator_exit") == 0 and manifest.get("complete")):
                return
            if all((path.parent / name).is_file() for name in ("observed-shapes.json", "selected-shapes.json", "calibration.json")):
                reuse = ["--reuse-calibration", path.parent]
    required = [inputs / name for name in ("model.pt", "inputs-hip.pt", "training.json", "publication.json")]
    missing = [str(path) for path in [*required, inputs.parent / "input-digests.json"] if not path.is_file()]
    if reuse and missing:
        raise ValueError(f"The saved calibration needs its frozen inputs to retry counters: {inputs}")
    if not args.roofline_inputs and missing:
        write(receipt, dict(status="unavailable", inputs=str(inputs), reason="Frozen G95 inputs missing", missing=missing))
        return
    state = dict(status="failed", inputs=str(inputs))
    try:
        with (source / "writer.lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            dest = Path(tempfile.mkdtemp(prefix="hardware-", dir=report))
            state["directory"] = str(dest.relative_to(report))
            try:
                run(sys.executable, REPO / "scripts/profile-roofline.py", "--inputs", inputs, "--output-dir", dest,
                    "--capture-environment", report / "environment.json", *reuse)
            finally:
                manifest = next(dest.glob("oeis-roofline-*/manifest.json"), None)
                if manifest:
                    state["manifest"] = str(manifest.relative_to(report))
            if manifest is None:
                raise ValueError("Missing hardware calibration manifest")
            result = json.loads(manifest.read_text())
            if not result["complete"]:
                raise ValueError("Incomplete hardware calibration")
            state.update(status="collected", manifest=str(manifest.relative_to(report)),
                         counters={k: v["status"] for k, v in result["counters"].items()})
    except CAPTURE_ERRORS as exc:
        state["error"] = str(exc)
        raise
    finally:
        write(receipt, state)


def failed_capture(exc):
    result = dict(complete=False, error=str(exc) or type(exc).__name__)
    if isinstance(exc, WorkloadExit):
        result.update(workload_exit_code=exc.code, stop_requested=exc.stop_requested)
    return result


def collect(args, original):
    measured = json.loads((original / "environment.json").read_text()) if original else {}
    options = measured.get("options", {})
    if original:
        # Collectors predating this option always omitted the derived index.
        args.cold_index = options.get("cold_index", True)
    for name, default in DURATIONS.items():
        if getattr(args, name) is None:
            setattr(args, name, options.get(name, default))
        if type(getattr(args, name)) is not int or getattr(args, name) < 1:
            raise ValueError(f"Expected positive seconds for {name}.")
    if (args.mode == "full" or args.handoffs) and args.handoff_seconds < 10:
        raise ValueError("Use at least ten seconds for the sampled handoff window.")
    source = Path(os.environ.get("OEIS_RUN") or measured.get("source_state", "/home/owen/oeis-state")).resolve()
    catalog = Path(os.environ.get("OEIS_CATALOG") or measured.get("catalog", "/home/owen/oeis-corpus-001")).resolve()
    output_dir = Path(args.output_dir).resolve()
    work_parent = Path(args.work_dir or options.get("work_dir") or source.parent).resolve()
    for parent in (output_dir, work_parent):
        if parent.is_relative_to(source) or parent.is_relative_to(catalog) or (original and parent.is_relative_to(original)):
            raise ValueError("Use output and work directories outside the state, catalog and input report.")
    output_dir.mkdir(parents=True, exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix="oeis-perf-", dir=output_dir))
    print(f"Report: {report}", flush=True)
    full = args.mode == "full"
    args.measure_handoffs = args.handoffs and args.mode in ("traces", "native")
    try:
        if original:
            shutil.copytree(original, report, dirs_exist_ok=True)
            if (report / "result.json").is_file() and not (report / "original-result.json").exists():
                shutil.copyfile(report / "result.json", report / "original-result.json")
            if full and options.get("handoffs"):
                raise ValueError("The original throughput window had detailed handoff instrumentation. Start a fresh full benchmark.")
            if full and not (report / "full-benchmark.json").exists():
                raise ValueError("Select a full benchmark archive to resume, or omit --recover for a fresh benchmark.")
            summary = system_summary(report, recover=True)
            write(report / "system-summary.json", summary)
            print(f"Recovered {summary['active_seconds']:.0f} seconds of ordinary measurements.", flush=True)
        elif args.mode == "native":
            run_live(args, report, source, catalog, work_parent, ("python",))
        elif args.mode == "traces":
            run_live(args, report, source, catalog, work_parent, TRACE_KINDS)
        elif args.mode == "stall":
            run_live(args, report, source, catalog, work_parent, ())
        else:
            # A launch-time profiler can affect its process even while collection is paused.
            if full:
                write(report / "full-benchmark.json", dict(retention_panel=args.retention_panel, roofline_inputs=args.roofline_inputs,
                                                           handoff_seconds=args.handoff_seconds))
            system_args = argparse.Namespace(**{**vars(args), "mode": "system",
                                                "handoffs": args.handoffs and args.mode == "system", "watch_pauses": full,
                                                "native_stacks": False})
            try:
                run_live(system_args, report, source, catalog, work_parent, ())
            except BaseException as exc:
                if full and not (report / "ordinary-outcome.json").exists():
                    write(report / "ordinary-outcome.json", failed_capture(exc))
                # Retain throughput if final shutdown failed. Keep the original exit status.
                if (report / "system-progress.jsonl").is_file():
                    try:
                        write(report / "system-summary.json", system_summary(report))
                    except CAPTURE_ERRORS as summary_error:
                        print(f"Could not summarize the partial window: {summary_error}", file=sys.stderr)
                raise
            write(report / "system-summary.json", system_summary(report))
        if original or args.mode in ("all", "full"):
            try:
                complete_traces(args, report, source, catalog, work_parent)
            except CAPTURE_ERRORS:
                # A failed profiler can still leave a valid ordinary run and an idle device.
                if full and not any(report.glob("trace-retry-*/cleanup-pending.json")):
                    try:
                        roofline(args, report, source)
                    except CAPTURE_ERRORS as calibration_error:
                        print(f"Calibration also failed: {calibration_error}", file=sys.stderr)
                raise
        if full:
            roofline(args, report, source)
            ordinary_receipt = report / "ordinary-outcome.json"
            if not ordinary_receipt.is_file() or not json.loads(ordinary_receipt.read_text()).get("complete"):
                raise ValueError("The original ordinary run did not verify a clean shutdown and final checkpoint.")
            if not (report / "retention.json").is_file():
                raise ValueError("The retention comparison is missing. See retention-error.json and the ordinary capture logs.")
        if not original:
            mark(report, "complete")
        result = {"complete": True}
        if args.mode == "stall":
            result["stall_outcome"] = json.loads((report / "stall/event.json").read_text())["outcome"]
        write(report / "result.json", result)
    except BaseException as exc:
        write(report / "result.json", failed_capture(exc))
        raise
    finally:
        review_error = None
        if full:
            try:
                from benchmark_review import summarize
                write(report / "benchmark-review.json", summarize(report))
            except (ImportError, KeyError, TypeError, *CAPTURE_ERRORS) as error:
                write(report / "benchmark-review.json", dict(error=str(error), findings=["Review incomplete. Inspect raw evidence."]))
                if json.loads((report / "result.json").read_text()).get("complete"):
                    review_error = RuntimeError(f"Could not assemble benchmark review: {error}")
                    write(report / "result.json", failed_capture(review_error))
        bundle = report.with_suffix(".tar.gz")
        pending = bundle.with_suffix(".pending")
        with tarfile.open(pending, "w:gz", compresslevel=1) as archive:
            archive.add(report, arcname=report.name)
        pending.replace(bundle)
        print(f"Return {bundle}", flush=True)
        if review_error:
            raise review_error


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name, default in DURATIONS.items():
        parser.add_argument("--" + name.replace("_", "-"), type=int, help=f"default {default}, or recorded duration on recovery")
    parser.add_argument("--system-seconds", type=int, help="system window or maximum time watching for a stall "
                        "(stall default: 1800s; system default: at least 1200s and one hourly save)")
    parser.add_argument("--mode", choices=("full", "all", "system", "traces", "native", "stall"),
                        help="full (fresh default) measures ordinary search, then worker handoffs and traces on a second copy. "
                             "all collects ordinary search and software traces. stall diagnoses a pause.")
    parser.add_argument("--output-dir", default=str(Path.home()), help="parent of the report and return archive")
    parser.add_argument("--work-dir", help="parent of the disposable state copy (default: beside the main state)")
    parser.add_argument("--recover", metavar="REPORT", help="reuse a completed ordinary window from a directory or .tar.gz")
    parser.add_argument("--cold-index", action="store_true", help="omit the derived visible index from the disposable copy")
    parser.add_argument("--handoffs", action="store_true", help="record detailed scheduler intervals on a diagnostic copy")
    parser.add_argument("--native-stacks", action="store_true", help="include native worker and coordinator frames in the bounded Python pass")
    parser.add_argument("--retention-panel", help="score frozen older or held_out targets on CPU after the copied run")
    parser.add_argument("--learner-checkout", help="build or select the image from this Git checkout using the current collector")
    parser.add_argument("--roofline-inputs", help="frozen G95 inputs for full mode (auto-detects ~/oeis-g95-focused/inputs)")
    args = parser.parse_args()
    if args.mode is None and not args.recover:
        args.mode = "full"
    if args.roofline_inputs:
        if args.mode not in ("full", None) or not Path(args.roofline_inputs).is_dir():
            parser.error("--roofline-inputs needs an existing frozen input directory and full mode")
        args.roofline_inputs = str(Path(args.roofline_inputs).resolve())
    if args.retention_panel:
        if args.recover or args.mode not in ("full", "all", "system") or not Path(args.retention_panel).is_file():
            parser.error("--retention-panel needs an existing panel and a fresh full, all or system capture")
        args.retention_panel = str(Path(args.retention_panel).resolve())
    if args.mode == "native":
        if args.recover:
            parser.error("--mode native requires a fresh native stack capture")
        args.native_stacks = True
    if args.native_stacks and args.mode not in (None, "full", "all", "traces", "native"):
        parser.error("--native-stacks needs a full, all, native or traces capture")
    if args.mode == "stall" and args.recover:
        parser.error("--mode stall requires a live disposable copy. Omit --recover.")
    if args.recover and args.system_seconds is not None:
        parser.error("--recover uses the original system window. Omit --system-seconds.")
    if args.recover and args.cold_index:
        parser.error("--recover inherits the original visible-index setting")
    if args.system_seconds is not None and args.system_seconds < 10:
        parser.error("use at least ten seconds for the system sample")
    os.environ.update(LC_ALL="C", TZ="UTC", S_TIME_FORMAT="ISO")
    time.tzset()
    with previous_report(args.recover) as original:
        plan = original / "full-benchmark.json" if original else None
        if args.mode is None:
            args.mode = "full" if plan and plan.is_file() else "all"
        if args.mode == "full":
            args.native_stacks = True
            if plan and plan.is_file():
                options = json.loads(plan.read_text())
                if args.handoff_seconds is None:
                    args.handoff_seconds = options["handoff_seconds"]
                args.roofline_inputs = args.roofline_inputs or options.get("roofline_inputs")
        elif args.roofline_inputs:
            parser.error("--roofline-inputs requires a full capture")
        collect(args, original)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    try:
        main()
    except (KeyboardInterrupt, OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit(str(error) or "Interrupted")
