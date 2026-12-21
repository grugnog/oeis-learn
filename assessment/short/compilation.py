"""Fresh Wasmtime calls and process-local compilation in an isolated CPU interpreter.

Only this module's single-threaded subprocess forks. Workers inherit trusted
in-memory modules, never serialized machine code or live device state.
"""

import hashlib
import json
import os
import resource
import subprocess
import sys
from collections import Counter
from contextlib import ExitStack, contextmanager
from itertools import zip_longest
from multiprocessing import get_context
from pathlib import Path
from time import monotonic_ns, process_time_ns

from oeis_learn import _native

MODES = ("reference", "resolved", "pooled", "guest", "modules")


def _requests(cases):
    # Admission and cross-admission carry complete, fitted executables.
    # Keep every occurrence in capture order, including repeated bindings.
    rows, modules = [], {}
    for stage, job, *_ in cases["jobs"]:
        if stage not in ("admit", "cross_admit"):
            continue
        fit, prompt = job["fit"], job["prompt"]
        if prompt["revision"] != cases["revision"]:
            raise ValueError("wrong admission revision")
        args = fit["structure"], fit["assignment"]
        ground = _native.validate_assignment(*args, fit["ground"])
        # execute() lowers with the installed guest and default rules. Never
        # silently change an old admission's fuel or its literal bindings.
        expected = json.loads(_native.frozen_package(*args))
        if expected != job["executable"]:
            raise ValueError("incompatible admission executable")
        indices = [index for index, _ in prompt["terms"]]
        if not indices or [str(x) for x in sorted(set(map(int, indices)))] != indices:
            raise ValueError("invalid admission indices")
        modules.setdefault(bytes(expected["wasm"]), ground)
        rows.append((ground, indices))
    if not rows:
        raise ValueError("missing admission requests")
    return rows, list(modules.values())


def _clock():
    return monotonic_ns(), process_time_ns()


def _elapsed(start, children=0):
    wall, cpu = _clock()
    return {"wall_ns": wall - start[0], "cpu_ns": cpu - start[1] + children}


def _worker(pipe, host, rows):
    host.close()  # Permit EOF if the launcher exits during the barrier.
    pipe.send(process_time_ns())
    for _ in range(2):
        pipe.recv_bytes()
        start = process_time_ns()
        digests, outcomes = [], Counter()
        for ground, indices in rows:
            reply = _native.execute(ground, indices)
            data = json.loads(reply)
            if [item["index"] for item in data] != indices:
                raise ValueError("execution indices differ")
            outcomes.update(item["outcome"] for item in data)
            digests.append(hashlib.sha256(reply.encode()).digest())
        if outcomes["worker_failure"]:
            raise ValueError("guest execution failed")
        pipe.send((process_time_ns() - start, digests, dict(outcomes)))


def _single_thread():
    if "torch" in sys.modules or len(os.listdir("/proc/self/task")) != 1:
        raise RuntimeError("sharing requires a single-threaded CPU launcher")


@contextmanager
def _child(rows):
    ctx = get_context("fork")
    with ExitStack() as stack:
        host, guest = ctx.Pipe()
        stack.enter_context(host)
        stack.enter_context(guest)
        process = ctx.Process(target=_worker, args=(guest, host, rows))
        _single_thread()
        process.start()
        guest.close()
        try:
            yield host
            process.join()
            if process.exitcode:
                raise RuntimeError(f"compilation child exited {process.exitcode}")
        finally:
            if process.is_alive():
                process.terminate()
                process.join()
            process.close()


def _pass(pipes):
    start = _clock()
    for pipe in pipes:
        pipe.send_bytes(b"go")
    results = [pipe.recv() for pipe in pipes]
    elapsed = _elapsed(start, sum(r[0] for r in results))
    signature = hashlib.sha256()
    outcomes = Counter()
    # Restore capture order before hashing the per-request replies.
    for group in zip_longest(*(r[1] for r in results), fillvalue=b""):
        signature.update(b"".join(group))
    for _, _, counts in results:
        outcomes.update(counts)
    return elapsed, signature.hexdigest(), dict(outcomes)


def _measure(mode, rows, modules, workers):
    start = _clock()
    if mode != "reference":
        _native.configure_indexed(32, True, mode == "pooled")
    preload = _clock()
    if mode in ("guest", "modules"):
        # An empty batch opens the guest. An empty index list compiles a
        # candidate without creating a Store or computing any answers.
        _native.visible_batch([])
        if mode == "modules":
            for ground in modules:
                _native.execute(ground, [])
    preload = _elapsed(preload)
    with ExitStack() as stack:
        pipes = [stack.enter_context(_child(rows[i::workers])) for i in range(workers)]
        setup = _elapsed(start, sum(p.recv() for p in pipes))
        cold, signature, outcomes = _pass(pipes)
        warm, again, counts = _pass(pipes)
        if again != signature or counts != outcomes:
            raise ValueError("cold and warm outcomes differ")
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    total = _elapsed(start, int((usage.ru_utime + usage.ru_stime) * 1e9))
    return {
        "preload": preload,
        "setup": setup,
        "cold": cold,
        "warm": warm,
        "total": total,
        "signature": signature,
        "outcomes": outcomes,
    }


def _arm(mode, rows, modules, workers):
    # Always exec a fresh interpreter, even for the independent control.
    # The invoking process may already hold HIP contexts and helper threads.
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve())],
        input=json.dumps([mode, rows, modules, workers]),
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def run(cases, workers, *, repeats=3):
    """Stripe true operands across workers. Clocks include response validation.

    Setup includes preload and worker readiness. Total includes worker exit.
    Each arm excludes the common CPU interpreter launch, input decoding and
    validation. The resolved and pooled arms use the indexed policy's import
    resolution. Fresh calls deliberately bypass indexed answer memoization.
    """
    if not isinstance(cases, dict):
        cases = json.loads(Path(cases).read_bytes())
    rows, modules = _requests(cases)
    if type(workers) is not int or not 1 <= workers <= len(rows):
        raise ValueError("expected one or more requests per worker")
    if type(repeats) is not int or repeats < 1:
        raise ValueError("expected positive repeats")
    # Match the runtime's 128-module LRU. Preload only the first distinct
    # modules that can be resident at launch, charging the full setup cost.
    preload = modules[:128]
    timings, expected = [], None
    for rep in range(repeats):
        for mode in MODES if rep % 2 == 0 else reversed(MODES):
            row = _arm(mode, rows, preload, workers)
            answer = row.pop("signature"), row.pop("outcomes")
            if expected is None:
                expected = answer
            elif answer != expected:
                raise ValueError("compilation outcomes differ")
            timings.append(dict(repeat=rep, mode=mode, **row))
    return {
        "workers": workers,
        "requests": len(rows),
        "positions": sum(len(ix) for _, ix in rows),
        "modules": len(modules),
        "preloaded": len(preload),
        "matched": True,
        "signature": expected[0],
        "outcomes": expected[1],
        "rows": timings,
        "guest": hashlib.sha256(_native.guest_bytes()).hexdigest(),
        "policy": "fresh calls, no indexed answer reuse",
    }


if __name__ == "__main__":
    print(json.dumps(_measure(*json.load(sys.stdin))))
