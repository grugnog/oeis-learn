#!/usr/bin/env python3
"""Benchmark ordinary training and collect separate Python and ROCm traces on disposable copies."""

import argparse
from contextlib import closing, nullcontext, suppress
import fcntl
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
import tarfile
import tempfile
import threading
import time

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import profile_report as report  # noqa: E402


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
        time.sleep(seconds)
    finally:
        os.environ["OEIS_ROCTX_WINDOW"] = "0"
        paused = pause(0)
    pending = out / "window.tmp"
    pending.write_text(json.dumps(dict(start_ns=begin, end_ns=time.monotonic_ns(), pid=os.getpid(),
                                      seconds=seconds, resume_status=resumed, pause_status=paused)))
    pending.replace(out / "window.json")
    os.kill(os.getpid(), signal.SIGINT)
threading.Thread(target=record, daemon=True).start()
(out / "target.pid").write_text(str(os.getpid()))
from oeis_learn.cli import main
sys.exit(main(sys.argv[1:]))
"""


def check_window(directory, seconds):
    receipt = json.loads((directory / "window.json").read_text())
    elapsed = (receipt["end_ns"] - receipt["start_ns"]) / 1e9
    if (receipt["pid"] != int((directory / "target.pid").read_text())
            or receipt["resume_status"] or receipt["pause_status"]
            or receipt["seconds"] != seconds or not seconds <= elapsed <= seconds + 5):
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
observe(Path(sys.argv.pop(1)))
"""


def note(message):
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {message}", flush=True)


def write(path, result):
    path.write_text(json.dumps(result, indent=2) + "\n")


def checkpoint(state):
    from oeis_learn.archive_reader import open_reader, publication

    with closing(open_reader(state)) as db:
        head = int(db.execute("SELECT value FROM info WHERE key='head'").fetchone()[0])
        identity, _, name = publication(db, head)
    if name != f"generation-{head:08d}.pt":
        raise ValueError("Invalid checkpoint path")
    with (state / name).open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != identity["checkpoint_digest"]:
            raise ValueError("Checkpoint digest mismatch")
    return identity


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
    env = dict(os.environ, OEIS_PHASE_TIMING=str(int(kind != "system")),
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
    if kind == "python":
        return [*python, PYTHON_SETUP + RUNNER, str(TOOLS), str(out / "shapes.json")], env
    return [*python, RUNNER], env


def start_spy(pid, out, seconds, log):
    os.kill(pid, signal.SIGUSR1)
    return subprocess.Popen([os.getenv("OEIS_PY_SPY", "py-spy"), "record",
                             "--pid", str(pid), "--subprocesses", "--threads", "--idle",
                             "--rate", "20", "--duration", str(seconds), "--format", "speedscope",
                             "-o", str(out / "stacks.json")], stdout=log, stderr=log, start_new_session=True)


def capture(args, options):
    from oeis_learn.timing import WorkerResources

    kind, out = args.mode, args.output
    state = Path(options[options.index("--state")+1])
    hip = "--device" in options and options[options.index("--device")+1] == "hip"
    out.mkdir()
    before = checkpoint(state)
    result = dict(before=before, options=options, cpu_capacity=WorkerResources.cpu_capacity(),
                  initial_files=report.footprint(state), device="hip" if hip else "cpu")
    rows, observed = [], {}
    spy = None
    with (out / "stderr.log").open("w") as log, (out / "progress.jsonl").open("w") as progress, \
            ((out / "samples.jsonl").open("w") if kind == "system" else nullcontext()) as stream:
        cmd, env = command(kind, out, args.seconds, hip, log)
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
                if now - last_live > 1800:
                    raise TimeoutError(f"{kind} stalled in {stage} for 30 min")
                if kind == "rocm" and stage == "measure" and (out / "window.json").exists():
                    stage, stopping = "save", now
                    last_live, next_log = now, 0
                if (stage == "measure" and now-measuring > args.seconds + 120
                        and (kind == "rocm" or (spy and spy.poll() is None))):
                    raise TimeoutError(f"{kind} trace exceeded its requested interval by two minutes")
                if kind == "system" and (now >= next_sample or stage != samples.stage):
                    samples.take(stage, roles, now-last_live)
                    next_sample = now + 1
                if now >= next_log:
                    left = ""
                    if stage == "warmup":
                        left = f", ~{max(0, args.warmup_seconds - (now-live)):.0f}s left plus worker settling"
                    elif stage == "measure":
                        left = f", ~{max(0, args.seconds - (now-measuring)):.0f}s left"
                    note(f"{kind} | {stage}, elapsed {now-start:.0f}s{left}")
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
                    if "coordinator_timing" in row and rows:
                        result["last_live_to_final_phase_ns"] = report.phases(
                            rows[-1]["coordinator_timing"], row["coordinator_timing"], "phase_ns")
                    continue
                last_live = time.monotonic()
                if stage == "recovery":
                    if (row["save_generation"] != before["generation"] or
                            any(row[k] != before[k] for k in ("catalog_revision", "run_id"))):
                        raise ValueError("Recovery did not use the requested head")
                    if kind == "rocm":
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
                    if last_live-live < args.warmup_seconds or not settled or (not args.echo and not training):
                        continue
                    measuring, stage, next_log = last_live, "measure", 0
                    result.update(warmup_s=measuring-live, start_ns=row["monotonic_ns"],
                                  split=[row[k + "_workers"] for k in ("fast", "solver", "check")])
                    if kind == "rocm":
                        os.kill(pid, signal.SIGUSR2)
                    if kind == "python":
                        result["spy_start_ns"] = time.monotonic_ns()
                        spy = start_spy(pid, out, args.seconds, log)
                if stage == "measure":
                    rows.append(row)
                    observed.update(roles)
                    if kind == "rocm":
                        continue  # The target owns its exact gate and stop signal.
                    active = row["discovery_clock"]["active_seconds"] - rows[0]["discovery_clock"]["active_seconds"]
                    if active < args.seconds or (spy and spy.poll() is None):
                        continue
                    stage, stopping, next_log = "save", last_live, 0
                    result["end_ns"] = row["monotonic_ns"]
                    os.kill(pid, signal.SIGINT)
            if proc.wait(timeout=90):
                raise RuntimeError(f"Learner failed. See {kind}/stderr.log")
            if kind == "rocm" and rows:
                check_window(out, args.seconds)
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
    after = checkpoint(state)
    if (after["generation"] <= before["generation"] or after["run_id"] != before["run_id"]
            or after["catalog_revision"] != before["catalog_revision"]):
        raise ValueError("Missing new publication after clean stop")
    result.update(after=after, final_files=report.footprint(state))
    if kind == "rocm":
        if not any((out / "trace").rglob("*_results.db")):
            raise ValueError("Missing ROCm trace")
        if hip:
            result["gpu"] = report.rocm(out / "trace", receipt)
    else:
        result["training"] = report.training(rows)
    if kind == "system":
        result["resources"] = {stage: report.summarize(data) for stage, data in samples.rows.items()}
        if not result["resources"].get("measure", {}).get("cores"):
            raise ValueError("No process CPU measurements in ordinary interval")
    write(out / "result.json", result)
    if kind == "python":
        import profile_roofline

        if spy.returncode:
            raise RuntimeError("py-spy failed. See python/stderr.log")
        result["python"] = report.stacks(out / "stacks.json", observed)
        write(out / "result.json", result)
        note("Measuring bandwidth, GEMM and the observed projection shapes")
        result["roofline"] = profile_roofline.calibrate(out, hip)
        write(out / "result.json", result)
        if args.pmc:
            profile_roofline.counters(out, args.pmc, result["roofline"]["projections"])
            write(out / "result.json", result)
    note(f"{kind} finished, verified disposable G{after['generation']}")
def source_files(state):
    if any((state / name).is_symlink() for name in ("writer.lock", "launch.json", "history", "switch.pending")) \
            or (state / "switch.pending").exists():
        raise ValueError("Redirected or incomplete state")
    config = state / "launch.json"
    if config.exists():
        selection = json.loads(config.read_text())
        if (selection["state"] != str(state) or selection["history"] != str(state / "history")
                or selection.get("history_roots") or not (state / "history/lineage.sqlite").is_file()):
            raise ValueError("Invalid managed history or state")
        catalog = Path(selection["catalog"])
    elif (state / "records/switch.json").exists():
        raise ValueError("Missing managed launch selection")
    else:
        catalog = Path(os.getenv("OEIS_CATALOG", Path.home() / "oeis-corpus-001"))
    files = list(state.glob("generation-*.pt"))
    if not files or not (state / "archive.sqlite").is_file():
        raise ValueError("Expected a stopped archive with a completed checkpoint")
    for path in list(files):
        model = state / path.name.replace("generation-", "model-")
        if model.exists():
            files.append(model)
    for db in ("archive.sqlite", "visible-index.sqlite", "history/lineage.sqlite", "history/tested-v2.sqlite"):
        for suffix in ("", "-shm", "-wal", "-journal"):
            path = state / (db + suffix)
            if path.exists() or path.is_symlink():
                files.append(path)
    if any(path.is_symlink() or not path.is_file() for path in files):
        raise ValueError("Archive inputs must be regular files")
    return catalog, files


def learner_options(state, catalog, device, settled=None):
    options = ["--state", str(state), "--catalog", str(catalog), "--device", device, "--log-progress",
               "--archive-transfer", "--cross-target-matching",
               "--proposal-batch-size", os.getenv("OEIS_PROPOSAL_BATCH_SIZE") or "64",
               "--training-batch-size", os.getenv("OEIS_TRAINING_BATCH_SIZE") or "32"]
    if fit := os.getenv("OEIS_SOLVER_FIT_SECONDS"):
        options += ["--solver-fit-seconds", fit]
    # Instrumentation changes pressure during startup. Replay the ordinary
    # split so stack and device attribution describe that worker capacity.
    if settled is not None:
        for lane, count in zip(("fast", "solver", "check"), settled, strict=True):
            options.extend([f"--{lane}-workers", str(count)])
        return options
    pools = {lane: os.getenv(f"OEIS_{lane.upper()}_WORKERS") for lane in ("fast", "solver", "check")}
    fixed = any(pools.values())
    auto = os.getenv("OEIS_AUTO_WORKERS") or ("0" if fixed else "1")
    if auto == "1" and not fixed:
        return [*options, "--auto-workers"]
    if auto != "0":
        raise ValueError("Set OEIS_AUTO_WORKERS to 0 or 1. Automatic and fixed counts conflict")
    for (lane, value), default in zip(pools.items(), ("2", "16", "12")):
        options.extend([f"--{lane}-workers", value or default])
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
    inner = ["--mode", kind, "--seconds", str(getattr(args, kind + "_seconds")),
             "--warmup-seconds", str(args.warmup_seconds), "--render-node", args.render_node]
    if kind == "python":
        spy = find_spy()
        for name in args.pmc:
            inner += ["--pmc", name]
    env = dict(os.environ, OEIS_CODE_REVISION=revision)
    if args.device == "cpu":
        if kind == "python":
            env["PATH"] = f"{spy.parent}:{env['PATH']}"
        return [sys.executable, __file__, *inner, "--output", str(args.output / kind), "--",
                *learner_options(clone, catalog, "cpu", settled)], env
    cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--userns=keep-id", "--group-add=keep-groups",
           "--network=none", "--device", "/dev/kfd", "--device", args.render_node,
           "-e", f"OEIS_CODE_REVISION={revision}", "-e", f"OEIS_IMAGE_DIGEST=sha256:{image}"]

    def mount(path, dest, readonly=True):
        if any(ch in str(path) for ch in ",\r\n"):
            raise ValueError(f"Unsupported mount path {path}")
        cmd.extend(["--mount", f"type=bind,src={path},dst={dest}" + (",readonly" if readonly else "")])

    mount(TOOLS, "/tools")
    mount(catalog, "/catalog")
    mount(clone, "/state", False)
    mount(args.output, "/report", False)
    if kind == "python":
        cmd += ["--cap-add=SYS_PTRACE"]
        if spy.is_relative_to("/nix/store"):
            mount("/nix/store", "/nix/store")
            cmd += ["-e", f"OEIS_PY_SPY={spy}"]
        else:
            mount(spy, "/opt/py-spy")
            cmd += ["-e", "OEIS_PY_SPY=/opt/py-spy"]
    return [*cmd, "--entrypoint", "python3", image, "/tools/profile-hip.py", *inner,
            "--output", f"/report/{kind}", "--", *learner_options("/state", "/catalog", "hip", settled)], env


def prepare(state, files, temp):
    start = time.monotonic()
    with subprocess.Popen(["cp", "--reflink=auto", "--sparse=always", "--parents", "--",
                           *(p.relative_to(state) for p in files), temp], cwd=state) as copying:
        while copying.poll() is None:
            try:
                copying.wait(timeout=30)
            except subprocess.TimeoutExpired:
                size = report.footprint(Path(temp))
                note(f"Copying, elapsed {time.monotonic()-start:.0f}s, free {size['free_bytes']/1024**3:.1f} GiB")
        if copying.returncode:
            raise ValueError("Could not copy the stopped state")
    return time.monotonic() - start


def collect(args):
    state, out = args.state.resolve(strict=True), args.output
    archive = Path(str(out) + ".tar.gz")
    revision = output("git", "-C", TOOLS.parent, "rev-parse", "HEAD")
    kinds = [args.mode] if args.mode != "full" else ["system", "python"] + (["rocm"] if args.device == "hip" else [])
    if archive.exists() or out.exists() or out.is_relative_to(state) or (state / "writer.lock").is_symlink():
        raise ValueError("Use a new output and archive outside the stopped state")
    # Hold a shared lock throughout. Never open the original databases with SQLite.
    with (state / "writer.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Stop training before benchmarking this checkpoint") from exc
        default_catalog, files = source_files(state)
        catalog = (args.catalog or default_catalog).resolve(strict=True)
        if (not catalog.is_dir() or out.is_relative_to(catalog) or state.is_relative_to(catalog)
                or catalog.is_relative_to(state)):
            raise ValueError("Expected disjoint output, state and catalog directories")
        learner_options(state, catalog, args.device)
        image = image_id(revision) if args.device == "hip" else None
        out.mkdir(parents=True, mode=0o700)
        total = sum(path.stat().st_size for path in files)
        summary = dict(revision=revision, image=image, kernel=platform.release(), machine=platform.machine(),
                       clock_ticks=os.sysconf("SC_CLK_TCK"), device=args.device,
                       render_node=args.render_node, input_bytes=total, modes=kinds, results={}, errors={})
        for cmd in (["lscpu"], ["lsblk", "-o", "NAME,TYPE,SIZE,ROTA"]):
            with suppress(OSError, subprocess.SubprocessError):
                (out / (cmd[0] + ".txt")).write_text(output(*cmd))
        identity = None
        try:
            for kind in kinds:
                try:
                    with tempfile.TemporaryDirectory(prefix=".profile-", dir=out.parent) as temp:
                        settled = summary["results"].get("system", {}).get("split")
                        cmd, env = invocation(args, kind, Path(temp), catalog, revision, image, settled)
                        if settled:
                            note(f"{kind} | reusing ordinary fast/solver/check split {'/'.join(map(str, settled))}")
                        note(f"{kind} | preparing {total/1024**3:.2f} GiB disposable state, reflink if supported")
                        elapsed = prepare(state, files, temp)
                        note(f"{kind} | copy complete in {elapsed:.1f}s")
                        with (out / f"{kind}.log").open("w") as log:
                            proc = subprocess.run(cmd, env=env, stderr=log)
                        result = out / kind / "result.json"
                        if result.exists():
                            data = json.loads(result.read_text())
                            identity = identity or data["before"]
                            if data["before"] != identity:
                                raise ValueError("Passes recovered different source checkpoints")
                            summary["results"][kind] = dict(data, prepare_s=elapsed)
                        if proc.returncode or not result.exists():
                            raise ValueError(f"Capture failed (exit {proc.returncode}). Check {kind}.log and {kind}/stderr.log")
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    note(f"{kind} incomplete. {exc}")
                    summary["errors"][kind] = str(exc)
                write(out / "summary.json", summary)
        finally:
            write(out / "summary.json", summary)
            note("Packaging measurements and traces")
            (out / "review.md").write_text(report.review(summary))
            with tarfile.open(archive, "x:gz", compresslevel=3) as tar:
                tar.add(out, arcname=out.name)
            note(f"Review bundle {archive}")
    if summary["errors"]:
        raise SystemExit("Incomplete. Retry failed modes with --mode and a fresh --output")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, required=True, help="new directory for results and a sibling .tar.gz")
    parser.add_argument("--state", type=Path, default=Path(os.getenv("OEIS_RUN", Path.home() / "oeis-state")))
    parser.add_argument("--catalog", type=Path, help="default from launch.json or OEIS_CATALOG")
    parser.add_argument("--device", choices=("hip", "cpu"), default="hip")
    parser.add_argument("--mode", choices=("full", "system", "python", "rocm"))
    parser.add_argument("--warmup-seconds", type=int, help="per pass after recovery, default 300")
    parser.add_argument("--system-seconds", type=int, default=1200)
    parser.add_argument("--python-seconds", type=int, default=60)
    parser.add_argument("--rocm-seconds", type=int, default=10)
    parser.add_argument("--pmc", action="append", default=[], help="optional ROCm counter per projection, repeatable")
    parser.add_argument("--render-node", default=os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128"))
    parser.add_argument("--seconds", type=int, help="in-image trace only, followed by -- and learner options")
    args, options = parser.parse_known_args()
    args.output = args.output.expanduser().resolve()
    if args.warmup_seconds is None:
        args.warmup_seconds = 0 if options else 300
    if args.warmup_seconds < 0 or min(args.system_seconds, args.python_seconds, args.rocm_seconds) <= 0:
        parser.error("warmup must be nonnegative and durations must be positive")
    if args.pmc and (args.device == "cpu" or args.mode in ("system", "rocm") or
                     not all(re.fullmatch("[A-Za-z][A-Za-z0-9_]*", name) for name in args.pmc)):
        parser.error("use a valid --pmc counter name with a HIP Python or full pass")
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
        if args.seconds is not None or (args.device == "cpu" and args.mode == "rocm"):
            parser.error("use --system-seconds, --python-seconds or --rocm-seconds and select a compatible device")
        args.mode = args.mode or "full"
        collect(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
