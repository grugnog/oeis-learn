"""One fresh process per cell. Detailed profiling stays out of application timing."""

import json
import os
from contextlib import contextmanager
from hashlib import sha256
from importlib.metadata import version
from multiprocessing import get_context
from pathlib import Path
from threading import Event, Thread
from time import monotonic_ns

from scripts.profile_report import capacity, distribution, summarize

from ..sampler_files import file_digest, write_json
from ..trial_records import digest
from ..trial_replay import opening
from ..trial_workstation import milestone


def solver_cpu():
    """Keep sequential fits on the same logical CPU in this disposable guest."""
    try:
        allowed = sorted(os.sched_getaffinity(0))
        # Use a stable member of the allowed set. Spawned workers inherit it.
        cpu = allowed[len(allowed) // 2]
        os.sched_setaffinity(0, {cpu})
    except (AttributeError, OSError) as exc:
        milestone(f"solver CPU affinity unavailable ({type(exc).__name__}), continuing unpinned")
        return None
    milestone(f"solver replay on logical CPU {cpu}")
    return cpu


def qualify(task, path, catalog, directory):
    from ..solver import qualification
    from .report import ENGINES

    engines = {name: version(name) for name in ENGINES}
    if engines != ENGINES:
        raise ValueError("unexpected comparison engines")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != task["cases"]:
        raise ValueError("private qualification capture changed")
    data = json.loads(raw)
    if data["opening"] != task["opening"]:
        raise ValueError("incompatible qualification opening")
    # Keep the case file, worker receipts and full audit evidence local.
    return dict(
        signature=task["cases"],
        opening=task["opening"],
        engines=engines,
        result=qualification.run(data, catalog, directory),
    )


def solver(state, arm, count, directory, cases=None):
    from ..solver import replay
    from ..solver.cases import archive_cases, capture_cases

    if arm == "archive":
        milestone(f"checking up to {count} saved visible bindings")
        selected, population = archive_cases(state, count)
    else:
        selected, population = capture_cases(cases, count)
    milestone(f"{arm} | {len(selected)} parameterized problems")
    return dict(
        population=population,
        engines=dict(z3=version("z3-solver"), cvc5=version("cvc5")),
        result=replay.run(selected, directory) if selected else None,
    )


def _pressure(pipe, state, path, device):
    """Run actual fixed model work in an independent process. Never fork HIP."""
    import torch

    from ..trial_device import Work, block

    with pipe:
        work = Work(state, path, torch.device(device))

        def cycle():
            return [block(work, mode, 1)[0] for mode in ("full", "update")]

        cycle()
        control = [cycle() for _ in range(3)]
        pipe.send("ready")
        observations = []
        while not pipe.poll() or not observations:
            observations.append(cycle())
            if len(observations) % 32 == 0:
                work.reset()
        pipe.recv()

        def stats(pairs):
            return {
                k: distribution(v)
                for k, v in zip(("sample_ns", "update_ns"), zip(*pairs, strict=True), strict=True)
            }

        pipe.send(
            dict(
                before=stats(control),
                during=stats(observations),
                after=stats([cycle() for _ in range(3)]),
            )
        )


@contextmanager
def pressure(state, path, device, enabled):
    result = {}
    if not enabled:
        yield result
        return
    context = get_context("spawn")
    owner, child = context.Pipe()
    process = context.Process(target=_pressure, args=(child, state, path, device))
    milestone("warming the background sampler and optimizer")
    process.start()
    child.close()
    try:
        if owner.recv() != "ready":
            raise ValueError("device load failed to start")
        yield result
        owner.send("stop")
        result.update(owner.recv())
        process.join()
        if process.exitcode:
            raise ValueError("device load failed")
    finally:
        owner.close()
        if process.is_alive():
            process.terminate()
        process.join()
        process.close()


def panel(kind, cases, state, catalog, workers):
    if kind == "allocation":
        from . import allocation

        return allocation.run(cases, state, catalog)
    if kind == "compilation":
        from . import compilation

        return compilation.run(cases, workers)
    if kind == "cache":
        from . import cache

        return cache.run(cases, state, workers, catalog=catalog)
    if kind == "admission":
        from . import admission

        return admission.run(cases, workers, catalog=catalog)
    raise ValueError("unknown component")


def observe(device, execute):
    stop = Event()
    samples = []

    def record():
        while not stop.is_set():
            samples.append((monotonic_ns(), capacity(device)))
            stop.wait(1)

    monitor = Thread(target=record, daemon=True)
    monitor.start()
    try:
        start = monotonic_ns()
        result = execute()
        end = monotonic_ns()
    finally:
        stop.set()
        monitor.join()
    window = [
        (stamp, v)
        for stamp, v in samples
        if result.get("start_ns", start) <= stamp <= result.get("end_ns", end)
    ]
    # Cumulative cgroup readings need a difference. A mean of the raw
    # counters would depend on time spent restoring a private snapshot.
    usage = {}
    if len(window) >= 2:
        (start_ns, left), (end_ns, right) = window[0], window[-1]
        for k in left.keys() & right.keys():
            if k.startswith("cgroup_") and k.endswith(("_usec", "_us")) and right[k] >= left[k]:
                usage[k] = right[k] - left[k]
        usage["span_ns"] = end_ns - start_ns
        if "cgroup_usage_usec" in usage:
            usage["cores"] = 1000 * usage["cgroup_usage_usec"] / usage["span_ns"]
    return dict(
        result, telemetry=summarize(v for _, v in window), sensor_samples=len(window), cgroup=usage
    )


def measure(task, state, catalog, path, device="cuda"):
    from ..trial_device import decode
    from ..trial_replay import capture

    arm = task["arm"]
    kind = arm["kind"]
    if kind == "application":
        from .application import run

        result = run(state, catalog, arm, device=device)
        if result["opening"] != task["opening"]:
            raise ValueError("different application opening")
        return result
    proof = opening(state)
    if digest(proof) != task["opening"]:
        raise ValueError("different snapshot")
    if kind == "capture":
        plan = dict(
            split=[2, 12, 12],
            seed=731,
            limit=30,
            capture_pages=256,
            positions=[22000, 155000],
            waves=[48, 128] * 5,
            warm_jobs=64,
            audit_count=160,
        )
        row = capture(
            catalog, state, "hip" if device == "cuda" else "cpu", path, plan, verified=proof
        )
        # Identity lists and request bodies are private. Only export coverage.
        row["metrics"].pop("identities")
        return row
    jobs = json.loads(path.read_bytes(), object_hook=decode)
    if jobs["opening"] != task["opening"] or jobs["revision"] != proof["catalog"]:
        raise ValueError("component requests do not match the snapshot")
    with pressure(state, path, device, arm["pressure"]) as load:
        milestone(f"measuring {kind} | background load {arm['pressure']}")
        result = panel(kind, jobs, state, catalog, 12)
    return dict(result, device_load=load)


def main():
    from oeis_learn import _native

    task = json.loads(Path("task.json").read_bytes())
    if (
        _native.build_revision() != task["revision"]
        or not hasattr(_native, "trial_fit")
        or not hasattr(_native, "configure_indexed")
        or _native.solver_work_limit() != 1_000_000
    ):
        raise ValueError("unexpected installed study wheel")
    kind = task["arm"]["kind"]
    state = Path("/clone")
    path = Path("cases.json").absolute() if kind == "capture" else Path("/cases.json")
    if kind != "qualification" and task["cases"] and file_digest(path) != task["cases"]:
        raise ValueError("private capture changed")
    if kind == "qualification":
        cpu = solver_cpu()
        result = qualify(task, path, Path("/catalog"), Path("/replay"))
        result["solver_cpu"] = cpu
    elif kind in ("archive", "requests"):
        data = json.loads(path.read_bytes()) if kind == "requests" else None
        if data is not None and data["opening"] != task["opening"]:
            raise ValueError("use requests from the same stopped publication")
        cpu = solver_cpu()
        result = solver(state, kind, task["templates"], Path("/replay"), data)
        result["solver_cpu"] = cpu
    else:
        import torch

        if (
            not torch.version.hip
            or torch.cuda.device_count() != 1
            or not torch.cuda.is_available()
            or torch.get_num_threads() != 1
        ):
            raise ValueError("expected one HIP device and one numerical thread")
        device = Path("/sys/class/drm") / task["render"] / "device"
        result = observe(device, lambda: measure(task, state, Path("/catalog"), path))
        props = torch.cuda.get_device_properties(0)
        result["platform"] = dict(
            hip=torch.version.hip,
            torch=str(torch.__version__),
            gpu=props.gcnArchName,
            cores=os.cpu_count(),
        )
    write_json(Path("measurement.json"), dict(task=digest(task), metrics=result))
