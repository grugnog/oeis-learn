"""Worker fixtures for queue, deadline and process isolation tests."""

import ctypes
import json
import os
import signal
import subprocess
import time
from unittest.mock import patch

from oeis_learn import _native
from oeis_learn.workers import Workers

# Only the deliberately stalled solver invokes this symbol. Intercepting both
# would require forwarding the check through the exact Z3 loaded by the wheel.
SHIM = r"""
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>

#ifdef EXTRACTION
void *Z3_solver_get_model(void *ctx, void *solver)
#else
int Z3_solver_check(void *ctx, void *solver)
#endif
{
    int fd = open(getenv("OEIS_TEST_READY"), O_WRONLY|O_CREAT, 0600);
    if (fd < 0) abort();
    close(fd);
    raise(SIGSTOP);
    abort();  // The test expects the supervisor to kill this worker.
}
"""


def run_jobs(pool, timeout=20):
    """Collect replies until the pool drains, including retries after replacement."""
    deadline = time.monotonic() + timeout
    rows = []
    while pool.depth() and time.monotonic() < deadline:
        rows.extend(pool.poll(0.1))
    assert not pool.depth(), pool.activity()
    return rows


def handle(reader, stage, items):
    for job in items:
        if job["block"]:
            if stage == "solver":
                _native.fit_batch(
                    [
                        (
                            "(program (return (mul (param.get p0) (param.get p0))))",
                            [("0", "81")],
                        )
                    ],
                    True,
                )
            else:
                ctypes.CDLL(os.environ["OEIS_TEST_COMPILER"]).blocked_candidate()
    return [x["cursor"] for x in items]


def compile_gate():
    if binary := os.environ.get("OEIS_TEST_COMPILER"):
        return binary
    build = subprocess.run(
        [
            "cargo",
            "build",
            "--locked",
            "-p",
            "oeis-core",
            "--example",
            "native_compile_gate",
            "--message-format=json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    artifacts = [json.loads(line) for line in build.stdout.splitlines()]
    return next(
        a["filenames"][0]
        for a in artifacts
        if a.get("target", {}).get("name") == "native_compile_gate"
    )


def solver_stall(reader, stage, jobs):
    from pathlib import Path
    from oeis_learn.workers import native_stage

    job, = jobs
    if job.get("stop_at") == "before_query":
        Path(os.environ["OEIS_TEST_READY"]).touch()
        signal.raise_signal(signal.SIGSTOP)
    return native_stage(reader, stage, jobs)


def solver_empty_error_worker(pipe, catalog, handler):
    from oeis_learn.workers import worker

    fit_batch = _native.fit_batch

    def fit(inputs, solver, *args):
        if solver and inputs[0][1] == [["0", "9"]]:
            raise MemoryError()
        return fit_batch(inputs, solver, *args)

    with patch.object(_native, "fit_batch", fit):
        worker(pipe, catalog, handler)


def build_shim(tmp_path, stop_at):
    flags = {"check": [], "extraction": ["-DEXTRACTION"]}[stop_at]
    shim = tmp_path / f"{stop_at}.so"
    subprocess.run(
        ["cc", "-x", "c", "-shared", "-fPIC", *flags, "-o", str(shim), "-"],
        input=SHIM,
        text=True,
        check=True,
    )
    return shim


def exercise_blocked(tmp_path, lane):
    ready = tmp_path / (lane + ".ready")
    preload = dict(LD_PRELOAD=str(build_shim(tmp_path, "check"))) if lane == "solver" else {}
    binary = compile_gate()
    with patch.dict(
        os.environ,
        **preload,
        OEIS_TEST_READY=str(ready),
        OEIS_TEST_COMPILER=binary,
    ):
        pool = Workers(None, handler=handle)
        try:
            for i in range(5):
                pool.submit(lane, dict(cursor=i, block=(i == 0)))
            done = []
            deadline = time.monotonic() + 45
            while not (ready.exists() and done) and time.monotonic() < deadline:
                done.extend(pool.poll(0.05))
            assert ready.exists() and done, (lane, done)
            pid = next(w["pid"] for w in pool.activity() if w["cursor"] == 0)
            os.kill(pid, signal.SIGKILL)
            while pool.depth() and time.monotonic() < deadline:
                done.extend(pool.poll(0.05))
            assert [(j["cursor"], error) for _, j, _, error in done if error] == [
                (0, "worker_failure")
            ]
            assert sorted(j["cursor"] for _, j, _, error in done if not error) == [1, 2, 3, 4]
            assert all(slot.process.pid != pid for slot in pool.slots)
            pool.submit(lane, dict(cursor=5, block=False))
            while pool.depth() and time.monotonic() < deadline:
                done.extend(pool.poll(0.05))
            assert done[-1][1]["cursor"] == 5
            if lane in ("admit", "cross_admit"):
                assert all(result[2] is None for result in done)
        finally:
            pool.close()


def blocked_witness(reader, stage, items):
    if stage == "stateful":
        ctypes.CDLL(os.environ["OEIS_TEST_COMPILER"]).blocked_candidate()
        raise AssertionError("blocked witness compiler returned")
    from oeis_learn.workers import native_stage

    return native_stage(reader, stage, items)


def stalled_transport(pipe, catalog, handler):
    from oeis_learn.native_workers import HEADER

    try:
        while True:
            _, jobs, _ = pipe.recv()
            for job in jobs:
                if job.get("stall") == "before":
                    signal.raise_signal(signal.SIGSTOP)
                pipe.send(("started", job["cursor"], time.monotonic_ns()))
                if job.get("stall") == "partial":
                    frame = HEADER.pack(1, 2, pipe.identity, time.monotonic_ns(), 100)
                    pipe.socket.sendall(frame + b"truncated")
                    signal.raise_signal(signal.SIGSTOP)
                pipe.send(("done", [job["cursor"]], time.monotonic_ns()))
    except (OSError, EOFError):
        pass
