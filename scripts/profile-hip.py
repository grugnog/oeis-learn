#!/usr/bin/env python3
"""Profile a disposable continuation of the latest stopped HIP save.

Run scripts/profile-hip.py from the workstation checkout. After five minutes of
warm search, sample ordinary training for at least twenty minutes and through
one hourly save. Then sample Python stacks for 60 seconds and ROCm for ten seconds.
Recovery, preflight, profiling and the final save are outside the ordinary throughput
interval. Return the printed .tar.gz. Use --mode system or --mode traces for independent invocations.
OEIS_RUN, OEIS_CATALOG and OEIS_RENDER_NODE use the run-hip.sh conventions.
The collector uses OEIS_HIP_IMAGE when present in local Podman storage. Otherwise
it reuses or builds the checkout's image. The selected image must match HEAD.
Missing host tools can be obtained with Nix.

system-summary.json uses ordinary live reports and host samples. Each CPU core is
one CPU-second per wall second. Worker roles come from reported assignments.
system.jsonl preserves host and container PIDs, process start ticks, main-thread
run and runnable-wait time, and cumulative I/O bytes. GPU readings are device-wide.
hwmon temperature is in millidegrees Celsius, power in microwatts and fan speed
in RPM. Unavailable sensors are null. phases.jsonl carries Unix and monotonic
timestamps. The raw Python stacks and ROCm database are in separate directories.
"""

import argparse
import fcntl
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
CAPTURE_ERRORS = (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError)
PREFLIGHT = """
import json, os, time, torch
x = torch.ones(1024, device="cuda")
print(json.dumps(dict(pid=os.getpid(), torch=str(torch.__version__), hip=torch.version.hip,
                      gpu=torch.cuda.get_device_name(0))), flush=True)
while True:
    x.add_(1).cpu()
    time.sleep(.005)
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
    with (out / "phases.jsonl").open("a") as f:
        line(f, **clock(), phase=phase)
    print(time.strftime("%H:%M:%S", time.gmtime()), "UTC", phase, flush=True)


def tools_ready(mode):
    packages = []
    if mode != "traces" and not all(shutil.which(t) for t in ("mpstat", "iostat")):
        packages.append("nixpkgs#sysstat")
    if mode != "system" and not shutil.which("py-spy"):
        packages.append("nixpkgs#py-spy")
    if packages:
        if not shutil.which("nix") or os.environ.get("OEIS_PERF_NIX"):
            raise ValueError("Install mpstat, iostat and py-spy or make nix shell available.")
        os.environ["OEIS_PERF_NIX"] = "1"
        os.execvp("nix", ["nix", "shell", *packages, "-c", sys.executable, *sys.argv])


def image_exists(reference):
    probe = subprocess.run(["podman", "image", "exists", reference])
    if probe.returncode == 1:
        return False
    probe.check_returncode()
    return True


def image_id(revision):
    tag = f"oeis-learn:perf-{revision[:12]}"
    reference = os.environ.get("OEIS_HIP_IMAGE") or tag
    if not image_exists(reference):
        if reference != tag:
            print(f"OEIS_HIP_IMAGE {reference} is absent from local Podman storage. Using {tag}.",
                  file=sys.stderr, flush=True)
        if reference == tag or not image_exists(tag):
            run("podman", "build", "--build-arg", f"OEIS_CODE_REVISION={revision}", "-t", tag, str(REPO))
        reference = tag
    fmt = '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
    parts = output("podman", "image", "inspect", "--format", fmt, reference).split()
    if len(parts) != 2 or parts[1] != revision:
        raise ValueError(f"Image {reference} must be built from checkout {revision}.")
    return parts[0]


def mount(source, destination, readonly=True):
    return ["--volume", f"{source}:{destination}:{'ro' if readonly else 'rw'}"]


def snapshot(source, dest):
    # Run recovery against independent files, including SQLite's stopped WAL if present.
    files = [source / "archive.sqlite", *sorted(source.glob("generation-*.pt"))]
    if len(files) < 2:
        raise ValueError("The selected state has no complete generation bundle.")
    for suffix in ("-wal", "-shm", "-journal"):
        path = source / ("archive.sqlite" + suffix)
        if path.exists():
            files.append(path)
    print(f"Copying {sum(p.stat().st_size for p in files) / 2**30:.1f} GiB of state, using reflinks where available.", flush=True)
    run("cp", "--dereference", "--reflink=auto", "--sparse=always", "--", *files, dest)


def settings(saved):
    args = []
    for key in ("discovery_policy", "fast_workers", "solver_workers", "check_workers",
                "solver_fit_seconds", "proposal_batch_size", "training_batch_size", "independent_draw_rate"):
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


@contextmanager
def container(common, command, cidfile, logfile, *, trainer=False):
    # Keep this invocation's ID until removal succeeds, including on cancellation.
    try:
        run(*common, "--cidfile", str(cidfile), *command, stdout=subprocess.DEVNULL)
        yield cidfile.read_text().strip()
    finally:
        if cidfile.exists() and (cid := cidfile.read_text().strip()):
            running = output("podman", "inspect", "--format", "{{.State.Running}}", cid) == "true"
            if running:
                run("podman", "kill", "--signal", "INT" if trainer else "TERM", cid, stdout=subprocess.DEVNULL)
            # A large archive may need minutes for the final save. Never force-remove a writer.
            code = output("podman", "wait", cid, timeout=1800)
            with logfile.open("w") as f:
                run("podman", "logs", "--timestamps", cid, stdout=f, stderr=subprocess.STDOUT)
            run("podman", "rm", cid, stdout=subprocess.DEVNULL)
            cidfile.unlink(missing_ok=True)
            if trainer and code != "0":
                raise RuntimeError(f"Trainer exited with {code}. See {logfile}.")


def processes(cid):
    listing = output("podman", "top", cid, "pid", "hpid", "ppid", timeout=15)
    return [tuple(map(int, row.split())) for row in listing.splitlines()[1:]]


def coordinator(cid):
    for proc in processes(cid):
        if proc[2] == 1:
            cmd = (read_text(Path(f"/proc/{proc[1]}/cmdline")) or "").split("\0")
            if any(Path(arg).name == "oeis-learn" and cmd[i+1:i+2] == ["run"] for i, arg in enumerate(cmd)):
                return proc
    raise ValueError("Could not identify the oeis-learn run coordinator under the container init process.")


def latest(cid):
    # Podman's timestamp anchors the trainer record to the host sensor clock.
    log = output("podman", "logs", "--timestamps", "--tail", "6", cid, stderr=subprocess.STDOUT, timeout=20)
    for row in reversed(log.splitlines()):
        stamp, _, payload = row.partition(" ")
        try:
            data = json.loads(payload)
        except ValueError:
            continue
        if isinstance(data, dict) and "active_workers" in data:
            return dict(stamp=stamp, **clock(), progress=data)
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


def trace(cid, pid, kind, seconds, dest, spy):
    dest.mkdir()
    # Both the target and the attach helper can write here in their private container.
    target = f"{TRACE_DIR}/{kind}"
    run("podman", "exec", cid, "mkdir", "-p", target)
    run("podman", "exec", cid, "chmod", "1777", target)
    if kind == "python":
        args = [spy, "record", "--pid", str(pid), "--rate", "20", "--duration", str(seconds),
                "--subprocesses", "--threads", "--idle", "--format", "speedscope", "-o", f"{target}/stacks.json"]
    else:
        args = ["rocprofv3", "--attach", str(pid), "--attach-children=false", "--attach-sync-output",
                "--attach-duration-msec", str(seconds * 1000), "--hip-trace", "--kernel-trace",
                "--memory-copy-trace", "--output-format", "rocpd", "--output-directory", target]
    with (dest / "attach.log").open("w") as f:
        run("podman", "exec", "--user", "0", "-e", f"ROCPROF_TMPDIR={target}", cid,
            "timeout", "--kill-after=5", str(seconds + 120), *args,
            stdout=f, stderr=subprocess.STDOUT, timeout=seconds + 180)
    run("podman", "cp", f"{cid}:{target}/.", str(dest), timeout=180)
    if kind == "python":
        data = json.loads((dest / "stacks.json").read_text())
        threads = [{"thread": p.get("name"), "samples": len(p.get("samples", []))} for p in data.get("profiles", [])]
        samples = sum(p["samples"] for p in threads)
        if not data.get("shared", {}).get("frames") or not samples:
            raise ValueError(f"Empty Python stack trace in {dest}.")
        return {"thread_samples": samples, "by_thread": threads}
    counts = Counter()
    kernel_ns = Counter()
    for path in dest.rglob("*.db"):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            counts["kernels"] += db.execute("SELECT count(*) FROM kernels").fetchone()[0]
            counts["hip_api"] += db.execute(
                "SELECT count(*) FROM regions_and_samples WHERE category LIKE 'HIP_%'").fetchone()[0]
            counts["copies"] += db.execute("SELECT count(*) FROM memory_copies").fetchone()[0]
            for name, duration in db.execute("SELECT name, sum(duration) FROM kernels GROUP BY name"):
                kernel_ns[name] += duration
    if not counts["kernels"] or not counts["hip_api"]:
        raise ValueError(f"No HIP API or GPU kernel activity in {dest}. See attach.log.")
    return dict(counts, top_kernels_by_summed_duration_ns=kernel_ns.most_common(15))


def read_text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def number(path):
    value = read_text(path)
    return int(value) if value and value.lstrip("-").isdigit() else None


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


def system_samples(cid, coord, gpu, dest, stop):
    sensors = {key: gpu / key for key in ("gpu_busy_percent", "mem_busy_percent", "mem_info_vram_used",
               "mem_info_vram_total", "mem_info_gtt_used", "mem_info_gtt_total")}
    hwmon = next(iter(sorted((gpu / "hwmon").glob("hwmon*"))), gpu / "hwmon")
    for name in ("temp1_input", "fan1_input", "power1_average", "power1_input", "freq1_input"):
        sensors[name] = hwmon / name
    cgline = read_text(Path(f"/proc/{coord[1]}/cgroup")) or ""
    cg = next((Path("/sys/fs/cgroup") / row[3:].lstrip("/") for row in cgline.splitlines()
               if row.startswith("0::/") and row[3:] != "/" and ".." not in Path(row[3:]).parts), None)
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
                         "memory.current", "memory.max", "memory.events", "io.stat")} if cg else None, tasks=tasks)
            stop.wait(max(0, INTERVAL - (time.monotonic() - tick)))


@contextmanager
def system_window(cid, coord, gpu, out):
    stop = Event()
    with ExitStack() as stack:
        children = []
        for filename, command in (
            ("mpstat.txt", ["mpstat", "-P", "ALL", str(INTERVAL)]),
            ("iostat.txt", ["iostat", "-d", "-x", "-y", "-t", str(INTERVAL)]),
            ("system-console.log", ["podman", "logs", "--timestamps", "--follow", "--tail", "16", cid]),
        ):
            f = stack.enter_context((out / filename).open("w"))
            p = subprocess.Popen(command, stdout=f, stderr=subprocess.STDOUT)
            children.append(p)
            stack.callback(p.wait)
            stack.callback(p.terminate)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        future = pool.submit(system_samples, cid, coord, gpu, out / "system.jsonl", stop)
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
                p95=values[math.ceil(.95 * len(values)) - 1], min=values[0], max=values[-1])


def summarize(out, begin, end, coord, rows):
    a, b = begin["progress"], end["progress"]
    seconds = b["elapsed_seconds"] - a["elapsed_seconds"]
    samples = [json.loads(s) for s in (out / "system.jsonl").read_text().splitlines()]
    if len(samples) < max(1, int(seconds / INTERVAL * .8)) or not advancing(a, b):
        raise ValueError("Insufficient system samples or no advancing training and decoding in the ordinary window.")
    host = [y-x for x, y in zip(samples[0]["cpu_ticks"], samples[-1]["cpu_ticks"])]
    ticks = os.sysconf("SC_CLK_TCK")
    roles = defaultdict(set)
    roles[coord[0]].add("coordinator")
    queues, assignments = defaultdict(list), defaultdict(list)
    for row in rows:
        busy = Counter(w["stage"] for w in row["active_workers"])
        for w in row["active_workers"]:
            roles[w["pid"]].add(w["stage"] if w["stage"] in ("fast", "solver") else "check")
        for stage, depth in row["pending_by_stage"].items():
            queues[stage].append(depth)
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
    coordinator_rss = [p["rss_bytes"] for s in samples for p in s["tasks"] if p["hpid"] == coord[1]]
    if len(coordinator_rss) < len(samples) * .8:
        raise ValueError("Too few samples included the live coordinator.")
    cgroup_mem = [int(c["memory.current"]) for s in samples if (c := s["cgroup"]) and c["memory.current"]]
    gaps = [y["elapsed_seconds"] - x["elapsed_seconds"] for x, y in zip(rows, rows[1:])]
    saved = [dict(generation=y["save_generation"], previous_report_elapsed=x["elapsed_seconds"],
                  next_report_elapsed=y["elapsed_seconds"]) for x, y in zip(rows, rows[1:])
             if x["save_generation"] != y["save_generation"]]
    info = dict(active_seconds=seconds, system_sample_seconds=sampled_s, live_reports=len(rows),
                longest_live_report_gap_seconds=max(gaps), publications=b["save_generation"]-a["save_generation"],
                reports_bracketing_publications=saved,
                cpu_tick_hz=ticks, host_busy_percent=100*(sum(host)-host[3]-host[4])/sum(host),
                observed_cpu_cores={k: v/ticks/sampled_s for k,v in used.items()},
                gpu={key: distribution(s["gpu"][key] for s in samples) for key in samples[0]["gpu"]},
                available_memory_kib=distribution(s["memory_kib"]["MemAvailable"] for s in samples),
                coordinator_rss_bytes=distribution(coordinator_rss), cgroup_memory_bytes=distribution(cgroup_mem),
                pending_by_stage={k: distribution(v) for k,v in queues.items()}, model_proposals_per_second=model/seconds,
                assigned_workers_by_stage={k: distribution(v) for k,v in assignments.items()},
                submissions_per_second=(submissions[1] - submissions[0]) / seconds,
                cross_checks_per_second=(b["matching_metrics"]["checks_completed"]-a["matching_metrics"]["checks_completed"])/seconds,
                decoded_tokens_per_second=(b["decoded_tokens"]-a["decoded_tokens"])/seconds,
                training_examples_per_second=(b["training_metrics"]["examples"]-a["training_metrics"]["examples"])/seconds,
                optimizer_steps_per_second=(b["training_metrics"]["optimizer_steps"]-a["training_metrics"]["optimizer_steps"])/seconds,
                coordinator_cpu_seconds={key: b["training_metrics"][key] - a["training_metrics"][key] for key in
                                         ("result_cpu_seconds", "proposal_cpu_seconds", "feature_prep_cpu_seconds")},
                full_ids=b["solved_full"] - a["solved_full"], worker_failures=b["worker_failures"] - a["worker_failures"],
                proposal_deferral_fraction=(b["proposal_deferral_seconds"]-a["proposal_deferral_seconds"])/seconds)
    if not info["gpu"]["gpu_busy_percent"] or info["gpu"]["gpu_busy_percent"]["samples"] < len(samples) * .8:
        raise ValueError("The selected render node returned too few GPU utilization samples.")
    return info


def ordinary_rows(begin, end, out):
    lo, hi = (r["progress"]["elapsed_seconds"] for r in (begin, end))
    # Follow during the window so log rotation cannot discard its early reports.
    # The two direct endpoint reads also cover the follower's startup and shutdown.
    rows = [begin["progress"]]
    raw = out / "system-console.log"
    with raw.open() as log, (out / "system-progress.jsonl").open("w") as f:
        line(f, timestamp=begin["stamp"], progress=rows[0])
        for item in log:
            stamp, _, payload = item.partition(" ")
            try:
                row = json.loads(payload)
            except ValueError:
                continue
            if isinstance(row, dict) and "active_workers" in row and lo < row["elapsed_seconds"] < hi:
                line(f, timestamp=stamp, progress=row)
                rows.append(row)
        line(f, timestamp=end["stamp"], progress=end["progress"])
    if len(rows) == 1 and hi-lo > 15:
        raise ValueError("The ordinary progress stream is missing its intermediate reports.")
    rows.append(end["progress"])
    raw.unlink()
    return rows


def preflight(common, image, report, work):
    available, errors = [], {}
    host_spy = Path(shutil.which("py-spy")).resolve()
    if host_spy.is_relative_to("/nix/store"):
        spy, tool_mount = str(host_spy), mount("/nix/store", "/nix/store")
    else:
        spy, tool_mount = "/opt/oeis-py-spy", mount(host_spy, "/opt/oeis-py-spy")
    # Only the debugger exec runs as namespace root. The learner keeps the host UID.
    attach = ["--cap-add=SYS_PTRACE", *tool_mount, "-e", "ROCP_TOOL_ATTACH=1"]
    mark(report, "preflight")
    pre = report / "preflight"
    pre.mkdir()
    try:
        with container([*common, *attach], ["--entrypoint", "python3", image, "-u", "-c", PREFLIGHT],
                       work / "preflight.cid", pre / "workload.log") as cid:
            def preflight_info(cid):
                for row in output("podman", "logs", "--tail", "3", cid, stderr=subprocess.STDOUT).splitlines():
                    if row.startswith('{"pid":'):
                        return json.loads(row)
            info = wait_for(cid, preflight_info, 120, "a working HIP device", interval=1)
            info["py_spy"] = output(str(host_spy), "--version")
            for kind in ("python", "rocm"):
                try:
                    if kind == "rocm":
                        info["rocprofv3"] = output("podman", "exec", cid, "rocprofv3", "--version", stderr=subprocess.STDOUT)
                    info[kind] = trace(cid, info["pid"], kind, 2, pre / kind, spy)
                    available.append(kind)
                except CAPTURE_ERRORS as exc:
                    errors[kind] = f"Preflight: {exc}"
            write(pre / "results.json", info)
    except CAPTURE_ERRORS as exc:
        errors["preflight"] = str(exc)
        available.clear()
    if errors:
        write(report / "trace-errors.json", errors)
        print(f"Preflight: {errors}", file=sys.stderr, flush=True)
    return attach, spy, available, errors


def ordinary(cid, begin, coord, gpu, report, seconds):
    automatic = seconds is None
    minimum = 1200 if automatic else seconds
    start = begin["progress"]
    mark(report, "ordinary system measurements start")
    write(report / "system-start.json", begin)
    with system_window(cid, coord, gpu, report) as sampler:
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
    rows = ordinary_rows(begin, end, report)
    write(report / "system-summary.json", summarize(report, begin, end, coord, rows))


def profile(args, report, work, source, catalog, render, gpu):
    revision = output("git", "-C", str(REPO), "rev-parse", "HEAD")
    image = image_id(revision)
    common = ["podman", "--runtime=crun", "run", "-d", "--init", "--network=none", "--userns=keep-id",
              "--group-add=keep-groups", "--device", "/dev/kfd", "--device", str(render),
              "-e", f"OEIS_CODE_REVISION={revision}", "-e", f"OEIS_IMAGE_DIGEST={image}"]
    write(report / "environment.json", dict(**clock(), revision=revision, image=image, kernel=platform.release(),
          logical_cpus=os.cpu_count(), allowed_cpus=sorted(os.sched_getaffinity(0)), gpu_device=str(gpu.resolve()),
          source_state=str(source), catalog=str(catalog), system_interval_seconds=INTERVAL, options=vars(args),
          podman=output("podman", "--version"),
          sysstat=output("mpstat", "-V", stderr=subprocess.STDOUT) if args.mode != "traces" else None))
    for name, command in (("cpu.txt", ["lscpu"]), ("storage.txt", ["lsblk", "-o", "NAME,TYPE,SIZE,ROTA,MOUNTPOINTS"])):
        if shutil.which(command[0]):
            with (report / name).open("w") as f:
                subprocess.run(command, stdout=f, stderr=subprocess.STDOUT)

    available, errors = [], {}
    if args.mode != "system":
        attach, spy, available, errors = preflight(common, image, report, work)
        if not available and args.mode == "traces":
            raise RuntimeError("Neither profiler passed preflight. See trace-errors.json and the attach logs.")
        if available:
            common += attach

    state = work / "state"
    state.mkdir()
    mark(report, "copy stopped save")
    snapshot(source, state)
    before = status(image, state)
    write(report / "before.json", before)
    options = settings(before)
    system_budget = (args.system_seconds or 4500) if args.mode != "traces" else 0
    budget = args.startup_seconds + args.warmup_seconds + system_budget + args.python_seconds + args.rocm_seconds + 900
    cmd = [*mount(catalog, "/catalog"), *mount(state, "/state", False), image, "run",
           "--catalog", "/catalog", "--state", "/state", "--device", "hip", *options, "--run-seconds", str(budget)]
    write(report / "learner-command.json", common + cmd)
    mark(report, "recover copied learner")
    with container(common, cmd, work / "trainer.cid", report / "trainer.log", trainer=True) as cid:
        first = wait_for(cid, latest, args.startup_seconds, "first live progress")
        a = first["progress"]
        if (a["run_id"] != before["run_id"] or a["catalog_revision"] != before["catalog_revision"]
                or a["save_generation"] != before["save_generation"] or a.get("source_revision") != revision
                or settings(a) != options):
            raise ValueError("Live progress differs from the selected save, settings or checkout.")
        coord = coordinator(cid)
        write(report / "first-live.json", first)
        write(report / "coordinator.json", dict(container_pid=coord[0], host_pid=coord[1]))
        mark(report, "warm search")
        begin = wait_for(cid, latest, args.warmup_seconds + 180, "warm proposals, decoding and optimizer steps",
                         lambda r: r and r["progress"]["elapsed_seconds"] >= a["elapsed_seconds"] + args.warmup_seconds
                         and advancing(a, r["progress"]))
        if args.mode != "traces":
            ordinary(cid, begin, coord, gpu, report, args.system_seconds)
        for kind in available:
            # Each profiler receives a separate live interval with fresh progress after the previous phase.
            last = wait_for(cid, latest, 180, "a live report")["progress"]
            wait_for(cid, latest, 180, f"ordinary progress before {kind}", lambda r: r and advancing(last, r["progress"]))
            mark(report, f"{kind} trace start")
            try:
                duration = args.python_seconds if kind == "python" else args.rocm_seconds
                write(report / kind / "counts.json", trace(cid, coord[0], kind, duration, report / kind, spy))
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
            or after["save_generation"] <= before["save_generation"] or not advancing(before, after)
            or after["source_revision"] != revision or settings(after) != options):
        raise ValueError("The copied learner did not publish an advancing complete save with the sampled settings.")
    if errors:
        raise RuntimeError("Partial capture. Available measurements are saved. See trace-errors.json.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for option, default in (("warmup", 300), ("python", 60), ("rocm", 10), ("startup", 3600)):
        parser.add_argument(f"--{option}-seconds", type=int, default=default, help=f"default {default}")
    parser.add_argument("--system-seconds", type=int, help="fixed system window. Default waits at least 1200s and through one hourly save")
    parser.add_argument("--mode", choices=("all", "system", "traces"), default="all",
                        help="all uses separate windows in one run (default). Each other mode starts a fresh copy.")
    parser.add_argument("--output-dir", default=str(Path.home()), help="parent of the report and return archive")
    parser.add_argument("--work-dir", help="parent of the disposable state copy (default: beside the main state)")
    args = parser.parse_args()
    if (min(args.warmup_seconds, args.python_seconds, args.rocm_seconds, args.startup_seconds) < 1
            or (args.system_seconds is not None and args.system_seconds < 10)):
        parser.error("use positive durations and at least ten seconds for the system sample")
    tools_ready(args.mode)
    os.environ.update(LC_ALL="C", TZ="UTC", S_TIME_FORMAT="ISO")
    time.tzset()
    source = Path(os.environ.get("OEIS_RUN", "/home/owen/oeis-state")).resolve(strict=True)
    catalog = Path(os.environ.get("OEIS_CATALOG", "/home/owen/oeis-corpus-001")).resolve(strict=True)
    render = Path(os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve(strict=True)
    gpu = Path("/sys/class/drm") / render.name / "device"
    if args.mode != "traces" and number(gpu / "gpu_busy_percent") is None:
        raise ValueError(f"Check OEIS_RENDER_NODE. Cannot measure GPU utilization at {gpu}.")
    if not (catalog / "inventory.sqlite").is_file() or not (source / "archive.sqlite").is_file():
        raise ValueError("Select the stopped OEIS state and its catalog.")
    parents = [Path(args.output_dir).resolve(), Path(args.work_dir or source.parent).resolve()]
    for parent in parents:
        if parent.is_relative_to(source) or parent.is_relative_to(catalog):
            raise ValueError("Use output and work directories outside the state and catalog.")
        parent.mkdir(parents=True, exist_ok=True)
    with (source / "writer.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("The main learner is running. Stop it and wait for its final save first.") from None
        report = Path(tempfile.mkdtemp(prefix="oeis-perf-", dir=parents[0]))
        work = Path(tempfile.mkdtemp(prefix="oeis-perf-copy-", dir=parents[1]))
        print(f"Report: {report}\nDisposable working directory: {work}", flush=True)
        try:
            profile(args, report, work, source, catalog, render, gpu)
            mark(report, "complete")
            write(report / "result.json", {"complete": True})
        except BaseException as exc:
            write(report / "result.json", {"complete": False, "error": str(exc) or type(exc).__name__})
            raise
        finally:
            if any(work.glob("*.cid")):
                print(f"Container cleanup is incomplete. Its ID and state are preserved in {work}.", file=sys.stderr)
            else:
                shutil.rmtree(work)
            bundle = report.with_suffix(".tar.gz")
            pending = bundle.with_suffix(".pending")
            with tarfile.open(pending, "w:gz", compresslevel=1) as archive:
                archive.add(report, arcname=report.name)
            pending.replace(bundle)
            print(f"Return {bundle}", flush=True)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    try:
        main()
    except (KeyboardInterrupt, OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit(str(error) or "Interrupted")
