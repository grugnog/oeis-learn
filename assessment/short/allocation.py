"""Compare only worker allocations on fixed jobs from both captured regions."""

import os
from collections import Counter, defaultdict
from itertools import cycle, product
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns, thread_time_ns
from unittest.mock import patch

from oeis_learn import _native
from oeis_learn.discovery_windows import occupancy_window
from oeis_learn.matching import index_metadata
from oeis_learn.native_workers import NativeWorkers
from oeis_learn.workers import Workers
from scripts.profile_report import process

from ..cache_trial.pool import pool
from ..trial_device import relay_clocks, release_wave, summary_ns
from ..trial_records import digest
from ..trial_workstation import ROUTES, milestone


def _inputs(cases):
    # Use the same consecutive mixed prefixes as trial_device.Work. Keep
    # warmup outside the timed population, even on a small CPU fixture.
    jobs = cases["jobs"]
    n, cut, m = cases["order"]
    if not 0 < n <= cut < cut + m <= len(jobs):
        raise ValueError("invalid allocation capture boundaries")
    measured = jobs[:n] + jobs[cut : cut + m]
    warm = (jobs[n:cut] + jobs[cut + m :])[:64]
    if not warm or any(
        stage not in ROUTES or {"tested_path", "index_path"} & job.keys()
        for stage, job, *_ in warm + measured
    ):
        raise ValueError("unsafe or incomplete allocation capture")
    return warm, measured


def _worker_clocks(active):
    # Linux process-accounting ticks include all threads. Match both PID
    # and birth time before subtracting, never bridge a replacement.
    clocks = {}
    try:
        for slot in active.slots:
            pid = slot.process.pid
            birth, _, _, counts = process(pid)
            clocks[pid, birth] = round(counts["cpu_s"] * 1e9)
    except (OSError, IndexError, ValueError):
        return None
    return clocks


def _delta(before, after):
    if before and after and before.keys() == after.keys():
        return sum(after.values()) - sum(before.values())


def _replay(active, jobs, solvers):
    pending, results, audits = {}, {}, []
    delays = defaultdict(list)
    failures, errors, deferrals = Counter(), Counter(), Counter()

    def publish(stage, job, evidence):
        # Compare admission outcomes after timing. Coverage provenance can
        # differ with cache placement on different numbers of check workers.
        audits.append((job["_trial"], stage, evidence))

    active.publish_audit = publish
    active.on_failures = failures.update

    def submit(stage, job):
        pending[job["_trial"]] = monotonic_ns()
        active.submit(stage, job)

    def collect():
        for stage, job, answer, error in active.poll(0.05):
            key = job["_trial"]
            delays[stage].append(monotonic_ns() - pending.pop(key))
            if error is not None:
                errors[stage] += 1
            results[key] = (stage, answer, error is not None)

    # release_wave isolates solver histories and enforces reservation caps.
    # Carry up to one large wave, then charge the last job to delivery.
    index = 0
    left = dict(worker_occupancy=active.occupancy())
    workers = _worker_clocks(active)
    relay = relay_clocks(active)
    cpu, thread = process_time_ns(), thread_time_ns()
    start = monotonic_ns()
    for width in cycle((48, 128)):
        batch = jobs[index : index + width]
        release_wave(active, batch, index, solvers, submit, collect, deferrals)
        active.dispatch()
        index += len(batch)
        while len(pending) > (128 if index < len(jobs) else 0):
            collect()
        if index == len(jobs):
            break
    end = monotonic_ns()
    thread, cpu = thread_time_ns() - thread, process_time_ns() - cpu
    relay_ns = _delta(relay, relay_clocks(active))
    worker_ns = _delta(workers, _worker_clocks(active))
    right = dict(worker_occupancy=active.occupancy())
    if active.depth() or results.keys() != set(range(len(jobs))):
        raise ValueError("incomplete allocation replay")
    return dict(
        ns=end - start,
        start_ns=start,
        end_ns=end,
        cpu_ns=cpu,
        thread_ns=thread,
        relay_ns=relay_ns,
        worker_cpu_ns=worker_ns,
        completed=len(results) - errors.total(),
        errors=errors.total(),
        failed_routes=dict(errors),
        deferrals=dict(deferrals),
        routes={stage: summary_ns(delays[stage]) for stage in ROUTES},
        occupancy=occupancy_window(left, right),
        audits=len(audits),
        signature=_signature(results, audits, failures),
    )


def _signature(results, audits, failures):
    receipts = []
    for key, stage, evidence in audits:
        rewrite = evidence["rewrite"]
        receipts.append(
            (
                key,
                stage,
                evidence["qualification"],
                evidence["structure"],
                evidence["assignment"],
                rewrite["disposition"],
                rewrite.get("comparison"),
            )
        )
    return digest([results, sorted(receipts), dict(failures)])


def _arm(manager, split, warm, jobs, catalog, index):
    begin = monotonic_ns()
    cls = Workers if manager == "python" else NativeWorkers
    with (
        TemporaryDirectory(dir=Path.cwd()) as tmp,
        pool(
            cls,
            catalog,
            Path(tmp, "tested-v2.sqlite"),
            fast_workers=split[0],
            solver_workers=split[1],
            check_workers=split[2],
            index_path=str(index),
            solver_fit_seconds=30,
            on_verified=lambda *args, **kwargs: None,
        ) as active,
    ):
        initial = [s.process.pid for s in active.slots]
        warmup = _replay(active, warm, split[1])
        result = _replay(active, jobs, split[1])
        replaced = sum(
            pid != s.process.pid or not s.process.is_alive()
            for pid, s in zip(initial, active.slots, strict=True)
        )
    return dict(
        result,
        manager=manager,
        split=list(split),
        setup_ns=result["start_ns"] - begin,
        warmup_errors=warmup["errors"],
        warmup_signature=warmup["signature"],
        replacements=replaced,
    )


def run(cases, state, catalog, *, splits=((2, 12, 12), (2, 12, 14)), repeats=2):
    """Caller checks the opening. No attached cache or writes in the source tree."""
    start = monotonic_ns()
    if any(Path.cwd().is_relative_to(Path(p).resolve()) for p in (state, catalog)):
        raise ValueError("allocation scratch must be outside the source")
    if (
        type(repeats) is not int
        or repeats < 1
        or len(splits) != 2
        or any(len(s) != 3 or any(type(n) is not int or n < 1 for n in s) for s in splits)
        or splits[0][:2] != splits[1][:2]
        or splits[0][2] == splits[1][2]
    ):
        raise ValueError("invalid allocation contrast")
    warm, jobs = _inputs(cases)
    index = Path(state) / "visible-index.sqlite"
    revision = _native.CatalogReader(str(catalog)).revision
    if cases["revision"] != revision or not index_metadata(index, revision, immutable=True):
        raise ValueError("incompatible allocation catalog or index")
    arms = []
    order = list(product(("python", "rust"), splits))
    with patch.dict(os.environ, OEIS_PHASE_TIMING="", OEIS_HANDOFF_METRICS="0"):
        for repeat in range(repeats):
            for manager, split in order:
                milestone(
                    f"allocation {repeat + 1}/{repeats} | {manager} {split} | {len(jobs)} jobs"
                )
                row = _arm(manager, split, warm, jobs, catalog, index)
                arms.append(dict(row, repeat=repeat))
            order.reverse()
    matched = len({(row["signature"], row["warmup_signature"]) for row in arms}) == 1 and not any(
        row["errors"] or row["warmup_errors"] or row["replacements"] for row in arms
    )
    return dict(
        work=len(jobs),
        warmup=len(warm),
        signature=digest([warm, jobs]),
        arms=arms,
        matched=matched,
        ns=monotonic_ns() - start,
    )
