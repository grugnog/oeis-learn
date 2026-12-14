"""Stop a real native solver call or code publication in an isolated worker."""

import ctypes
import json
import os
import signal
import subprocess
import time
from unittest.mock import patch

from oeis_learn import _native
from oeis_learn.workers import Workers

SHIM = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <sys/mman.h>
#include <unistd.h>
#include <fcntl.h>
#include <stdlib.h>
static int armed;
void arm_worker_test(int kind) { armed = kind; }
static void stop_once(int kind) {
    if (armed != kind) return;
    armed = 0;
    int fd = open(getenv("OEIS_TEST_READY"), O_WRONLY|O_CREAT, 0600);
    if (fd >= 0) close(fd);
    raise(SIGSTOP);
}
int Z3_solver_check(void *ctx, void *solver) {
    static int (*real)(void *,void *);
    if (!real) real = dlsym(RTLD_NEXT,"Z3_solver_check");
    stop_once(2);
    if (!real) {
        void *lib = dlopen("libz3.so.5.4", RTLD_NOW);
        real = dlsym(lib,"Z3_solver_check");
    }
    return real(ctx,solver);
}
"""


def handle(reader, stage, items):
    for job in items:
        if job["block"]:
            if stage == "solver":
                ctypes.CDLL(None).arm_worker_test(2)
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
    from oeis_learn.workers import fit_inputs, native_stage

    job, = jobs
    stop_at = job.get("stop_at")

    def stop():
        Path(os.environ["OEIS_TEST_READY"]).touch()
        signal.raise_signal(signal.SIGSTOP)

    if stop_at == "before_query":
        stop()
    elif stop_at == "check":
        ctypes.CDLL(None).arm_worker_test(2)
    elif stop_at == "extraction":
        # Use the native boundary after the actual SAT check. The fixture keeps
        # this observation local, so the relay still has only the coarse stage.
        def report(phase, _):
            if phase == "result_extraction":
                stop()

        (source, pairs), = fit_inputs(jobs)
        answer, _ = json.loads(_native.observed_fit(source, pairs, report))
        return [answer]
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


def partial_solver_worker(pipe, catalog, handler):
    from oeis_learn.workers import SolverConnection, worker

    if not isinstance(pipe, SolverConnection):
        return worker(pipe, catalog, handler)
    try:
        while message := pipe.recv():
            _, (job,) = message
            cursor = job["cursor"]
            pipe.send(("started", cursor, time.monotonic_ns()))
            if job.get("block"):
                pipe.socket.sendall(pipe.length.pack(100) + b"partial")
                signal.raise_signal(signal.SIGSTOP)
            pipe.send(("done", [cursor], None))
    except (EOFError, OSError):
        pass
    finally:
        pipe.close()


def build_shim(tmp_path):
    shim = tmp_path / "instrument.so"
    if not shim.exists():
        subprocess.run(
            ["cc", "-x", "c", "-shared", "-fPIC", "-o", str(shim), "-", "-ldl"],
            input=SHIM,
            text=True,
            check=True,
        )
    return shim


def exercise_blocked(tmp_path, lane):
    shim = build_shim(tmp_path)
    ready = tmp_path / (lane + ".ready")
    binary = compile_gate()
    with patch.dict(
        os.environ,
        LD_PRELOAD=str(shim),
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

def blocked_recovery(reader, stage, items):
    # Park inside actual Wasmtime code publication on the migration worker.
    from pathlib import Path

    Path(os.environ["OEIS_TEST_RECOVERY_PID"]).write_text(str(os.getpid()))
    ctypes.CDLL(os.environ["OEIS_TEST_COMPILER"]).blocked_candidate()
    raise AssertionError("blocked compiler returned")


def blocked_witness(reader, stage, items):
    if stage == "stateful":
        ctypes.CDLL(os.environ["OEIS_TEST_COMPILER"]).blocked_candidate()
        raise AssertionError("blocked witness compiler returned")
    from oeis_learn.workers import native_stage

    return native_stage(reader, stage, items)


def pause_second_fit(pipe, catalog, handler):
    """Stop after the second started notification on the selected fitting lane."""
    from pathlib import Path
    from oeis_learn.workers import worker

    fit_batch = _native.fit_batch
    solver_calls = 0
    def pause():
        Path(os.environ["OEIS_TEST_READY"]).touch()
        signal.raise_signal(signal.SIGSTOP)

    def fit(inputs, solver, progress=None):
        nonlocal solver_calls
        if solver:
            solver_calls += 1
            if solver_calls == 2 and os.environ["OEIS_TEST_LANE"] == "solver":
                pause()
        if progress is None:
            return fit_batch(inputs, solver)
        def report(i, answer):
            progress(i, answer)
            if i == 1 and answer is None and os.environ["OEIS_TEST_LANE"] == "fast":
                pause()
        return fit_batch(inputs, solver, report)

    with patch.object(_native, "fit_batch", fit):
        worker(pipe, catalog, handler)

def stalled_transport(pipe, catalog, handler):
    try:
        while True:
            stage, jobs, *_ = pipe.recv()
            for job in jobs:
                if job.get("stall") == "before":
                    signal.raise_signal(signal.SIGSTOP)
                pipe.send(("started", job["cursor"], time.monotonic_ns() if stage == "solver" else None))
                if job.get("stall") == "partial":
                    pipe.socket.sendall(pipe.length.pack(100) + b"truncated")
                    signal.raise_signal(signal.SIGSTOP)
                pipe.send(("done", [job["cursor"]], None))
    except (OSError, EOFError):
        pass
