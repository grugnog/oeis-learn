"""Run the pinned KB wheel with both managers and the original trained model."""

import json
import os
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

import torch

from oeis_learn import workers
from oeis_learn.matching import index_metadata
from oeis_learn.native_workers import NativeWorkers
from oeis_learn.timing import CoordinatorTiming

from ..sampler_files import file_digest, write_json
from ..trial_builds import verify_installed
from ..trial_device import (
    Work,
    audit_trial,
    frame_delta,
    one_pass,
    release_wave,
    summary_ns,
)
from ..trial_records import digest
from ..trial_replay import expected_attempts
from ..trial_workstation import ROUTES, milestone, schedule
from . import report, sql


def observe(pool, stack, first, refill):
    probe = pool.timing.handoffs
    seen = set()
    dispatch = probe.dispatched

    def tracked(slot, batch):
        # Handoffs starts its clock at eligibility, including initial queue fill.
        key = slot.incarnation, slot.stage
        start = probe.eligible_since.get(key)
        dispatch(slot, batch)
        if start is not None:
            (refill if key in seen else first)[slot.stage].append(slot.metric_dispatch - start)
        seen.add(key)

    stack.enter_context(patch.object(probe, "dispatched", tracked))


def io_counts(pool):
    # Kernel accounting across all worker processes. Page cache hits need
    # no block read. These counts do not measure DRAM traffic or just SQLite.
    try:
        rows = {}
        for slot in pool.slots:
            pid = slot.process.pid
            raw = Path(f"/proc/{pid}/io").read_text()
            fields = dict(line.split(": ") for line in raw.splitlines())
            rows[pid] = {k: int(fields[k]) for k in report.IO}
        return rows
    except (OSError, KeyError, ValueError):
        return None


def io_delta(before, after):
    if before and after and before.keys() == after.keys():
        return {k: sum(after[pid][k] - before[pid][k] for pid in before) for k in report.IO}


def timed_steps(work, stack):
    # Events on the learner stream are read only after one_pass has made its
    # regular synchronization. The interval includes idle time between issues.
    samples = []
    step = work.step

    def timed(panel):
        begin = end = None
        if work.device.type == "cuda":
            begin, end = (torch.cuda.Event(enable_timing=True) for _ in range(2))
            begin.record()
        start = monotonic_ns()
        value = step(panel)
        wall = monotonic_ns() - start
        if end is not None:
            end.record()
        samples.append((wall, begin, end))
        return value

    stack.enter_context(patch.object(work, "step", timed))
    return samples


def block(work, catalog, state, scratch, name, plan):
    with ExitStack() as stack:
        caches = {}
        for item in report.blocks()[name]:
            _, manager, storage, detail = item
            key = manager, storage.removeprefix("warm-"), detail
            if storage == "snapshot":
                cache = scratch
            elif storage.startswith("warm-"):
                cache = caches[key]
            else:
                parent = Path("/dev/shm") if storage == "memory" else scratch
                cache = Path(stack.enter_context(TemporaryDirectory(dir=parent)))
                caches[key] = cache
            yield measure(work, catalog, state, cache, item, plan)


def measure(work, catalog, state, cache, item, plan):
    load, manager, storage, detail = item
    fast, solvers, checks = plan["split"]
    cls = NativeWorkers if manager == "rust" else workers.Workers
    n = sum(plan["waves"])
    end = n + plan["warm_jobs"]
    directory = Path("/dev/shm")
    index = state / "visible-index.sqlite"
    if not index_metadata(index, work.revision, immutable=True):
        raise ValueError("missing or incompatible stopped visible index")
    with ExitStack() as stack:
        flags = dict(OEIS_PHASE_TIMING="1" if detail else "", OEIS_HANDOFF_METRICS=str(int(detail)))
        stack.enter_context(patch.dict(os.environ, flags))
        if detail:
            logs = Path(stack.enter_context(TemporaryDirectory(dir=directory)))
            stack.enter_context(
                patch.object(workers, "worker", partial(sql.worker, directory=logs))
            )
        timing = CoordinatorTiming(detail)
        work.learner.timing = work.learner.writer.timing = work.learner.encoder.timing = timing
        pool = stack.enter_context(
            closing(
                cls(
                    str(catalog),
                    fast_workers=fast,
                    solver_workers=solvers,
                    check_workers=checks,
                    solver_fit_seconds=plan["limit"],
                    index_path=str(index),
                    timing=timing,
                )
            )
        )
        pool.tested_path = str(cache / "tested-v2.sqlite")
        pool.on_verified = lambda *a, **kw: None
        pool.publish_audit = lambda *a: None
        failures = []
        poll = pool.poll
        finished = None

        def stop_clock():
            nonlocal finished
            finished = monotonic_ns()

        def track(*args, **kwargs):
            batch = poll(*args, **kwargs)
            for stage, job, _, error in batch:
                if error is not None:
                    failures.append([job["_trial"], stage, report.reason(error)])
            return batch

        stack.enter_context(patch.object(pool, "poll", track))
        release_wave(
            pool, work.jobs[n:end], n, solvers, pool.submit, lambda: track(0.05), Counter()
        )
        while pool.depth():
            track(0.05)
        if failures:
            raise ValueError(f"warm-up failure {failures}")
        pool.flow.clear()
        pool.tested_metrics.clear()
        steps = timed_steps(work, stack) if detail and load == "mixed" else []
        io_start = io_counts(pool) if detail else None
        timing.counters.clear()
        first, refill = defaultdict(list), defaultdict(list)
        if detail:
            observe(pool, stack, first, refill)
            before = timing.handoffs.counts.copy()
        milestone(f"{load} | {manager} | {storage} | {'detail' if detail else 'timing off'}")
        start = monotonic_ns()
        if load == "mixed":
            result = one_pass(pool, work, plan["waves"], plan["split"])
            m = result["metrics"]
            routes = m["routes"]
            elapsed = result["ns"]
            cpu = m["coordination"]
            draws = [w[3] for w in m["waves"]]
            replaced = m["replacements"]
        else:
            jobs = ((s, dict(j, _trial=i)) for i, (s, j, *_) in enumerate(work.jobs[end:], end))
            result = m = audit_trial(
                pool, jobs, plan["audit_count"], plan["audit_loads"][load], on_collected=stop_clock
            )
            elapsed = finished - start
            routes = {s: m["samples"].get(s + ".arrival_ns", [0] * 5) for s in ROUTES}
            cpu, draws, replaced = None, [], 0
        if m["errors"] != len(failures) or pool.depth():
            raise ValueError("unaccounted worker outcome")
        counters = {k: timing.counters[k] for k in report.COUNTERS} if detail else {}
        frames = frame_delta(before, timing.handoffs.counts) if detail else {}
        cache_stats = {k: pool.flow["cache." + k] for k in report.CACHE} if detail else {}
        io = io_delta(io_start, io_counts(pool)) if detail else None
        hits = {k: pool.tested_metrics[k] for k in report.HITS} if detail else {}
        device_steps = [
            [
                wall,
                round(start_event.elapsed_time(end_event) * 1e6)
                if start_event is not None
                else None,
            ]
            for wall, start_event, end_event in steps
        ]
        return dict(
            device_steps=device_steps,
            io=io,
            hits=hits,
            load=load,
            manager=manager,
            storage=storage,
            detail=detail,
            ns=elapsed,
            routes=routes,
            work=sum(v[0] for v in routes.values()),
            signature=result["signature"],
            failures=failures,
            replacements=replaced,
            checks=m["checks"],
            tokens=sum(draws),
            draws=draws,
            cpu=cpu,
            counters=counters,
            frames=frames,
            cache=cache_stats,
            first={s: summary_ns(first[s]) for s in ROUTES} if detail else {},
            refill={s: summary_ns(refill[s]) for s in ROUTES} if detail else {},
            sql=sql.reduce_sql(logs, start) if detail else {},
        )


def main():
    name = sys.argv[1]
    plan = schedule("screen")
    proof = json.loads(Path("/proof.json").read_bytes())
    if not torch.version.hip or torch.cuda.device_count() != 1 or torch.cuda.current_device() != 0:
        raise ValueError("expected one HIP device")
    verify_installed(proof["record"], plan, "KB")
    cases = Path("/inputs/cases.json")
    if proof["reader"] != report.reader() or file_digest(cases) != proof["cases"]:
        raise ValueError("changed controller or capture")
    state = Path("/source")
    milestone("restoring the fixed HIP model and captured jobs")
    work = Work(state, cases, torch.device("cuda"), verified=proof["opening"])
    if digest(expected_attempts(work.jobs, plan)) != report.ATTEMPTS:
        raise ValueError("unexpected admission jobs")
    if any(load == "mixed" for load, *_ in report.blocks()[name]):
        for panel in ("full", "sparse", "update"):
            work.step(panel)
        work.sync()
    results = []
    for result in block(work, Path("/catalog"), state, Path("/cache"), name, plan):
        results.append(result)
        milestone(f"completed {result['work']} jobs | {len(result['failures'])} errors")
        write_json(Path("/result/measurement.json"), dict(key=proof["key"], results=results))
