"""Fixed release windows in a continuous learner on disposable private state."""

import os
from contextlib import ExitStack, closing
from functools import partial
from pathlib import Path
from time import monotonic_ns, process_time_ns, thread_time_ns
from unittest.mock import patch

import torch

from oeis_learn import _native, workers
from oeis_learn import run as owner
from oeis_learn.native_workers import NativeRecoveryWorker, NativeWorkers
from scripts.profile_report import phases

from ..cache_trial.pool import _worker
from ..trial_device import relay_clocks, summary_ns
from ..trial_metrics import window
from ..trial_records import digest
from ..trial_replay import check_run, opening
from ..trial_workstation import milestone
from . import live_solver
from .coverage import AuditWindow
from .report import validate_coverage


def _snapshot(app):
    pool = app.workers
    return dict(
        app.progress(),
        queued_by_stage={stage: len(q) for stage, q in pool.queues.items()},
        profile_flow=dict(pool.flow),
        worker_occupancy=pool.occupancy(),
    )


def _advance(app, label, count, queue_peak):
    """Count real page releases. Deferrals can take any number of batch calls."""
    before = app.timing.pages
    pages, waits = [], []
    previous = report = monotonic_ns()
    while app.timing.pages < before + count:
        deferrals, waiting = app.proposal_deferrals, app.proposal_deferral_seconds
        app.batch()
        now = monotonic_ns()
        if app.proposal_deferrals > deferrals:
            waits.append(round((app.proposal_deferral_seconds - waiting) * 1e9))
        if app.timing.pages > before + len(pages):
            pages.append(now - previous)
            previous = now
            for stage, queue in app.workers.queues.items():
                queue_peak[stage] = max(queue_peak.get(stage, 0), len(queue))
        if now - report >= 15_000_000_000:
            milestone(f"{label} {len(pages)}/{count} pages | {app.workers.depth()} pending")
            report = now
    if app.device.type == "cuda":
        # Charge outstanding device work to its window without synchronizing per page.
        torch.cuda.synchronize(app.device)
    return pages, waits


def _measure(app, arm, audits=None, activity=None):
    warmup, count = arm["warmup"], arm["pages"]
    initial = [s.process.pid for s in app.workers.slots]
    prior_failures = app.worker_failures
    milestone(f"warmup | {warmup} pages")
    _advance(app, "warmup", warmup, {})
    milestone(f"measured | {count} pages")
    left = _snapshot(app)
    peak = left["queued_by_stage"].copy()
    before = relay_clocks(app.workers)
    left["coordinator_timing"] = app.timing.snapshot()
    cpu, thread, start = process_time_ns(), thread_time_ns(), monotonic_ns()
    if audits:
        audits.begin(start, left["pending_by_stage"]["cross_admit"])
    if activity:
        activity.begin()
    pages, waits = _advance(app, "measured", count, peak)
    end = monotonic_ns()
    thread, cpu = thread_time_ns() - thread, process_time_ns() - cpu
    # Keep progress aggregation and Linux scheduler reads outside both timers.
    timing = app.timing.snapshot()
    after = relay_clocks(app.workers)
    relay = None
    if before and after and before.keys() == after.keys():
        relay = sum(after.values()) - sum(before.values())
    right = _snapshot(app)
    right["coordinator_timing"] = timing
    summary = window([left, right])
    stages = summary["work"]["stages"]
    if (
        len(pages) != count
        or summary["training"].get("released_pages") != count
        or len(waits) != summary["counters"]["proposal_deferrals"]
        or summary["proposals"] <= 0
        or left["save_generation"] != right["save_generation"]
        or not all(s.process.is_alive() for s in app.workers.slots)
    ):
        raise ValueError("incomplete application window")
    # Queue peaks sample release boundaries only. Each stage's opening,
    # closing and residual include assigned work as well as queued jobs.
    queued = {}
    for stage, last in right["queued_by_stage"].items():
        queued[stage] = dict(
            opening=left["queued_by_stage"][stage],
            closing=last,
            peak=max(last, peak[stage]),
        )
    return dict(
        **({"coverage": audits.results(left, right, summary, end)} if audits else {}),
        start_ns=start,
        end_ns=end,
        ns=end - start,
        cpu_ns=cpu,
        thread_ns=thread,
        relay_ns=relay,  # A subset of process CPU, excluding child processes.
        pages=count,
        warmup=warmup,
        page_ns=summary_ns(pages),
        deferral_wait_ns=summary_ns(waits),
        deferrals=len(waits),
        deferral_ns=round(summary["proposal_deferral_seconds"] * 1e9),
        proposals=summary["proposals"],
        submitted=summary["work"]["submitted"],
        decoded_tokens=summary["decoded_tokens"],
        optimizer_steps=summary["optimizer_steps"],
        examples=summary["training"].get("examples", 0),
        completed=sum(s["completed"] for s in stages.values()),
        stages=stages,
        queued=queued,
        occupancy=summary["occupancy"],
        phase_ns=phases(left["coordinator_timing"], right["coordinator_timing"], "phase_ns"),
        cache={k: v for k, v in summary["work"]["flow"].items() if k.startswith("cache.")},
        tested=summary["coverage"],
        events=summary["events"],
        counters=summary["counters"],
        worker_failures=summary["worker_failures"],
        warmup_worker_failures=left["worker_failures"] - prior_failures,
        # Count slots changed since activation, including the warm-up.
        replacements=sum(
            pid != s.process.pid for pid, s in zip(initial, app.workers.slots, strict=True)
        ),
    )


def run(state, catalog, arm, *, device="cuda"):
    """Restore a verified copy and discard it after measuring, without an exit save."""
    manager, runtime, split = arm["manager"], arm["runtime"], arm["split"]
    candidate = arm.get("solver") == live_solver.CANDIDATE
    if (
        arm.get("solver", "z3") not in ("z3", live_solver.CANDIDATE)
        or (candidate and (manager != "rust" or runtime != "pooled" or not arm.get("coverage")))
        or device not in ("cpu", "cuda")
        or manager not in ("python", "rust")
        or runtime not in ("reference", "indexed", "pooled")
        or not isinstance(split, list)
        or len(split) != 3
        or any(type(n) is not int or n < 1 for n in (*split, arm["warmup"], arm["pages"]))
    ):
        raise ValueError("invalid application configuration")
    selector = "hip" if device == "cuda" else "cpu"
    milestone(f"application | {manager} {runtime} {split} | verifying private state")
    proof = opening(Path(state))
    with ExitStack() as stack:
        stack.enter_context(
            patch.dict(
                os.environ,
                OEIS_PHASE_TIMING="summary",
                OEIS_HANDOFF_METRICS="0",
                OEIS_TIMING_MARKERS="0",
            )
        )
        if manager == "rust":
            stack.enter_context(patch.object(owner, "Workers", NativeWorkers))
            stack.enter_context(patch.object(owner, "RecoveryWorker", NativeRecoveryWorker))
        if runtime != "reference":
            if not hasattr(_native, "configure_indexed"):
                raise ValueError("application runtime requires the trial wheel")
            if candidate:
                from importlib.metadata import version

                from ..solver.challenger import CVC5_VERSION

                if not hasattr(_native, "trial_fit") or version("cvc5") != CVC5_VERSION:
                    raise ValueError("unexpected trial solver build")
                entry = partial(live_solver.worker, indexed=(32, True, True))
            else:
                entry = partial(_worker, config=None, indexed=(32, True, runtime == "pooled"))
            stack.enter_context(patch.object(workers, "worker", entry))
        app = stack.enter_context(
            closing(
                owner.Run(
                    catalog,
                    state,
                    selector,
                    fast_workers=split[0],
                    solver_workers=split[1],
                    check_workers=split[2],
                    proposal_batch_size=64,
                    training_batch_size=32,
                    solver_fit_seconds=live_solver.SECONDS,
                    archive_transfer=True,
                    cross_target_matching=True,
                )
            )
        )
        actual = check_run(app, proof, selector, split)
        if app.writer.backend != "reference" or app.worker_scaler or app.timing.handoffs:
            raise ValueError("unexpected application settings")
        audits = AuditWindow() if arm.get("coverage") else None
        if audits:
            stack.enter_context(audits.observe(app))
        activity = live_solver.Activity() if candidate else None
        if activity:
            stack.enter_context(activity.observe(app.workers))
        metrics = _measure(app, arm, audits, activity)
        if "solver" in arm:
            metrics["solver"] = arm["solver"]
        if activity:
            metrics["solver_activity"] = activity.results()
            live_solver.validate_activity(metrics)
        if audits:
            validate_coverage(metrics)
        milestone(
            f"measured | {metrics['pages']} pages, {metrics['proposals']} proposals, "
            f"{metrics['completed']} stage completions, {metrics['worker_failures']} failures"
        )
        return dict(
            metrics,
            manager=manager,
            runtime=runtime,
            split=actual,
            opening=digest(proof),
        )
