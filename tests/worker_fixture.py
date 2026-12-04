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
void *Z3_solver_get_model(void *ctx, void *solver) {
    void *(*real)(void *,void *) = dlsym(RTLD_NEXT,"Z3_solver_get_model");
    stop_once(3);
    if (!real) real = dlsym(dlopen("libz3.so.5.4", RTLD_NOW),"Z3_solver_get_model");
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
    from oeis_learn.workers import native_stage

    job, = jobs
    stop_at = job.get("stop_at")
    if stop_at == "before_query":
        from pathlib import Path

        Path(os.environ["OEIS_TEST_READY"]).touch()
        signal.raise_signal(signal.SIGSTOP)
    elif stop_at:
        ctypes.CDLL(None).arm_worker_test({"check": 2, "extraction": 3}[stop_at])
    return native_stage(reader, stage, jobs)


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
