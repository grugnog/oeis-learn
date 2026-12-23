"""One fresh process per cell. Detailed profiling stays out of application timing."""

import json
import os
from importlib.metadata import version
from pathlib import Path
from threading import Event, Thread
from time import monotonic_ns

from scripts.profile_report import capacity, summarize

from ..sampler_files import file_digest, write_json
from ..trial_records import CONTROL, digest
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
    if "coordinates" in result:
        from .latency import pressure

        result["pressure"] = pressure(result, window)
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


def measure(task, state, catalog, device="cuda"):
    from .application import reopen, run

    arm = task["arm"]
    if arm["kind"] != "application":
        raise ValueError("unknown application")
    if "reopen" in task:
        result = reopen(state, catalog, arm, task["reopen"], device=device)
    else:
        if "startup_pages" in task:
            arm = dict(arm, warmup=task["startup_pages"])
        result = run(state, catalog, arm, device=device)
        if result["opening"] != task["opening"]:
            raise ValueError("different application opening")
    if arm.get("matched") or arm.get("latency"):
        from oeis_learn import _native

        result["build"] = _native.build_revision()
    return result


def check_wheel(revision, *, control):
    """Run the same check in an empty image probe and in every learner guest."""
    from oeis_learn import _native

    if control and revision != CONTROL:
        raise ValueError(f"expected reference revision {CONTROL}, got {revision}")
    features = ("trial_fit", "configure_indexed", "ParentPool", "LoopPool", "shared_work")
    expected = {
        "build_revision": revision,
        **{name: not control for name in features},
        "solver_work_limit": 1_000_000,
    }
    actual = {
        "build_revision": _native.build_revision(),
        **{name: hasattr(_native, name) for name in features},
        "solver_work_limit": _native.solver_work_limit(),
    }
    if actual != expected:
        raise ValueError(f"unexpected installed study wheel, expected {expected}, got {actual}")


def platform(torch, expected=None):
    actual = dict(
        hip=torch.version.hip,
        torch=str(torch.__version__),
        gpu=torch.cuda.get_device_properties(0).gcnArchName,
        cores=os.cpu_count(),
    )
    if expected is not None and actual != expected:
        raise ValueError(f"different platform, expected {expected}, got {actual}")
    return actual


def main():
    task = json.loads(Path("task.json").read_bytes())
    control = task["arm"].get("variant") == "R"
    check_wheel(task["revision"], control=control)
    kind = task["arm"]["kind"]
    state = Path("/clone")
    path = Path("/cases.json")
    if task["cases"] and file_digest(path) != task["cases"]:
        raise ValueError("private capture changed")
    if kind in ("archive", "requests"):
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
        current = platform(torch, task.get("expected_platform"))
        result = observe(device, lambda: measure(task, state, Path("/catalog")))
        result["platform"] = current
    write_json(Path("measurement.json"), dict(task=digest(task), metrics=result))
