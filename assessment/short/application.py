"""Matched release windows in a continuous learner on disposable private state."""

import os
from contextlib import ExitStack, closing, contextmanager
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic_ns, process_time_ns, thread_time_ns
from unittest.mock import patch

import torch

from oeis_learn import _native, workers
from oeis_learn import run as owner
from scripts.profile_report import phases

from ..trial_device import relay_clocks, summary_ns
from ..trial_metrics import window
from ..trial_records import digest
from ..trial_replay import check_run, opening
from ..trial_workstation import milestone
from . import latency, stalls, value
from .coverage import AuditWindow
from .finalist import RESTART_PAGES
from .report import validate_coverage


def _failures(app, previous):
    # The cumulative counter also includes handled solver deadlines. Carry
    # the cause across each phase boundary without any job identifiers.
    return {
        k: count - previous.get(k, 0)
        for k, count in app.worker_failure_causes.items()
        if k != "from_generation" and count != previous.get(k, 0)
    }


def _snapshot(app):
    pool = app.workers
    return dict(
        app.progress(),
        queued_by_stage={stage: len(q) for stage, q in pool.queues.items()},
        profile_flow=dict(pool.flow),
        worker_occupancy=pool.occupancy(),
    )


def _advance(
    app, label, count, queue_peak, *, settle=None, initial=None, sustained=None, coordinates=None
):
    """Count real page releases. Deferrals can take any number of batch calls."""
    before = app.timing.pages
    pages, waits = [], []
    first = previous = report = monotonic_ns()
    target = None if settle else count
    while sustained or target is None or len(pages) < target:
        deferrals, waiting = app.proposal_deferrals, app.proposal_deferral_seconds
        app.batch()
        if sustained:
            sustained.publish(app)
        now = monotonic_ns()
        if app.proposal_deferrals > deferrals:
            waits.append(round((app.proposal_deferral_seconds - waiting) * 1e9))
        if app.timing.pages > before + len(pages):
            pages.append(now - previous)
            previous = now
            if coordinates and len(pages) < count and len(pages) % latency.STRIDE == 0:
                coordinates.record(app, now, len(pages))
            for stage, queue in app.workers.queues.items():
                queue_peak[stage] = max(queue_peak.get(stage, 0), len(queue))
        if sustained:
            if now - report >= 5_000_000_000:
                report = now
                if sustained.observe(app):
                    break
            continue
        if target is None:
            # New slots are added at the end. Growth is not replacement.
            initial.extend(s.process.pid for s in app.workers.slots[len(initial) :])
            if settle.settled:
                if settle.error or app.timing.handoffs:
                    raise ValueError("automatic worker startup failed")
                target = len(pages) + count
                milestone(f"settled {settle.split} after {len(pages)} pages | {settle.reason}")
        if now - report >= 15_000_000_000:
            goal = "settling" if target is None else str(target)
            milestone(f"{label} {len(pages)}/{goal} pages | {app.workers.depth()} pending")
            report = now
    if app.device.type == "cuda":
        # Charge outstanding device work to its window without synchronizing per page.
        torch.cuda.synchronize(app.device)
    return pages, waits, first


def _startup(app, warmup, initial):
    scaler = app.worker_scaler
    left = app.timing.snapshot()
    start = monotonic_ns()
    pages, _, first = _advance(app, "startup", warmup, {}, settle=scaler, initial=initial)
    end = monotonic_ns()
    timing = app.timing.snapshot()
    return dict(
        start_ns=start,
        end_ns=end,
        pages=len(pages),
        page_ns=summary_ns(pages),
        stalls=stalls.summary(left, timing, first, pages, start, end),
        scaling=scaler.report() if scaler else None,
    )


class Sustained:
    """Include hourly saves, waits and GC in the ordinary discovery clock."""

    def __init__(self, app, left, seconds):
        self.start = left["discovery_clock"]["active_seconds"]
        self.seconds = seconds
        self.region = [app.passes, app.pass_usable]
        self.last_stall = app.save_stalls
        self.opening = self.sample(app, 0)
        self.causes = app.worker_failure_causes.copy()
        self.routine = []
        self.samples = []

    def publish(self, app):
        if app.maybe_save():
            self.routine.append(
                dict(
                    generation=app.archive.generation,
                    version=app.writer.version,
                    ns=round((app.save_stalls - self.last_stall) * 1e9),
                )
            )
            self.last_stall = app.save_stalls
            milestone(
                f"periodic save {app.archive.generation} | {self.routine[-1]['ns'] / 1e9:.1f}s"
            )

    @staticmethod
    def sample(app, elapsed):
        return [
            round(elapsed * 1e9),
            app.passes,
            app.pass_usable,
            app.timing.pages,
            app.submitted,
            app.writer.version,
            app.workers.depth(),
            app.archive.generation,
            app.worker_failures,
            app.writer.decoded_tokens,
            app.training_metrics["optimizer_steps"],
        ]

    def observe(self, app):
        app.collect_results()
        elapsed = app.active_base + app.clock() - app.active_start - self.start
        self.samples.append(self.sample(app, elapsed))
        if len(self.samples) % 6 == 1:
            milestone(
                f"active {elapsed:.0f}/{self.seconds}s | {app.timing.pages - self.opening[3]} pages | "
                f"{app.workers.depth()} pending | {app.worker_failures - self.opening[8]} failures in window"
            )
        return elapsed >= self.seconds


def _measure(app, arm, audits=None):
    warmup, count = arm["warmup"], arm.get("pages")
    initial = [s.process.pid for s in app.workers.slots]
    prior_failures = app.worker_failures
    milestone(f"warmup | {warmup} pages")
    startup = None
    short = arm.get("latency")
    if arm.get("finalist") or short:
        before = Sustained.sample(app, 0) if arm.get("matched") or short else None
        if before is not None:
            causes = app.worker_failure_causes.copy()
        startup = _startup(app, warmup, initial)
        if before is not None:
            startup.update(initial=before, causes=_failures(app, causes))
        warmup = startup["pages"]
    else:
        _advance(app, "warmup", warmup, {})
    milestone(
        f"measured | {arm['seconds']} active seconds"
        if arm.get("matched")
        else f"measured | {count} pages"
    )
    left = _snapshot(app)
    sustained = Sustained(app, left, arm["seconds"]) if arm.get("matched") else None
    peak = left["queued_by_stage"].copy()
    before = relay_clocks(app.workers)
    left["coordinator_timing"] = app.timing.snapshot()
    cpu, thread, start = process_time_ns(), thread_time_ns(), monotonic_ns()
    if audits:
        audits.begin(start, left["pending_by_stage"]["cross_admit"])
    coordinates = latency.Coordinates(app, start) if short else None
    if sustained or short:
        if short:
            causes = app.worker_failure_causes.copy()
        with value.ValueWindow(app) as exposure:
            pages, waits, first = _advance(
                app, "measured", count, peak, sustained=sustained, coordinates=coordinates
            )
        count = len(pages)
    else:
        pages, waits, first = _advance(app, "measured", count, peak)
    end = monotonic_ns()
    thread, cpu = thread_time_ns() - thread, process_time_ns() - cpu
    # Keep progress aggregation and Linux scheduler reads outside both timers.
    timing = app.timing.snapshot()
    if coordinates:
        coordinates.record(app, end, count)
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
        or (not sustained and left["save_generation"] != right["save_generation"])
        or not all(s.process.is_alive() for s in app.workers.slots)
    ):
        raise ValueError(
            f"incomplete application window | releases {len(pages)}/{count}, "
            f"reported {summary['training'].get('released_pages')}, proposals {summary['proposals']}, "
            f"deferrals {len(waits)}/{summary['counters']['proposal_deferrals']}, "
            f"generation {left['save_generation']} to {right['save_generation']}, "
            f"live {sum(s.process.is_alive() for s in app.workers.slots)}/{len(app.workers.slots)}"
        )
    # Queue peaks sample release boundaries only. Each stage's opening,
    # closing and residual include assigned work as well as queued jobs.
    queued = {}
    for stage, last in right["queued_by_stage"].items():
        queued[stage] = dict(
            opening=left["queued_by_stage"][stage],
            closing=last,
            peak=max(last, peak[stage]),
        )
    extra = {}
    if short or sustained:
        extra.update(variant=arm["variant"], value=exposure.results())
    if short:
        extra.update(
            controls=latency.controls(arm),
            coordinates=coordinates.rows,
            decoder_steps=right["decoder_steps"] - left["decoder_steps"],
            causes=_failures(app, causes),
        )
    if sustained:
        extra.update(
            active_s=summary["active_seconds"],
            region=sustained.region,
            end_region=[app.passes, app.pass_usable],
            samples=[sustained.opening, *sustained.samples],
            routine=sustained.routine,
            end_version=app.writer.version,
            causes=_failures(app, sustained.causes),
        )
    if startup:
        extra.update(
            startup=startup,
            stalls=stalls.summary(left["coordinator_timing"], timing, first, pages, start, end),
        )
    return dict(
        **extra,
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


@contextmanager
def _activate(state, catalog, arm, device, *, expected=None):
    manager, runtime, split = arm["manager"], arm["runtime"], arm["split"]
    auto = arm.get("finalist") and split is None
    if (
        arm.get("solver", "z3") != "z3"
        or device not in ("cpu", "cuda")
        or manager not in ("python", "rust")
        or runtime not in ("reference", "pooled")
        or (not auto and (not isinstance(split, list) or len(split) != 3))
        or any(
            type(n) is not int or n < 1
            for n in (*(split or []), arm["warmup"], arm.get("pages", arm.get("seconds")))
        )
    ):
        raise ValueError("invalid application configuration")
    selector = "hip" if device == "cuda" else "cpu"
    milestone(f"application | {manager} {runtime} {split or 'auto'} | verifying private state")
    proof = opening(Path(state))
    if expected is not None and digest(proof) != expected:
        raise ValueError("restart checkpoint changed")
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
            from oeis_learn.native_workers import NativeRecoveryWorker, NativeWorkers

            stack.enter_context(patch.object(owner, "Workers", NativeWorkers))
            stack.enter_context(patch.object(owner, "RecoveryWorker", NativeRecoveryWorker))
        options = {}
        entry = None
        if runtime != "reference":
            from ..cache_trial.pool import _worker

            if not hasattr(_native, "configure_indexed"):
                raise ValueError("application runtime requires the trial wheel")
            indexed = (32, True, True)
            if arm.get("matched") or arm.get("latency"):
                options.update(native_parents=True, native_loops=arm.get("native_loops", False))
            if arm.get("shared", arm.get("matched")):
                # One private RAM file, removed after all workers close. A fresh
                # process on restart receives a different, empty cache.
                pages = stack.enter_context(
                    NamedTemporaryFile(dir="/dev/shm" if device == "cuda" else None)
                )
                indexed += (pages.name,)
            entry = partial(_worker, config=None, indexed=indexed)
        if arm.get("latency") or arm.get("reuse"):
            entry = partial(
                latency.cache_worker,
                target=entry,
                reuse=arm["reuse"],
                detailed=arm.get("latency", False),
            )
        if entry is not None:
            stack.enter_context(patch.object(workers, "worker", entry))
        allocation = (
            dict(auto_workers=True)
            if auto
            else dict(fast_workers=split[0], solver_workers=split[1], check_workers=split[2])
        )
        app = stack.enter_context(
            closing(
                owner.Run(
                    catalog,
                    state,
                    selector,
                    **allocation,
                    **options,
                    proposal_batch_size=64,
                    training_batch_size=32,
                    solver_fit_seconds=30,
                    archive_transfer=True,
                    cross_target_matching=True,
                )
            )
        )
        if (
            app.writer.backend != "reference"
            or bool(app.worker_scaler) != bool(auto)
            or bool(app.timing.handoffs) != bool(auto)
        ):
            raise ValueError("unexpected application settings")
        check_run(app, proof, selector, list(app.worker_scaler.split) if auto else split)
        if arm.get("early_checks"):
            # Restore resolves Workers.audit_key on the class. Enable the
            # experiment only after restoring all pending work normally.
            app.workers.early_checks = True
        if (arm.get("latency") or arm.get("native_loops")) and (
            bool(getattr(app.workers, "early_checks", False)) != arm["early_checks"]
            or bool(getattr(app.archive, "native_loops", False)) != arm["native_loops"]
        ):
            raise ValueError("different dispatch or retained state")
        yield app, proof


def _split(app):
    actual = [
        sum(s.lane == lane and s.process.is_alive() for s in app.workers.slots)
        for lane in ("fast", "solver", "check")
    ]
    if actual != [app.fast_workers, app.solver_workers, app.check_workers]:
        raise ValueError("different live allocation")
    return actual


def run(state, catalog, arm, *, device="cuda"):
    """Time a continuous learner. Only the finalist exercises a post-window save."""
    with _activate(state, catalog, arm, device) as (app, proof):
        with ExitStack() as stack:
            short = arm.get("latency", False)
            audits = AuditWindow(delay=short) if arm.get("coverage") else None
            if audits:
                stack.enter_context(audits.observe(app))
            if arm.get("finalist") or short:
                stack.enter_context(stalls.watch(app.timing, extended=short or arm.get("matched")))
            metrics = _measure(app, arm, audits)
        if "solver" in arm:
            metrics["solver"] = arm["solver"]
        if audits:
            validate_coverage(metrics)
        if arm.get("matched"):
            value.validate(metrics)
        metrics.update(
            manager=arm["manager"], runtime=arm["runtime"], split=_split(app), opening=digest(proof)
        )
        milestone(
            f"measured | {metrics['pages']} pages, {metrics['proposals']} proposals, "
            f"{metrics['completed']} stage completions, {metrics['worker_failures']} failures"
        )
        if not arm.get("finalist"):
            return metrics
        milestone("exit publication" if arm.get("matched") else "periodic save on private state")
        failures = app.worker_failures
        if arm.get("matched"):
            causes = app.worker_failure_causes.copy()
        start = monotonic_ns()
        if arm.get("matched"):
            app.finish()
        else:
            app.save()
        ns = monotonic_ns() - start
        version = app.writer.version
        # Exercise the live continuation as well as restoring the publication.
        # Arrival order can differ after restart. Compare the saved model,
        # never the sequence of updates from the two continuations.
        if arm.get("matched"):
            # The measured window already contains continued work after a
            # routine save. Exit drains the pool. Only the new guest resumes.
            pages = []
        else:
            pages, _, _ = _advance(app, "after save", RESTART_PAGES, {})
        continued_version = app.writer.version
        failures = app.worker_failures - failures
    saved = opening(Path(state))
    if (
        (not arm.get("matched") and saved["generation"] != proof["generation"] + 1)
        or saved["version"] != version
        or any(saved[k] != proof[k] for k in ("run", "catalog"))
    ):
        raise ValueError("unexpected private checkpoint")
    metrics["checkpoint"] = dict(
        identity=digest(saved),
        generation=saved["generation"],
        prior=proof["generation"],
        version=version,
        ns=ns,
        continued_pages=len(pages),
        continued_version=continued_version,
        worker_failures=failures,
        **({"causes": _failures(app, causes)} if arm.get("matched") else {}),
    )
    return metrics


def reopen(state, catalog, arm, checkpoint, *, device="cuda"):
    """Verify restored weights and pending work, then resume without an exit save."""
    start = monotonic_ns()
    with _activate(state, catalog, arm, device, expected=checkpoint["identity"]) as (app, proof):
        split = _split(app)
        restored = monotonic_ns()
        failures = app.worker_failures
        submitted = app.submitted
        if arm.get("matched"):
            causes = app.worker_failure_causes.copy()
        pages, _, _ = _advance(app, "restart", RESTART_PAGES, {})
        work = {}
        if arm.get("matched"):
            work = dict(
                causes=_failures(app, causes),
                submissions=app.submitted - submitted,
                completions=sum(
                    app.workers.flow[stage + ".completed"] for stage in app.workers.queues
                ),
            )
        return dict(
            **work,
            identity=digest(proof),
            generation=proof["generation"],
            version=proof["version"],
            split=split,
            pages=len(pages),
            restore_ns=restored - start,
            advance_ns=monotonic_ns() - restored,
            final_version=app.writer.version,
            worker_failures=app.worker_failures - failures,
        )
