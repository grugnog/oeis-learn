"""One resident encoder/writer and the native discovery pipeline."""

import hashlib
import json
import math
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
from fractions import Fraction
from functools import lru_cache, partial
from itertools import islice
from pathlib import Path
from uuid import uuid4

import torch

from . import (
    CATALOG_PAGE_SIZE, OPTIONAL_AUDIT_CAPACITY, DEFAULT_CHECK_WORKERS, DEFAULT_FAST_WORKERS, DEFAULT_PROPOSAL_BATCH_SIZE,
    DEFAULT_SOLVER_FIT_SECONDS, DEFAULT_SOLVER_WORKERS,
    TRAINING_BATCH_SIZES, TRAINING_DRAW_SIZE, DISCOVERY_ALLOCATIONS, _native, validate_solver_fit_seconds,
)
from . import compact, qualification as qualification_policy
from .attribution import CROSS, OPERATIONS, Attribution, DiscoveryEvents, historical, origin, reference, validate, validate_history
from .assessment import Capture
from .learning import Learner
from .matching import prepare_index
from .novelty import Novelty
from .tested import LIVE_CACHE
from .state import Archive, UnsupportedBundle, replay, saved_status, timed_summary
from .timing import CoordinatorTiming, RecoveryStudy, RecoveryTimer
from .workers import RecoveryInterrupted, RecoveryWorker, Workers, interrupted_audit, validate_worker_count


PROPOSAL_SOURCES = ("model", "independent", "edit", "archive_transfer")
FIT_BACKLOG_LIMIT = 96
ORDINARY_STAGES = ("fast", "visible", "admit")


@lru_cache(maxsize=256)
def exact_error(numerator, denominator):
    return Fraction(int(numerator, 16), int(denominator, 16))


class Parents:
    """The current winner and the strongest witness at each visible position."""

    def __init__(self):
        self.winner = None
        self.by_position = {}
        self.perfect = False
        self.tied = deque(maxlen=8)

    @staticmethod
    def rank(p):
        score = p["score"]
        return score["exact"], -exact_error(*score["error_ratio"])

    def add(self, candidate, previous_best=0):
        if self.perfect:
            if candidate["score"]["exact"] == len(candidate["score"]["match_mask"]):
                if all((p["structure"], p["assignment"]) != (candidate["structure"], candidate["assignment"])
                       for p in (self.winner, *self.tied)):
                    self.tied.append(candidate)
            return None
        rank = self.rank(candidate)
        exact = candidate["score"]["exact"]
        partial = 0 < exact < len(candidate["score"]["match_mask"])
        milestone = None
        if partial and exact > previous_best and (self.winner is None or exact > self.winner["score"]["exact"]):
            milestone = "best_exact"
        if self.winner is None or rank > self.rank(self.winner):
            self.winner = candidate
        for i, matched in enumerate(candidate["score"]["match_mask"]):
            previous = self.by_position.get(i)
            if matched and (previous is None or rank > self.rank(previous)):
                self.by_position[i] = candidate
                if partial and previous is None and milestone is None:
                    milestone = "new_position"
        if rank == (len(candidate["score"]["match_mask"]), 0):
            self.perfect = True
        return milestone

    def validate(self, prompt, migrate):
        length = len(prompt["terms"])
        if any(p["score"]["exact"] != length for p in self.tied):
            raise ValueError("incompatible tied parent")
        if self.winner is None or not isinstance(self.by_position, dict):
            raise ValueError("missing parent winner or witnesses")
        parents = {id(p): p for p in (self.winner, *self.by_position.values(), *self.tied)}
        legacy = any("error_ratio" not in p["score"] for p in parents.values())
        for p in parents.values():
            ground = _native.validate_assignment(p["structure"], p["assignment"])
            s = p["score"]
            mask, errors = s["match_mask"], s["errors"]
            if (
                len(mask) != length or len(errors) != length
                or type(s["exact"]) is not int or s["exact"] != sum(mask)
                or any(type(m) is not bool for m in mask)
                or any(not 0 <= e <= 1 or (m and e != 0) for m, e in zip(mask, errors))
                or not math.isclose(s["mean_error"], sum(errors) / length, rel_tol=1e-12)
            ):
                raise ValueError("incompatible parent score")
            if "error_ratio" not in s:
                scored = migrate(ground=ground, terms=prompt["terms"])
                if scored["match_mask"] != mask:
                    raise ValueError("saved parent disagrees with original visible prompt")
                p["score"] = scored
            if not 0 <= exact_error(*p["score"]["error_ratio"]) <= 1:
                raise ValueError("invalid exact parent error")
        for i, p in self.by_position.items():
            if type(i) is not int or not 0 <= i < length or not p["score"]["match_mask"][i]:
                raise ValueError("incompatible parent witness")
            if not legacy and self.rank(p) > self.rank(self.winner):
                raise ValueError("incompatible parent rank")
        if any(m and i not in self.by_position for i, m in enumerate(self.winner["score"]["match_mask"])):
            raise ValueError("missing parent witness")
        if legacy:
            # A formerly rounded tie can change order. Visit the incumbent first
            # so that a genuine tie keeps the same representative.
            self.winner = None
            self.by_position = {}
            for p in parents.values():
                self.add(p)
        else:
            # A saved winner can have weaker position witnesses. The next
            # perfect candidate must still get a chance to improve those.
            self.perfect = all(self.rank(p) == (length, 0) for p in parents.values())

    def choices(self):
        if self.winner is None:
            return []
        choices = [self.winner, *self.tied]
        seen = {(self.winner["structure"], tuple(self.winner["assignment"]))}
        for i, matched in enumerate(self.winner["score"]["match_mask"]):
            p = self.by_position.get(i)
            if not matched and p is not None:
                key = (p["structure"], tuple(p["assignment"]))
                if key not in seen:
                    choices.append(p)
                    seen.add(key)
        return choices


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
    def __init__(
        self, catalog, state, device, *, fast_workers=None, solver_workers=None, check_workers=None,
        auto_workers=False,
        proposal_batch_size=DEFAULT_PROPOSAL_BATCH_SIZE, training_batch_size=TRAINING_DRAW_SIZE,
        archive_transfer=False, cross_target_matching=False, seed=None,
        solver_fit_seconds=DEFAULT_SOLVER_FIT_SECONDS, assessment_dir=None,
        clock=time.monotonic, started=None, stopped=lambda: False, forensic=False, inspect_only=False,
        training_only=False,
    ):
        self.training_only = training_only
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
        self.assessment_dir = assessment_dir
        if type(proposal_batch_size) is not int or proposal_batch_size < 1:
            raise ValueError("--proposal-batch-size must be a positive integer")
        self.proposal_batch_size = proposal_batch_size
        if type(training_batch_size) is not int or training_batch_size not in TRAINING_BATCH_SIZES:
            raise ValueError("--training-batch-size must be 8, 16 or 32")
        self.training_batch_size = training_batch_size
        self.cross_target_matching = cross_target_matching
        self.archive_transfer = archive_transfer
        study = os.environ.get("OEIS_RECOVERY_STUDY") == "1"
        self.timing = CoordinatorTiming(study or os.environ.get("OEIS_PHASE_TIMING") == "1")
        self.clock = clock
        self.started = clock() if started is None else started
        self.elapsed_base = 0.0
        self.last_save = self.started
        if device == "hip" and not (torch.version.hip and torch.cuda.is_available()):
            raise ValueError("requested HIP device is unavailable")
        self.device = torch.device("cuda" if device == "hip" else "cpu")
        if study:
            launch = int(self.started * 1e9) if clock is time.monotonic else self.timing.started
            fence = partial(torch.cuda.synchronize, self.device) if device == "hip" else None
            self.timing.study = RecoveryStudy(launch, fence)
        if device == "cpu":
            torch.set_num_threads(min(4, torch.get_num_threads()))
        self.catalog_path = str(Path(catalog).resolve())
        self.reader = _native.CatalogReader(self.catalog_path)
        self.archive = Archive(state, self.reader.revision,
                               request_stateful=self.request_stateful, timing=self.timing, forensic=forensic, inspect_only=inspect_only)
        try:
            with self.timing.span("recovery"):
                self.initialize(seed, stopped, forensic or inspect_only or training_only)
        except BaseException:
            self.archive.close()
            raise

    def initialize(self, seed, stopped, offline):
        cpu_rng = torch.get_rng_state()
        device_rng = torch.cuda.get_rng_state(self.device) if self.device.type == "cuda" else None

        def restore_rng():
            torch.set_rng_state(cpu_rng)
            if device_rng is not None:
                torch.cuda.set_rng_state(device_rng, self.device)

        try:
            self.recover(seed, stopped, offline, restore_rng)
        except BaseException:
            restore_rng()
            raise

    def recover(self, seed, stopped, offline, restore_rng):
        rejected = None
        candidates = self.archive.candidates()
        for row in candidates:
            try:
                timer, bundle, summary, pending, migration = self.restore_candidate(row, seed, stopped)
            except (RecoveryInterrupted, UnsupportedBundle):
                raise
            except (ValueError, KeyError, TypeError, IndexError, AttributeError,
                    OverflowError, EOFError, pickle.UnpicklingError) as error:
                if row is None:
                    raise
                reason = f"generation {row[0]} failed {self.recovery_stage} verification: {error}"
                if self.archive.inspect_only:
                    raise ValueError(f"latest checkpoint failed verification: {reason}") from error
                if rejected:
                    raise ValueError(f"both saved bundles are unavailable: {rejected}; {reason}") from error
                if len(candidates) == 1:
                    raise ValueError(f"no validated predecessor for {reason}") from error
                print(reason, file=sys.stderr, flush=True)
                rejected = reason
                restore_rng()
                self.archive.reset_activation()
                continue
            break

        self.archive.finish_activation(*migration, rejected)
        if self.archive.inspect_only:
            # The stopped converter can carry the verified continuation forward
            # without loading the full checkpoint a second time.
            self.inspected_bundle = bundle
        if self.training_only:
            if not bundle or not bundle.get("rebuild_source"):
                raise ValueError("training block requires a rebuilt publication")
            self.frozen_search = bundle["pending_search"]
            self.frozen_loops = bundle.get("loop_pool")
            self.training_block = bundle.get("training_block")
            self.archive.request_stateful = None
            self.frozen_clock = summary.get("discovery_clock")
        recovered = timer.finish
        recovered("archive_examples")
        self.start_workers(bundle, summary, pending, stopped, recovered)
        self.active_start = None if offline else self.clock()
        self.recovery_seconds = timer.seconds()
        self.recovery_seconds["total"] = sum(self.recovery_seconds.values())
        if self.archive_recovery_seconds:
            measured = sum(self.archive_recovery_seconds.values())
            self.archive_recovery_seconds["other"] = self.recovery_seconds["archive_examples"] - measured

    def restore_candidate(self, row, seed, stopped):
        """Recreate the learner, local RNGs, search and training pools for each attempt."""
        self.recovery_stage = "learner setup"
        study = self.timing.study
        timer = RecoveryTimer(record=study.recovery if study else None)
        recovered = timer.finish

        self.saved_hip_rng = None
        self.rng = random.Random(seed)
        if seed is not None:
            torch.manual_seed(seed)
        self.learner = Learner(self.device, self.timing)
        self.encoder, self.writer = self.learner.encoder, self.learner.writer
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
        self.rebuild_inventory = None

        recovered("learner_setup")
        self.recovery_stage = "membership and bundle"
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
        self.deferral_depths = prior.get("proposal_deferral_depths", dict(
            from_generation=gen + 1, samples=0, totals=dict.fromkeys(ORDINARY_STAGES, 0), last=None))
        self.next_deferral_depth_sample = self.started
        if summary and "verified_structures" not in prior:
            prior["verified_structures"], = self.archive.db.execute(
                "SELECT count(*) FROM discoveries WHERE generation<=?", (gen,)).fetchone()
        self.run_id = prior.get("run_id") or uuid4().hex
        self.tags = Attribution(prior, gen)
        self.settings_history = list(prior.get("settings_history", []))
        for period in self.settings_history:
            period["settings"].setdefault("fast_workers", 1)
            period["settings"].setdefault("check_workers", 2)  # Fixed pool size in older saves.
            period["settings"].setdefault("training_batch_size", TRAINING_DRAW_SIZE)
            period["settings"].setdefault("discovery_policy", "baseline")
            period["settings"].setdefault("random_proposal_policy", "observe")
        settings = dict(archive_transfer=self.archive_transfer, cross_target_matching=self.cross_target_matching,
                        fast_workers=self.fast_workers, solver_workers=self.solver_workers, check_workers=self.check_workers,
                        proposal_batch_size=self.proposal_batch_size, training_batch_size=self.training_batch_size,
                        independent_draw_rate=1.0, discovery_policy="trial",
                        solver_fit_seconds=self.solver_fit_seconds, trial_allocations=DISCOVERY_ALLOCATIONS.copy(),
                        random_proposal_policy="observe")
        self.withdrawal = (bundle or {}).get("withdrawal")
        if self.withdrawal:
            from .rewrite import withdrawal_rules
            disabled = self.withdrawal["disabled"]
            # An older withdrawal must never silently gain newly enabled rules.
            if self.withdrawal not in (withdrawal_rules(disabled), withdrawal_rules(disabled, legacy=True)):
                raise ValueError("withdrawn rewrite policy requires requalification")
        rules = self.withdrawal["rules"] if self.withdrawal else list(_native.REWRITE_RULES)
        settings.update(new_program_fuel=_native.DEFAULT_FUEL, rewrite_rules=rules, comparison_rate=100)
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
                self.archive_recovery_seconds, migration = self.archive.activate(gen, self.reader, recovery)
            with self.timing.span("restore_loops"):
                self.pending_probes = self.archive.restore_loops((bundle or {}).get("loop_pool"))
            if study:
                study.activation_seconds = self.archive_recovery_seconds.copy()
        self.recovery_stage = "novelty"
        with self.timing.span("novelty_attach"):
            self.novelty.attach(self.archive)
        self.recovery_stage = "discovery metadata"
        changed_pool = (summary and summary.get("qualification_policy") == qualification_policy.PREVIOUS_POLICY
                        and len(self.archive.entry_ids) != summary["sequences_solved"])
        if summary and ("qualified_entries_by_band" not in summary or changed_pool):
            # The frozen learner and visible search parents remain reusable. Old
            # draw sizes and success credits referred to the previous evidence policy.
            self.pending_training_draws.clear()
            self.learn_due = False
            self.first_verified_version = self.later_proposal_version = None
            previous_milestones = self.tags.milestones
            self.tags = Attribution({}, gen)
            self.tags.milestones = previous_milestones
            for counters in self.proposal_sources.values():
                counters["first_full_solves"] = 0
            for lane in ("general", "reserved"):
                self.recipient_audits[lane]["first_full"] = 0
        self.events = DiscoveryEvents((bundle or {}).get("discovery_events"))
        for entry, band in self.archive.initial_bands.items():
            self.events.inherit(entry, band)
        for entry in self.archive.historical_entries:
            self.events.best.setdefault(entry, "unknown")
        clock_state = prior.get("discovery_clock", {})
        self.active_base = clock_state.get("active_seconds", 0.)
        self.active_from = clock_state.get("from_generation", gen + 1)
        self.save_stalls = clock_state.get("save_stalls", 0.)
        return timer, bundle, summary, pending, migration

    def start_workers(self, bundle, summary, pending, stopped, recovered):
        index_path = None
        if self.cross_target_matching:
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
            self.timing.handoffs = Handoffs(window_s=self.worker_scaler.window_s)
            self.workers.timing = self.timing
        if self.withdrawal:
            self.workers.rewrite_rules = self.withdrawal["rules"]
        cache_root = self.archive.root
        if self.archive.compact:
            cache_root = self.archive.lineage.directory
            external = os.environ.get("OEIS_TESTED_SEED")
            # Only an explicit request should probe a potentially huge legacy seed.
            self.workers.tested_seed = external if external and Path(external).is_file() else None
        self.workers.tested_path = str(cache_root / LIVE_CACHE)
        self.workers.tested_metrics.update((summary or {}).get("tested_signatures", {}))
        self.workers.ordinary_since_optional = (bundle or {}).get("pending_search", {}).get("ordinary_since_optional", 0)
        if self.training_only:
            recovered("workers_and_pending")
            return
        with self.timing.span("pending_dispatch"):
            for stage, job in pending:
                if self.archive.inspect_only:
                    break
                if stage == "visible":
                    self.assign_probe(job)
                self.workers.submit(stage, job)
        if not self.archive.inspect_only:
            for entry, structure in self.pending_probes:
                self.request_stateful(entry, structure)
        recovered("workers_and_pending")

    def restore_rebuilt_checkpoint(self, bundle, receipt):
        self.learner.restore(bundle["learner"], trained=bool(receipt["model_version"]))
        self.rng.setstate(bundle["rng"]["search"])
        self.learning_rng.setstate(bundle["rng"]["learning"])
        self.saved_hip_rng = bundle["rng"].get("hip")
        torch.set_rng_state(bundle["rng"]["torch"])
        self.cursor, self.passes, self.ordinal = bundle["catalog_order_cursor"][:3]
        self.reader.validate_cursor(self.cursor)
        search = bundle["pending_search"]
        self.submitted = search.get("submitted", self.ordinal)
        self.pass_usable = search.get("pass_usable", int(bool(self.cursor)))
        self.proposal_version = search.get("proposal_version")
        self.decoded_history = search.get("decoded_history", {})
        for page in bundle["catalog_order_cursor"][3:]:
            self.decoded_pages.extend(page)
        if bundle.get("archive_format") == compact.VERSION:
            self.transfer_ready.extend(search.get("transfer_ready", ()))
            self.probed_layouts = search.get("probed_layouts", {})
            self.workers.ordinary_since_optional = search.get("ordinary_since_optional", 0)
            self.source_errors = search.get("source_errors", 0)
            self.last_source_error = search.get("last_source_error")
            for stage, saved in search["jobs"]:
                job = saved.copy()
                if stage in ("admit", "cross_admit"):
                    # The old executable selection and partial verdict belong to the
                    # old rule set. Restart this cursor against its original fit.
                    for key in ("audit_selected", "confirmed_indices", "audit_source", "projection_receipt"):
                        job.pop(key, None)
                self.workers.submit(stage, job)
        self.metadata = list(bundle.get("metadata", []))
        self.rebuild_source = receipt

    def restore_visible(self, bundle, recovery):
        search = bundle["pending_search"]
        self.parents.clear()
        self.counts = _native.BestCounts()
        # Older checkpoints only stored floating-point display scores. Recompute
        # those parents from visible data in a disposable CPU process.
        for entry, raw in recovery.prompts(search["parents"]):
            winner, witnesses = search["parents"][entry]
            pool = Parents()
            pool.winner = winner
            pool.by_position = witnesses
            tied = search.get("tied_parents", {}).get(entry, [])
            if len(tied) > pool.tied.maxlen:
                raise ValueError("oversized tied parent pool")
            pool.tied.extend(tied)
            try:
                pool.validate(json.loads(raw), partial(recovery.call, "recover_parent", entry))
            except RecoveryInterrupted:
                raise
            except ValueError as exc:
                raise ValueError(f"parent {entry}: {exc}") from exc
            self.parents[entry] = pool
        best = bundle["best_visible"]
        for entry, count in best.items():
            parent = self.parents.get(entry)
            if parent is not None:
                length = len(parent.winner["score"]["match_mask"])
            else:
                try:
                    length = len(json.loads(recovery.read("prompt", entry))["terms"])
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
            self.rebuild_inventory = bundle.get("rebuild_inventory")
            search = bundle["pending_search"]
            self.probed_layouts = search.get("probed_layouts", {})
            if not 0 <= search.get("ordinary_since_optional", 0) <= 8:
                raise ValueError("invalid checker schedule")
            ready = search.get("transfer_ready", [])
            if len(ready) > 64:
                raise ValueError("oversized transfer queue")
            for req in ready:
                if req["prompt"] != json.loads(recovery.read("prompt", req["prompt"]["entry"])):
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
            self.learn_due = search["learn_due"]
            pending = search.get("pending_training_examples", 0)
            if type(pending) is int:  # An older checkpoint held at most one draw.
                pending = [pending] if pending else []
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
                        if prompt != json.loads(recovery.read("prompt", prompt["entry"])):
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
                        or (job.get("reserved") and stage != "cross_admit")
                        or ("proposal_source" in job and job["proposal_source"] not in PROPOSAL_SOURCES)
                        or prompt != json.loads(recovery.read("prompt", prompt["entry"]))
                        or not isinstance(subset, list) or not subset
                        or any(type(i) is not int or not 0 <= i < len(prompt["terms"]) for i in subset)
                        or subset != sorted(set(subset))):
                    raise ValueError("incompatible pending job")
                if "origin" in job:
                    validate(job["origin"])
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
        if self.decoded_pages:
            # The catalog cursor has read ahead. Older readers that only handle a
            # three-part position must reject this save instead of skipping rows.
            position += (list(self.decoded_pages),)
        with self.timing.span("capture_loops"):
            loop_pool = self.frozen_loops if self.training_only else self.archive.capture_loops(self.workers.pending_probes())
        return dict(
            discovery_events=self.events.snapshot(),
            withdrawal=self.withdrawal,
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
                jobs=self.workers.pending(),
                tied_parents={e: list(p.tied) for e, p in self.parents.items() if p.tied},
                parents={
                    entry: (p.winner, p.by_position)
                    for entry, p in self.parents.items()
                },
            ),
            best_visible=self.counts.snapshot(),
            clean_source=self.clean_source,
            rebuild_source=self.rebuild_source,
            rebuild_inventory=self.rebuild_inventory,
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
        study = self.timing.study
        with study.saving(self.archive.generation + 1) if study else nullcontext():
            self._save()

    def _save(self):
        saving = self.clock()
        self.collect_results()
        with self.timing.span("capture_state"):
            bundle = self.capture()
        with self.timing.span("publish"):
            progress = self.progress()
            if self.training_only:
                bundle.update(pending_search=self.frozen_search, training_block=self.training_block)
                if self.frozen_clock:
                    progress["discovery_clock"] = self.frozen_clock
            if self.active_start is not None:
                progress["discovery_clock"]["save_stalls"] += self.clock() - saving
            self.archive.publish(bundle, progress, self.elapsed)
        self.timeout_receipts.clear()
        self.last_save = self.clock()
        if self.active_start is not None:
            self.save_stalls += self.last_save - saving

    def finish(self, *, saved=False):
        if not saved or self.collect_results():
            self.save()
        # A relay can expire during publication. Join it before deciding
        # whether the recovery point needs a timeout receipt.
        results = self.workers.quiesce()
        if results:
            self.accept_results(results)
            self.save()
        return bool(results)

    def maybe_save(self):
        if self.clock() - self.last_save >= 3600.0:
            self.save()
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
        try:
            self.workers.close()
            if self.workers.capture is not None:
                self.workers.capture.close()
        finally:
            self.archive.close()

    def start_assessment(self):
        path, self.assessment_dir = self.assessment_dir, None
        if path is not None:
            try:
                self.workers.capture = Capture(path, self.run_id, self.metadata[-1]["code_revision"] if self.metadata else None)
            except (OSError, RuntimeError) as exc:
                print(f"assessment unavailable: {exc}", file=sys.stderr, flush=True)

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

    def edit_proposals(self, prompts, rows):
        inputs, pending, edits = [], [], {}
        accumulator_rows, refine_rows, retry_positions = [], [], {}
        for i in rows:
            prompt = prompts[i]
            entry = prompt["entry"]
            if self.archive_transfer:
                self.transfer_metrics["eligible_slots"] += 1
                if self.rng.randrange(8) == 0:
                    self.transfer_metrics["selected_slots"] += 1
                    if self.transfer_ready:
                        req = self.transfer_ready.popleft()
                        prompt = req["prompt"]
                        tags = dict(req["origin"], operation="transfer_mutation",
                                    earlier=self.tags.milestones.get(prompt["entry"], {}))
                        inputs.append((req["structure"], len(prompt["terms"]), self.rng.getrandbits(64), False))
                        pending.append((i, prompt, tags))
                        self.transfer_metrics["mutations"] += 1
                        continue
                    donor = self.donors.choose(entry, prompt["terms"], self.rng.getrandbits(64))
                    if donor is not None:
                        structure = self.rng.choice(sorted(self.archive.examples[donor]))
                        with self.timing.span("donor_parent"):
                            archived = self.archive.donor_parent(donor, structure)
                        tags = origin("transfer_refit", self.tags.milestones.get(entry), archived)
                        self.transfer_metrics["donor_hits"] += 1
                        self.transfer_metrics["refits"] += 1
                        edits[i] = prompt, (structure, None), tags
                        continue
            parent = self.rng.choice(self.parents[entry].choices())
            job = self.edit_input(prompt, parent)
            op = "constant_refit" if job[-1] else "expression_mutation"
            if not job[-1] and self.rng.getrandbits(3) == 0:
                accumulator_rows.append(len(inputs))
                score = parent["score"]
                if "(loop " in parent["structure"] and 0 < score["exact"] < len(prompt["terms"]):
                    missed = [j for j, matched in enumerate(score["match_mask"]) if not matched]
                    refine_rows.append(len(inputs))
                    retry_positions[i] = missed[job[2] % len(missed)]
                op = "stateful_mutation"
            inputs.append(job)
            pending.append((i, prompt, self.child_origin(op, entry, parent)))
        changes = _native.edits(inputs, accumulator_rows, refine_rows) if accumulator_rows else (_native.edits(inputs) if inputs else [])
        for (i, prompt, tags), change in zip(pending, changes, strict=True):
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
        if retry_position is not None:
            job["retry_position"] = retry_position
        if fast_only:
            job["fast_only"] = True
        if source is not None:
            self.proposal_sources[source]["submitted"] += 1
            job["proposal_source"] = source
        self.workers.submit("fast", job)

    def accept_results(self, results):
        visible_counts = []
        for stage, job, result, error in results:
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
                if self.workers.capture is not None and cause in ("solver_wall_timeout", "stateful_wall_timeout"):
                    self.workers.capture.costly(stage, job, cause, self.solver_fit_seconds, error["attempt"])
                selected = job.get("audit_selected", {})
                completed = selected.get("completed_audit")
                if stage in ("admit", "cross_admit") and "executable" in job and completed is None:
                    self.archive.record_audit(interrupted_audit(job, stage, cause))
                    if selected.get("comparing") and "rewrite_fallback" not in job:
                        self.events.events["retries"] += 1
                        retry = dict(job, rewrite_fallback=selected["rewrite"])
                        for field in ("audit_selected", "confirmed_indices", "audit_source", "projection_receipt"):
                            retry.pop(field, None)
                        self.workers.submit(stage, retry)
                if stage in ("fast", "solver", "visible", "admit", "cross_admit"):
                    test_stage = ("extension" if completed is not None else "comparison" if selected.get("comparing") else
                                  "qualification" if stage in ("admit", "cross_admit") else
                                  "visible" if stage == "visible" else "fit")
                    self.workers.tested_metrics[test_stage + ".transient"] += 1
                self.worker_failure_causes[cause] = self.worker_failure_causes.get(cause, 0) + 1
                self.worker_failures += 1
                self.execution_failures["worker_failure"] += 1
                if completed is None:
                    continue
                self.workers.publish_audit(stage, job, completed)
            if stage == "stateful":
                if result:
                    self.archive.record_stateful(job["cursor"], job["structure"], job["audit_id"])
            elif stage in ("fast", "solver"):
                outcome = result["outcome"]
                transfer = job.get("proposal_source") == "archive_transfer"
                if transfer and stage == "solver" and outcome == "fitted":
                    self.transfer_metrics["solver_fits"] += 1
                if outcome in {"invalid_source", "invalid_operation", "resource_exhausted", "indeterminate"}:
                    self.execution_failures[outcome] += 1
                if outcome == "resource_exhausted" and self.workers.capture is not None:
                    self.workers.capture.costly(stage, job, outcome, self.solver_fit_seconds)
                if outcome == "needs_solver":
                    if job.get("fast_only") and self.workers.depth("fast", "solver") >= FIT_BACKLOG_LIMIT:
                        if self.workers.depth("solver") >= self.solver_workers:
                            self.solver_capacity_skips += 1
                            if transfer:
                                self.transfer_metrics["solver_capacity_skips"] += 1
                            continue
                        self.solver_capacity_recoveries += 1
                    self.workers.submit("solver", job)
                elif (outcome in {"inconsistent", "invalid_operation", "resource_exhausted"} and len(job["subset"]) > 1
                      and len(job["subset"]) == len(job["prompt"]["terms"])):
                    # A failed full fit has no assignment to edit yet. Give this
                    # cursor one proper subset, then score any fit on every term.
                    if "retry_position" in job:
                        subset = [job["retry_position"]]
                    else:
                        size = self.rng.randrange(1, len(job["subset"]))
                        subset = sorted(self.rng.sample(job["subset"], size))
                    self.workers.submit(stage, dict(job, subset=subset))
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
                if failures.get("fuel_exhausted") and self.workers.capture is not None:
                    self.workers.capture.costly(stage, job, "fuel_exhausted", self.solver_fit_seconds)
                entry = job["prompt"]["entry"]
                tags = job.get("origin") or historical(job.get("proposal_source"))
                self.record_visible(entry, job["fit"], score, tags, job["cursor"])
                visible_counts.append((entry, score["exact"]))
                if "origin" in job and len(score["match_mask"]) == 20:
                    row = self.tags.rows[job["origin"]["operation"]]
                    row["scored_20"] += 1
                    row["hits_20"] += int(score["exact"] == 20)
                if all(score["match_mask"]):
                    self.workers.submit("admit", dict(job, executable=exe))
                elif sum(failures.values()) < len(score["match_mask"]):
                    self.schedule_mutation(job)
                if probe:
                    self.accept_hits(job, exe, probe[0], visible_counts, direct=all(score["match_mask"]))
            elif stage == "cross_admit":
                lane = "reserved" if job.get("reserved") else "general"
                self.recipient_audits[lane]["completed"] += 1
                self.match_metrics["checks_completed"] += 1

        if visible_counts:
            self.counts.update(visible_counts)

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

    def accept_hits(self, job, executable, probe, visible_counts, *, direct=False):
        hits, layouts = probe.pop("hits"), probe.pop("layouts")
        self.probed_layouts.update(layouts)
        for key, value in probe.items():
            self.match_metrics[key] += value
        capture = self.workers.capture
        serial = job.get("probe_serial", job["cursor"])
        # Use a different period from the native alternate-layout probe (64).
        observations = [] if capture is not None and serial % 63 == 1 and capture.select_recipient_probe() else None
        recording = capture is not None and (direct or hits) and capture.recording_recipients()
        if not hits and observations is None and not recording:
            return
        scheduled = 0
        outstanding = self.workers.depth("cross_admit")
        available = OPTIONAL_AUDIT_CAPACITY - outstanding
        fit = job["fit"]
        producer = job.get("origin") or historical(job.get("proposal_source"))
        parent_tags = dict(producer, route=CROSS)
        reserved_cap = DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]
        reserved_count = len(self.workers.reserved_recipients)
        general = outstanding - reserved_count
        general_cap = OPTIONAL_AUDIT_CAPACITY - reserved_cap
        room = min(available, reserved_cap - reserved_count)
        if recording:
            source = job["prompt"]["entry"]
            entries = [e for terms, group in hits for e in group]
            pending = [self.workers.audit_key(e, fit) for e in entries
                       if self.workers.audit_key(e, fit) in self.workers.pending_audits]
            row = dict(entry=source, cursor=job["cursor"], prompt=job["prompt"], hits=hits,
                       structure=fit["structure"], assignment=fit["assignment"], executable=executable,
                       direct=[source] if direct else [], pending=pending, outstanding=outstanding,
                       reserved_slots=room, fanout=4, cap=OPTIONAL_AUDIT_CAPACITY,
                       eligible=[e for e in entries if e not in self.archive.examples
                                 and e not in self.workers.reserved_recipients],
                       archived=[e for e in [source, *entries] if e in self.archive.examples],
                       producer=producer, decisions=[], skipped=Counter())
            jobs = [("admit", job["cursor"])] if direct else []
        ordered = self.reserve_recipient_hits(hits, fit, room) if room > 0 else (
            (terms, entries, False) for terms, entries in hits)
        for terms, entries, reserved in ordered:
            length = len(terms)
            perfect = None
            self.match_metrics["exact_hits"] += len(entries)
            for entry in entries:
                if perfect is None:
                    perfect = dict(exact=length, match_mask=[True] * length, errors=[0.0] * length,
                                   mean_error=0.0, error_ratio=["0", "1"])
                self.record_visible(entry, fit, perfect, parent_tags, job["cursor"])
                visible_counts.append((entry, length))
                if self.workers.audit_key(entry, fit) in self.workers.pending_audits:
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
                                     origin=tags, prompt=prompt, subset=list(range(length)))
                    if "proposal_source" in job:
                        recipient["proposal_source"] = job["proposal_source"]
                    if reserved:
                        recipient["reserved"] = True
                    self.recipient_audits["reserved" if reserved else "general"]["submitted"] += 1
                    self.workers.submit("cross_admit", recipient)
                    scheduled += 1
                    general += int(not reserved)
                    disposition = "checks_submitted"
                if recording:
                    row["decisions"].append([entry, disposition, reserved])
                    if disposition == "checks_submitted":
                        jobs.append(("cross_admit", recipient["cursor"]))
                    else:
                        row["skipped"][disposition] += 1
                self.match_metrics[disposition] += 1
                if self.timing.handoffs is not None:
                    seen = self.timing.handoffs.selected if disposition == "checks_submitted" else self.timing.handoffs.skipped
                    seen.add(entry)
                if observations is not None:
                    observations.append(dict(entry=entry, visible=length, exact=length,
                                             archived=entry in self.archive.examples, disposition=disposition))
        if recording:
            capture.recipients(row, jobs)
        if observations is not None:
            capture.stream("hits.jsonl", dict(cursor=job["cursor"], probe_serial=serial, ns=time.monotonic_ns(),
                complete=not any(probe.get(key) for key in ("failed_layouts", "recipient_read_errors")),
                unexamined=probe.get("truncated", 0), same_probes=probe.get("same_probes", 0),
                alternate_probes=probe.get("alternate_probes", 0),
                failed_layouts=probe.get("failed_layouts", 0), recipient_read_errors=probe.get("recipient_read_errors", 0),
                matches=observations, replay=dict(revision=job["prompt"]["revision"], source_entry=job["prompt"]["entry"],
                    structure=fit["structure"], assignment=fit["assignment"], entries=[e for _, group in hits for e in group])))

    def record_visible(self, entry, fit, score, tags, cursor):
        pool = self.parents.get(entry)
        if pool is None:
            self.parents[entry] = pool = Parents()
        elif pool.perfect and score["exact"] < len(score["match_mask"]):
            return
        parent = dict(structure=fit["structure"], assignment=fit["assignment"], score=score,
                      origin={key: tags[key] for key in ("operation", "route", "parents")})
        milestone = pool.add(parent, self.counts.get(entry))
        self.tags.partial(entry, tags["operation"], score, cursor, milestone)

    def verified(self, discovery, *, source=None):
        first = not self.archive.entry_ids
        previous_full = self.archive.full
        entry = discovery["entry"]
        first_for_entry = entry not in self.archive.examples
        tags = discovery.get("origin") or historical(source)
        accepted = self.archive.accept(dict(discovery, origin=tags))
        qualification = discovery["qualification"]
        if not qualification["eligible"]:
            return  # Hidden failures do not influence parent selection or correction.
        full = qualification["band"] in ("100-999", "1000-10001")
        self.events.record(entry, qualification["band"], tags, source,
                           rebuilt="rebuild_input" in discovery)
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

    def update_learner(self, *draw_sizes):
        if self.workers.queues["fast"]:
            self.workers.dispatch(fast_only=True)
        with self.workers.span("training"):
            examples = self.learner.update(self.archive, self.learning_rng, draw_sizes)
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
        sampled = []
        for start in range(0, len(prompts), self.proposal_batch_size):
            group = prompts[start:start + self.proposal_batch_size]
            if self.timing.enabled:
                self.timing.begin_batch(self.writer.version)
            with self.timing.span("encode"):
                memory, padding = self.encode(group)
            self.proposal_version = self.writer.version
            with self.timing.span("sample"):
                programs = self.writer.sample(memory, padding, [self.budget() for _ in group])
            sampled.extend(zip(group, programs, strict=True))
        self.decoded_history = {p["entry"]: self.tags.milestones.get(p["entry"], {}) for p in prompts}
        rows = iter(sampled)
        self.decoded_pages.extend(list(islice(rows, len(page))) for page in pages)
        if (self.archive.entry_ids and self.later_proposal_version is None
                and self.first_verified_version is not None
                and self.proposal_version > self.first_verified_version):
            self.later_proposal_version = self.proposal_version

    def poll_results(self, timeout=0):
        # Thread CPU time excludes idle waits in poll and work done by child processes.
        started = time.thread_time()
        if not self.timing.enabled and (self.workers.capture is None or not self.workers.capture.active()):
            self.accept_results(self.workers.poll(timeout))
        else:
            with self.workers.span("polling"), self.timing.span("worker_poll"):
                results = self.workers.poll(timeout)
            with self.workers.span("results"), self.timing.span("handle_results"):
                self.accept_results(results)
        self.training_metrics["result_cpu_seconds"] += time.thread_time() - started

    def sample_deferral_depths(self):
        previous = self.deferral_depths
        last = {stage: self.workers.depth(stage) for stage in ORDINARY_STAGES}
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
                self.timing.handoffs = None
                if not self.timing.enabled:
                    self.workers.timing = None

    def batch(self):
        if self.assessment_dir is not None:
            self.start_assessment()
        self.poll_results()
        if self.worker_scaler and not self.worker_scaler.settled:
            self.scale_workers()
        self.train_pending()
        if self.workers.depth(*ORDINARY_STAGES) > 96:
            if self.timing.handoffs:
                self.timing.handoffs.deferred(self.workers, ORDINARY_STAGES)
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
            with self.workers.span("decoding"), self.timing.span("decode"):
                self.decode_pages()
        if not self.decoded_pages:
            return
        with self.timing.span("release_page"):
            self.release_page()

    def release_page(self):
        started = time.thread_time()
        if self.timing.enabled and self.proposal_version is not None:
            self.timing.counters["released_version_lag_sum"] += self.writer.version - self.proposal_version
            self.timing.counters["released_version_observations"] += 1
        prompts, model = zip(*self.decoded_pages.popleft())
        draw_inputs = [(self.budget(), self.rng.getrandbits(64)) for _ in prompts]
        draws = _native.draws(draw_inputs)
        rows = [i for i, prompt in enumerate(prompts) if prompt["entry"] in self.parents]
        edits = self.edit_proposals(prompts, rows)
        for i, (prompt, structure) in enumerate(zip(prompts, model, strict=True)):
            model_tags = origin("model")
            model_tags["earlier"] = self.decoded_history.pop(prompt["entry"], None)
            self.propose(prompt, structure, source="model", tags=model_tags)
            budget, _ = draw_inputs[i]
            fast_only = self.workers.depth("fast", "solver") >= FIT_BACKLOG_LIMIT
            opportunity = ("trial", self.solver_fit_seconds, self.solver_work_limit, fast_only)
            self.novelty.record(prompt, budget, draws[i], opportunity)
            self.propose(prompt, draws[i], source="independent")
            if i in edits:
                target, change, tags = edits[i]
                if change is None:
                    self.execution_failures["invalid_edit"] += 1
                else:
                    source = "archive_transfer" if tags["operation"].startswith("transfer_") else "edit"
                    self.propose(target, *change, source=source, tags=tags)
        self.workers.dispatch()
        self.training_metrics["proposal_cpu_seconds"] += time.thread_time() - started
        self.training_metrics["released_pages"] += 1
        if self.archive.examples:
            self.learn_due = True

    def drain(self, learn=True):
        """Finish submitted worker jobs without releasing another catalog page."""
        while self.workers.depth():
            self.poll_results(0.1)
        if learn:
            self.train_pending()

    def progress(self):
        sources = {source: counts.copy() for source, counts in self.proposal_sources.items()}
        # Older checkpoints retain total submissions and full solves, but no origins.
        sources["unattributed"] = dict(
            submitted=self.submitted - sum(row["submitted"] for row in self.proposal_sources.values()),
            first_full_solves=self.archive.full - sum(row["first_full_solves"] for row in self.proposal_sources.values()),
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
            pending_by_stage={stage: self.workers.depth(stage) for stage in self.workers.queues},
            execution_failures=dict(self.execution_failures),
            fast_workers=self.fast_workers,
            solver_workers=self.solver_workers,
            solver_fit_seconds=self.solver_fit_seconds,
            discovery_policy="trial",
            check_workers=self.check_workers,
            proposal_batch_size=self.proposal_batch_size,
            training_batch_size=self.training_batch_size,
            training_metrics=dict(self.training_metrics, feature_prep_cpu_seconds=self.learner.feature_prep_cpu_seconds),
            independent_draw_rate=1.0,
            solver_capacity_skips=self.solver_capacity_skips,
            solver_capacity_recoveries=self.solver_capacity_recoveries,
            proposal_deferrals=self.proposal_deferrals,
            proposal_deferral_seconds=self.proposal_deferral_seconds,
            proposal_deferrals_from_generation=self.proposal_deferrals_from_generation,
            proposal_deferral_depths=self.deferral_depths,
            proposal_model_version=self.proposal_version,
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
            counts["rebuild_inventory"] = self.rebuild_inventory
        return timed_summary(counts, self.elapsed())

    def report(self, summary=None, *, log=None):
        diagnostics = {"coordinator_timing": self.timing.snapshot()} if self.timing.enabled else {}
        if summary is None:
            # Pending includes the entire batch assigned to each occupied slot.
            # A final saved summary can predate shutdown and cannot use live queues.
            diagnostics["queued_by_stage"] = {stage: len(jobs) for stage, jobs in self.workers.queues.items()}
        if self.timing.handoffs is not None and (not self.worker_scaler or self.keep_handoffs):
            diagnostics["worker_handoffs"] = self.timing.handoffs.snapshot(self.workers)
        line = json.dumps(dict(
            self.progress() if summary is None else summary, **diagnostics,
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
        if args.command in ("requalify", "clean-state"):
            rules = None if args.rules is None else [name.strip() for name in args.rules.split(",") if name.strip()]
        if args.command == "status":
            print(json.dumps(saved_status(args.state, args.entry)))
        elif args.command == "clean-state":
            from .clean_state import clean_state
            print(json.dumps(clean_state(args.catalog,args.state,args.destination,args.history,generation=args.generation,
                                         original_state=args.original_state,rules=rules,dry_run=args.dry_run,verify_only=args.verify_only),
                             sort_keys=True))
        elif args.command == "requalify":
            from .rebuild import rebuild
            from .rebuild_inventory import Progress
            previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
            def diagnostic(fields):
                print(json.dumps(fields, sort_keys=True), file=sys.stderr, flush=True)
            monitor = Progress(diagnostic) if args.clean or args.sample or args.advance_to or args.history_root else None
            try:
                report = rebuild(args.catalog, args.state, destination=args.destination, generation=args.generation,
                                 entry=args.entry, rules=rules, workers=args.rebuild_workers, watched_entries=args.watch_entry,
                                 selective=not args.exhaustive,
                                 clean=args.clean, history=args.history, history_roots=args.history_root, sample=args.sample,
                                 seed=args.seed, advance_to=args.advance_to, progress=monitor,
                                 withdraw_rules=args.withdraw_rule, details_file=args.details_file)
                if args.clean and not report["published"]:
                    diagnostic(dict(stage="incomplete", cause="unresolved qualifications",
                                    affected=[r for r in report.get("inputs", []) if r["disposition"] == "unresolved"]
                                    or report.get("selections"), resume="inspect unresolved rows, repair the named history or worker fault and repeat this command with the same destination",
                                    **monitor.summary()))
                    return 1
                print(json.dumps(report, sort_keys=True))
            except (ValueError, OSError, sqlite3.Error, RuntimeError, KeyboardInterrupt) as exc:
                if not monitor and not isinstance(exc, KeyboardInterrupt):
                    raise
                if monitor:
                    diagnostic(dict(stage=monitor.stage, cause=str(exc) or "interrupted", affected=args.state,
                                    resume="correct the reported cause and repeat the same command",
                                    **monitor.summary()))
                if isinstance(exc, KeyboardInterrupt):
                    return 130
                return 2 if isinstance(exc, ValueError) else 1
            finally:
                signal.signal(signal.SIGTERM, previous)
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
                    proposal_batch_size=args.proposal_batch_size, training_batch_size=args.training_batch_size,
                    solver_fit_seconds=args.solver_fit_seconds,
                    assessment_dir=args.assessment_dir,
                    archive_transfer=args.archive_transfer, cross_target_matching=args.cross_target_matching,
                    started=started, stopped=lambda: stop,
                )) as run,
                run.timing.watch_stalls(),
                (open_progress_log(args.state) if args.log_progress else nullcontext()) as log,
            ):
                reported = 0
                next_report = 0.0
                saved = False
                while not stop and (args.run_seconds is None or run.clock() - run.started < args.run_seconds):
                    run.batch()
                    saved = run.maybe_save()
                    solved = len(run.archive.examples)
                    if run.clock() >= next_report or (solved and not reported):
                        if run.collect_results():
                            saved = False
                        run.report(log=log)
                        reported = solved
                        next_report = run.clock() + 5
                # An hourly save can also be the exit save when no newer
                # terminal results have changed the recovery point.
                if run.finish(saved=saved) or run.timing.enabled or log is not None:
                    run.report(saved_status(args.state), log=log)
        return 0
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
