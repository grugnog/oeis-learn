"""One resident encoder/writer and the native discovery pipeline."""

import hashlib
import json
import os
import random
import signal
import sqlite3
import subprocess
import sys
import time
from collections import Counter, deque
from contextlib import ExitStack, closing, nullcontext, suppress
from itertools import islice
from pathlib import Path
from uuid import uuid4

import torch

from . import (
    CATALOG_PAGE_SIZE, DEFAULT_CHECK_WORKERS, DEFAULT_FAST_WORKERS, DEFAULT_PROPOSAL_BATCH_SIZE,
    DEFAULT_SOLVER_FIT_SECONDS, DEFAULT_SOLVER_WORKERS, TRAINING_BATCH_SIZES, TRAINING_DRAW_SIZE,
    _native, retained, validate_solver_fit_seconds,
)
from .archive_reader import require_current
from . import search_checkpoint
from .attribution import Attribution, CurrentDiscovery, origin, reference, validate_history
from .evaluation import CurrentArchive
from .learning import Learner
from .matching import completed_fit_inputs, visible_parents
from .novelty import Novelty, independent_draws
from .training_snapshot import pending_draws, Exposure, LearningRotation
from .state import replay, reconcile_draws, restore_allocation, restore_retry_seed, saved_status, timed_summary
from .timing import CoordinatorTiming, RecoveryTimer, Substeps, record_sample
from .workers import RecoveryInterrupted, RecoveryWorker, Workers, validate_worker_count


PROPOSAL_SOURCES = search_checkpoint.PROPOSAL_SOURCES
FIT_BACKLOG_LIMIT = 96


def provenance():
    code = os.environ.get("OEIS_CODE_REVISION")
    if not code:
        root = Path(__file__).resolve().parents[2]
        if (root / ".git").exists():
            try:
                code = subprocess.check_output(
                    ["git", "-C", str(root), "rev-parse", "HEAD"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
            except (OSError, subprocess.CalledProcessError):
                pass
    return dict(code_revision=code or _native.build_revision(), image_digest=os.environ.get("OEIS_IMAGE_DIGEST"))


class Run:
    ordinary_stages = ("fast", "evaluation")

    def __init__(
        self, catalog, state, device, *, fast_workers=None, solver_workers=None, check_workers=None,
        auto_workers=False, worker_trial=None,
        proposal_batch_size=DEFAULT_PROPOSAL_BATCH_SIZE, training_batch_size=TRAINING_DRAW_SIZE,
        archive_transfer=None, compare_rewrites=False, guard_rewrites=False, seed=None,
        solver_fit_seconds=DEFAULT_SOLVER_FIT_SECONDS,
        clock=time.monotonic, started=None, stopped=lambda: False,
        writer_backend="reference", writer_variant=None,
        maintenance=None, review_workers=None, review_bytes=None, drain=False, retry=False, extra_tiers=0,
        attempt_sample_hours=24, allocation_study=None, learning_rotation=False,
    ):
        self.worker_scaler = None
        self.worker_trial = worker_trial
        self.intake_wait = None
        self.rotation = LearningRotation() if learning_rotation else None
        if worker_trial is not None and (not auto_workers or device != "cpu"):
            raise ValueError("worker study requires automatic CPU sizing")
        if auto_workers:
            from .autoscale import StartupScaler
            from .timing import WorkerResources
            if any(n is not None for n in (fast_workers, solver_workers, check_workers)):
                raise ValueError("--auto-workers cannot be combined with fixed worker counts")
            capacity = WorkerResources.cpu_capacity() or 1
            if worker_trial is None:
                self.worker_scaler = StartupScaler(capacity)
            else:
                from .autoscale import ContinuingScaler
                self.worker_scaler = ContinuingScaler(capacity, worker_trial)
            fast_workers, solver_workers, check_workers = self.worker_scaler.split
        else:
            fast_workers = DEFAULT_FAST_WORKERS if fast_workers is None else fast_workers
            solver_workers = DEFAULT_SOLVER_WORKERS if solver_workers is None else solver_workers
            check_workers = DEFAULT_CHECK_WORKERS if check_workers is None else check_workers
        self.fast_workers = validate_worker_count("--fast-workers", fast_workers)
        self.solver_workers = validate_worker_count("--solver-workers", solver_workers)
        self.check_workers = validate_worker_count("--check-workers", check_workers)
        self.solver_fit_seconds = validate_solver_fit_seconds(solver_fit_seconds)
        if type(proposal_batch_size) is not int or proposal_batch_size < 1:
            raise ValueError("--proposal-batch-size must be a positive integer")
        self.proposal_batch_size = proposal_batch_size
        if type(training_batch_size) is not int or training_batch_size not in TRAINING_BATCH_SIZES:
            raise ValueError("--training-batch-size must be 8, 16 or 32")
        self.training_batch_size = training_batch_size
        self.requested_transfer = archive_transfer
        self.requested_study = allocation_study
        if writer_backend not in ("reference", "device"):
            raise ValueError("invalid writer backend")
        from .writer_variants import DEFAULT_VARIANT, VARIANTS
        if writer_variant is not None and writer_variant not in VARIANTS:
            raise ValueError(f"invalid writer variant {writer_variant}")
        if writer_backend == "reference" and writer_variant is not None:
            raise ValueError("optimized writer variants require the device backend")
        if writer_backend == "device" and writer_variant is None:
            writer_variant = DEFAULT_VARIANT
        self.writer_backend = writer_backend
        self.writer_variant = writer_variant
        mode = os.environ.get("OEIS_PHASE_TIMING")
        self.timing = CoordinatorTiming("summary" if mode == "summary" else mode == "1")
        self.clock = clock
        self.started = clock() if started is None else started
        self.elapsed_base = 0.0
        self.last_save = self.started
        self.shutdown_timing = None
        if device == "hip" and not (torch.version.hip and torch.cuda.is_available()):
            raise ValueError("requested HIP device is unavailable")
        self.device = torch.device("cuda" if device == "hip" else "cpu")
        if device == "cpu":
            torch.set_num_threads(min(4, torch.get_num_threads()))
        self.catalog_path = str(Path(catalog).resolve())
        self.reader = _native.CatalogReader(self.catalog_path)
        self.draining = drain
        self.retry = retry or extra_tiers
        self.extra_tiers = extra_tiers
        self.review_options = maintenance, review_workers, review_bytes
        self.ready_fits = []
        require_current(state)
        self.archive = CurrentArchive(self.catalog_path, state, detailed=self.timing.details, timing=self.timing)
        self.archive.compare_rewrites |= compare_rewrites
        self.archive.guard_rewrites = guard_rewrites
        try:
            from .attempt_samples import Examples

            self.archive.attempt_samples = Examples(state, attempt_sample_hours)
            with self.timing.span("recovery"):
                self.initialize(seed, stopped)
        except BaseException:
            try:
                if hasattr(self, "workers"):
                    self.workers.close()
            finally:
                self.archive.close()
            raise

    def initialize(self, seed, stopped):
        cpu_rng = torch.get_rng_state()
        device_rng = torch.cuda.get_rng_state(self.device) if self.device.type == "cuda" else None

        def restore_rng():
            torch.set_rng_state(cpu_rng)
            if device_rng is not None:
                torch.cuda.set_rng_state(device_rng, self.device)

        try:
            self.recover(seed, stopped)
        except BaseException:
            restore_rng()
            raise

    def recover(self, seed, stopped):
        # Selection already verified the pair, RNGs and pending jobs on CPU.
        # A later live startup failure must not rewind a healthy checkpoint.
        timer, bundle, summary, pending = self.restore_candidate(seed, stopped)
        from .review import configure
        for identity, detail in self.archive.rejected:
            print(f"Rejected recovery {identity} ({detail})", file=sys.stderr, flush=True)
        self.service, self.maintenance = configure(self.archive, summary, *self.review_options)
        if self.retry:
            self.archive.retry(self.extra_tiers)
        self.service.tick(draining=self.draining)
        self.next_review = time.monotonic() + 1
        recovered = timer.finish
        recovered("archive_examples")
        self.start_workers(bundle, summary, pending, stopped, recovered)
        self.active_start = self.clock()
        self.recovery_seconds = timer.seconds()
        self.recovery_seconds["total"] = sum(self.recovery_seconds.values())

    def restore_candidate(self, seed, stopped):
        """Recreate the learner, local RNGs, search and training pools for each attempt."""
        timer = RecoveryTimer()
        recovered = timer.finish

        self.saved_hip_rng = None
        self.rng = random.Random(seed)
        if seed is not None:
            torch.manual_seed(seed)
        self.learner = Learner(self.device, self.timing)
        self.encoder, self.writer = self.learner.encoder, self.learner.writer
        self.writer.backend = self.writer_backend
        self.writer.variant = self.writer_variant
        self.learning_rng = random.Random(self.rng.getrandbits(64))
        self.parents = {}
        self.ordinal = self.submitted = 0
        self.decoded_history = {}
        self.learn_due = False
        self.pending_training_draws = []
        self.proposal_version = None
        self.decoded_pages = deque()
        self.first_verified_version = None
        self.later_proposal_version = None
        self.worker_failures = 0
        self.last_worker_failure = None
        self.timeout_receipts = []
        self.execution_failures = Counter()
        self.solver_capacity_skips = 0
        self.cursor = ""
        self.passes = 0
        self.pass_usable = 0
        self.source_errors = 0
        self.last_source_error = None
        self.counts = _native.BestCounts()
        self.metadata = []
        self.clean_source = None
        self.rebuild_source = None

        recovered("learner_setup")
        gen = self.archive.generation
        saved = self.archive.saved or {}
        bundle, summary = saved.get("bundle"), saved.get("summary")
        self.archive.saved = None
        if gen and (not bundle or not summary or summary["save_generation"] != gen
                    or bundle["learner"]["version"] != summary["model_version"]
                    or summary["sequences_solved"] != len(self.archive.entry_ids)):
            raise ValueError("inconsistent saved learner and publication")
        recovered("select_checkpoint")
        self.novelty = Novelty.restore((bundle or {}).get("random_proposals"),
                                       (summary or {}).get("random_proposals"))
        self.solver_work_limit = _native.solver_work_limit()
        self.worker_failure_causes = (summary or {}).get("worker_failure_causes") or dict(
            from_generation=gen + 1, solver_wall_timeout=0, worker_loss=0, handler_error=0)
        self.transfer_ready = deque()
        previous = (summary or {}).get("transfer_metrics", {})
        self.transfer_metrics = dict.fromkeys(("eligible_slots", "selected_slots", "donor_hits", "refits",
            "mutations", "followup_drops", "solver_fits", "solver_capacity_skips"), 0)
        self.transfer_metrics.update(previous)
        prior = dict(summary or {})
        self.training_metrics = dict(from_generation=gen + 1, examples=0, optimizer_steps=0, released_pages=0,
                                     result_cpu_seconds=0.0, proposal_cpu_seconds=0.0)
        self.training_metrics.update(prior.get("training_metrics", {}))
        self.learner.feature_prep_cpu_seconds = self.training_metrics.pop("feature_prep_cpu_seconds", 0.0)
        self.solver_capacity_recoveries = prior.get("solver_capacity_recoveries", 0)
        self.proposal_deferrals = prior.get("proposal_deferrals", 0)
        self.proposal_deferral_seconds = prior.get("proposal_deferral_seconds", 0.0)
        self.proposal_deferrals_from_generation = prior.get("proposal_deferrals_from_generation", gen + 1)
        self.deferral_depths = prior.get("proposal_deferral_depths", {})
        if set(self.deferral_depths.get("totals", {})) != set(self.ordinary_stages):
            self.deferral_depths = dict(from_generation=gen + 1, samples=0,
                                        totals=dict.fromkeys(self.ordinary_stages, 0), last=None)
        self.next_deferral_depth_sample = self.started
        self.run_id = prior.get("run_id") or uuid4().hex
        state = bundle["rng"]["search"] if bundle else self.rng.getstate()
        self.retry_seed = restore_retry_seed(bundle, state)
        self.tags = Attribution(prior, gen)
        self.settings_history = list(prior.get("settings_history", []))
        self.allocation, self.archive_transfer = restore_allocation(
            bundle, prior, state, archive_transfer=self.requested_transfer, study=self.requested_study)
        self.current_discovery = CurrentDiscovery(self.archive.db)
        allocation = self.allocation.report()
        settings = dict(archive_transfer=self.archive_transfer, discovery_policy=self.allocation.identity,
                        allocation=allocation["policy"], independent_draw_rate=allocation["policy"]["independent_floor"],
                        random_proposal_policy="observe", new_program_fuel=_native.DEFAULT_FUEL,
                        fast_workers=self.fast_workers, solver_workers=self.solver_workers, check_workers=self.check_workers,
                        proposal_batch_size=self.proposal_batch_size, training_batch_size=self.training_batch_size,
                        solver_fit_seconds=self.solver_fit_seconds, **self.archive.rewrite_settings())
        if self.worker_scaler:
            settings["auto_workers"] = True
            if self.worker_trial is not None:
                settings["worker_policy"] = self.worker_scaler.policy()
                self.worker_scaler.restore(prior.get("worker_scaling"))
                self.fast_workers, self.solver_workers, self.check_workers = self.worker_scaler.split
        if not self.settings_history or self.settings_history[-1]["settings"] != settings:
            self.settings_history.append(dict(from_generation=gen + 1, settings=settings))
        saved_sources = (summary or {}).get("proposal_sources", {})
        self.proposal_sources = {
            source: dict(submitted=saved_sources.get(source, {}).get("submitted", 0))
            for source in PROPOSAL_SOURCES
        }
        pending = []
        with RecoveryWorker(self.catalog_path, stopped, timing=self.timing) as recovery:
            if bundle is not None:
                pending = self.restore(bundle, summary, recovery)
            recovered("restore_search")
        with self.timing.span("novelty_attach"):
            self.novelty.attach(self.archive)
        clock_state = prior.get("discovery_clock", {})
        self.active_base = clock_state.get("active_seconds", 0.)
        self.active_from = clock_state.get("from_generation", gen + 1)
        if self.archive.detailed:
            self.archive.view.exposure = Exposure(self.archive.entry_ids, self.active_base)
            self.archive.view.active_time = lambda: self.active_base + (
                self.clock()-self.active_start if self.active_start is not None else 0)
        self.save_stalls = clock_state.get("save_stalls", 0.)
        return timer, bundle, summary, pending

    def start_workers(self, bundle, summary, pending, stopped, recovered):
        self.donors = _native.DonorIndex() if self.archive_transfer else None
        if self.donors is not None:
            self.archive.view.refresh_donors(self.donors)
        recovered("donor_index")
        meta = provenance()
        if any(meta.values()) and (not self.metadata or self.metadata[-1] != meta):
            self.metadata.append(meta)
        self.workers = Workers(
            self.catalog_path, fast_workers=self.fast_workers, solver_workers=self.solver_workers,
            check_workers=self.check_workers, solver_fit_seconds=self.solver_fit_seconds,
            run_id=self.run_id, timing=self.timing,
        )
        if self.worker_scaler:
            from .handoffs import Handoffs
            self.keep_handoffs = self.timing.handoffs is not None
            self.timing.handoffs = Handoffs(window_s=self.worker_scaler.window_s, detailed=self.keep_handoffs)
            self.workers.timing = self.timing
        if self.timing.handoffs is not None:
            self.archive.ledger.observe_waits(self.timing.handoffs)
        if self.timing.enabled:
            self.archive.solver_profile = self.timing.solver
        self.workers.tested_metrics.update((summary or {}).get("tested_signatures", {}))
        with self.timing.span("pending_dispatch"):
            for stage, job in pending:
                self.workers.submit(stage, job)
        recovered("workers_and_pending")

    def restore_visible(self, bundle, recovery):
        search = bundle["pending_search"]
        self.parents.clear()
        self.counts = _native.BestCounts()
        for group in retained.batches(search, self.timing):
            for entry, length in recovery.prompt_lengths(group):
                if entry in self.parents:
                    raise ValueError("incompatible visible parent references")
                try:
                    self.parents[entry] = retained.Parents.from_checkpoint(length, *group[entry])
                except RecoveryInterrupted:
                    raise
                except ValueError as exc:
                    raise ValueError(f"parent {entry}: {exc}") from exc
        best = bundle["best_visible"]
        for entry, count in best.items():
            parent = self.parents.get(entry)
            if parent is not None:
                length = parent.visible
            else:
                try:
                    length = recovery.prompt_length(entry)
                except RecoveryInterrupted:
                    raise
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"invalid visible count entry {entry}") from exc
            if type(count) is not int or not 0 <= count <= length:
                raise ValueError(f"invalid visible count {count} for {entry}")
        self.counts.update(list(best.items()))

    def restore(self, bundle, summary, recovery):
        try:
            with self.timing.span("learner_restore"):
                self.learner.restore(bundle["learner"], trained=bool(summary["model_version"] and summary["sequences_solved"]))
            self.writer.decoded_tokens = summary.get("decoded_tokens", 0)
            self.writer.decoder_steps = summary.get("decoder_steps", 0)
            rng = bundle["rng"]
            self.rng.setstate(rng["search"])
            self.learning_rng.setstate(rng["learning"])
            torch.set_rng_state(rng["torch"])
            self.saved_hip_rng = rng.get("hip")
            if self.device.type == "cuda":
                if self.saved_hip_rng is None:
                    # CPU-only checkpoints still define a reproducible device stream.
                    seed_bytes = hashlib.sha256(bytes(rng["torch"].tolist())).digest()[:8]
                    torch.cuda.manual_seed(int.from_bytes(seed_bytes, "little"))
                else:
                    torch.cuda.set_rng_state(self.saved_hip_rng, self.device)
            self.cursor, self.passes, self.ordinal, *continuation = bundle["catalog_order_cursor"]
            self.reader.validate_cursor(self.cursor)
            self.metadata = list(bundle.get("metadata", []))
            self.clean_source = bundle.get("clean_source")
            self.rebuild_source = bundle.get("rebuild_source")
            search = bundle["pending_search"]
            ready, pages = search_checkpoint.buffers(
                search, continuation, self.writer.version,
                lambda prompt, label: search_checkpoint.require_prompt(prompt, label, recovery))
            self.transfer_ready.extend(ready)
            self.decoded_pages.extend(pages)
            self.submitted = search.get("submitted", self.ordinal)
            self.tags.milestones = search.get("milestones", {})
            self.decoded_history = search.get("decoded_history", {})
            if type(self.submitted) is not int or not 0 <= self.submitted <= self.ordinal:
                raise ValueError("invalid proposal submission total")
            for history in self.tags.milestones.values():
                validate_history(history)
            for history in self.decoded_history.values():
                validate_history(history)
            self.pass_usable = search.get("pass_usable", int(bool(self.cursor)))
            self.source_errors = search.get("source_errors", 0)
            self.last_source_error = search.get("last_source_error")
            self.ready_fits = search.get("ready_fits", [])
            self.learn_due = search["learn_due"]
            if search.get("learning_rotation") is not None:
                self.rotation = LearningRotation(*search["learning_rotation"])
            pending = search.get("pending_training_examples", 0)
            self.pending_training_draws = reconcile_draws(pending, len(self.archive.entry_ids))
            self.proposal_version = search.get("proposal_version")
            buffered = {p["entry"] for page in self.decoded_pages for p, _ in page}
            if self.decoded_history.keys() - buffered:
                raise ValueError("visible history outside buffered proposals")
            self.first_verified_version = search.get("first_verified_version")
            self.later_proposal_version = search.get("later_proposal_version")
            self.worker_failures = search["worker_failures"]
            self.last_worker_failure = search.get("last_worker_failure")
            self.execution_failures.update(search.get("execution_failures", {}))
            self.solver_capacity_skips = search.get("solver_capacity_skips", 0)
            with self.timing.span("restore_visible"):
                self.restore_visible(bundle, recovery)
            pending = search["jobs"]
            if (type(self.ordinal) is not int or self.ordinal < 0 or type(self.passes) is not int
                    or self.passes < 0 or not isinstance(self.cursor, str)):
                raise ValueError("incompatible catalog cursor")
            seen = set()
            for stage, job in pending:
                cursor, prompt, subset = job["cursor"], job["prompt"], job["subset"]
                if (stage not in {"fast", "solver"}
                        or type(cursor) is not int or not 0 < cursor <= self.ordinal or cursor in seen
                        or ("retry_position" in job and (type(job["retry_position"]) is not int
                            or not 0 <= job["retry_position"] < len(prompt["terms"])
                            or job.get("origin", {}).get("operation") != "stateful_mutation"))
                        or type(job.get("fast_only", False)) is not bool
                        or type(job["model_version"]) is not int or not 0 <= job["model_version"] <= self.writer.version
                        or prompt != json.loads(recovery.prompt(prompt["entry"]))
                        or not isinstance(subset, list) or not subset
                        or any(type(i) is not int or not 0 <= i < len(prompt["terms"]) for i in subset)
                        or subset != sorted(set(subset))):
                    raise ValueError("incompatible pending job")
                search_checkpoint.program(job)
                seen.add(cursor)
            self.elapsed_base = summary["elapsed_seconds"]
            return pending
        except (RecoveryInterrupted, torch.OutOfMemoryError, torch.AcceleratorError):
            raise
        except (IndexError, KeyError, TypeError, RuntimeError, ValueError, ArithmeticError) as exc:
            raise ValueError(
                f"incompatible search or learner checkpoint: {exc}"
            ) from exc

    def capture(self):
        position = (self.cursor, self.passes, self.ordinal)
        draws = reconcile_draws(self.pending_training_draws, len(self.archive.entry_ids))
        if self.decoded_pages:
            # The catalog cursor has read ahead. Older readers that only handle a
            # three-part position must reject this save instead of skipping rows.
            position += (list(self.decoded_pages),)
        return dict(
            allocation=self.allocation.snapshot(),
            retry_seed=self.retry_seed,
            learner=self.learner.capture(),
            rng=dict(
                search=self.rng.getstate(),
                learning=self.learning_rng.getstate(),
                torch=torch.get_rng_state(),
                hip=torch.cuda.get_rng_state(self.device)
                if self.device.type == "cuda"
                else self.saved_hip_rng,
            ),
            catalog_order_cursor=position,
            pending_search=dict(
                learn_due=self.learn_due,
                learning_rotation=self.rotation.snapshot() if self.rotation else None,
                pending_training_examples=sum(draws) if len(draws) <= 1 else draws.copy(),
                submitted=self.submitted,
                transfer_ready=list(self.transfer_ready),
                milestones=self.tags.milestones,
                decoded_history=self.decoded_history,
                pass_usable=self.pass_usable,
                source_errors=self.source_errors,
                last_source_error=self.last_source_error,
                proposal_version=self.proposal_version,
                first_verified_version=self.first_verified_version,
                later_proposal_version=self.later_proposal_version,
                worker_failures=self.worker_failures,
                last_worker_failure=self.last_worker_failure,
                execution_failures=dict(self.execution_failures),
                solver_capacity_skips=self.solver_capacity_skips,
                jobs=[(s, j) for s, j in self.workers.pending() if "evaluation" not in j],
                ready_fits=self.ready_fits.copy(),
                **retained.capture(self.parents, self.timing),
            ),
            best_visible=self.counts.snapshot(),
            clean_source=self.clean_source,
            rebuild_source=self.rebuild_source,
            random_proposals=self.novelty.snapshot(),
            metadata=self.metadata,
        )

    def elapsed(self):
        return self.elapsed_base + (self.clock() - self.started)

    def collect_results(self):
        with self.timing.span("worker_poll"):
            results = self.workers.collect_ready()
        with self.timing.span("handle_results"):
            self.accept_results(results)
        return bool(results)

    def settle_checkpoint(self, *, wait=True):
        points = self.archive.points
        points.check_owner()
        if points.pending is None:
            return points.settle(wait=False)
        if not wait and not points.pending.future.done():
            return
        resume = self.timing.watchdog
        self.timing.stop_watchdog()
        start = self.clock()
        started = time.monotonic_ns()
        outcome = "failed"
        try:
            self.archive.settle_checkpoint(wait=True)
            outcome = "complete"
        finally:
            if self.active_start is not None:
                pause = self.clock() - start
                self.save_stalls += pause
                self._settlement_due = pause > 0
            if self.timing.enabled:
                self.timing.settled_checkpoint(outcome, started)
            if resume:
                self.timing.watchdog = True
                self.timing.heartbeat()

    def save(self, *, periodic=False):
        self.archive.points.check_writer()
        self.settle_checkpoint()
        self.learner.ensure_ready()
        # Release the captured bundle before the next stall deadline starts.
        generation = self.archive.points.next_generation() if self.timing.enabled else self.archive.generation + 1
        trigger = "exit" if getattr(self, "_finishing", False) else "periodic" if periodic else "explicit"
        with self.timing.checkpoint(generation, trigger=trigger):
            self._publish_checkpoint(periodic=periodic)
            self.timing.capture_pending = self.archive.points.pending is not None
        self._settlement_due = False

    def _publish_checkpoint(self, *, periodic):
        saving = self.clock()
        self.collect_results()
        with self.timing.span("capture_state"):
            bundle = self.capture()
        with self.timing.span("publish"):
            progress = self.progress()
            # Retain observation counters for review. The next process
            # selects its backend from its own launch arguments.
            del progress["model_writer"]["requested"]
            if self.active_start is not None:
                progress["discovery_clock"]["save_stalls"] += self.clock() - saving

                def clock_at_commit():
                    end = self.clock()
                    return dict(progress["discovery_clock"],
                                save_stalls=self.save_stalls + end - saving,
                                active_seconds=self.active_base + end - self.active_start)
                self.archive.points.clock_at_commit = clock_at_commit
            try:
                if periodic:
                    self.archive.publish(bundle, progress, self.elapsed, background=True)
                else:
                    self.archive.publish(bundle, progress, self.elapsed)
            finally:
                self.archive.points.clock_at_commit = None
        self.timeout_receipts.clear()
        self.last_save = self.clock()
        if self.active_start is not None:
            self.save_stalls += self.last_save - saving

    @property
    def execution_full(self):
        return self.archive.storage_blocked

    def drain_step(self):
        """Finish saved proposals and review work, preserving a finite intake watermark."""
        self.settle_checkpoint(wait=False)
        self.poll_results(0.05)
        self.advance_evaluation([])
        if self.workers.depth():
            return False
        if self.execution_full:
            return True
        started = self.service.tick(draining=True)
        self.archive.dispatch_training(self.workers, self.check_workers)
        if self.workers.depth() or started or self.service.scanning or self.archive.feedback_ready():
            return False
        if self.ready_fits and self.archive.ledger.stats()["runnable"]:
            return False
        if self.archive.ledger.pending() or self.ready_fits:
            print(f"Drain suspended with {self.archive.ledger.pending()} obligations and "
                  f"completed fits awaiting admission={len(self.ready_fits)}. "
                  "Repair sources, resume paused reviews or retry with --extra-fuel-tiers.", file=sys.stderr)
        return True

    def finish(self, *, saved=False):
        self.archive.points.check_writer()
        self.learner.ensure_ready()
        # Neither the first save nor a late worker result should rearm the
        # timer while draining, publishing again or reporting the final state.
        self.timing.stop_watchdog()
        self._finishing = True
        started = time.monotonic_ns()
        # Requeue each unconsumed suffix and apply any watchdog receipts
        # before the synchronous write. No active timer spans that write.
        pending = self.archive.points.pending
        if pending is not None and pending.future.done() and pending.future.exception() is not None:
            self.settle_checkpoint()
        changed = self.collect_results()
        results = self.workers.quiesce()
        if results:
            self.accept_results(results)
        publishing = time.monotonic_ns()
        self.settle_checkpoint()
        # A periodic marker is immutable at capture. Persist a final measured
        # settlement stall even when the deadline coincided with that cut.
        additional = changed or results or getattr(self, "_settlement_due", False)
        if not saved or additional:
            self.save()
        publication_ns = time.monotonic_ns() - publishing
        self.shutdown_timing = dict(publication_seconds=publication_ns / 1e9,
                                    drain_seconds=(time.monotonic_ns() - started - publication_ns) / 1e9)
        return bool(results or saved and additional)

    def maybe_save(self):
        self.settle_checkpoint(wait=False)
        if self.clock() - self.last_save >= 3600.0:
            self.save(periodic=True)
            return True
        return False

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        try:
            if kind is None:
                self.finish()
        finally:
            self.close()

    def close(self):
        self.archive.points.check_owner()
        if getattr(self, "_closed", False):
            return
        self._closed = True
        with ExitStack() as stack:
            stack.callback(self.archive.close)
            stack.callback(self.workers.close)
            self.timing.stop_watchdog()
            self.archive.attempt_samples.sweep()

    def catalog_pages(self, count, *, wrap=True):
        pages = []
        while len(pages) < count:
            # The native reader fetches uncached payloads in groups of up to 128 keys.
            size = min(count - len(pages), 128 // CATALOG_PAGE_SIZE) * CATALOG_PAGE_SIZE
            rows = json.loads(self.reader.page(self.cursor, size))
            if not rows:
                if not self.cursor:
                    raise ValueError("catalog inventory is empty")
                if pages or not wrap:
                    break
                if self.pass_usable == 0:
                    raise ValueError(f"catalog pass contained no usable prompts: {self.last_source_error}")
                self.pass_usable = 0
                self.passes += 1
                self.cursor = ""
                continue
            self.cursor = rows[-1]["entry"]
            for start in range(0, len(rows), CATALOG_PAGE_SIZE):
                prompts = []
                for row in rows[start:start + CATALOG_PAGE_SIZE]:
                    if row["prompt"] is not None:
                        prompts.append(row["prompt"])
                    else:
                        self.source_errors += 1
                        self.last_source_error = f"{row['entry']}: {row['error']}"
                self.pass_usable += len(prompts)
                pages.append(prompts)
            if len(rows) < size:
                break
        return pages

    def budget(self):
        # A short draw can close immediately. Larger trees retain all legal operations.
        return min(128, 4 + int(self.rng.expovariate(1 / 16)))

    def encode(self, prompts):
        return self.learner.encode(prompts)

    def edit_input(self, prompt, parent):
        refit = bool(parent["assignment"]) and self.rng.random() < 0.5
        return parent["structure"], len(prompt["terms"]), self.rng.getrandbits(64), refit

    def transfer_available(self, entry):
        return self.archive_transfer and (
            bool(self.transfer_ready) or len(self.archive.entry_ids) > int(entry in self.archive.examples))

    def edit_proposals(self, prompts, rows):
        inputs, pending, edits = [], [], {}
        accumulator_rows, refine_rows, retry_positions = [], [], {}
        for i in rows:
            prompt = prompts[i]
            entry = prompt["entry"]
            selected = self.allocation.transfer(enabled=self.archive_transfer,
                                                available=self.transfer_available(entry))
            if self.archive_transfer:
                self.transfer_metrics["eligible_slots"] += 1
                if selected:
                    self.transfer_metrics["selected_slots"] += 1
                    if self.transfer_ready:
                        req = self.transfer_ready.popleft()
                        prompt = req["prompt"]
                        tags = dict(req["origin"], operation="transfer_mutation",
                                    earlier=self.tags.milestones.get(prompt["entry"], {}))
                        for key in ("refit", "retry"):
                            tags.pop(key, None)
                        inputs.append((req["structure"], len(prompt["terms"]), self.rng.getrandbits(64), False))
                        pending.append((i, prompt, tags))
                        self.transfer_metrics["mutations"] += 1
                        continue
                    seed = self.rng.getrandbits(64)
                    donor = self.donors.choose(entry, prompt["terms"], seed)
                    if donor is not None:
                        structure = self.rng.choice(sorted(self.archive.examples[donor]))
                        with self.timing.span("donor_parent"):
                            archived = self.archive.donor_parent(donor, structure)
                        tags = origin("transfer_refit", self.tags.milestones.get(entry), archived)
                        tags["donor_seed"] = seed
                        structure = retained.refit_request(archived, structure, tags)
                        self.transfer_metrics["donor_hits"] += 1
                        self.transfer_metrics["refits"] += 1
                        edits[i] = prompt, (structure, None), tags
                        continue
            parent = self.parents[entry].choose(self.rng)
            if (refit := parent.get("refit")) and any(
                    (refit["version"], rule) in self.archive.revoked for rule in refit["trace"]):
                # Mutations as well as refits must start from a sound AST. Keep
                # the visible score, but never feed the revoked shape to edits.
                parent = dict(parent, structure=refit["structure"],
                              assignment=refit["preconditions"]["assignment"])
                parent.pop("reference", None)
                parent.pop("refit")
            job = self.edit_input(prompt, parent)
            op = "constant_refit" if job[-1] else "expression_mutation"
            stateful = not job[-1] and self.allocation.stateful()
            refine = False
            if stateful:
                score = parent["score"]
                refine = "(loop " in parent["structure"] and 0 < score["exact"] < len(prompt["terms"])
                op = "stateful_mutation"
            tags = self.child_origin(op, entry, parent)
            if job[-1]:
                job = (retained.refit_request(parent, job[0], tags), *job[1:])
            if stateful:
                accumulator_rows.append(len(inputs))
                if refine:
                    missed = [j for j, matched in enumerate(score["match_mask"]) if not matched]
                    refine_rows.append(len(inputs))
                    retry_positions[i] = missed[job[2] % len(missed)]
            inputs.append(job)
            pending.append((i, prompt, tags))
        changes = _native.edits(inputs, accumulator_rows, refine_rows) if accumulator_rows else (_native.edits(inputs) if inputs else [])
        for (i, prompt, tags), change, job in zip(pending, changes, inputs, strict=True):
            if change is not None:
                kind = ("refit" if job[-1] else "refine" if i in retry_positions else
                        "insert" if tags["operation"] == "stateful_mutation" else "expression")
                tags["operator"] = dict(kind=kind, structure=job[0], seed=job[2])
                if (self.allocation.study == "double"
                        and tags["operation"] in ("expression_mutation", "stateful_mutation")):
                    change = self.allocation.second_edit(change, tags, job[1])
            if change is not None and i in retry_positions:
                change = (*change, retry_positions[i])
            edits[i] = prompt, change, tags
        return edits

    def schedule_mutation(self, job):
        if job.get("origin", {}).get("operation") != "transfer_refit":
            return
        if len(self.transfer_ready) < 64:
            self.transfer_ready.append({key: job[key] for key in ("prompt", "structure", "origin")})
        else:
            self.transfer_metrics["followup_drops"] += 1

    def child_origin(self, operation, entry, parent):
        if "reference" not in parent:
            parent["reference"] = reference(entry, parent["structure"], parent["assignment"])
        return origin(operation, self.tags.milestones.get(entry), parent)

    def submit(self, prompt, structure, subset=None, retry_position=None, *, fast_only=False, source=None, tags=None):
        self.learner.ensure_ready()
        version = self.writer.version if self.proposal_version is None else self.proposal_version
        self.ordinal += 1
        self.submitted += 1
        if tags is None:
            tags = origin(source if source in ("model", "independent") else "unknown",
                          self.tags.milestones.get(prompt["entry"]))
        row = self.tags.rows[tags["operation"]]
        row["submitted"] += 1
        if len(prompt["terms"]) == 20:
            row["submitted_20"] += 1
        job = dict(
            cursor=self.ordinal,
            origin=tags,
            prompt=prompt,
            structure=structure,
            subset=list(range(len(prompt["terms"]))) if subset is None else subset,
        )
        if self.timing.enabled:
            self.timing.counters["submitted." + tags["operation"]] += 1
            self.timing.proposals.append(dict(cursor=self.ordinal, page=self.timing.pages,
                version=self.proposal_version, operation=tags["operation"], retry=retry_position is not None,
                submitted_ns=time.monotonic_ns()))
        if retry_position is not None:
            job["retry_position"] = retry_position
        if fast_only:
            job["fast_only"] = True
        if source is not None:
            self.proposal_sources[source]["submitted"] += 1
            job["proposal_source"] = source
        job["model_version"] = version
        self.workers.submit("fast", job)

    def accept_results(self, results):
        self.learner.ensure_ready()

        def after_publication():
            # A failure, proposal or solver result is an ordering boundary.
            # Never submit downstream work under a tentative publication.
            buffered = isinstance(results, list)
            events = results if buffered else list(results)
            checks = ["evaluation" in job and error is None for _, job, _, error in events]
            if not any(checks):
                yield from events
                return
            refill = (buffered and not self.ready_fits and not self.draining
                      and not getattr(self, "_finishing", False) and time.monotonic() < self.next_review)
            for batch, first, end, replace in self.archive.writer.advance(checks, refill):
                rows = events[first:end]
                if batch:
                    replies = [(job, result) for _, job, result, _ in rows]
                    self.archive.complete_batch(replies, refill=(self.workers, self.check_workers) if replace else None)
                else:
                    yield from rows

        visible_counts = []
        for stage, job, result, error in after_publication():
            if "evaluation" in job:
                self.archive.complete(job, result, error)
            if error is not None:
                if isinstance(error, dict):
                    cause = error["cause"]
                    self.timeout_receipts.append(error)
                    self.last_worker_failure = dict(error, cursor=job["cursor"])
                else:
                    cause = "worker_loss" if error == "worker_failure" else "handler_error"
                    self.last_worker_failure = dict(stage=stage, cursor=job["cursor"])
                    if error != "worker_failure":
                        self.last_worker_failure["detail"] = error
                if stage in ("fast", "solver"):
                    self.allocation.counts["fit_attempts"] += 1
                    self.allocation.counts["timeouts" if "timeout" in cause else "fit_failures"] += 1
                    self.workers.tested_metrics["fit.transient"] += 1
                self.worker_failure_causes[cause] = self.worker_failure_causes.get(cause, 0) + 1
                self.worker_failures += 1
                self.execution_failures["worker_failure"] += 1
            elif stage in ("fast", "solver"):
                self._fit_result(stage, job, result)

        self.advance_evaluation(visible_counts)
        if visible_counts:
            self.counts.update(visible_counts)

    def _fit_result(self, stage, job, result):
        outcome = result["outcome"]
        self.allocation.counts[stage + "_calls"] += 1
        if outcome != "needs_solver":
            self.allocation.counts["fit_attempts"] += 1
            self.allocation.counts["fitted"] += outcome == "fitted"
        transfer = job.get("proposal_source") == "archive_transfer"
        if transfer and stage == "solver" and outcome == "fitted":
            self.transfer_metrics["solver_fits"] += 1
        if outcome in {"invalid_source", "invalid_operation", "resource_exhausted", "indeterminate"}:
            self.execution_failures[outcome] += 1
        action = _native.fit_action(outcome, 1 < len(job["subset"]) == len(job["prompt"]["terms"]))
        if action == "solver":
            self.workers.submit("solver", job)
            self.allocation.counts["solver_handoffs"] += 1
        elif action == "retry":
            # A failed full fit has no assignment to edit yet. Give this
            # cursor one proper subset, then score any fit on every term.
            seed = None
            if "retry_position" in job:
                subset = [job["retry_position"]]
            else:
                # Per-request sampling survives a different completion
                # order and never advances the model's proposal stream.
                seed = f'subset/v1/{self.retry_seed}/{job["cursor"]}'
                rng = random.Random(seed)
                size = rng.randrange(1, len(job["subset"]))
                subset = sorted(rng.sample(job["subset"], size))
            if self.timing.enabled:
                self.timing.counters["proposal.subset_retry." + stage] += 1
            self.allocation.counts["subset_retries"] += 1
            retry = dict(stage=stage, outcome=outcome, seed=seed, subset=subset,
                         solver_fit_seconds=self.solver_fit_seconds, solver_work_limit=self.solver_work_limit)
            job = dict(job, origin=dict(job["origin"], retry=True), fit_retry=retry)
            self.workers.submit(stage, dict(job, subset=subset))
        else:
            inputs = completed_fit_inputs(job, self.solver_fit_seconds, self.solver_work_limit)
            self.ready_fits.append(dict(
                run=self.run_id, cursor=job["cursor"], entry=job["prompt"]["entry"], origin=job["origin"],
                model_version=job["model_version"], solver=stage, policy=self.allocation.identity,
                rng_ref=None, fit_inputs=inputs, structure=result.get("structure") or job["structure"],
                assignment=result["assignment"] if result["ground"] is not None else None))
            if result["ground"] is None:
                self.ready_fits[-1]["terminal_reason"] = outcome
            if outcome == "inconsistent":
                self.schedule_mutation(job)

    def advance_evaluation(self, visible_counts):
        if self.archive.detailed:
            delivering = time.monotonic_ns()
        for proposals, delta in self.archive.deliveries():
            for entry, fit, score, tags, proposal, encode in visible_parents(self.archive.index, proposals, delta):
                self.record_visible(entry, fit, score, tags, proposal["cursor"], encode)
                visible_counts.append((entry, score["exact"]))
                if encode is not None:
                    continue
                if len(score["match_mask"]) == 20:
                    row = self.tags.rows[tags["operation"]]
                    row["scored_20"] += 1
                    row["hits_20"] += int(score["exact"] == 20)
                if not all(score["match_mask"]):
                    self.schedule_mutation(proposal)
        if self.archive.detailed:
            record_sample(self.archive.profile, "visible", delivery_ns=time.monotonic_ns() - delivering)
        first = not self.archive.entry_ids
        changed, _ = self.archive.refresh()
        if changed:
            if self.archive.view.exposure is not None:
                self.archive.view.exposure.offer(
                    (e for e in changed if e in self.archive.examples), self.archive.view.active_time(),
                    withdrawn=(e for e in changed if e not in self.archive.examples))
            if first and self.archive.entry_ids:
                self.first_verified_version = self.writer.version
            if self.donors is not None:
                self.archive.view.refresh_donors(self.donors, changed)
            self.learn_due = True
        if self.execution_full:
            return
        if self.ready_fits:
            accepted = self.archive.admit_ready(self.ready_fits, draining=self.draining)
            del self.ready_fits[:accepted]
        if not getattr(self, "_finishing", False):
            if time.monotonic() >= self.next_review:
                self.service.tick(draining=self.draining)
                self.next_review = time.monotonic() + 1
            # Leave undispatched continuations cancelable in the ledger.
            self.archive.dispatch_training(self.workers, self.check_workers)

    def record_visible(self, entry, fit, score, tags, cursor, encode=None):
        milestone = retained.remember(self.parents, entry, fit, score, tags, self.counts.get(entry), encode)
        self.tags.partial(entry, tags["operation"], score, cursor, milestone)

    def update_learner(self, *draw_sizes):
        self.learner.ensure_ready()
        if self.workers.next_stage("fast") is not None:
            self.workers.dispatch(fast_only=True)
        examples = self.learner.update(self.archive.view, self.learning_rng, draw_sizes)
        if examples:
            self.training_metrics["examples"] += examples
            self.training_metrics["optimizer_steps"] += 1

    def train_pending(self):
        self.learner.ensure_ready()
        draws = self.pending_training_draws
        draws[:], batches = pending_draws(draws, len(self.archive.entry_ids), self.learn_due,
                                          not self.learner.optimizer.state, self.training_batch_size)
        self.learn_due = False
        for batch in batches:
            self.update_learner(*batch)
            del draws[:len(batch)]

    def propose(self, prompt, structure, subset=None, retry_position=None, *, source=None, tags=None):
        self.submit(prompt, structure, subset, retry_position,
                    source=source, tags=tags)

    def decode_pages(self):
        self.learner.ensure_ready()
        count = (self.proposal_batch_size + CATALOG_PAGE_SIZE - 1) // CATALOG_PAGE_SIZE
        with self.timing.span("catalog_read"):
            pages = [page for page in self.catalog_pages(count) if page]
        if not pages:
            return
        prompts = [prompt for page in pages for prompt in page]
        sampled = self._sample_prompts(prompts)
        self.decoded_history = {p["entry"]: self.tags.milestones.get(p["entry"], {}) for p in prompts}
        rows = iter(sampled)
        self.decoded_pages.extend(list(islice(rows, len(page))) for page in pages)
        if (self.archive.entry_ids and self.later_proposal_version is None
                and self.first_verified_version is not None
                and self.proposal_version > self.first_verified_version):
            self.later_proposal_version = self.proposal_version

    def _sample_prompts(self, prompts):
        sampled = []
        version = None
        for start in range(0, len(prompts), self.proposal_batch_size):
            group = prompts[start:start + self.proposal_batch_size]
            if self.timing.enabled:
                self.timing.begin_batch(self.writer.version)
            with self.timing.span("encode"):
                memory, padding = self.encode(group)
            if version is None:
                version = self.writer.version
            self.proposal_version = version
            with self.timing.span("sample"):
                programs = self.writer.sample(memory, padding, [self.budget() for _ in group])
            if self.writer.version != version:
                raise ValueError("model changed while decoding proposals")
            sampled.extend(zip(group, programs, strict=True))
        return sampled

    def poll_results(self, timeout=0):
        self.learner.ensure_ready()
        # Thread CPU time excludes idle waits in poll and work done by child processes.
        started = time.thread_time()
        if not self.timing.enabled:
            self.accept_results(self.workers.poll(timeout))
        else:
            with self.timing.span("worker_poll"):
                results = self.workers.poll(timeout)
            with self.timing.span("handle_results"):
                self.accept_results(results)
        # Offer newly freed check workers the whole burst before training
        # and decoding. Blocking drain polls retain their own dispatch point.
        if not timeout:
            self.workers.dispatch_checks()
        self.training_metrics["result_cpu_seconds"] += time.thread_time() - started

    def sample_deferral_depths(self, waiting=None):
        previous = self.deferral_depths
        last = {stage: self.workers.depth(stage) for stage in self.ordinary_stages}
        last["evaluation"] += self.archive.ledger.ready_training() if waiting is None else waiting
        totals = {stage: previous["totals"][stage] + depth for stage, depth in last.items()}
        self.deferral_depths = dict(previous, samples=previous["samples"] + 1, totals=totals, last=last)

    def scale_workers(self):
        scaler = self.worker_scaler
        if scaler is None or scaler.settled:
            return
        if self.worker_trial is not None:
            disturbed = "storage" if self.execution_full else "publication" if self.archive.points.pending else None
            scaler.advance(self.workers, self.timing.handoffs, disturbed=disturbed)
            self.fast_workers, self.solver_workers, self.check_workers = scaler.split
            return
        scaler.advance(self.workers, self.timing.handoffs)
        if scaler.split != (self.fast_workers, self.solver_workers, self.check_workers):
            self.fast_workers, self.solver_workers, self.check_workers = scaler.split
            period = self.settings_history[-1]
            if period["from_generation"] <= self.archive.admission_generation:
                period = dict(from_generation=self.archive.admission_generation + 1, settings=period["settings"].copy())
                self.settings_history.append(period)
            period["settings"].update(solver_workers=self.solver_workers, check_workers=self.check_workers)
        if scaler.settled:
            if self.keep_handoffs:
                self.timing.handoffs.window_ns = 60_000_000_000
            else:
                self.archive.ledger.observe_waits(None)
                self.timing.handoffs = None
                if not self.timing.enabled:
                    self.workers.timing = None

    def batch(self):
        self.settle_checkpoint(wait=False)
        self.learner.ensure_ready()
        self.poll_results()
        if self.worker_scaler and not self.worker_scaler.settled:
            self.scale_workers()
        depth = self.workers.depth(*self.ordinary_stages)
        waiting = self.archive.ledger.ready_training()
        backlog = depth + waiting > FIT_BACKLOG_LIMIT
        defer = self.archive.defer_intake(waiting, self.check_workers, backlog=backlog,
                                          fitting=self.workers.depth("fast"))
        # Throttle before the next page. An accepted fit already owns its
        # solver handoff, even if other workers complete in a different order.
        if self.workers.depth("solver") > FIT_BACKLOG_LIMIT:
            defer = defer or "solver"
        self.intake_wait = defer or None
        if self.rotation:
            turn, owners, progress = self.archive.db.execute("""SELECT turn,active,
                coalesce((SELECT n FROM evaluation_counts WHERE key='positions'),0)
                FROM work_clock CROSS JOIN work_flow""").fetchone()
            if self.rotation.observe(turn, owners, progress, blocked=bool(
                    (defer or self.ready_fits) and not self.draining and self.archive.entry_ids)):
                self.learn_due = True
                key = "rotation_opportunities"
                self.training_metrics[key] = self.training_metrics.get(key, 0) + 1
        self.train_pending()
        if defer or self.ready_fits:
            if self.timing.handoffs:
                self.timing.handoffs.deferred(self.workers, self.ordinary_stages,
                                              waiting=("evaluation",) if waiting else ())
            started = self.clock()
            if started >= self.next_deferral_depth_sample:
                self.sample_deferral_depths(waiting)
                self.next_deferral_depth_sample = started + 1.0
                started = self.clock()
            self.poll_results(0.05)
            elapsed = self.clock() - started
            if self.timing.enabled:
                # Polling also handles completed work. This is time spent
                # servicing a hold, not an estimate of idle worker time.
                key = "deferral_" + (defer or "ready_fits")
                self.timing.counters[key] += 1
                self.timing.counters[key + "_ns"] += int(elapsed * 1e9)
                if self.workers.last_wake_reason:
                    self.timing.counters["deferral_wake_" + self.workers.last_wake_reason] += 1
            self.proposal_deferral_seconds += elapsed
            self.proposal_deferrals += 1
            return
        if not self.decoded_pages:
            with self.timing.span("decode"):
                self.decode_pages()
        if not self.decoded_pages:
            return
        with self.timing.span("release_page"):
            self.release_page()

    def release_page(self):
        self.learner.ensure_ready()
        started = time.thread_time()
        if self.timing.enabled:
            self.timing.pages += 1
        if self.timing.enabled and self.proposal_version is not None:
            self.timing.counters["released_version_lag_sum"] += self.writer.version - self.proposal_version
            self.timing.counters["released_version_observations"] += 1
        detail = Substeps(self.timing.counters, "proposal") if self.timing.details else None
        prompts, model = zip(*self.decoded_pages.popleft())
        rows = [i for i, prompt in enumerate(prompts) if prompt["entry"] in self.parents]
        start = self.allocation.counts["model_opportunities"]
        selected, decisions = [], []
        for i in range(len(prompts)):
            if self.allocation.study:
                decisions.append(dict(availability=self.allocation.availability,
                                      has_parent=i in rows, rate=self.allocation.rate))
            selected.append(self.allocation.model(i in rows))
        draw_inputs = [(self.budget(), self.rng.getrandbits(64)) for _ in prompts]
        draws = independent_draws(draw_inputs, selected)
        if detail:
            detail.finish("draws")
        edits = self.edit_proposals(prompts, rows)
        if detail:
            detail.finish("edits")
        for i, (prompt, structure, draw) in enumerate(zip(prompts, model, draws, strict=True)):
            position = start + i + 1
            entry = prompt["entry"]
            model_tags = dict(origin("model"), earlier=self.decoded_history.pop(entry, None), opportunity=position)
            if decisions:
                model_tags["allocation"] = dict(decisions[i], independent=selected[i])
            self.propose(prompt, structure, source="model", tags=model_tags)
            budget, seed = draw_inputs[i]
            fast_only = False
            if detail:
                detail.finish("submit")
            if draw is not None:
                self.novelty.record(prompt, budget, draw, (self.solver_fit_seconds, self.solver_work_limit, fast_only),
                                    allocation=self.allocation)
                if detail:
                    detail.finish("novelty")
                tags = dict(origin("independent", self.tags.milestones.get(entry)),
                            opportunity=position, operator=dict(kind="draw", budget=budget, seed=seed))
                self.propose(prompt, draw, source="independent", tags=tags)
            if i in edits:
                target, change, tags = edits[i]
                if change is None:
                    self.execution_failures["invalid_edit"] += 1
                    continue
                tags["opportunity"] = position
                source = "archive_transfer" if tags["operation"].startswith("transfer_") else "edit"
                self.propose(target, *change, source=source, tags=tags)
        if detail:
            detail.finish("submit")
        self.workers.dispatch()
        if detail:
            detail.finish("dispatch")
        self.training_metrics["proposal_cpu_seconds"] += time.thread_time() - started
        self.training_metrics["released_pages"] += 1
        if self.archive.examples:
            self.learn_due = True

    def progress(self):
        sources = {source: counts.copy() for source, counts in self.proposal_sources.items()}
        sources["unattributed"] = dict(
            submitted=self.submitted - sum(row["submitted"] for row in self.proposal_sources.values()),
        )
        counts = dict(
            model_version=self.writer.version,
            recovery_seconds=self.recovery_seconds.copy(),
            source_errors=self.source_errors,
            last_source_error=self.last_source_error,
            save_generation=self.archive.generation,
            visible_terms_matched=self.counts.total,
            reserved_terms_verified=self.archive.reserved,
            sequences_solved=self.archive.full + self.archive.short,
            verified_structures=self.archive.verified_structures,
            solved_full=self.archive.full,
            solved_short=self.archive.short,
            worker_failures=self.worker_failures,
            last_worker_failure=self.last_worker_failure,
            tested_signatures=dict(self.workers.tested_metrics),
            random_proposals=self.novelty.report(),
            pending_by_stage={stage: self.workers.depth(stage) for stage in self.workers.stages},
            execution_failures=dict(self.execution_failures),
            fast_workers=self.fast_workers,
            solver_workers=self.solver_workers,
            solver_fit_seconds=self.solver_fit_seconds,
            check_workers=self.check_workers,
            proposal_batch_size=self.proposal_batch_size,
            training_batch_size=self.training_batch_size,
            training_metrics=dict(self.training_metrics, feature_prep_cpu_seconds=self.learner.feature_prep_cpu_seconds),
            solver_capacity_skips=self.solver_capacity_skips,
            solver_capacity_recoveries=self.solver_capacity_recoveries,
            proposal_deferrals=self.proposal_deferrals,
            proposal_deferral_seconds=self.proposal_deferral_seconds,
            proposal_deferrals_from_generation=self.proposal_deferrals_from_generation,
            proposal_deferral_depths=self.deferral_depths,
            proposal_model_version=self.proposal_version,
            model_writer=dict(requested=self.writer_backend, used=self.writer.last_sample_backend,
                              **self.writer.variant_stats(),
                              batches=dict(self.writer.sample_backends), fallbacks=self.writer.sample_fallbacks,
                              fallback_causes=dict(self.writer.sample_fallback_causes),
                              last_fallback=self.writer.last_sample_fallback),
            decoded_tokens=self.writer.decoded_tokens,
            decoder_steps=self.writer.decoder_steps,
            proposal_sources=sources,
            strategy_metrics=self.tags.summary(),
            run_id=self.run_id,
            catalog_revision=self.reader.revision,
            source_revision=self.metadata[-1]["code_revision"] if self.metadata else None,
            settings_history=self.settings_history,
            archive_transfer=self.archive_transfer,
            transfer_metrics=self.transfer_metrics.copy(),
            worker_failure_causes=self.worker_failure_causes.copy(),
            first_verified_entry=self.archive.entry_ids[0] if self.archive.entry_ids else None,
            first_verified_model_version=self.first_verified_version,
            later_proposal_model_version=self.later_proposal_version,
        )
        if self.active_start is not None:
            counts["discovery_clock"] = dict(
                from_generation=self.active_from, active_seconds=self.active_base + self.clock() - self.active_start,
                save_stalls=self.save_stalls, scope="dispatch through commit, including saves")
        if self.worker_scaler:
            counts["worker_scaling"] = self.worker_scaler.report()
        if self.timeout_receipts:
            counts["timeout_receipts"] = list(self.timeout_receipts)
        from .qualification import current_progress
        discovery = self.current_discovery.report()
        allocation = self.allocation.report()
        counts.update(current_progress(self.archive.db, self.archive.stats(), live=self.archive,
                                       events=self.current_discovery.membership))
        from .discovery_windows import coordinator_state, next_actions
        stages = dict(counts["pending_by_stage"], admission=len(self.ready_fits))
        counts["coordinator_state"] = coordinator_state(counts["verification"], stages,
                                                        self.draining, self.execution_full)
        if self.archive.points.pending:
            counts["pending_generation"] = self.archive.points.pending.generation
        counts["waiting_fits"] = len(self.ready_fits)
        counts.update(self.archive.rewrite_settings(), current_discovery=discovery,
                      rewrite_checks=self.archive.rewrite_report(),
                      discovery_policy=self.allocation.identity, allocation=allocation,
                      independent_draw_rate=allocation["rate"])
        if self.archive.detailed:
            counts["evaluation_profile"] = self.archive.profile
            if self.archive.view.exposure is not None:
                counts["learning_exposure"] = self.archive.view.exposure.report(self.archive.view.active_time())
        counts["attempt_samples"] = self.archive.attempt_samples.report()
        counts["maintenance"] = self.maintenance
        counts["reviews"] = [self.service.report(job) for job, in
                             self.archive.db.execute("SELECT id FROM review_jobs WHERE state!='complete'")]
        if self.intake_wait and not self.draining:
            counts["intake_wait"] = self.intake_wait
        counts["next_actions"] = list(next_actions(counts))
        if self.clean_source:
            counts["clean_source"] = self.clean_source
        if self.rebuild_source:
            counts["rebuild_source"] = self.rebuild_source
        return timed_summary(counts, self.elapsed())

    def report(self, summary=None, *, log=None):
        diagnostics = {}
        if self.timing.enabled:
            diagnostics["profile_solver"] = self.timing.solver.report()
            diagnostics["coordinator_timing"] = self.timing.snapshot()
            diagnostics["profile_flow"] = dict(self.workers.flow)
            diagnostics["profile_position"] = dict(catalog_pass=self.passes, usable=self.pass_usable,
                                                   released_pages=self.timing.pages, submitted=self.submitted)
            diagnostics["catalog_cost"] = json.loads(self.reader.profile_stats())
        if summary is not None and self.timing.enabled and self.shutdown_timing is not None:
            diagnostics["shutdown_timing"] = self.shutdown_timing
        if summary is None:
            # Pending includes the entire batch assigned to each occupied slot.
            # A final saved summary can predate shutdown and cannot use live queues.
            diagnostics["queued_by_stage"] = self.workers.queue_depths()
            # Include idle workers so process samples can distinguish CPU use
            # from the slots that happen to be assigned at report time.
            diagnostics["worker_pools"] = {s.process.pid: s.lane for s in self.workers.slots}
            diagnostics["worker_occupancy"] = self.workers.occupancy()
        if self.timing.handoffs is not None and (not self.worker_scaler or self.keep_handoffs):
            diagnostics["worker_handoffs"] = self.timing.handoffs.snapshot(self.workers)
        line = json.dumps(dict(
            self.progress() if summary is None else summary, **diagnostics,
            monotonic_ns=time.monotonic_ns(), unix_ns=time.time_ns(),
            active_workers=self.workers.activity(),
            example_ids=list(islice(reversed(self.archive.examples), 3)),
        ))
        if log is not None and not log.closed:
            try:
                print(line, file=log, flush=True)
            except OSError as exc:
                print(f"Progress log {log.name} failed: {exc}. Continuing with stdout.", file=sys.stderr, flush=True)
                with suppress(OSError):
                    log.close()
        print(line, flush=True)
        self.timing.heartbeat()


class SearchRestore:
    """Run the same CPU restore checks without opening a writer or starting workers."""

    restore = Run.restore
    restore_visible = Run.restore_visible

    def __init__(self, db, generation, index, snapshot, entries):
        from types import SimpleNamespace

        self.reader = self
        self.index, self.snapshot = index, snapshot
        self.archive = SimpleNamespace(db=db, generation=generation, entry_ids=range(entries))
        self.timing = CoordinatorTiming()
        self.device = torch.device("cpu")
        self.learner = Learner(self.device)
        self.writer = self.learner.writer
        self.learning_rng, self.rng = random.Random(0), random.Random(0)
        self.transfer_ready, self.decoded_pages = deque(), deque()
        self.tags = SimpleNamespace()
        self.parents, self.execution_failures = {}, Counter()

    def validate_cursor(self, cursor):
        excluded = self.snapshot["coverage"]["unavailable"]
        if cursor and cursor not in excluded and self.index.prompt(cursor) is None:
            raise ValueError("invalid catalog cursor")

    def prompt(self, entry):
        terms = self.index.prompt(entry)
        if terms is None:
            raise ValueError("unknown visible prompt")
        return json.dumps(dict(entry=entry, revision=self.snapshot["revision"], terms=terms))

    def prompt_length(self, entry):
        length = self.index.prompt_length(entry)
        if length is None:
            raise ValueError("unknown visible prompt")
        return length

    def prompt_lengths(self, entries):
        for entry in entries:
            yield entry, self.prompt_length(entry)


def open_progress_log(state):
    directory = Path(state) / "progress"
    directory.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return (directory / f"{stamp}-{uuid4().hex}.jsonl").open("x", encoding="utf-8")


def dispatch_command(args, started=None):
    try:
        if args.command == "status":
            print(json.dumps(saved_status(args.state, args.entry)))
        elif args.command == "benchmark":
            from .discovery_windows import benchmark
            print(json.dumps(benchmark(args.state, args.start, args.end)))
        elif args.command == "score-model":
            from .evidence import score_model
            print(json.dumps(score_model(Path(args.state), args.generation)))
        elif args.command == "replay":
            rows = replay(args.catalog, args.state, args.entry, generation=args.generation)
            print(json.dumps(rows))
            return int(any(r["outcome"] != "pass" for r in rows))
        else:
            stop = False

            def request_stop(*_):
                nonlocal stop
                stop = True

            signal.signal(signal.SIGINT, request_stop)
            signal.signal(signal.SIGTERM, request_stop)
            with (
                closing(Run(
                    args.catalog, args.state, args.device, fast_workers=args.fast_workers,
                    solver_workers=args.solver_workers, check_workers=args.check_workers,
                    auto_workers=args.auto_workers,
                    drain=args.drain, retry=args.retry_verification, extra_tiers=args.extra_fuel_tiers,
                    maintenance=args.maintenance, review_workers=args.review_workers, review_bytes=args.review_bytes,
                    proposal_batch_size=args.proposal_batch_size, training_batch_size=args.training_batch_size,
                    solver_fit_seconds=args.solver_fit_seconds,
                    attempt_sample_hours=args.attempt_sample_hours,
                    archive_transfer=args.archive_transfer,
                    compare_rewrites=args.compare_rewrites, guard_rewrites=args.guard_rewrites,
                    writer_backend=args.writer_backend, writer_variant=args.writer_variant,
                    started=started, stopped=lambda: stop,
                )) as run,
                run.timing.watch_stalls(),
                (open_progress_log(args.state) if args.log_progress else nullcontext()) as log,
            ):
                reported = 0
                next_report = 0.0
                saved = False
                while not stop and (args.run_seconds is None or run.clock() - run.started < args.run_seconds):
                    if run.execution_full:
                        break
                    if args.drain:
                        if run.drain_step():
                            # The final poll can settle work after a periodic save.
                            saved = False
                            break
                    else:
                        run.batch()
                    saved = run.maybe_save()
                    solved = len(run.archive.examples)
                    if run.clock() >= next_report or (solved and not reported):
                        if run.collect_results():
                            saved = False
                        run.report(log=log)
                        reported = solved
                        next_report = run.clock() + 5
                if run.execution_full:
                    print("Execution storage full. Stopping intake and attempting a checkpoint.", file=sys.stderr)
                # An hourly save can also be the exit save when no newer
                # terminal results have changed the recovery point.
                if run.finish(saved=saved) or run.timing.enabled or log is not None:
                    run.report(saved_status(args.state), log=log)
                if run.execution_full:
                    print("Verification suspended. Free disk space and resume with --retry-verification.",
                          file=sys.stderr)
                    return 1
        return 0
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        if os.environ.get("OEIS_PROFILE_TRACEBACK") == "1":
            import traceback
            traceback.print_exc()
        else:
            print(str(exc), file=sys.stderr)
        return 1
