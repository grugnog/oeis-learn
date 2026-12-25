"""One resident encoder/writer and the native discovery pipeline."""

import hashlib
import json
import os
import pickle
import random
import signal
import sqlite3
import subprocess
import sys
import time
from collections import Counter, deque
from contextlib import closing, nullcontext, suppress
from itertools import groupby, islice
from pathlib import Path
from uuid import uuid4

import torch

from . import (
    CATALOG_PAGE_SIZE, CROSS_TARGET_MODES, OPTIONAL_AUDIT_CAPACITY, DEFAULT_CHECK_WORKERS, DEFAULT_FAST_WORKERS,
    DEFAULT_PROPOSAL_BATCH_SIZE, DEFAULT_SOLVER_FIT_SECONDS, DEFAULT_SOLVER_WORKERS, DISCOVERY_ALLOCATIONS,
    DISCOVERY_SETTINGS, TRAINING_BATCH_SIZES, TRAINING_DRAW_SIZE, _native, retained, validate_solver_fit_seconds,
)
from .attribution import CROSS, OPERATIONS, Attribution, CurrentDiscovery, DiscoveryEvents, historical, origin, reference, validate, validate_history
from .learning import Learner
from .evaluation import CurrentArchive, FittedReplay
from .obligations import WorkPressure
from .matching import prepare_index, visible_parents
from .novelty import Novelty
from .tested import LIVE_CACHE
from .allocation import PolicyChange
from .state import Archive, UnsupportedBundle, replay, reconcile_draws, restore_allocation, saved_status, timed_summary
from .timing import CoordinatorTiming, RecoveryTimer, Substeps
from .workers import RecoveryInterrupted, RecoveryWorker, Workers, interrupted_audit, validate_worker_count


PROPOSAL_SOURCES = ("model", "independent", "edit", "archive_transfer")
FIT_BACKLOG_LIMIT = 96
ORDINARY_STAGES = ("fast", "visible", "admit")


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


def discovery_settings(compare_rewrites):
    return dict(DISCOVERY_SETTINGS, trial_allocations=DISCOVERY_ALLOCATIONS.copy(), new_program_fuel=_native.DEFAULT_FUEL,
                rewrite_rules=list(_native.REWRITE_RULES), comparison_rate=100 if compare_rewrites else 0)


class Run:
    ordinary_stages = ORDINARY_STAGES

    def __init__(
        self, catalog, state, device, *, fast_workers=None, solver_workers=None, check_workers=None,
        auto_workers=False,
        proposal_batch_size=DEFAULT_PROPOSAL_BATCH_SIZE, training_batch_size=TRAINING_DRAW_SIZE,
        archive_transfer=None, cross_target_mode="disabled", compare_rewrites=False, seed=None,
        solver_fit_seconds=DEFAULT_SOLVER_FIT_SECONDS,
        clock=time.monotonic, started=None, stopped=lambda: False,
        writer_backend="reference", writer_variant=None, current=False, allocation_policy=None,
        maintenance=None, review_workers=None, review_bytes=None, drain=False, retry=False, extra_tiers=0,
    ):
        self.worker_scaler = None
        if auto_workers:
            from .autoscale import StartupScaler
            from .timing import WorkerResources
            if any(n is not None for n in (fast_workers, solver_workers, check_workers)):
                raise ValueError("--auto-workers cannot be combined with fixed worker counts")
            self.worker_scaler = StartupScaler(WorkerResources.cpu_capacity() or 1)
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
        if cross_target_mode not in CROSS_TARGET_MODES:
            raise ValueError("invalid cross-target mode")
        self.cross_target_mode = "full" if current else cross_target_mode
        self.compare_rewrites = compare_rewrites
        self.archive_transfer = bool(archive_transfer)
        self.requested_transfer = archive_transfer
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
        self.current = current
        self.draining = drain
        self.retry = retry or extra_tiers
        self.extra_tiers = extra_tiers
        self.allocation_policy = allocation_policy
        if allocation_policy is not None and not current:
            raise ValueError("versioned allocations require a current run")
        self.review_options = maintenance, review_workers, review_bytes
        self.ready_fits = []
        self.archive = (CurrentArchive(self.catalog_path, state, detailed=self.timing.details, timing=self.timing) if current else
                        Archive(state, self.reader.revision, request_stateful=self.request_stateful, timing=self.timing))
        if current:
            self.archive.compare_rewrites |= compare_rewrites
        try:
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
            self.recover(seed, stopped, restore_rng)
        except BaseException:
            restore_rng()
            raise

    def recover(self, seed, stopped, restore_rng):
        rejected = None
        with self.timing.span("save_selection"):
            # A current attempt replaces the working image in place under its
            # writer lock. Legacy candidates carry their own generation rows.
            candidates = [None] if self.current else self.archive.candidates()
        while candidates:
            row = candidates[0]
            try:
                timer, bundle, summary, pending = self.restore_candidate(row, seed, stopped)
            except (RecoveryInterrupted, UnsupportedBundle, PolicyChange):
                raise
            except (ValueError, KeyError, TypeError, IndexError, AttributeError,
                    OverflowError, EOFError, pickle.UnpicklingError) as error:
                if self.current:
                    if not self.archive.generation:
                        raise
                    self.archive.previous(str(error))
                    self.elapsed_base = 0.
                    restore_rng()
                    continue
                if row is None:
                    raise
                reason = f"generation {row[0]} failed {self.recovery_stage} verification: {error}"
                if rejected:
                    raise ValueError(f"both saved bundles are unavailable: {rejected}; {reason}") from error
                if len(candidates) == 1:
                    raise ValueError(f"no validated predecessor for {reason}") from error
                print(reason, file=sys.stderr, flush=True)
                rejected = reason
                restore_rng()
                self.archive.reset_activation()
                candidates = candidates[1:]
                continue
            break

        if self.current:
            from .review import configure
            for identity, detail in self.archive.rejected:
                print(f"Rejected recovery {identity} ({detail})", file=sys.stderr, flush=True)
            self.service, self.maintenance = configure(self.archive, summary, *self.review_options)
            if self.retry:
                self.archive.retry(self.extra_tiers)
            self.service.tick(draining=self.draining)
            self.next_review = time.monotonic() + 1
        else:
            self.archive.finish_activation(rejected)
        recovered = timer.finish
        recovered("archive_examples")
        self.start_workers(bundle, summary, pending, stopped, recovered)
        self.active_start = self.clock()
        self.recovery_seconds = timer.seconds()
        self.recovery_seconds["total"] = sum(self.recovery_seconds.values())
        if self.archive_recovery_seconds:
            measured = sum(self.archive_recovery_seconds.values())
            self.archive_recovery_seconds["other"] = self.recovery_seconds["archive_examples"] - measured

    def restore_candidate(self, row, seed, stopped):
        """Recreate the learner, local RNGs, search and training pools for each attempt."""
        self.recovery_stage = "learner setup"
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
        self.recovery_stage = "membership and bundle"
        if self.current:
            gen = self.archive.generation
            saved = self.archive.saved or {}
            bundle, summary = saved.get("bundle"), saved.get("summary")
            self.archive.saved = None
            if gen and (not bundle or not summary or summary["save_generation"] != gen
                        or bundle["learner"]["version"] != summary["model_version"]
                        or summary["sequences_solved"] != len(self.archive.entry_ids)):
                raise ValueError("inconsistent saved learner and publication")
        else:
            gen, bundle, summary = self.archive.select(row)
        recovered("select_checkpoint")
        self.recovery_stage = "search metadata"
        self.novelty = Novelty((bundle or {}).get("random_proposals"))
        self.solver_work_limit = _native.solver_work_limit()
        self.probed_layouts = {}
        self.index_info = (summary or {}).get("visible_index")
        self.match_metrics = dict.fromkeys(("grounded", "same_probes", "alternate_probes", "extra_indices",
            "examined", "truncated", "failed_layouts", "recipient_read_errors", "exact_hits", "checks_submitted",
            "checks_completed", "archived_skips", "pending_skips", "capacity_skips", "fanout_skips"), 0)
        self.match_metrics.update((summary or {}).get("matching_metrics", {}))
        self.recipient_audits = (summary or {}).get("recipient_audits") or dict(from_generation=gen + 1,
            **{lane: dict(submitted=0, completed=0, first_full=0) for lane in ("reserved", "general")})
        self.worker_failure_causes = (summary or {}).get("worker_failure_causes") or dict(
            from_generation=gen + 1, solver_wall_timeout=0, stateful_wall_timeout=0, worker_loss=0, handler_error=0)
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
        self.ordinary_stages = ("fast", "evaluation") if self.current else ORDINARY_STAGES
        self.deferral_depths = prior.get("proposal_deferral_depths", {})
        if set(self.deferral_depths.get("totals", {})) != set(self.ordinary_stages):
            self.deferral_depths = dict(from_generation=gen + 1, samples=0,
                                        totals=dict.fromkeys(self.ordinary_stages, 0), last=None)
        self.next_deferral_depth_sample = self.started
        self.run_id = prior.get("run_id") or uuid4().hex
        # Derive an independent stream without consuming a model or search draw.
        # Old saves establish their stream at the first restored RNG state.
        if self.current:
            state = bundle["rng"]["search"] if bundle else self.rng.getstate()
            self.retry_seed = (bundle or {}).get("retry_seed", hashlib.sha256(
                json.dumps(state, separators=(",", ":")).encode()).hexdigest())
            if not isinstance(self.retry_seed, str) or len(self.retry_seed) != 64:
                raise ValueError("invalid subset retry seed")
            bytes.fromhex(self.retry_seed)
        self.tags = Attribution(prior, gen)
        self.settings_history = list(prior.get("settings_history", []))
        settings = dict(archive_transfer=self.archive_transfer, cross_target_matching=self.cross_target_matching,
                        fast_workers=self.fast_workers, solver_workers=self.solver_workers, check_workers=self.check_workers,
                        proposal_batch_size=self.proposal_batch_size, training_batch_size=self.training_batch_size,
                        solver_fit_seconds=self.solver_fit_seconds, **discovery_settings(self.compare_rewrites))
        self.allocation = None
        if self.current:
            seed_state = bundle["rng"]["search"] if bundle else self.rng.getstate()
            self.allocation, self.archive_transfer = restore_allocation(
                bundle, prior, seed_state, self.allocation_policy, self.requested_transfer)
            settings.update(self.archive.rewrite_settings(), archive_transfer=self.archive_transfer,
                            discovery_policy=self.allocation.identity, allocation=self.allocation.report()["policy"],
                            independent_draw_rate=self.allocation.policy.independent_floor)
            settings.pop("trial_allocations", None)
            self.current_discovery = CurrentDiscovery(self.archive.db)
        if self.cross_target_mode == "visible-only":
            # Only this mode needs more than the saved on/off field to distinguish it.
            settings["cross_target_mode"] = self.cross_target_mode
            self.match_metrics.setdefault("policy_skips", 0)
        if self.worker_scaler:
            settings["auto_workers"] = True
        if not self.settings_history or self.settings_history[-1]["settings"] != settings:
            self.settings_history.append(dict(from_generation=gen + 1, settings=settings))
        saved_sources = (summary or {}).get("proposal_sources", {})
        self.proposal_sources = {
            source: dict(saved_sources.get(source, {"submitted": 0, "first_full_solves": 0}))
            for source in PROPOSAL_SOURCES
        }
        pending = []
        with RecoveryWorker(self.catalog_path, stopped, timing=self.timing) as recovery:
            if bundle is not None:
                self.recovery_stage = "learner and search"
                pending = self.restore(bundle, summary, recovery)
            recovered("restore_search")
            self.recovery_stage = "archive activation"
            with self.timing.span("archive_activation"):
                self.archive_recovery_seconds = {} if self.current else self.archive.activate(gen, recovery)
            with self.timing.span("restore_loops"):
                self.pending_probes = [] if self.current else self.archive.restore_loops((bundle or {}).get("loop_pool"))
        self.recovery_stage = "novelty"
        with self.timing.span("novelty_attach"):
            self.novelty.attach(self.archive)
        self.recovery_stage = "discovery metadata"
        self.events = DiscoveryEvents((bundle or {}).get("discovery_events"))
        for entry, band in ({} if self.current else self.archive.initial_bands).items():
            self.events.inherit(entry, band)
        clock_state = prior.get("discovery_clock", {})
        self.active_base = clock_state.get("active_seconds", 0.)
        self.active_from = clock_state.get("from_generation", gen + 1)
        self.save_stalls = clock_state.get("save_stalls", 0.)
        return timer, bundle, summary, pending

    def start_workers(self, bundle, summary, pending, stopped, recovered):
        index_path = None
        if self.cross_target_matching and not self.current:
            index_path, self.index_info = prepare_index(self.catalog_path, self.archive.root, self.reader.revision, stopped)
        recovered("visible_index")
        self.donors = _native.DonorIndex() if self.archive_transfer else None
        if self.donors is not None:
            for entry in self.archive.entry_ids:
                terms, _, _ = self.archive.training_rows[entry][0]
                self.donors.add(entry, terms)
        recovered("donor_index")
        meta = provenance()
        if any(meta.values()) and (not self.metadata or self.metadata[-1] != meta):
            self.metadata.append(meta)
        self.workers = Workers(
            self.catalog_path, fast_workers=self.fast_workers, solver_workers=self.solver_workers,
            check_workers=self.check_workers, index_path=index_path, on_verified=self.verified,
            on_failures=self.execution_failures.update, solver_fit_seconds=self.solver_fit_seconds,
            run_id=self.run_id, timing=self.timing,
        )
        if self.worker_scaler:
            from .handoffs import Handoffs
            self.keep_handoffs = self.timing.handoffs is not None
            self.timing.handoffs = Handoffs(window_s=self.worker_scaler.window_s, detailed=self.keep_handoffs)
            self.workers.timing = self.timing
        if self.current and self.timing.handoffs is not None:
            self.archive.ledger.observe_waits(self.timing.handoffs)
        self.workers.tested_path = str(self.archive.root / "cache.sqlite" if self.current else self.archive.lineage.directory / LIVE_CACHE)
        if self.current and self.timing.enabled:
            self.archive.solver_profile = self.timing.solver
        self.workers.tested_metrics.update((summary or {}).get("tested_signatures", {}))
        self.workers.ordinary_since_optional = (bundle or {}).get("pending_search", {}).get("ordinary_since_optional", 0)
        with self.timing.span("pending_dispatch"):
            for stage, job in pending:
                if stage == "visible":
                    self.assign_probe(job)
                self.workers.submit(stage, job)
        for entry, structure in self.pending_probes:
            self.request_stateful(entry, structure)
        recovered("workers_and_pending")

    def restore_visible(self, bundle, recovery):
        search = bundle["pending_search"]
        self.parents.clear()
        self.counts = _native.BestCounts()
        for group in retained.batches(search, self.timing):
            for entry, raw in recovery.prompts(group):
                if entry in self.parents:
                    raise ValueError("incompatible visible parent references")
                try:
                    length = len(json.loads(raw)["terms"])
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
                    length = len(json.loads(recovery.prompt(entry))["terms"])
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
            self.probed_layouts = search.get("probed_layouts", {})
            if not 0 <= search.get("ordinary_since_optional", 0) <= 8:
                raise ValueError("invalid checker schedule")
            ready = search.get("transfer_ready", [])
            if len(ready) > 64:
                raise ValueError("oversized transfer queue")
            for req in ready:
                if req["prompt"] != json.loads(recovery.prompt(req["prompt"]["entry"])):
                    raise ValueError("incompatible transfer recipient")
                _native.tokens(req["structure"])
                validate(req["origin"])
            self.transfer_ready.extend(ready)
            self.submitted = search.get("submitted", self.ordinal)
            self.tags.milestones = search.get("milestones", {})
            self.tags.coverage = search.get("coverage", {})
            self.decoded_history = search.get("decoded_history", {})
            if type(self.submitted) is not int or not 0 <= self.submitted <= self.ordinal:
                raise ValueError("invalid proposal submission total")
            if any(type(bitset) is not int or not 0 < bitset < (1 << len(OPERATIONS))
                   for bitset in self.tags.coverage.values()):
                raise ValueError("invalid strategy coverage")
            for history in self.tags.milestones.values():
                validate_history(history)
            for history in self.decoded_history.values():
                validate_history(history)
            self.pass_usable = search.get("pass_usable", int(bool(self.cursor)))
            self.source_errors = search.get("source_errors", 0)
            self.last_source_error = search.get("last_source_error")
            self.ready_fits = search.get("ready_fits", [])
            self.learn_due = search["learn_due"]
            pending = search.get("pending_training_examples", 0)
            if type(pending) is int:  # A single pending draw is stored as an integer.
                pending = [pending] if pending else []
            if self.current:
                pending = reconcile_draws(pending, len(self.archive.entry_ids))
            max_draw = min(TRAINING_DRAW_SIZE, summary["sequences_solved"])
            if (not isinstance(pending, list) or len(pending) >= max(TRAINING_BATCH_SIZES) // TRAINING_DRAW_SIZE
                    or any(type(size) is not int or not 1 <= size <= max_draw for size in pending)):
                raise ValueError("invalid pending training draws")
            self.pending_training_draws = pending
            self.proposal_version = search.get("proposal_version")
            if continuation:
                pages, = continuation
                if (not isinstance(pages, list) or not pages or type(self.proposal_version) is not int
                        or not 0 <= self.proposal_version <= self.writer.version):
                    raise ValueError("incompatible decoded proposal continuation")
                for page in pages:
                    if not isinstance(page, list) or not 1 <= len(page) <= CATALOG_PAGE_SIZE:
                        raise ValueError("incompatible decoded proposal page")
                    for prompt, structure in page:
                        if prompt != json.loads(recovery.prompt(prompt["entry"])):
                            raise ValueError("incompatible decoded proposal prompt")
                        _native.tokens(structure)
                    self.decoded_pages.append(page)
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
            cross_keys = set()
            reserved_recipients = set()
            for stage, job in pending:
                cursor, prompt, subset = job["cursor"], job["prompt"], job["subset"]
                if (stage not in {"fast", "solver", "visible", "admit", "cross_admit"}
                        or type(cursor) is not int or not 0 < cursor <= self.ordinal or cursor in seen
                        or ("retry_position" in job and (type(job["retry_position"]) is not int
                            or not 0 <= job["retry_position"] < len(prompt["terms"])
                            or job.get("origin", {}).get("operation") != "stateful_mutation"))
                        or type(job.get("fast_only", False)) is not bool
                        or type(job.get("reserved", False)) is not bool
                        or type(job.get("compare_rewrites", False)) is not bool
                        or (job.get("reserved") and stage != "cross_admit")
                        or ("proposal_source" in job and job["proposal_source"] not in PROPOSAL_SOURCES)
                        or prompt != json.loads(recovery.prompt(prompt["entry"]))
                        or not isinstance(subset, list) or not subset
                        or any(type(i) is not int or not 0 <= i < len(prompt["terms"]) for i in subset)
                        or subset != sorted(set(subset))):
                    raise ValueError("incompatible pending job")
                if "origin" in job:
                    validate(job["origin"])
                    edits = job["origin"].get("edits")
                    if edits and edits[-1]["structure"] != job["structure"]:
                        raise ValueError("pending chain has a different final child")
                if "probe_serial" in job and (type(job["probe_serial"]) is not int or
                        not 0 < job["probe_serial"] <= self.match_metrics["grounded"]):
                    raise ValueError("invalid matching probe serial")
                if stage == "cross_admit":
                    tags = job["origin"]
                    if (tags["route"] != CROSS or tags["source_entry"] == prompt["entry"]
                            or not 0 < tags["source_cursor"] < cursor):
                        raise ValueError("invalid recipient audit origin")
                    self.reader.validate_cursor(tags["source_entry"])
                    key = Workers.audit_key(prompt["entry"], job["fit"])
                    if key in cross_keys or len(cross_keys) == OPTIONAL_AUDIT_CAPACITY:
                        raise ValueError("incompatible pending recipient audits")
                    cross_keys.add(key)
                    if job.get("reserved"):
                        entry = prompt["entry"]
                        if entry in reserved_recipients or len(reserved_recipients) == DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]:
                            raise ValueError("incompatible pending recipient reservation")
                        reserved_recipients.add(entry)
                seen.add(cursor)
                tokens = _native.tokens(job["structure"])
                if self.current and stage not in ("fast", "solver"):
                    raise ValueError("unconverted pending fit")
                if stage in {"visible", "admit", "cross_admit"}:
                    fit = job["fit"]
                    if (fit["outcome"] != "fitted" or not isinstance(fit["ground"], str)
                            or _native.tokens(fit["structure"]) != tokens):
                        raise ValueError("incompatible pending fit")
                    _native.validate_assignment(fit["structure"], fit["assignment"], fit["ground"],
                                                json.dumps(job["executable"]) if stage in {"admit", "cross_admit"} else None)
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
        draws = self.pending_training_draws
        if self.current:
            draws = reconcile_draws(draws, len(self.archive.entry_ids))
        if self.decoded_pages:
            # The catalog cursor has read ahead. Older readers that only handle a
            # three-part position must reject this save instead of skipping rows.
            position += (list(self.decoded_pages),)
        with self.timing.span("capture_loops"):
            loop_pool = None if self.current else self.archive.capture_loops(self.workers.pending_probes())
        return dict(
            **(dict(allocation=self.allocation.snapshot(), retry_seed=self.retry_seed) if self.current else {}),
            discovery_events=self.events.snapshot(),
            loop_pool=loop_pool,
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
                pending_training_examples=sum(draws) if len(draws) <= 1 else draws.copy(),
                submitted=self.submitted,
                transfer_ready=list(self.transfer_ready),
                probed_layouts=self.probed_layouts,
                ordinary_since_optional=self.workers.ordinary_since_optional,
                milestones=self.tags.milestones,
                coverage=self.tags.coverage,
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

    def save(self):
        # Release the captured bundle before the next stall deadline starts.
        with self.timing.checkpoint(self.archive.generation + 1):
            self._publish_checkpoint()
        if self.timing.enabled:
            self.timing.publications[-1]["trigger"] = "exit" if getattr(self, "_finishing", False) else "periodic"

    def _publish_checkpoint(self):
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
            if self.current and self.active_start is not None:
                def clock_at_commit():
                    end = self.clock()
                    return dict(progress["discovery_clock"],
                                save_stalls=self.save_stalls + end - saving,
                                active_seconds=self.active_base + end - self.active_start)
                self.archive.points.clock_at_commit = clock_at_commit
            self.archive.publish(bundle, progress, self.elapsed)
        self.timeout_receipts.clear()
        self.last_save = self.clock()
        if self.active_start is not None:
            self.save_stalls += self.last_save - saving

    @property
    def execution_full(self):
        return self.current and self.archive.storage_blocked

    def drain_step(self):
        """Finish saved proposals and review work, preserving a finite intake watermark."""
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
        # Neither the first save nor a late worker result should rearm the
        # timer while draining, publishing again or reporting the final state.
        self.timing.stop_watchdog()
        self._finishing = True
        started = time.monotonic_ns()
        publication_ns = 0

        def publish():
            nonlocal publication_ns
            before = time.monotonic_ns()
            self.save()
            publication_ns += time.monotonic_ns() - before

        if not saved or self.collect_results():
            publish()
        # A worker can time out during publication. Stop the watchdogs before deciding
        # whether the recovery point needs a timeout receipt.
        results = self.workers.quiesce()
        if results:
            self.accept_results(results)
            publish()
        self.shutdown_timing = dict(publication_seconds=publication_ns / 1e9,
                                    drain_seconds=(time.monotonic_ns() - started - publication_ns) / 1e9)
        return bool(results)

    def maybe_save(self):
        if self.clock() - self.last_save >= 3600.0:
            self.save()
            return True
        return False

    @property
    def cross_target_matching(self):
        return self.cross_target_mode != "disabled"

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        try:
            if kind is None:
                self.finish()
        finally:
            self.close()

    def close(self):
        self.timing.stop_watchdog()
        try:
            self.workers.close()
        finally:
            self.archive.close()

    def page(self, *, wrap=True):
        pages = self.catalog_pages(1, wrap=wrap)
        return pages[0] if pages else None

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

    def transfer_available(self, entry, *, followups=True):
        return self.archive_transfer and (
            followups and bool(self.transfer_ready) or len(self.archive.entry_ids) > int(entry in self.archive.examples))

    def related_edit(self, prompt, proposals):
        """Pin the donor and model at selection, then return an unbound refit."""
        from . import related
        from .attribution import related_origin

        archive = self.archive
        generation = archive.publisher.generation
        version = self.writer.version if self.proposal_version is None else self.proposal_version
        if version != self.writer.version:
            raise ValueError("stale related writer proposal")
        search = getattr(self, "related", None)
        if search is None or search.generation != generation:
            with self.timing.span("related_refresh"):
                self.related = search = related.live_search(archive, self.learner, generation, search)
        with self.timing.span("related_query"):
            rows = search.live(prompt, proposals)["results"]
            if not rows:
                return None
            row = rows[0]
            if archive.publisher.generation != generation:
                raise ValueError("membership changed during transfer")
            donor = search.dispatch(row, prompt, related.live_membership(archive, generation),
                                    self.learner, model_version=version)
            proof = archive.publisher.verdict(search.receipts[donor.id], supporting_only=True)
            parent = retained.donor_parent(proof, archive.db)
            tags = related_origin(row, prompt["entry"], generation, parent, self.tags.milestones)
            tags["retrieval"]["writer_proposals"] = list(proposals)
            return retained.refit_request(parent, donor.structure, tags), tags

    def edit_proposals(self, prompts, rows, *, forced=None, proposals=None):
        inputs, pending, edits = [], [], {}
        accumulator_rows, refine_rows, retry_positions = [], [], {}
        for i in rows:
            prompt = prompts[i]
            entry = prompt["entry"]
            if forced:
                selected = forced[i] == "related"
            elif self.current:
                selected = self.allocation.transfer(enabled=self.archive_transfer,
                                                    available=self.transfer_available(entry))
            else:
                selected = self.archive_transfer and self.rng.randrange(8) == 0
            if self.archive_transfer:
                self.transfer_metrics["eligible_slots"] += 1
                if selected:
                    self.transfer_metrics["selected_slots"] += 1
                    # A released related opportunity belongs to this prompt.
                    # Only ordinary transfer service may consume a follow-up.
                    if self.transfer_ready and not forced:
                        req = self.transfer_ready.popleft()
                        prompt = req["prompt"]
                        tags = dict(req["origin"], operation="transfer_mutation",
                                    earlier=self.tags.milestones.get(prompt["entry"], {}))
                        if self.current:
                            for key in ("refit", "retry"):
                                tags.pop(key, None)
                        inputs.append((req["structure"], len(prompt["terms"]), self.rng.getrandbits(64), False))
                        pending.append((i, prompt, tags))
                        self.transfer_metrics["mutations"] += 1
                        continue
                    if self.current and forced:
                        selected = self.related_edit(prompt, [proposals[i]] if proposals and proposals[i] else [])
                        if selected:
                            structure, tags = selected
                            self.transfer_metrics["donor_hits"] += 1
                            self.transfer_metrics["refits"] += 1
                            edits[i] = prompt, (structure, None), tags
                            continue
                        self.allocation.counts["unused_after_release"] += 1
                        continue
                    seed = self.rng.getrandbits(64)
                    donor = self.donors.choose(entry, prompt["terms"], seed)
                    if donor is not None:
                        structure = self.rng.choice(sorted(self.archive.examples[donor]))
                        with self.timing.span("donor_parent"):
                            archived = self.archive.donor_parent(donor, structure)
                        tags = origin("transfer_refit", self.tags.milestones.get(entry), archived)
                        if self.current:
                            tags["donor_seed"] = seed
                            structure = retained.refit_request(archived, structure, tags)
                        self.transfer_metrics["donor_hits"] += 1
                        self.transfer_metrics["refits"] += 1
                        edits[i] = prompt, (structure, None), tags
                        continue
            if forced and selected:
                self.allocation.counts["unused_after_release"] += 1
                continue
            parent = self.parents[entry].choose(self.rng)
            if self.current and (refit := parent.get("refit")) and any(
                    (refit["version"], rule) in self.archive.revoked for rule in refit["trace"]):
                # Mutations as well as refits must start from a sound AST. Keep
                # the visible score, but never feed the revoked shape to edits.
                parent = dict(parent, structure=refit["structure"],
                              assignment=refit["preconditions"]["assignment"])
                parent.pop("reference", None)
                parent.pop("refit")
            job = ((parent["structure"], len(prompt["terms"]), self.rng.getrandbits(64), False)
                   if forced else self.edit_input(prompt, parent))
            op = "constant_refit" if job[-1] else "expression_mutation"
            stateful = not job[-1] and (bool(forced) or (
                self.allocation.stateful() if self.current else self.rng.getrandbits(3) == 0))
            refine = False
            if stateful:
                score = parent["score"]
                refine = "(loop " in parent["structure"] and 0 < score["exact"] < len(prompt["terms"])
                op = "stateful_mutation"
            tags = self.child_origin(op, entry, parent)
            if self.current and job[-1]:
                job = (retained.refit_request(parent, job[0], tags), *job[1:])
            if self.current and not job[-1] and not forced:
                kind = "refine" if refine else "insert" if stateful else "expression"
                steps = self.allocation.chain(kind)
                if steps:
                    tags["edit_parent"] = dict(structure=parent["structure"], assignment=parent["assignment"])
                    edits[i] = prompt, self.allocation.edit(job[0], steps, tags, job[1]), tags
                    continue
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
            if change is not None and self.current:
                kind = ("refit" if job[-1] else "refine" if i in retry_positions else
                        "insert" if tags["operation"] == "stateful_mutation" else "expression")
                tags["operator"] = dict(kind=kind, structure=job[0], seed=job[2])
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
        version = self.writer.version if self.proposal_version is None else self.proposal_version
        if self.current and tags and tags["operation"] == "transfer_refit" and "retrieval" in tags:
            retrieval = tags["retrieval"]
            if (version != retrieval["version"] or version != self.writer.version
                    or retrieval["target"] != prompt["entry"]
                    or retrieval["generation"] != self.archive.publisher.generation):
                raise ValueError("stale related submission")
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
        if self.current:
            job["model_version"] = version
        self.workers.submit("fast", job)

    def accept_results(self, results):
        def after_publication():
            # A failure, proposal or solver result is an ordering boundary.
            # Never submit downstream work under a tentative publication.
            for batch, rows in groupby(results, key=lambda row: "evaluation" in row[1] and row[3] is None):
                if batch:
                    replies = [(job, result) for _, job, result, _ in rows]
                    # Only an evaluation-only poll can safely refill before
                    # handling fits, operator requests or shutdown.
                    refill = None
                    if (isinstance(results, list) and len(replies) == len(results) and not self.ready_fits
                            and not self.draining and not getattr(self, "_finishing", False)
                            and time.monotonic() < self.next_review):
                        refill = self.workers, self.check_workers
                    self.archive.complete_batch(replies, refill=refill)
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
                if self.current and stage in ("fast", "solver"):
                    self.allocation.counts["fit_attempts"] += 1
                    self.allocation.counts["timeouts" if "timeout" in cause else "fit_failures"] += 1
                selected = job.get("audit_selected", {})
                completed = selected.get("completed_audit")
                retrying = False
                if stage in ("admit", "cross_admit") and "executable" in job and completed is None:
                    self.archive.record_audit(interrupted_audit(job, stage, cause))
                    if selected.get("comparing") and "rewrite_fallback" not in job:
                        self.events.events["retries"] += 1
                        retry = dict(job, rewrite_fallback=selected["rewrite"])
                        for field in ("audit_selected", "confirmed_indices", "audit_source", "projection_receipt"):
                            retry.pop(field, None)
                        self.workers.submit(stage, retry)
                        retrying = True
                if stage in ("fast", "solver", "visible", "admit", "cross_admit"):
                    test_stage = ("extension" if completed is not None else "comparison" if selected.get("comparing") else
                                  "qualification" if stage in ("admit", "cross_admit") else
                                  "visible" if stage == "visible" else "fit")
                    self.workers.tested_metrics[test_stage + ".transient"] += 1
                self.worker_failure_causes[cause] = self.worker_failure_causes.get(cause, 0) + 1
                self.worker_failures += 1
                self.execution_failures["worker_failure"] += 1
                if completed is None:
                    if self.timing.enabled and not retrying and stage in ("visible", "admit", "cross_admit"):
                        self.timing.solver.pending.pop(job["cursor"], None)
                    continue
                self.workers.publish_audit(stage, job, completed)
            if stage == "stateful":
                if result:
                    self.archive.record_stateful(job["cursor"], job["structure"], job["audit_id"])
            elif stage in ("fast", "solver"):
                outcome = result["outcome"]
                if self.current:
                    self.allocation.counts[stage + "_calls"] += 1
                    if outcome != "needs_solver":
                        self.allocation.counts["fit_attempts"] += 1
                        self.allocation.counts["fitted"] += outcome == "fitted"
                transfer = job.get("proposal_source") == "archive_transfer"
                if transfer and stage == "solver" and outcome == "fitted":
                    self.transfer_metrics["solver_fits"] += 1
                if outcome in {"invalid_source", "invalid_operation", "resource_exhausted", "indeterminate"}:
                    self.execution_failures[outcome] += 1
                if outcome == "needs_solver":
                    if job.get("fast_only") and self.workers.depth("fast", "solver") >= FIT_BACKLOG_LIMIT:
                        if self.workers.depth("solver") >= self.solver_workers:
                            self.solver_capacity_skips += 1
                            if self.current:
                                self.allocation.counts["solver_deferrals"] += 1
                                self.allocation.counts["fit_attempts"] += 1
                            if transfer:
                                self.transfer_metrics["solver_capacity_skips"] += 1
                            continue
                        self.solver_capacity_recoveries += 1
                    self.workers.submit("solver", job)
                elif (outcome in {"inconsistent", "invalid_operation", "resource_exhausted"} and len(job["subset"]) > 1
                      and len(job["subset"]) == len(job["prompt"]["terms"])):
                    # A failed full fit has no assignment to edit yet. Give this
                    # cursor one proper subset, then score any fit on every term.
                    seed = None
                    if "retry_position" in job:
                        subset = [job["retry_position"]]
                    else:
                        # Per-request sampling survives a different completion
                        # order and never advances the model's proposal stream.
                        rng = self.rng
                        if self.current:
                            seed = f'subset/v1/{self.retry_seed}/{job["cursor"]}'
                            rng = random.Random(seed)
                        size = rng.randrange(1, len(job["subset"]))
                        subset = sorted(rng.sample(job["subset"], size))
                    if self.timing.enabled:
                        self.timing.counters["proposal.subset_retry." + stage] += 1
                    if self.current:
                        self.allocation.counts["subset_retries"] += 1
                        retry = dict(stage=stage, outcome=outcome, seed=seed, subset=subset,
                                     solver_fit_seconds=self.solver_fit_seconds, solver_work_limit=self.solver_work_limit)
                        job = dict(job, origin=dict(job["origin"], retry=True), fit_retry=retry)
                    self.workers.submit(stage, dict(job, subset=subset))
                elif self.current:
                    retry = job.get("fit_retry")
                    subset = job["subset"]
                    if retry is None and job["origin"].get("retry"):
                        # Pending jobs from earlier checkpoints carried the
                        # chosen positions, but no cause or random seed.
                        retry = dict(legacy=True, subset=subset, seed=None, stage=None, outcome=None)
                    initial = list(range(len(job["prompt"]["terms"]))) if retry else subset
                    inputs = dict(structure=job["structure"], initial_subset=initial, subset=subset,
                                  retry_position=job.get("retry_position"), retry=retry,
                                  fast_only=job.get("fast_only", False), solver_fit_seconds=self.solver_fit_seconds,
                                  solver_work_limit=self.solver_work_limit)
                    self.ready_fits.append(dict(
                        run=self.run_id, cursor=job["cursor"], entry=job["prompt"]["entry"], origin=job["origin"],
                        model_version=job["model_version"], solver=stage, policy=self.allocation.identity,
                        rng_ref=None, fit_inputs=inputs, structure=result.get("structure") or job["structure"],
                        assignment=result["assignment"] if result["ground"] is not None else None))
                    if outcome == "inconsistent":
                        self.schedule_mutation(job)
                elif result["ground"] is not None:
                    visible_job = dict(job, fit=result)
                    self.assign_probe(visible_job)
                    self.workers.submit("visible", visible_job)
                elif outcome == "inconsistent":
                    self.schedule_mutation(job)
            elif stage == "visible":
                exe, score, *probe = result
                failures = score.pop("failures", {})
                self.execution_failures.update(failures)
                entry = job["prompt"]["entry"]
                tags = job.get("origin") or historical(job.get("proposal_source"))
                self.record_visible(entry, job["fit"], score, tags, job["cursor"])
                visible_counts.append((entry, score["exact"]))
                if "origin" in job and len(score["match_mask"]) == 20:
                    row = self.tags.rows[job["origin"]["operation"]]
                    row["scored_20"] += 1
                    row["hits_20"] += int(score["exact"] == 20)
                full = all(score["match_mask"])
                if full:
                    self.workers.submit("admit", dict(job, executable=exe, compare_rewrites=self.compare_rewrites))
                elif sum(failures.values()) < len(score["match_mask"]):
                    self.schedule_mutation(job)
                if probe:
                    self.accept_hits(job, exe, probe[0], visible_counts)
                if self.timing.enabled:
                    self.timing.solver.visible(job["cursor"], full)
            elif stage == "cross_admit":
                lane = "reserved" if job.get("reserved") else "general"
                self.recipient_audits[lane]["completed"] += 1
                self.match_metrics["checks_completed"] += 1

        if self.current:
            self.advance_evaluation(visible_counts)
        if visible_counts:
            self.counts.update(visible_counts)

    def advance_evaluation(self, visible_counts):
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
        first = not self.archive.entry_ids
        changed, prior = self.archive.refresh()
        if changed:
            if first and self.archive.entry_ids:
                self.first_verified_version = self.writer.version
            if self.donors is not None:
                if any(entry not in self.archive.examples for entry in prior):
                    self.donors = _native.DonorIndex()
                    additions = self.archive.entry_ids
                else:
                    additions = [e for e in changed if e not in prior and e in self.archive.examples]
                for entry in additions:
                    self.donors.add(entry, self.archive.training_rows[entry][0][0])
            self.learn_due = True
        if self.execution_full:
            return
        if self.ready_fits:
            n = len(self.ready_fits)
            while n:
                try:
                    self.archive.enqueue(self.ready_fits[:n])
                except WorkPressure:
                    self.archive.count(pressure_events=1)
                    if n == 1 and not self.archive.ledger.pending() and not self.archive.feedback_ready():
                        if self.draining:
                            break
                        raise
                    n //= 2
                else:
                    del self.ready_fits[:n]
                    break
        if not getattr(self, "_finishing", False):
            if time.monotonic() >= self.next_review:
                self.service.tick(draining=self.draining)
                self.next_review = time.monotonic() + 1
            # Leave undispatched continuations cancelable in the ledger.
            self.archive.dispatch_training(self.workers, self.check_workers)

    def assign_probe(self, job):
        if self.cross_target_matching and "probe_serial" not in job:
            self.match_metrics["grounded"] += 1
            job["probe_serial"] = self.match_metrics["grounded"]

    def reserve_recipient_hits(self, hits, fit, room):
        reserved = self.workers.reserved_recipients
        priority, rest, selected = [], [], set()
        for terms, entries in hits:
            for entry in entries:
                eligible = (len(priority) < room and len(terms) == 20 and entry not in reserved
                            and entry not in selected and entry not in self.archive.examples
                            and self.workers.audit_key(entry, fit) not in self.workers.pending_audits)
                if eligible:
                    selected.add(entry)
                    priority.append((terms, [entry], True))
                else:
                    rest.append((terms, [entry], False))
        return priority + rest

    def accept_hits(self, job, executable, probe, visible_counts):
        hits, layouts = probe.pop("hits"), probe.pop("layouts")
        self.probed_layouts.update(layouts)
        for key, value in probe.items():
            self.match_metrics[key] += value
        if not hits:
            return
        scheduled = 0
        outstanding = self.workers.depth("cross_admit")
        available = OPTIONAL_AUDIT_CAPACITY - outstanding
        fit = job["fit"]
        producer = job.get("origin") or historical(job.get("proposal_source"))
        parent_tags = dict(producer, route=CROSS)
        encode = retained.perfect_encoder()
        reserved_cap = DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]
        reserved_count = len(self.workers.reserved_recipients)
        general = outstanding - reserved_count
        general_cap = OPTIONAL_AUDIT_CAPACITY - reserved_cap
        room = min(available, reserved_cap - reserved_count)
        ordered = self.reserve_recipient_hits(hits, fit, room) if room > 0 else (
            (terms, entries, False) for terms, entries in hits)
        for terms, entries, reserved in ordered:
            length = len(terms)
            perfect = None
            self.match_metrics["exact_hits"] += len(entries)
            for entry in entries:
                if perfect is None:
                    perfect = retained.perfect_score(length)
                self.record_visible(entry, fit, perfect, parent_tags, job["cursor"], encode)
                visible_counts.append((entry, length))
                if self.cross_target_mode == "visible-only":
                    disposition = "policy_skips"
                elif self.workers.audit_key(entry, fit) in self.workers.pending_audits:
                    disposition = "pending_skips"
                elif scheduled >= 4:
                    disposition = "fanout_skips"
                elif scheduled >= available or (not reserved and general >= general_cap):
                    disposition = "capacity_skips"
                else:
                    self.ordinal += 1
                    prompt = dict(revision=job["prompt"]["revision"], entry=entry, terms=terms)
                    tags = dict(parent_tags, source_cursor=job["cursor"], source_entry=job["prompt"]["entry"],
                                earlier=self.tags.milestones.get(entry, {}))
                    recipient = dict(cursor=self.ordinal, fit=fit, structure=fit["structure"], executable=executable,
                                     compare_rewrites=self.compare_rewrites,
                                     origin=tags, prompt=prompt, subset=list(range(length)))
                    if "proposal_source" in job:
                        recipient["proposal_source"] = job["proposal_source"]
                    if reserved:
                        recipient["reserved"] = True
                    self.recipient_audits["reserved" if reserved else "general"]["submitted"] += 1
                    self.workers.submit("cross_admit", recipient)
                    if self.timing.enabled:
                        self.timing.solver.recipient(job["cursor"], recipient["cursor"])
                    scheduled += 1
                    general += int(not reserved)
                    disposition = "checks_submitted"
                self.match_metrics[disposition] += 1
                if self.timing.enabled:
                    self.timing.counters["recipient." + disposition] += 1
                if self.timing.handoffs is not None:
                    seen = self.timing.handoffs.selected if disposition == "checks_submitted" else self.timing.handoffs.skipped
                    seen.add(entry)

    def record_visible(self, entry, fit, score, tags, cursor, encode=None):
        milestone = retained.remember(self.parents, entry, fit, score, tags, self.counts.get(entry), encode)
        self.tags.partial(entry, tags["operation"], score, cursor, milestone)

    def verified(self, discovery, *, source=None):
        """Publish the audit and, when profiling, identify the first solution for this entry."""
        first = not self.archive.entry_ids
        previous_full = self.archive.full
        entry = discovery["entry"]
        first_for_entry = entry not in self.archive.examples
        tags = discovery.get("origin") or historical(source)
        qualification = discovery["qualification"]
        if self.timing.enabled:
            # Keep the old row alive until we remove its sampling credit.
            # Its identity must not be recycled during replacement.
            structure = discovery["structure"]
            old = self.archive.examples.get(entry, {}).get(structure)
        accepted = self.archive.accept(dict(discovery, origin=tags))
        if self.timing.enabled:
            current = self.archive.examples[entry][structure] if qualification["eligible"] else None
            new_entry = entry not in self.events.best
            self.timing.qualifications.publication(tags, old, current, first_for_entry, not new_entry)
            self.timing.counters["accepted" if accepted else "not_accepted"] += 1
            self.timing.counters["eligible" if qualification["eligible"] else "ineligible"] += 1
        if not qualification["eligible"]:
            return  # Hidden failures do not influence parent selection or correction.
        full = qualification["band"] in ("100-999", "1000-10001")
        self.events.record(entry, qualification["band"], tags, source)
        self.tags.passed(entry, tags, full=full, first=first_for_entry, accepted=accepted)
        if accepted:
            if first_for_entry and full and "audit_lane" in tags:
                self.recipient_audits[tags["audit_lane"]]["first_full"] += 1
            if first_for_entry and self.donors is not None:
                self.donors.add(entry, discovery["prompt"])
            if source is not None and self.archive.full > previous_full:
                self.proposal_sources[source]["first_full_solves"] += 1
            if first:
                self.first_verified_version = self.writer.version
            self.learn_due = True
        if self.timing.enabled:
            return new_entry

    def update_learner(self, *draw_sizes):
        if self.workers.next_stage("fast") is not None:
            self.workers.dispatch(fast_only=True)
        examples = self.learner.update(self.archive.view if self.current else self.archive, self.learning_rng, draw_sizes)
        if examples:
            self.training_metrics["examples"] += examples
            self.training_metrics["optimizer_steps"] += 1

    def request_stateful(self, entry, structure):
        # One optional job can share the solver pool at a time. A training draw
        # always proceeds using the archived evidence already available.
        if self.workers.depth("stateful"):
            return False
        with self.timing.span("stateful_input"):
            evidence = self.archive.stateful_input(entry, structure)
        if "witness" in evidence:
            if evidence["witness"]:
                self.archive.record_stateful(entry, structure, evidence["audit_id"])
        else:
            self.workers.submit("stateful", dict(cursor=entry, **evidence))
        return True

    def train_pending(self):
        draws = self.pending_training_draws
        if self.current and draws:
            draws[:] = reconcile_draws(draws, len(self.archive.entry_ids))
        if self.learn_due:
            size = min(TRAINING_DRAW_SIZE, len(self.archive.entry_ids))
            if size:
                draws.append(size)
            self.learn_due = False
        if not draws:
            return
        if not self.learner.optimizer.state:  # The first verified draw updates immediately.
            self.update_learner(draws[0])
            del draws[0]
        per_step = self.training_batch_size // TRAINING_DRAW_SIZE
        while len(draws) >= per_step:
            self.update_learner(*draws[:per_step])
            del draws[:per_step]

    def propose(self, prompt, structure, subset=None, retry_position=None, *, source=None, tags=None):
        # Reserve against the combined backlog. Unreserved proposals can still
        # use spare solver capacity when their fast fit returns.
        self.submit(prompt, structure, subset, retry_position, fast_only=self.workers.depth("fast", "solver") >= FIT_BACKLOG_LIMIT,
                    source=source, tags=tags)

    def decode_pages(self):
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

    def sample_deferral_depths(self):
        previous = self.deferral_depths
        last = {stage: self.workers.depth(stage) for stage in self.ordinary_stages}
        if self.current:
            last["evaluation"] += self.archive.ledger.ready_training()
        totals = {stage: previous["totals"][stage] + depth for stage, depth in last.items()}
        self.deferral_depths = dict(previous, samples=previous["samples"] + 1, totals=totals, last=last)

    def scale_workers(self):
        scaler = self.worker_scaler
        if scaler is None or scaler.settled:
            return
        scaler.advance(self.workers, self.timing.handoffs)
        if scaler.split != (self.fast_workers, self.solver_workers, self.check_workers):
            self.fast_workers, self.solver_workers, self.check_workers = scaler.split
            period = self.settings_history[-1]
            if period["from_generation"] <= self.archive.generation:
                period = dict(from_generation=self.archive.generation + 1, settings=period["settings"].copy())
                self.settings_history.append(period)
            period["settings"].update(solver_workers=self.solver_workers, check_workers=self.check_workers)
        if scaler.settled:
            if self.keep_handoffs:
                self.timing.handoffs.window_ns = 60_000_000_000
            else:
                if self.current:
                    self.archive.ledger.observe_waits(None)
                self.timing.handoffs = None
                if not self.timing.enabled:
                    self.workers.timing = None

    def batch(self):
        self.poll_results()
        if self.worker_scaler and not self.worker_scaler.settled:
            self.scale_workers()
        self.train_pending()
        depth = self.workers.depth(*self.ordinary_stages)
        waiting = self.archive.ledger.ready_training() if self.current else 0
        backlog = depth + waiting > FIT_BACKLOG_LIMIT
        defer = (self.archive.defer_intake(waiting, self.check_workers, backlog=backlog,
                                           fitting=self.workers.depth("fast"))
                 if self.current else backlog)
        if defer or self.ready_fits:
            if self.timing.handoffs:
                self.timing.handoffs.deferred(self.workers, self.ordinary_stages,
                                              waiting=("evaluation",) if waiting else ())
            started = self.clock()
            if started >= self.next_deferral_depth_sample:
                self.sample_deferral_depths()
                self.next_deferral_depth_sample = started + 1.0
                started = self.clock()
            self.poll_results(0.05)
            if self.timing.enabled and self.workers.last_wake_reason:
                self.timing.counters["deferral_wake_" + self.workers.last_wake_reason] += 1
            self.proposal_deferral_seconds += self.clock() - started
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
        buffered = self.proposal_version
        try:
            self._release_page()
        finally:
            # Any pages still buffered were decoded together before this release.
            if self.decoded_pages:
                self.proposal_version = buffered

    def _release_page(self):
        started = time.thread_time()
        if self.timing.enabled:
            self.timing.pages += 1
        if self.timing.enabled and self.proposal_version is not None:
            self.timing.counters["released_version_lag_sum"] += self.writer.version - self.proposal_version
            self.timing.counters["released_version_observations"] += 1
        detail = Substeps(self.timing.counters, "proposal") if self.timing.details else None
        prompts, model = zip(*self.decoded_pages.popleft())
        rows = [i for i, prompt in enumerate(prompts) if prompt["entry"] in self.parents]
        destinations = ["independent"] * len(prompts)
        if self.current:
            destinations = [self.allocation.model(i in rows, related=self.transfer_available(
                prompt["entry"], followups=False)) for i, prompt in enumerate(prompts)]
            if "related" in destinations:
                if self.learner.signature != self.learner.parameter_versions():
                    self.learner.invalidate()
                if self.proposal_version != self.writer.version:
                    # Only a released page using live learned ranking depends
                    # on current weights. Refresh its writer prefixes together.
                    model = [s for _, s in self._sample_prompts(list(prompts))]
                    self.decoded_history.update({p["entry"]: self.tags.milestones.get(p["entry"], {})
                                                 for p in prompts})
        # Pair the random budget and grammar seed at the same model position
        # even when a comparison arm releases some independent opportunities.
        opportunities = [(self.budget(), self.rng.getrandbits(64)) for _ in prompts]
        draw_inputs = {i: opportunities[i] for i, choice in enumerate(destinations) if choice == "independent"}
        draws = dict(zip(draw_inputs, _native.draws(list(draw_inputs.values())), strict=True))
        if detail:
            detail.finish("draws")
        edits = self.edit_proposals(prompts, rows, proposals=model) if self.current else self.edit_proposals(prompts, rows)
        released = {i: choice for i, choice in enumerate(destinations) if choice in ("related", "stateful")}
        extra = {}
        if released:
            ordinary = self.rng
            self.rng = self.allocation.streams["release"]
            try:
                extra = self.edit_proposals(prompts, released, forced=released, proposals=model)
            finally:
                self.rng = ordinary
        if detail:
            detail.finish("edits")
        for i, (prompt, structure) in enumerate(zip(prompts, model, strict=True)):
            model_tags = origin("model")
            model_tags["earlier"] = self.decoded_history.pop(prompt["entry"], None)
            position = self.allocation.counts["model_opportunities"] - len(prompts) + i + 1 if self.current else None
            if self.current:
                model_tags["opportunity"] = position
            self.propose(prompt, structure, source="model", tags=model_tags)
            if i in draws:
                budget, seed = draw_inputs[i]
                fast_only = self.workers.depth("fast", "solver") >= FIT_BACKLOG_LIMIT
                opportunity = (DISCOVERY_SETTINGS["discovery_policy"], self.solver_fit_seconds,
                               self.solver_work_limit, fast_only)
                if detail:
                    detail.finish("submit")
                self.novelty.record(prompt, budget, draws[i], opportunity, allocation=self.allocation)
                if detail:
                    detail.finish("novelty")
                tags = None
                if self.current:
                    tags = dict(origin("independent", self.tags.milestones.get(prompt["entry"])),
                                opportunity=position, operator=dict(kind="draw", budget=budget, seed=seed))
                self.propose(prompt, draws[i], source="independent", tags=tags)
            for choices in (edits, extra):
                if i not in choices:
                    continue
                target, change, tags = choices[i]
                if change is None:
                    self.execution_failures["invalid_edit"] += 1
                    if choices is extra:
                        self.allocation.counts["unused_after_release"] += 1
                    continue
                if self.current:
                    tags.update(opportunity=position, released=choices is extra)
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

    def drain(self, learn=True):
        """Finish submitted worker jobs without releasing another catalog page."""
        if self.current:
            self.accept_results([])
        while self.workers.depth() or self.ready_fits or self.current and self.archive.feedback_ready():
            if self.current and not self.workers.depth() and self.archive.feedback_ready():
                self.accept_results([])
                continue
            if self.ready_fits and not self.workers.depth():
                raise WorkPressure("intake suspended with no runnable workers")
            self.poll_results(0.1)
        if learn:
            self.train_pending()

    def progress(self):
        sources = {source: counts.copy() for source, counts in self.proposal_sources.items()}
        # Legacy archives retained total full solves without all origins.
        # Current summaries derive this field from fresh events below.
        sources["unattributed"] = dict(
            submitted=self.submitted - sum(row["submitted"] for row in self.proposal_sources.values()),
            first_full_solves=0 if self.current else self.archive.full - sum(
                row["first_full_solves"] for row in self.proposal_sources.values()),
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
            discovery_policy=DISCOVERY_SETTINGS["discovery_policy"],
            check_workers=self.check_workers,
            proposal_batch_size=self.proposal_batch_size,
            training_batch_size=self.training_batch_size,
            training_metrics=dict(self.training_metrics, feature_prep_cpu_seconds=self.learner.feature_prep_cpu_seconds),
            independent_draw_rate=DISCOVERY_SETTINGS["independent_draw_rate"],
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
            discovery_events=self.events.summary(),
            run_id=self.run_id,
            catalog_revision=self.reader.revision,
            source_revision=self.metadata[-1]["code_revision"] if self.metadata else None,
            settings_history=self.settings_history,
            archive_transfer=self.archive_transfer,
            transfer_metrics=self.transfer_metrics.copy(),
            cross_target_matching=self.cross_target_matching,
            cross_target_mode=self.cross_target_mode,
            matching_metrics=self.match_metrics.copy(),
            recipient_audits={key: value.copy() if isinstance(value, dict) else value
                             for key, value in self.recipient_audits.items()},
            worker_failure_causes=self.worker_failure_causes.copy(),
            visible_index=self.index_info,
            indexed_ids_in_probed_layouts=sum(self.probed_layouts.values()),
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
        if self.current:
            from .qualification import current_progress
            discovery = self.current_discovery.report()
            counts.update(current_progress(self.archive.db, self.archive.stats(), live=self.archive,
                                           events=self.current_discovery.membership))
            counts.update(self.archive.rewrite_settings(), current_discovery=discovery,
                          rewrite_checks=self.archive.rewrite_report(),
                          discovery_policy=self.allocation.identity, allocation=self.allocation.report(),
                          independent_draw_rate=self.allocation.policy.independent_floor)
            if self.archive.detailed:
                counts["evaluation_profile"] = self.archive.profile
            counts["maintenance"] = self.maintenance
            counts["reviews"] = [self.service.report(job) for job, in
                                 self.archive.db.execute("SELECT id FROM review_jobs WHERE state!='complete'")]
        else:
            counts.update(self.archive.stats())
            if self.archive.saved_rewrites is not None:
                counts["rewrite_metrics"] = self.archive.saved_rewrites
            counts["pending_rewrite_metrics"] = self.archive.pending_rewrites.snapshot(self.archive.generation + 1)
        if self.archive_recovery_seconds:
            counts["archive_recovery_path"] = self.archive.recovery_path
            counts["archive_recovery_seconds"] = self.archive_recovery_seconds.copy()
            counts["archive_index_checks"] = self.archive.recovery_index_checks.copy()
        if self.clean_source:
            counts["clean_source"] = self.clean_source
        if self.rebuild_source:
            counts["rebuild_source"] = self.rebuild_source
        return timed_summary(counts, self.elapsed())

    def report(self, summary=None, *, log=None):
        diagnostics = {}
        if self.timing.enabled:
            diagnostics["profile_draws"] = self.timing.qualifications.report()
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
            if args.checkpoint and (Path(args.state) / "recovery").is_dir():
                raise ValueError("current score-model requires --generation, --checkpoint is for legacy models.json")
            print(json.dumps(score_model(Path(args.state), args.generation, args.checkpoint)))
        elif args.command == "restore-evidence":
            from .evidence import restore_evidence
            if (Path(args.state) / "recovery").is_dir():
                raise ValueError("restore-evidence requires a legacy cold archive. Use replay --generation for current saves.")
            print(json.dumps(restore_evidence(Path(args.state), Path(args.destination), args.manifest_sha256)))
        elif args.command == "replay":
            rows = replay(args.catalog, args.state, args.entry, generation=args.generation)
            print(json.dumps(rows))
            return int(any(r["outcome"] != "pass" for r in rows))
        else:
            if args.cross_target_mode != "full":
                raise ValueError("universal evaluation requires full matching, remove the legacy cross-target setting")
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
                    current=True, drain=args.drain, retry=args.retry_verification, extra_tiers=args.extra_fuel_tiers,
                    maintenance=args.maintenance, review_workers=args.review_workers, review_bytes=args.review_bytes,
                    proposal_batch_size=args.proposal_batch_size, training_batch_size=args.training_batch_size,
                    solver_fit_seconds=args.solver_fit_seconds,
                    archive_transfer=args.archive_transfer, cross_target_mode=args.cross_target_mode,
                    compare_rewrites=args.compare_rewrites,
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
