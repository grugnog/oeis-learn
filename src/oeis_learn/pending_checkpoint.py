"""One periodic checkpoint, owned and published by the training coordinator."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import copy, deepcopy
import json
import threading
import time

from . import _native
from .state import RecoveryPoints, _observed, _unchanged, verified_files
from .timing import CoordinatorTiming


class PendingCheckpoint:
    """Retain the private marker and shared pin until verification settles.

    The worker sees only the frozen bundle and independent database images.
    The writer retains the freeze ticket, restore probe and rename authority.
    """

    def __init__(self, points, marker, raw, name, assets, digests):
        self.assets = assets
        try:
            self.owner = threading.get_ident()
            self.marker, self.raw, self.name = marker, raw, name
            self.record = json.loads(raw)
            self.generation = self.record["generation"]
            self.queued_bytes = sum(p.stat().st_size for p in (
                points.work_path(self.record), points.learner_path(self.record)))
            # Unpickling and exporting weights compete with training for
            # Python and PyTorch. Read only the just-persisted CPU bundle.
            with points.timing.span("deserialize_bundle"):
                self.learner = (_observed(points.learner_path(self.record)),
                                points._load_learner(self.record))
            self.parent = deepcopy(points.head)
            self.markers = points._records(refresh=True)
            self.root = points.root.parent
            self.validated = points._validated.copy()
            self.seals = copy(points.seals)
            self.digests = digests
            self.timed = points.timing.enabled
            self.range_workers = points.range_workers
            self.started = time.monotonic_ns()
            pool = assets.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="checkpoint"))
            self.future = pool.submit(self._check)
        except BaseException:
            assets.close()
            raise

    def _check(self):
        timing = CoordinatorTiming("summary" if self.timed else False)
        check = RecoveryPoints(self.root, timing=timing)
        check.head = self.parent
        check._validated = self.validated
        check.range_workers = self.range_workers
        check.seals = self.seals
        check.seals.timing = timing
        check._frozen_learner = self.learner
        record = json.loads(self.raw)
        for field in ("verified_metadata", "transition", "imported"):
            record.pop(field, None)
        start = time.thread_time_ns()
        with verified_files(timing=timing, previous=self.digests):
            dependencies, retire = check._check_pair(record, self.marker.parent)
        if json.dumps(record, allow_nan=False, sort_keys=True).encode() != self.raw:
            raise ValueError("verification disagrees with frozen checkpoint")
        if self.timed:
            timing.counters["checkpoint_background_ns"] += time.monotonic_ns() - self.started
            timing.counters["checkpoint_background_cpu_ns"] += time.thread_time_ns() - start
            for phase, (wall, _) in timing.totals.items():
                timing.counters[f"background_{phase}_ns"] += wall
        return dependencies, retire, check

    def check_owner(self):
        if threading.get_ident() != self.owner:
            raise RuntimeError("only the checkpoint owner can publish")

    def finish(self, points):
        self.check_owner()
        timing = points.timing
        start = time.monotonic_ns()
        with self.assets:
            deps, retire, check = self.future.result()
            ready = time.monotonic_ns()
            if (self.parent != points.head or self.record != json.loads(self.raw)
                    or not _unchanged(deps)):
                raise ValueError("changed checkpoint during background verification")
            rechecked = time.monotonic_ns()
            # SearchRestore both constructs a CPU model and restores the
            # process-wide random generator. Only run it between batches.
            with verified_files(timing=timing):
                with (timing.span("verify_training"),
                      closing(_native.Store(points.work_path(self.record), readonly=True, immutable=True)) as db):
                    points._check_training(db, self.record, self.learner[1], template_proof=check._training_proof)
                restored = time.monotonic_ns()
                export = check._score_export
                if export is not None:
                    with timing.span("rotate"):
                        retire = points._pack_originals(export, self.marker.parent, [points.learner_path(export)], retire)
            exported = time.monotonic_ns()
            points._commit(self.marker, self.raw, self.name, deps)
            committed = time.monotonic_ns()
            # _load_learner authenticated this file before dispatch. Both
            # the worker and the commit just rechecked its original stamp.
            self.digests[self.learner[0]] = self.record["learner"]
            points._writer_digests = self.digests
            points.seals = self.seals
            points.seals.timing = timing
        points._reclaim(self.record, deps, retire)
        if timing.enabled:
            # Consecutive, non-overlapping intervals. Capture and background
            # phase spans alone omit the coordinator's post-verification work.
            retired = time.monotonic_ns()
            timing.counters.update(check.timing.counters)
            timing.counters["checkpoint_verification_lag_ns"] += committed - self.started
            timing.counters["checkpoint_wait_ns"] += ready - start
            timing.counters["settle_recheck_ns"] += rechecked - ready
            timing.counters["settle_training_ns"] += restored - rechecked
            timing.counters["settle_export_ns"] += exported - restored
            timing.counters["settle_commit_ns"] += committed - exported
            timing.counters["settle_retire_ns"] += retired - committed
            timing.counters["checkpoint_settle_ns"] += retired - start
            timing.counters["checkpoint_queued_bytes"] += self.queued_bytes
        return self.record
