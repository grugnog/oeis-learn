#!/usr/bin/env python3
"""Benchmark ordinary training and collect separate Python and ROCm traces on disposable copies."""

import argparse
from contextlib import suppress
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import platform
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import profile_report as report  # noqa: E402

# Match run-hip.sh when the operator fixes only some worker counts.
FIXED_WORKERS = {"fast": "2", "solver": "16", "check": "12"}


# rocprofv3 traces only calls between these two markers. Start after recovery
# and the first live progress report, then stop through the normal save handler.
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
        anchors = []
        def mark(i):
            before = time.monotonic_ns()
            api.roctxRangePushA(f"oeis.anchor.{i}".encode())
            api.roctxRangePop()
            anchors.append([before, time.monotonic_ns()])
        time.sleep(.05)
        mark(0)
        begin = time.monotonic_ns()
        time.sleep(seconds / 2)
        mark(1)
        time.sleep(seconds / 2)
        end = time.monotonic_ns()
        mark(2)
        time.sleep(.05)
    finally:
        os.environ["OEIS_ROCTX_WINDOW"] = "0"
        paused = pause(0)
    pending = out / "window.tmp"
    pending.write_text(json.dumps(dict(start_ns=begin, end_ns=end, anchors=anchors, pid=os.getpid(),
                                      seconds=seconds, resume_status=resumed, pause_status=paused)))
    pending.replace(out / "window.json")
    os.kill(os.getpid(), signal.SIGINT)
threading.Thread(target=record, daemon=True).start()
(out / "target.pid").write_text(str(os.getpid()))
from oeis_learn.cli import main
sys.exit(main(sys.argv[1:]))
"""


TRAINING_RUNNER = """
import json, os, signal, sys, threading, time
from pathlib import Path
import torch
from oeis_learn.timing import CoordinatorTiming

out = Path(sys.argv.pop(1))
seconds = int(sys.argv.pop(1))
armed = threading.Event()
signal.signal(signal.SIGUSR2, lambda *_: armed.set())
anchors = []
updates = []
prof = None
def mark():
    before = time.monotonic_ns()
    with torch.profiler.record_function(f"oeis.anchor.{len(anchors)}"):
        pass
    anchors.append([before, time.monotonic_ns()])
def gate(timing, boundary):
    global prof, begin
    if not armed.is_set():
        return
    if prof is None:
        if boundary != "start":
            return
        prof = torch.profiler.profile(activities=[torch.profiler.ProfilerActivity.CPU,
            torch.profiler.ProfilerActivity.CUDA], profile_memory=True, record_shapes=True)
        prof.start()
        timing.trace = lambda name: torch.profiler.record_function(f"oeis.{name} batch={timing.batch}")
        mark()
        begin = time.monotonic_ns()
    if boundary == "end":
        updates.append(timing.updates[-1])
        elapsed = (time.monotonic_ns()-begin)/1e9
        if elapsed >= seconds/2 and len(anchors) == 1:
            mark()
        if elapsed >= seconds:
            end = time.monotonic_ns()
            timing.trace = timing.update_gate = None
            mark()
            prof.stop()
            prof.export_chrome_trace(str(out / "activity.json"))
            pending = out / "window.tmp"
            pending.write_text(json.dumps(dict(start_ns=begin, end_ns=end, pid=os.getpid(),
                seconds=seconds, resume_status=0, pause_status=0, anchors=anchors,
                updates=updates, partial=False)))
            pending.replace(out / "window.json")
            os.kill(os.getpid(), signal.SIGINT)
CoordinatorTiming.training_gate = staticmethod(gate)
(out / "target.pid").write_text(str(os.getpid()))
from oeis_learn.cli import main
sys.exit(main(sys.argv[1:]))
"""


def check_window(directory, seconds, *, training=False):
    receipt = json.loads((directory / "window.json").read_text())
    elapsed = (receipt["end_ns"] - receipt["start_ns"]) / 1e9
    # Kineto stops on an optimizer boundary. A slow next batch can put
    # that boundary well beyond the requested duration on a large save.
    late = elapsed > seconds + 5
    if training and late:
        updates = receipt.get("updates", [])
        due = receipt["start_ns"] + seconds * 10**9
        late = not (updates and all(u["end_ns"] < due for u in updates[:-1])
                    and due <= updates[-1]["end_ns"] <= receipt["end_ns"])
    if (receipt["pid"] != int((directory / "target.pid").read_text())
            or receipt["resume_status"] or receipt["pause_status"]
            or receipt["seconds"] != seconds or elapsed < seconds or late):
        raise ValueError("Invalid ROCm trace interval or marker failure")


RUNNER = """
import sys
from oeis_learn.cli import main
sys.exit(main(sys.argv[1:]))
"""
PYTHON_SETUP = """
import ctypes, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
from profile_roofline import observe
# On Linux with Yama scope 1 permit only the supervisor and its children to attach.
ctypes.CDLL(None).prctl(0x59616d61, os.getppid(), 0, 0, 0)
from profile_report import trace_evaluations
shapes = Path(sys.argv.pop(1))
observe(shapes)
from oeis_learn.cli import main
with trace_evaluations(shapes.with_name("evaluation.csv.gz")):
    sys.exit(main(sys.argv[1:]))
"""


def note(message):
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {message}", flush=True)


def write(path, result):
    path.write_text(json.dumps(result, indent=2) + "\n")


def checkpoint(state, verification=None):
    from profile_capture import committed_files, current_identity
    record, _ = committed_files(state)
    return current_identity(state, record, verification=verification)


def stop(process):
    if process is not None and process.poll() is None:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=30)


def lines(stream, pending):
    try:
        for line in stream:
            pending.put(line)
    finally:
        pending.put(None)


def command(kind, out, seconds, hip, log):
    env = dict(os.environ, OEIS_PROFILE_TRACEBACK="1", OEIS_PHASE_TIMING=str(int(kind != "system")),
               OEIS_TIMING_MARKERS=str(int(kind == "rocm")), OEIS_HANDOFF_METRICS=str(int(kind == "python")))
    python = [sys.executable, "-u", "-c"]
    if kind == "rocm":
        env["ROCPROF_TMPDIR"] = str(out)
        flags = ["rocprofv3", "--disable-signal-handlers", "--hip-trace", "--kernel-trace",
                 "--memory-copy-trace", "--marker-trace", "--output-format", "rocpd", "--output-directory"]
        if hip:
            # Detect an unusable SDK or a device without dispatch tracing before recovery.
            pre = out / "preflight"
            pre.mkdir()
            subprocess.run([*flags, str(pre), "--", *python, "import torch; torch.ones(1024,device='cuda').sum().item()"],
                           env=env, stdout=log, stderr=log, check=True, timeout=120)
            write(pre / "counts.json", report.rocm(pre))
        data = out / "trace"
        data.mkdir()
        return [*flags, str(data), "--selected-regions", "--", *python, ROCM_RUNNER, str(out), str(seconds)], env
    if kind == "training":
        return [*python, TRAINING_RUNNER, str(out), str(seconds)], env
    if kind == "python":
        return [*python, PYTHON_SETUP, str(TOOLS), str(out / "shapes.json")], env
    return [*python, RUNNER], env


def start_spy(pid, out, seconds, log):
    return subprocess.Popen([os.getenv("OEIS_PY_SPY", "py-spy"), "record",
                             "--pid", str(pid), "--subprocesses", "--threads", "--idle",
                             "--rate", "20", "--duration", str(seconds), "--format", "speedscope",
                             "-o", str(out / "stacks.json")], stdout=log, stderr=log, start_new_session=True)


def final_publications(result, receipts):
    """A capture in the measured window can finish verifying during shutdown."""
    observed = result.get("training", {}).get("publications", [])
    known = {(p["generation"], p["start_ns"]): p for p in observed}
    result["exit_saves"] = []
    for row in receipts:
        key = row["generation"], row["start_ns"]
        if key in known:
            known[key].update(row)
        elif row.get("settled_ns", row["end_ns"]) > result["end_ns"]:
            result["exit_saves"].append(row)


def capture(args, options):
    from oeis_learn.timing import WorkerResources

    kind, out = args.mode, args.output
    gated = kind in ("training", "rocm")
    state = Path(options[options.index("--state")+1])
    hip = "--device" in options and options[options.index("--device")+1] == "hip"
    out.mkdir()
    before = checkpoint(state)
    result = dict(before=before, options=options, cpu_capacity=WorkerResources.cpu_capacity(),
                  initial_files=report.footprint(state), device="hip" if hip else "cpu")
    # Direct in-image traces can supply plain learner arguments and
    # inherit the learner's default. Scheduled passes always pin the mode.
    rows, observed = [], {}
    spy = terminal = last_row = None
    result["limitations"] = []
    with (out / "stderr.log").open("w") as log, (out / "progress.jsonl").open("w") as progress, \
            (out / "samples.jsonl").open("w") as stream:
        cmd, env = command(kind, out, args.seconds, hip, log)
        if getattr(args, "evaluation_study", False):
            scenario = "direct" if args.direct_only else "backlog"
            cmd = [sys.executable, "-u", str(TOOLS / "profile_evaluation.py"), str(out), scenario]
        if kind == "system" and args.ordinary_timing == "summary":
            env["OEIS_PHASE_TIMING"] = "summary"
        samples = report.Samples(stream, state, args.render_node if hip else None)
        start = last_live = next_sample = next_log = live = measuring = time.monotonic()
        result.update(launch_ns=time.monotonic_ns(), launch_unix_ns=time.time_ns())
        stage = "recovery"
        proc = subprocess.Popen([*cmd, "run", *options], stdout=subprocess.PIPE, stderr=log,
                                text=True, env=env, start_new_session=True)
        pending = queue.Queue()
        threading.Thread(target=lines, args=(proc.stdout, pending), daemon=True).start()
        pid = proc.pid
        roles = {str(pid): "coordinator"}
        try:
            while True:
                now = time.monotonic()
                if (out.parent / "STOP").exists() and stage != "save":
                    os.kill(pid, signal.SIGINT)
                    stage, stopping = "save", now
                if gated and stage == "measure" and (out / "window.json").exists():
                    stage, stopping = "save", now
                    last_live, next_log = now, 0
                if (stage == "measure" and now-measuring > args.seconds + 120
                        and (gated or (spy and spy.poll() is None))):
                    raise TimeoutError(f"{kind} trace exceeded its requested interval by two minutes")
                if now >= next_sample or stage != samples.stage:
                    if kind == "native" and stage == "measure":
                        targets = {}
                        for target, role in roles.items():
                            with suppress(OSError, ValueError, IndexError):
                                targets[target] = dict(role=role, start=report.process(target)[0],
                                    namespace=Path(f"/proc/{target}/ns/pid").stat().st_ino)
                        write(out / "targets.tmp", targets)
                        (out / "targets.tmp").replace(out / "targets.json")
                    (out / "stage").write_text(stage)
                    samples.take(stage, roles, now-last_live)
                    next_sample = now + 1
                if now >= next_log:
                    left = ""
                    if stage == "warmup":
                        left = f", ~{max(0, args.warmup_seconds - (now-live)):.0f}s left plus worker settling"
                    elif stage == "measure":
                        left = f", ~{max(0, args.seconds - (now-measuring)):.0f}s left"
                    free = samples.rows[stage][-1]["free_bytes"]
                    note(f"{kind} | {stage}, elapsed {now-start:.0f}s{left}, "
                         f"last live {now-last_live:.0f}s ago, free {free/2**30:.2f} GiB")
                    next_log = now + 30
                try:
                    line = pending.get(timeout=.25)
                except queue.Empty:
                    continue
                if line is None:
                    break
                try:
                    row = json.loads(line)
                except ValueError:
                    row = None
                if not isinstance(row, dict) or "save_generation" not in row:
                    log.write(line)
                    continue
                print(line, file=progress, end="", flush=True)
                if args.echo:
                    print(line, end="", flush=True)
                if "queued_by_stage" not in row:
                    terminal = row
                    if "coordinator_timing" in row and rows:
                        result["last_live_to_final_phase_ns"] = report.phases(
                            rows[-1]["coordinator_timing"], row["coordinator_timing"], "phase_ns")
                    continue
                last_row = row
                last_live = time.monotonic()
                if stage == "recovery":
                    if (row["save_generation"] != before["generation"] or
                            any(row[k] != before[k] for k in ("catalog_revision", "run_id"))):
                        raise ValueError("Recovery did not use the requested head")
                    if gated:
                        pid = int((out / "target.pid").read_text())
                    live, stage, next_log = last_live, "warmup", 0
                    initial = row
                    result.update(first_live_s=live-start, recovery=row["recovery_seconds"],
                                  archive_recovery=row.get("archive_recovery_seconds"),
                                  recovery_path=row.get("archive_recovery_path"), index=row.get("visible_index"))
                roles = {str(pid): "coordinator", **row["worker_pools"]}
                if stage == "warmup":
                    settled = row.get("worker_scaling", {}).get("settled", True)
                    training = (row["training_metrics"]["optimizer_steps"] > initial["training_metrics"]["optimizer_steps"]
                                and row["decoded_tokens"] > initial["decoded_tokens"])
                    if last_live-live > args.warmup_seconds + 600:
                        raise TimeoutError("Worker sizing, training or decoding did not stabilize")
                    studying = getattr(args, "evaluation_study", False)
                    if last_live-live < args.warmup_seconds or not settled or (not args.echo and not training and not studying):
                        continue
                    if studying and not training:
                        result["limitations"].append("no updates or decoding during warmup")
                    measuring, stage, next_log = last_live, "measure", 0
                    result.update(warmup_s=measuring-live, start_ns=row["monotonic_ns"],
                                  split=[row[k + "_workers"] for k in FIXED_WORKERS])
                    if gated:
                        os.kill(pid, signal.SIGUSR2)
                    if kind == "python":
                        result["spy_start_ns"] = time.monotonic_ns()
                        os.kill(pid, signal.SIGUSR1)
                        limit = time.monotonic()+10
                        while not (out / "shapes.json").exists() and time.monotonic() < limit:
                            time.sleep(.01)
                        if not args.no_spy and (out / "shapes.json").exists():
                            with suppress(OSError):
                                spy = start_spy(pid, out, args.seconds, log)
                if stage == "measure":
                    rows.append(row)
                    observed.update(roles)
                    if gated:
                        continue  # The target owns its exact gate and stop signal.
                    active = row["discovery_clock"]["active_seconds"] - rows[0]["discovery_clock"]["active_seconds"]
                    if active < args.seconds or (spy and spy.poll() is None):
                        continue
                    stage, stopping, next_log = "save", last_live, 0
                    result["end_ns"] = row["monotonic_ns"]
                    os.kill(pid, signal.SIGINT)
            if proc.wait(timeout=90):
                raise RuntimeError(f"Learner failed. See {kind}/stderr.log")
            if gated and rows:
                check_window(out, args.seconds, training=kind == "training")
                receipt = json.loads((out / "window.json").read_text())
                stopping = receipt["end_ns"] / 1e9
                result.update(start_ns=receipt["start_ns"], end_ns=receipt["end_ns"])
            elif stage != "save":
                raise ValueError("Trainer stopped before completing the interval")
            result["stop_to_exit_s"] = time.monotonic() - stopping
            result["exit_ns"] = time.monotonic_ns()
        finally:
            stop(spy)
            stop(proc)
            proc.stdout.close()
    if not gated:
        result["training"] = report.training(rows)
    if kind == "python":
        selected, = (part for part in result["training"]["segments"] if part["selected"])
        result["training"]["evaluation_slices"] = report.slice_costs(
            out / "evaluation.csv.gz", selected["start_ns"], selected["end_ns"])
    after = checkpoint(state, result.get("training", {}).get("verification"))
    verify_exit(before, after, last_row, terminal)
    result["terminal"] = {k: terminal[k] for k in ("save_generation", "checkpoint_digest", "model_version")}
    if "coordinator_timing" in terminal:
        final_publications(result, terminal["coordinator_timing"]["publications"])
        result["shutdown"] = terminal.get("shutdown_timing", {})
    import torch
    result["versions"] = dict(torch=str(torch.__version__), hip=torch.version.hip, python=platform.python_version())
    if hip:
        props = torch.cuda.get_device_properties(0)
        result["hardware"] = dict(architecture=getattr(props, "gcnArchName", "").split(":")[0],
                                  memory=props.total_memory, compute_units=props.multi_processor_count)
    result["resources"] = {stage: report.summarize(data) for stage, data in samples.rows.items()}
    result.update(after=after, final_files=report.footprint(state))
    if kind == "rocm":
        if not any((out / "trace").rglob("*_results.db")):
            raise ValueError("Missing ROCm trace")
        if hip:
            with (out / "stderr.log").open(errors="replace") as stream:
                receipt["lost"] = any(re.search(r"(lost|dropped) [1-9][0-9]* (records|events)", line, re.I)
                                      for line in stream)
            result["gpu"] = report.rocm(out / "trace", receipt)
            if not result["gpu"]["busy_ns"] or receipt["lost"]:
                result["limitations"].append("missing device activity")
    elif kind == "training":
        with (out / "stderr.log").open(errors="replace") as stream:
            receipt["lost"] = any(re.search(r"(lost|dropped) [1-9][0-9]* (records|events)", line, re.I)
                                  for line in stream)
        result["gpu"] = report.kineto(out / "activity.json", receipt)
        if not result["gpu"]["busy_ns"] or receipt["lost"]:
            result["limitations"].append("missing device activity")
    elif len(result["training"]["segments"]) > 1:
        result["limitations"].append("split measurement")
    if kind == "system":
        if not result["resources"].get("measure", {}).get("cores"):
            result["limitations"].append("CPU samples unavailable")
        result["continued"] = continued(rows)
        work = result["training"]
        result["representative"] = bool(work["active_seconds"] >= 3900 and result["continued"]
            and len(work["segments"]) == 1 and work["optimizer_steps"] and work["decoded_tokens"] and work["proposals"])
        if not result["representative"]:
            result["limitations"].append("interval only")
    if kind == "python":
        shapes = out / "shapes.json"
        if shapes.is_file():
            result["shape_digest"] = hashlib.sha256(shapes.read_bytes()).hexdigest()
        else:
            result["limitations"].append("shapes unavailable")
        if spy and spy.returncode == 0:
            try:
                result["python"] = report.stacks(out / "stacks.json", observed)
            except (OSError, ValueError, KeyError, IndexError):
                result["limitations"].append("invalid Python trace")
        else:
            result["limitations"].append("py-spy unavailable")
    if getattr(args, "evaluation_study", False):
        import profile_evaluation
        result["scenario"] = json.loads((out / "scenario.json").read_text())
        if result["scenario"]["name"] != scenario:
            raise ValueError("Wrong evaluation scenario")
        note(f"Collecting {scenario} samples after measurement")
        try:
            profile_evaluation.finish(out, state, Path(options[options.index("--catalog")+1]), result,
                                      direct=args.direct_only)
        except Exception as error:
            import traceback
            traceback.print_exc()
            result["limitations"].append(f"evaluation sample incomplete ({type(error).__name__})")
    write(out / "result.json", result)
    note(f"{kind} finished, verified disposable G{after['generation']}")


def verify_exit(before, after, live, saved):
    if (not saved or not live or after["generation"] <= before["generation"]
            or after["generation"] < live["save_generation"] or after["generation"] != saved.get("save_generation")
            or any(before.get(k) != after.get(k) for k in ("run_id", "catalog_revision",
                                                           "catalog_snapshot", "policy_epoch", "qualification_policy"))
            or any(k in after and (after[k] != saved.get(k) or after[k] != live.get(k))
                   for k in ("catalog_snapshot", "policy_epoch", "qualification_policy"))
            or any(after[k] != saved.get(k) for k in ("run_id", "catalog_revision", "checkpoint_digest", "model_version"))):
        raise ValueError("Missing or inconsistent terminal publication")


def continued(rows):
    return any(r["save_generation"] > rows[0]["save_generation"]
               and r["training_metrics"]["optimizer_steps"] < rows[-1]["training_metrics"]["optimizer_steps"]
               for r in rows)


def source_catalog(state):
    if any((state / name).is_symlink() for name in ("publisher.lock", "launch.json", "history", "switch.pending")) \
            or (state / "switch.pending").exists():
        raise ValueError("Redirected or incomplete state")
    config = state / "launch.json"
    if config.exists():
        selection = json.loads(config.read_text())
        if (selection["state"] != str(state) or selection["history"] != str(state / "history")
                or selection.get("history_roots")
                or not (state / "recovery").is_dir()):
            raise ValueError("Invalid managed history or state")
        catalog = Path(selection["catalog"])
    elif (state / "records/switch.json").exists():
        raise ValueError("Missing managed launch selection")
    else:
        catalog = Path(os.getenv("OEIS_CATALOG", Path.home() / "oeis-corpus-001"))
    return catalog


def source_files(state, *, current=None):
    catalog = source_catalog(state)
    from profile_capture import committed_files
    if (state / "archive.sqlite").exists() or (state / "archive.sqlite").is_symlink():
        raise ValueError("Profile a stopped, migrated publication")
    _, selected = current or committed_files(state)
    files = list(selected)
    for name in ("cache.sqlite", "requests.sqlite", "executions.sqlite"):
        for suffix in ("", "-shm", "-wal", "-journal"):
            path = state / (name + suffix)
            if path.is_symlink() or path.exists() and not path.is_file():
                raise ValueError("Indirect current cache or requests")
            if path.is_file():
                files.append(path)
    return catalog, files


def learner_options(state, catalog, device, settled=None, *, direct=False):
    options = ["--state", str(state), "--catalog", str(catalog), "--device", device, "--log-progress",
               "--proposal-batch-size", os.getenv("OEIS_PROPOSAL_BATCH_SIZE") or "64",
               "--training-batch-size", os.getenv("OEIS_TRAINING_BATCH_SIZE") or "32"]
    backend = os.getenv("OEIS_WRITER_BACKEND") or "reference"
    variant = os.getenv("OEIS_WRITER_VARIANT")
    if backend not in ("device", "reference"):
        raise ValueError("OEIS_WRITER_BACKEND must be reference or device")
    if backend == "device":
        options += ["--writer-backend", backend]
    if variant:
        if backend != "device" or variant not in ("compiled", "rust-expanded-graph", "triton-fused-graph"):
            raise ValueError("OEIS_WRITER_VARIANT requires a supported device writer")
        options += ["--writer-variant", variant]
    for name in ("solver-fit-seconds", "review-workers", "review-bytes"):
        if value := os.getenv("OEIS_" + name.upper().replace("-", "_")):
            options += ["--" + name, value]
    maintenance = "off" if direct else os.getenv("OEIS_MAINTENANCE")
    if maintenance:
        options += ["--maintenance", maintenance]
    compare = "0" if direct else os.getenv("OEIS_COMPARE_REWRITES") or "0"
    if compare == "1":
        options.append("--compare-rewrites")
    elif compare == "matches":
        options.append("--guard-rewrites")
    elif compare != "0":
        raise ValueError("OEIS_COMPARE_REWRITES must be 0, matches or 1")
    # Instrumentation changes pressure during startup. Replay the ordinary
    # split so stack and device attribution describe that worker capacity.
    if settled is not None:
        for lane, count in zip(FIXED_WORKERS, settled, strict=True):
            options.extend([f"--{lane}-workers", str(count)])
        return options
    pools = {lane: os.getenv(f"OEIS_{lane.upper()}_WORKERS") for lane in FIXED_WORKERS}
    fixed = any(pools.values())
    auto = os.getenv("OEIS_AUTO_WORKERS") or ("0" if fixed else "1")
    if auto == "1" and not fixed:
        return [*options, "--auto-workers"]
    if auto != "0":
        raise ValueError("Set OEIS_AUTO_WORKERS to 0 or 1. Automatic and fixed counts conflict")
    for lane, value in pools.items():
        options.extend([f"--{lane}-workers", value or FIXED_WORKERS[lane]])
    return options


def output(*cmd):
    return subprocess.check_output(cmd, text=True).strip()


def image_id(revision):
    ref = os.getenv("OEIS_HIP_IMAGE")
    if not ref:
        ref = "oeis-learn:profile"
        note(f"Building the current checkout {revision[:12]}")
        subprocess.run(["podman", "build", "--build-arg", f"OEIS_CODE_REVISION={revision}",
                        "-t", ref, str(TOOLS.parent)], check=True)
    meta, = json.loads(output("podman", "image", "inspect", ref.removeprefix("sha256:")))
    if meta["Config"]["Labels"].get("org.opencontainers.image.revision") != revision:
        raise ValueError("Selected image does not match the checkout")
    return meta["Id"].removeprefix("sha256:")


def find_spy():
    spy = shutil.which("py-spy")
    if not spy and shutil.which("nix"):
        spy = output("nix", "shell", "nixpkgs#py-spy", "-c", "sh", "-c", "command -v py-spy")
    if not spy:
        raise ValueError("Python profiling needs py-spy on PATH or Nix")
    return Path(spy).resolve(strict=True)


def invocation(args, kind, clone, catalog, revision, image, settled=None):
    calibrate = kind == "calibration"
    if calibrate:
        inner = ["--calibrate", "--device", args.device, "--render-node", args.render_node]
        for name in args.pmc:
            inner += ["--pmc", name]
    else:
        duration = args.rocm_seconds if kind == "training" else getattr(args, kind + "_seconds")
        inner = ["--mode", kind, "--seconds", str(duration), "--warmup-seconds", str(args.warmup_seconds),
                 "--ordinary-timing", getattr(args, "ordinary_timing", "summary"), "--render-node", args.render_node]
    direct = getattr(args, "direct_only", False)
    if getattr(args, "evaluation_study", False):
        inner.append("--evaluation-study")
        if direct:
            inner.append("--direct-only")
    spy = None
    if kind == "python":
        spy = args.spy if hasattr(args, "spy") else find_spy()
        if not spy:
            inner.append("--no-spy")
    env = dict(os.environ, OEIS_CODE_REVISION=revision)
    if args.device == "cpu":
        if calibrate:
            return [sys.executable, __file__, *inner, "--output", str(args.output / kind)], env
        if spy:
            env["PATH"] = f"{spy.parent}:{env['PATH']}"
        return [sys.executable, __file__, *inner, "--output", str(args.output / kind), "--",
                *learner_options(clone, catalog, "cpu", settled, direct=direct)], env
    cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--userns=keep-id", "--group-add=keep-groups",
           "--network=none", "--device", "/dev/kfd", "--device", args.render_node,
           "-e", f"OEIS_CODE_REVISION={revision}", "-e", f"OEIS_IMAGE_DIGEST=sha256:{image}"]

    def mount(path, dest, readonly=True):
        if any(ch in str(path) for ch in ",\r\n"):
            raise ValueError(f"Unsupported mount path {path}")
        cmd.extend(["--mount", f"type=bind,src={path},dst={dest}" + (",readonly" if readonly else "")])

    if kind == "native":
        cmd.extend(["--cidfile", str(args.output / "container.id")])
    mount(TOOLS, "/tools")
    if not calibrate:
        mount(catalog, "/catalog")
        mount(clone, "/state", False)
        scratch = Path(clone)/".scratch"
        if scratch.is_symlink():
            raise ValueError("indirect profiling scratch")
        scratch.mkdir(mode=0o700, exist_ok=True)
        cmd.extend(["-e", "TMPDIR=/state/.scratch", "-e", "SQLITE_TMPDIR=/state/.scratch"])
    mount(args.output, "/report", False)
    if calibrate:
        return [*cmd, "--entrypoint", "python3", image, "/tools/profile-hip.py", *inner,
                "--output", "/report/calibration"], env
    if spy:
        cmd += ["--cap-add=SYS_PTRACE"]
        if spy.is_relative_to("/nix/store"):
            mount("/nix/store", "/nix/store")
            cmd += ["-e", f"OEIS_PY_SPY={spy}"]
        else:
            mount(spy, "/opt/py-spy")
            cmd += ["-e", "OEIS_PY_SPY=/opt/py-spy"]
    return [*cmd, "--entrypoint", "python3", image, "/tools/profile-hip.py", *inner,
            "--output", f"/report/{kind}", "--",
            *learner_options("/state", "/catalog", "hip", settled, direct=direct)], env


def clone_inventory(files, *, direct):
    if not direct:
        return files
    # Paused owners still pin derived pages. Carrying their spill into
    # the fresh queue would throttle intake even with no inherited service.
    scratch = {"executions.sqlite" + suffix for suffix in ("", "-shm", "-wal", "-journal")}
    return {path: record for path, record in files.items() if path not in scratch}


def prepare(state, files, temp):
    start = time.monotonic()
    # A selected profile cut never authorizes retirement or portable export,
    # even when generation one happens to contain the complete history.
    (Path(temp) / ".profile-clone").touch(exist_ok=False)
    # A page-compacted save can exceed execve's argument limit.
    for offset in range(0, len(files), 512):
        batch = files[offset:offset+512]
        with subprocess.Popen(["cp", "--reflink=auto", "--sparse=always", "--parents", "--",
                               *(p.relative_to(state) for p in batch), temp], cwd=state) as copying:
            while copying.poll() is None:
                try:
                    copying.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    size = report.footprint(Path(temp), inventory=False)
                    note(f"Copying, elapsed {time.monotonic()-start:.0f}s, free {size['free_bytes']/1024**3:.1f} GiB")
            if copying.returncode:
                raise ValueError("Could not copy the stopped state")
    return time.monotonic() - start


def collect(args):
    import profile_capture as host
    import profile_review

    start = time.monotonic()
    state, out = args.state.expanduser().absolute(), args.output
    selected = source_catalog(state)
    catalog = (args.catalog or selected).expanduser().absolute()
    studying = getattr(args, "evaluation_study", False)
    if (state / "launch.json").exists() and selected.resolve() != catalog.resolve():
        raise ValueError("Managed catalog differs from requested catalog")
    with host.locked(state, catalog, out):
        note("Checking stopped source and catalog")
        revision = output("git", "-C", TOOLS.parent, "rev-parse", "HEAD")
        image = image_id(revision) if args.device == "hip" else None

        def inspect_source():
            current = host.current_inputs(state, image)
            active, files = source_files(state, current=current)
            if selected != active:
                raise ValueError("Managed selection changed before profile lock")
            return host.source_identity(state, catalog, files, current=current)

        identity = inspect_source()
        total = sum(f["size"] for f in identity["files"].values())
        # A new writer database, plus the next sealed work and learner pair.
        publication = identity["publication"]
        learner = identity["files"]["recovery/" + publication["learner_digest"]]
        floor = int(os.getenv("OEIS_RESERVE_BYTES", "0"))
        if floor < 0:
            raise ValueError("negative operator reserve")
        reserve = floor + 2 * publication["work_bytes"] + learner["size"]
        kinds = host.schedule(args.mode, args.device)
        runtime = dict(kernel=platform.release(), machine=platform.machine(), cpu_count=os.cpu_count(),
                       affinity=sorted(os.sched_getaffinity(0)), python=platform.python_version(),
                       threads={k: os.getenv(k) for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")})
        render = Path("/sys/class/drm") / Path(args.render_node).name / "device"
        if image:
            for field in ("vendor", "device", "revision"):
                with suppress(OSError):
                    runtime[field] = (render / field).read_text().strip()
            runtime["render"] = str(render.resolve())
            if not all(os.access(p, os.R_OK | os.W_OK) for p in (args.render_node, "/dev/kfd")):
                raise ValueError("Selected render device or KFD is inaccessible")
            with suppress(OSError):
                runtime["driver"] = Path("/sys/module/amdgpu/version").read_text().strip()
        inputs = dict(revision=revision, image=image, runtime=runtime, source=identity,
                      script_digest=host.files_digest(TOOLS, TOOLS.glob("profile*.py")),
                      schedule=kinds, timing=args.ordinary_timing, evaluation_study=studying,
                      warmup=args.warmup_seconds, counters=args.pmc, render_node=args.render_node,
                      durations={k: getattr(args, k+"_seconds") for k in ("system","python","native","rocm")})
        tools = {}
        args.spy = None
        if "python" in kinds:
            with suppress(OSError, ValueError, subprocess.SubprocessError):
                args.spy = find_spy()
            tools["python"] = host.file_digest(args.spy) if args.spy else None
        perf = shutil.which("perf")
        tools["native"] = None
        if perf:
            with suppress(OSError, subprocess.SubprocessError):
                version = output(perf, "--version")
                tools["native"] = dict(version=version)
                with suppress(OSError):
                    tools["native"]["paranoid"] = Path("/proc/sys/kernel/perf_event_paranoid").read_text().strip()

        def run(attempt, split, results, *, direct):
            kind = attempt.record["kind"]
            note(f"{kind} | attempt {attempt.number}, elapsed {time.monotonic()-start:.0f}s")
            local = argparse.Namespace(**vars(args))
            local.output = attempt.path
            local.direct_only = direct
            if kind == "native" and not tools.get(kind):
                return dict(limitations=["perf unavailable"], perf={"reason":"tool"})
            if kind == "calibration":
                path = results["python"].get("shape_digest")
                if not path:
                    return dict(limitations=["shapes unavailable"])
                folder = out / "attempts/python"
                selection = json.loads((folder / "selected.json").read_text())
                shape = folder / f"{selection['number']:04}" / "python/shapes.json"
                if host.file_digest(shape) != path:
                    raise ValueError("Shape digest changed")
                shutil.copyfile(shape, attempt.path / "shapes.json")
                cmd, env = invocation(local, kind, None, catalog, revision, image)
                return host.supervise(cmd, env, attempt, start, floor, note)
            inventory = clone_inventory(identity["files"], direct=direct)
            host.space(out, sum(item["size"] for item in inventory.values()) + reserve)
            with tempfile.TemporaryDirectory(prefix=".profile-", dir=out.parent) as temp:
                clone = Path(temp)
                elapsed = prepare(state, [state / path for path in inventory], clone)
                if inventory != host.files_digest(clone, [clone / path for path in inventory]):
                    raise ValueError("Copy differs from source")
                cmd, env = invocation(local, kind, clone, catalog, revision, image, split)
                result = host.supervise(cmd, env, attempt, start, reserve, note)
                return dict(result, prepare_s=elapsed)

        # Independent system captures let auto-sizing react to each workload.
        # The lock, source identity and image span both. Clones never overlap.
        captures = {}
        try:
            for scenario in (("backlog", "direct") if studying else ("ordinary",)):
                direct = scenario == "direct"
                root = out / "direct" if direct else out
                options = learner_options(state, catalog, args.device, direct=direct)
                settings = dict(inputs, options=options)
                if studying:
                    note(f"Evaluation study | {scenario} | starting from the stopped checkpoint")
                    settings["scenario"] = scenario
                summary = host.execute(root, host.manifest(settings), tools, partial(run, direct=direct))
                captures[scenario] = (root, summary)
                if summary["cancelled"]:
                    break
        finally:
            try:
                verified = inspect_source() == identity
            except (ValueError, OSError, subprocess.SubprocessError):
                verified = False
        for root, summary in captures.values():
            summary.update(source_verified=verified, revision=revision, image=image, runtime=runtime,
                           input_bytes=total, device=args.device, tool_availability=tools,
                           clock_ticks=os.sysconf("SC_CLK_TCK"), elapsed_s=time.monotonic()-start)
            if not verified:
                summary["errors"]["source"] = "Source changed or could not be verified"
            host.write(root / "summary.json", summary)
            profile_review.export(root, summary)
            status = "failed" if summary["errors"] else "interrupted" if summary["cancelled"] else (
                "limited" if any(v["status"] == "limited" for v in summary["passes"].values()) else "completed")
            note(f"Review {status} | inspect {root / 'review.md'} before sharing {root / 'review.zip'}")
        if studying:
            import profile_evaluation
            profile_evaluation.bundle(out, captures)
        if any(s["cancelled"] for _, s in captures.values()):
            raise SystemExit(130)
        if any(s["errors"] for _, s in captures.values()):
            raise SystemExit(1)


def calibration(args):
    import profile_roofline
    args.output.mkdir()
    source = args.output.parent / "shapes.json"
    shutil.copyfile(source, args.output / "shapes.json")
    device_path = Path("/sys/class/drm") / Path(args.render_node).name / "device"
    data = profile_roofline.calibrate(args.output, args.device == "hip", args.pmc, device_path)
    missing = any(row["status"] != "complete" for key in ("references", "shapes", "counters", "controls")
                  for row in data[key])
    missing |= any(row["unit"] == "KiB" and not any(row.get("values", ())) for row in data["counters"])
    write(args.output / "result.json", dict(roofline=data, limitations=["partial calibration"] if missing else []))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, required=True, help="new or matching profile directory with review.zip")
    offline = parser.add_mutually_exclusive_group()
    offline.add_argument("--review", type=Path, help="rebuild a portable archive offline into a new directory")
    offline.add_argument("--recover", type=Path, metavar="PROFILE",
                         help="recover an interval from a failed system capture into a new directory")
    offline.add_argument("--regroup", type=Path, metavar="PROFILE",
                         help="regroup sealed device traces into a separate review without a learner")
    if any(arg.partition("=")[0] in ("--review", "--recover", "--regroup") for arg in sys.argv[1:]):
        args = parser.parse_args()
        try:
            if args.regroup:
                import profile_recovery
                profile_recovery.recover(args.regroup, args.output, regroup=True)
                note(f"Regrouped verified device traces | inspect {args.output / 'review.md'} "
                     f"before sharing {args.output / 'review.zip'}")
            elif args.recover:
                import profile_recovery
                result = profile_recovery.recover(args.recover, args.output)
                seconds = result["windows"]["system"]["active_seconds"]
                note(f"Recovered {seconds:.1f} active seconds | interval only, original capture "
                     f"{result['passes']['system']['status']} | inspect {args.output / 'review.md'} "
                     f"before sharing {args.output / 'review.zip'}")
            else:
                import profile_review
                profile_review.rebuild(args.review, args.output)
        except (ValueError, OSError) as error:
            parser.exit(1, f"Review unavailable. {error}\n")
        return
    parser.add_argument("--state", type=Path, default=Path(os.getenv("OEIS_RUN", Path.home() / "oeis-state")))
    parser.add_argument("--catalog", type=Path, help="default from launch.json or OEIS_CATALOG")
    parser.add_argument("--device", choices=("hip", "cpu"), default="hip")
    parser.add_argument("--mode", choices=("full", "system", "python", "native", "rocm", "training"))
    parser.add_argument("--warmup-seconds", type=int, help="per pass after recovery, default 300")
    parser.add_argument("--system-seconds", type=int, default=3900)
    parser.add_argument("--evaluation-study", action="store_true",
                        help="two private system runs with and without inherited work, exporting programs, "
                             "recipient IDs and sampled public b-files")
    parser.add_argument("--direct-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--python-seconds", type=int, default=120)
    parser.add_argument("--native-seconds", type=int, default=60)
    parser.add_argument("--ordinary-timing", choices=("off", "summary"), default="summary")
    parser.add_argument("--no-spy", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--calibrate", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--rocm-seconds", type=int, default=10)
    parser.add_argument("--pmc", action="append", default=[], help="optional ROCm counter per projection, repeatable")
    parser.add_argument("--render-node", default=os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128"))
    parser.add_argument("--seconds", type=int, help="in-image trace only, followed by -- and learner options")
    args, options = parser.parse_known_args()
    args.output = args.output.expanduser().absolute()
    if args.evaluation_study and (args.mode != "system" or args.ordinary_timing != "summary" or args.calibrate):
        parser.error("--evaluation-study requires --mode system and summary timing")
    if args.direct_only and not (args.evaluation_study and options):
        parser.error("--direct-only is internal to the two-run evaluation study")
    if args.warmup_seconds is None:
        args.warmup_seconds = 0 if options else 300
    if args.warmup_seconds < 0 or min(args.system_seconds, args.python_seconds, args.native_seconds, args.rocm_seconds) <= 0:
        parser.error("warmup must be nonnegative and durations must be positive")
    if args.pmc and (args.device == "cpu" or args.mode in ("system", "rocm", "native", "training") or
                     not all(re.fullmatch("[A-Za-z][A-Za-z0-9_]*", name) for name in args.pmc)):
        parser.error("use a valid --pmc counter name with a HIP Python or full pass")
    if args.calibrate and not options:
        return calibration(args)
    if options:
        if options[0] != "--" or "--state" not in options or args.mode == "full":
            parser.error("in-image mode expects -- followed by learner options including --state")
        args.echo = args.mode is None
        args.mode = args.mode or "rocm"
        args.seconds = args.rocm_seconds if args.seconds is None else args.seconds
        if args.seconds <= 0:
            parser.error("supply positive seconds")
        capture(args, options[1:])
    else:
        if args.seconds is not None or args.mode == "training" or (args.device == "cpu" and args.mode == "rocm"):
            parser.error("use --system-seconds, --python-seconds or --rocm-seconds and select a compatible device")
        args.mode = args.mode or "full"
        collect(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        if "--" in sys.argv or "--calibrate" in sys.argv:
            raise  # Keep the in-image traceback in the local supervisor log.
        sys.exit(str(error))
