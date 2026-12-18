#!/usr/bin/env python3
"""Profile one bounded window of a real run inside the ROCm image."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new directory for the trace")
    parser.add_argument("--seconds", type=int, default=10)
    args, options = parser.parse_known_args()
    if args.seconds <= 0 or options[:1] != ["--"]:
        parser.error("supply positive seconds and pass oeis-learn run options after --")
    directory = args.output.resolve()
    directory.mkdir()
    env = dict(os.environ, OEIS_PHASE_TIMING="1", OEIS_TIMING_MARKERS="1", ROCPROF_TMPDIR=str(directory))
    command = ["rocprofv3", "--disable-signal-handlers", "--selected-regions", "--hip-trace",
               "--kernel-trace", "--memory-copy-trace", "--marker-trace", "--output-format", "rocpd",
               "--output-directory", str(directory), "--", sys.executable, "-u", "-c", ROCM_RUNNER,
               str(directory), str(args.seconds), "run", *options[1:]]
    started = False
    with subprocess.Popen(command, stdout=subprocess.PIPE, env=env, text=True) as process:
        for line in process.stdout:
            print(line, end="", flush=True)
            if started:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and "queued_by_stage" in row:
                os.kill(int((directory / "target.pid").read_text()), signal.SIGUSR2)
                started = True
        if status := process.wait():
            raise SystemExit(status)
    if not started or not any(directory.rglob("*_results.db")):
        raise SystemExit("Missing live training interval or ROCm trace")
    check_window(directory, args.seconds)


if __name__ == "__main__":
    main()
