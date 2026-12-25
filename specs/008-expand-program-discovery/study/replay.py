"""Local paired studies. One private directory per frozen comparison.

Pass explicit panel, code, features, guest, model, catalog and split receipts
(None for an inapplicable input). execute(unit, arm) owns fresh state and must
join its workers before returning. Only that call is inside the reported clock.
Use setup(unit, arm) for isolated warmup outside that interval.
Inspect eligible arms on timing_pairs for timing decisions. A clean result
never implies adoption. Repeating run resumes from immutable pair receipts.
"""
import fcntl
import json
import os
import platform
import resource
import signal
import sqlite3
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from importlib import metadata
from pathlib import Path

from oeis_learn.discovery_windows import window
from oeis_learn.timing import RecoveryTimer, WorkerResources

sys.path.append(str(Path(__file__).resolve().parents[3]))
from scripts import profile_capture as capture, profile_report as report

LOCK = Path(f"/tmp/oeis-study-{os.getuid()}.lock")


@dataclass(frozen=True)
class Unit:
    name: str
    seed: int
    order: tuple[str, ...]


@dataclass
class Result:
    work: dict
    outcomes: dict
    expected: dict | None = None  # Independent answers for checked outcome fields.
    mismatch: str | None = None  # Or provide an independent checker's reason.
    missing: dict = field(default_factory=dict)
    interval: tuple[dict, dict] | None = None
    memory_bytes: int | None = None  # Traffic, never inferred from RSS or disk I/O.


@contextmanager
def exclusive():
    """Coordinate all study roots and defer a clean stop to the pair boundary."""
    with os.fdopen(os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stop = []
        previous = {s: signal.signal(s, lambda sig, _: stop.append(signal.Signals(sig).name))
                    for s in (signal.SIGINT, signal.SIGTERM)}
        try:
            yield stop
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


def resources():
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(process_s=time.process_time(), children_s=children.ru_utime + children.ru_stime,
                peak_process_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)


def snapshot():
    counters = report.capacity(None)
    try:
        _, _, counters["threads"], proc = report.process(os.getpid())
        counters.update(proc)
    except (OSError, ValueError, IndexError):
        pass
    return counters


def measure(action):
    # Sample the broader CPU envelope for contention. Exclude telemetry calls
    # themselves from the clocks reported for the workload.
    outer = resources()
    a = snapshot()
    before = resources()
    start_ns = time.time_ns()
    timer = RecoveryTimer()
    value = action()
    timer.finish("elapsed_s")
    end_ns = time.time_ns()
    after = resources()
    b = snapshot()
    end = resources()
    cost = dict(timer.seconds(), start_ns=start_ns, end_ns=end_ns,
                process_s=after["process_s"] - before["process_s"],
                children_s=after["children_s"] - before["children_s"],
                peak_process_rss_bytes=after["peak_process_rss_bytes"])
    for key in ("cgroup_usage_usec", "cgroup_throttled_usec", "cgroup_nr_throttled",
                "cgroup_cpu_some_us", "main_runnable_s", "major_faults", "minor_faults",
                "read_bytes", "write_bytes"):
        if key in a and key in b and b[key] >= a[key]:
            cost[key] = b[key] - a[key]
    for key in ("threads", "cpu_some_avg10", "memory.current"):
        if key in a and key in b:
            cost[key] = [a[key], b[key]]
    if "cgroup_usage_usec" in cost:
        own = sum(end[k] - outer[k] for k in ("process_s", "children_s"))
        cost["other_cpu_s"] = cost["cgroup_usage_usec"] / 1e6 - own
    cost["contaminated"], cost["warnings"] = isolation(cost)
    return value, cost


def isolation(cost):
    """Retry observed interference. Missing counters leave time unverified."""
    # Allow one accounting tick for sampling skew.
    tick = 1 / os.sysconf("SC_CLK_TCK")
    retry = False
    warnings = []
    if "other_cpu_s" not in cost:
        warnings.append("cgroup CPU accounting unavailable")
    elif cost["other_cpu_s"] < -tick:
        warnings.append("process and cgroup CPU accounting disagree")
    elif cost["other_cpu_s"] > tick:
        retry = True
        warnings.append("other CPU activity during sampling")
    if cost.get("cgroup_nr_throttled") or cost.get("cgroup_throttled_usec"):
        retry = True
        warnings.append("cgroup CPU throttling during sampling")
    elif "cgroup_nr_throttled" not in cost and "cgroup_throttled_usec" not in cost:
        warnings.append("CPU throttling counters unavailable")
    return retry, warnings


def timing_verified(pair):
    """Require observability in the preflight and every arm, including on resume."""
    costs = [pair["preflight"], *(arm["cost"] for arm in pair["observations"])]
    return all(not warnings for _, warnings in map(isolation, costs))


def observe(unit, arm, execute):
    result, cost = measure(lambda: execute(unit, arm))
    missing = dict(result.missing)
    if result.memory_bytes is not None:
        cost["memory_bytes"] = result.memory_bytes
    else:
        missing.setdefault("memory_bytes", "no memory traffic counter")
    for key in ("threads", "cpu_some_avg10", "other_cpu_s", "cgroup_throttled_usec",
                "cgroup_cpu_some_us", "main_runnable_s"):
        if key not in cost:
            missing.setdefault(key, "counter unavailable or reset")
    work = dict(result.work)
    if result.interval is not None:
        work["interval"] = window(*result.interval)
    reason = result.mismatch
    for key, expected in (result.expected or {}).items():
        if key not in result.outcomes or result.outcomes[key] != expected:
            reason = f"oracle disagreement on {key}"
            break
    observation = dict(arm=arm, work=work, outcomes=result.outcomes, expected=result.expected,
                       cost=cost, missing=missing, reason=reason, validity="valid",
                       completeness="partial" if missing else "complete",
                       selection="unsafe" if reason else "inconclusive")
    # An arm can reuse scratch buffers. Freeze its results before the next setup.
    return json.loads(json.dumps(observation, allow_nan=False))


def code_receipts(files=()):
    """Include lazy evaluator imports and distinguish study and product basenames."""
    import oeis_learn

    study = Path(__file__).resolve().parent
    product = Path(oeis_learn.__file__).resolve().parent
    repo = study.parents[2]
    paths = {*product.rglob("*.py"), *study.glob("*.py"), Path(capture.__file__), Path(report.__file__),
             repo / "tests/fixtures/catalog.py", *(Path(f).resolve() for f in files)}
    result = {}
    for path in paths:
        if path.is_relative_to(product):
            key = "oeis_learn/" + path.relative_to(product).as_posix()
        elif path.is_relative_to(repo):
            key = path.relative_to(repo).as_posix()
        else:
            key = str(path)
        result[key] = capture.file_digest(path)
    return result


def eligible_trials(results, pair):
    """Keep all original receipts. A disqualified arm supplies no comparison."""
    unsafe = set(results["unsafe"])
    return [t for t in pair["observations"] if t["arm"] not in unsafe
            and t.get("selection") != "unsafe" and t.get("validity", "valid") == "valid"]


def prepare(root, receipts, settings, units):
    required = {"panel", "code", "features", "guest", "model", "catalog", "split"}
    if required - receipts.keys():
        raise ValueError(f"undeclared inputs {sorted(required - receipts.keys())}")
    env = dict(python=sys.version, platform=platform.platform(), sqlite=sqlite3.sqlite_version,
               packages={k: metadata.version(k) for k in ("torch", "z3-solver")},
               cores=WorkerResources.cpu_capacity(), affinity=sorted(os.sched_getaffinity(0)),
               threads={k: os.getenv(k) for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS",
                                                  "OPENBLAS_NUM_THREADS", "RAYON_NUM_THREADS")})
    plan = {}
    for unit in units:
        key = capture.digest(["study-unit-v1", asdict(unit)])
        if key in plan or not unit.order or len(set(unit.order)) != len(unit.order):
            raise ValueError("duplicate unit or invalid paired order")
        plan[key] = unit
    identity = dict(format="study-v2", receipts=receipts, environment=env,
                    driver=capture.file_digest(Path(__file__)), dependencies=code_receipts(),
                    configuration=settings,
                    units={key: asdict(unit) for key, unit in plan.items()}, order=list(plan))
    manifest = capture.manifest(json.loads(json.dumps(identity, allow_nan=False)))
    path = root / "manifest.json"
    if path.exists():
        prior = json.loads(path.read_bytes())
        if any(prior.get(k) != manifest[k] for k in ("schema", "inputs", "id")):
            raise ValueError("incompatible study receipts, environment or schedule")
    else:
        if root.exists() and any(root.iterdir()):
            raise ValueError("missing study manifest")
        capture.write(path, manifest)
    return manifest, plan


def run(root, receipts, settings, units, execute, *, setup=None, estimate_s=None):
    root = Path(root)
    with exclusive() as stop:
        manifest, plan = prepare(root, receipts, settings, units)
        study = manifest["id"]
        pairs, quarantined, warnings, unsafe = {}, [], set(), set()
        started = time.monotonic()
        last = None

        def accept(key, pair):
            nonlocal last
            if "preflight" in pair:
                warnings.update(pair["preflight"]["warnings"])
            for arm in pair["observations"]:
                warnings.update(arm["cost"]["warnings"])
                if arm["selection"] == "unsafe":
                    unsafe.add(arm["arm"])
            if pair["status"] == "completed":
                last = max(last or 0, pair["end_ns"])
                prior = pairs.get(key)
                if prior is None or (prior["contaminated"] and (
                        not pair["contaminated"] or pair["end_ns"] > prior["end_ns"])):
                    pairs[key] = pair

        for key, unit in plan.items():
            for path in (root / "units" / key).glob("*.json"):
                try:
                    row = json.loads(path.read_bytes())
                    if (capture.digest(row) != path.stem or row["study"] != study
                            or row["unit"] != manifest["inputs"]["units"][key]
                            or (row["status"] == "completed"
                                and tuple(r["arm"] for r in row["observations"]) != unit.order)):
                        raise ValueError("contradictory receipt")
                    accept(key, row)
                except (ValueError, KeyError, TypeError) as exc:
                    quarantined.append([str(path.relative_to(root)), str(exc)])

        def progress(key, status="running", cause=None):
            elapsed = time.monotonic() - started
            if estimate_s is not None and elapsed > estimate_s:
                warnings.add("elapsed estimate exceeded")
            row = dict(study=study, unit=manifest["inputs"]["units"].get(key), status=status,
                       elapsed_s=elapsed, last_completion_ns=last,
                       completed=len(pairs), pending=len(plan) - len(pairs), resources=resources(),
                       warnings=sorted(warnings), quarantined=quarantined, stop_cause=cause)
            print(json.dumps(row), flush=True)
            return row

        todo = [k for k in plan if k not in pairs or pairs[k]["contaminated"]]
        status, cause = "completed", "schedule complete"
        # One additional pass over affected timings, then report persistent
        # noise for the next invocation. Do not spin on a busy host.
        initial = len(todo)
        for pos, key in enumerate(todo):
            if stop:
                break
            unit = plan[key]
            progress(key)
            pair = dict(study=study, unit=manifest["inputs"]["units"][key], observations=[],
                        status="completed", start_ns=time.time_ns(), contaminated=False)
            try:
                _, preflight = measure(lambda: time.sleep(0.05))
                pair.update(preflight=preflight, contaminated=preflight["contaminated"])
                for arm in unit.order:
                    if setup is not None:
                        setup(unit, arm)
                    obs = observe(unit, arm, execute)
                    pair["observations"].append(obs)
                    pair["contaminated"] |= obs["cost"]["contaminated"]
            except KeyboardInterrupt:
                status, cause = "interrupted", "KeyboardInterrupt"
                pair.update(status=status, reason=cause)
            except Exception as exc:
                pair.update(status="interrupted", reason=repr(exc))
                progress(key, "interrupted", repr(exc))
                raise
            finally:
                pair["end_ns"] = time.time_ns()
                path = root / "units" / key / f"{capture.digest(pair)}.json"
                if path.exists():
                    if json.loads(path.read_bytes()) != pair:
                        raise ValueError("conflicting observation digest")
                else:
                    capture.write(path, pair)
                accept(key, pair)
            if status == "interrupted":
                break
            if pair["contaminated"] and pos < initial:
                todo.append(key)

        if stop:
            status, cause = "paused", stop[0]
        summary = progress(None, status, cause)
        # Unavailable counters are different from observed interference.
        # Keep the completed work without rerunning it on an uninstrumented host.
        retry = {k for k, pair in pairs.items() if pair["contaminated"]}
        disqualified = {k for k, pair in pairs.items()
                        if any(t["arm"] in unsafe for t in pair["observations"])}
        clean = [k for k, pair in pairs.items()
                 if k not in retry | disqualified and timing_verified(pair)]
        arms = {arm["arm"] for pair in pairs.values() for arm in pair["observations"]}
        summary.update(pending=[k for k in plan if k not in pairs], timing_pairs=clean,
                       retry_timing=sorted(retry),
                       unverified_timing=sorted(pairs.keys() - retry - set(clean) - disqualified),
                       unsafe_pairs=sorted(disqualified),
                       unsafe=sorted(unsafe), eligible=sorted(arms - unsafe))
        capture.write(root / "summary.json", summary)
        return dict(summary, pairs=pairs)
