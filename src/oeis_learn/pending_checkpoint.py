"""One periodic checkpoint, owned and published by the training coordinator."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import copy, deepcopy
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import threading
import time

from . import _native, checkpoint_staging
from .state import RecoveryPoints, _observed, _read_marker, _unchanged, metadata_seal, verified_files
from .timing import CoordinatorTiming


@dataclass(frozen=True)
class Verification:
    dependencies: dict
    retire: dict
    training_proof: object
    projection: tuple
    evidence: str | None
    score_export: dict | None
    counters: dict
    deferred: dict
    seals: object
    digests: dict


@dataclass(frozen=True)
class Capture:
    """No live writer, executor, publication ticket or resource stack."""
    root: Path
    marker: Path
    raw: bytes
    learner: tuple
    parent: dict | None
    validated: dict
    seals: object
    digests: dict
    range_workers: int
    timed: bool
    started: int

    def verify(self):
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
        return Verification(dependencies, retire, check._training_proof, check._projection,
                            self.seals.evidence, check._score_export, timing.counters,
                            check._deferred, self.seals, self.digests)


class PendingCheckpoint:
    """Retain the private marker and shared pin until verification settles.

    The worker sees only the frozen bundle and independent database images.
    The writer retains the authorization, restore probe and rename authority.
    """

    def __init__(self, points, prepared, raw, name, cut, assets, digests):
        self.assets = assets
        try:
            self.owner = threading.current_thread()
            self.marker, self.identity = prepared
            self.raw, self.name, self.cut = raw, name, cut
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
            seals = copy(points.seals)
            seals.timing = None
            self.started = time.monotonic_ns()
            capture = Capture(points.root.parent, self.marker, raw, self.learner,
                              deepcopy(self.parent), points._validated.copy(), seals,
                              digests, points.range_workers, points.timing.enabled, self.started)
            pool = assets.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="checkpoint"))
            self.future = pool.submit(capture.verify)
        except BaseException:
            assets.close()
            raise

    def check_owner(self):
        if threading.current_thread() is not self.owner:
            raise RuntimeError("only the checkpoint owner can publish")

    def _publish(self, points, result, deps):
        if self.record != json.loads(self.raw):
            raise ValueError("changed private checkpoint record")
        roots = self.record["inputs"]["roots"]
        if not isinstance(roots["evidence"], dict):
            points._commit((self.marker, self.identity), self.raw, self.name, self.cut, deps)
            return

        # The ticket authorized one exact input witness. It cannot be reused
        # after thaw. Only the owner can resolve its deterministic digest.
        points.check_writer()
        if (_read_marker(self.marker) != (self.raw, self.identity)
                or self.name != f"{self.generation:016d}-{hashlib.sha256(self.raw).hexdigest()}.commit"
                or not result.evidence or result.evidence != result.seals.evidence
                or roots["evidence"] != {"publication_inputs": list(result.seals.inputs)}):
            raise ValueError("changed private checkpoint authorization")
        roots["evidence"] = result.evidence
        self.record["verified_metadata"] = metadata_seal(self.record)
        raw = json.dumps(self.record, allow_nan=False, sort_keys=True).encode()
        marker = self.marker.parent / "sealed"
        with checkpoint_staging.create(marker) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        name = f"{self.generation:016d}-{hashlib.sha256(raw).hexdigest()}.commit"
        points._commit((marker, _observed(marker)), raw, name, self.cut, {**deps, self.marker: self.identity})

    def finish(self, points):
        self.check_owner()
        timing = points.timing
        start = time.monotonic_ns()
        with self.assets:
            points.check_writer()
            result = self.future.result()
            deps, retire = result.dependencies, result.retire
            ready = time.monotonic_ns()
            if (self.parent != points.head or self.record != json.loads(self.raw)
                    or not _unchanged(deps)):
                raise ValueError("changed checkpoint during background verification")
            rechecked = time.monotonic_ns()
            # SearchRestore both constructs a CPU model and restores the
            # process-wide random generator. Only run it between batches.
            # Only the original whose score must be exported can use the
            # verifier's digest. A replacement inode must be read again.
            export = result.score_export
            prior = {}
            if export:
                stamp = _observed(points.learner_path(export))
                if result.digests.get(stamp) == export["learner"]:
                    prior[stamp] = export["learner"]
            with verified_files(timing=timing, previous=prior):
                with (timing.span("verify_training"),
                      closing(_native.Store(points.work_path(self.record), readonly=True, immutable=True)) as db):
                    points._check_training(db, self.record, self.learner[1], result.projection,
                                           template_proof=result.training_proof)
                restored = time.monotonic_ns()
                if export is not None:
                    with timing.span("rotate"):
                        retire = points._pack_originals(export, self.marker.parent, [points.learner_path(export)], retire)
            exported = time.monotonic_ns()
            self._publish(points, result, deps)
            committed = time.monotonic_ns()
            # _load_learner authenticated this file before dispatch. Both
            # the worker and the commit just rechecked its original stamp.
            result.digests[self.learner[0]] = self.record["learner"]
            points._writer_digests = result.digests
            points.seals = result.seals
            points.seals.timing = timing
        points._reclaim(self.record, deps, retire)
        if timing.enabled:
            # Consecutive, non-overlapping intervals. Capture and background
            # phase spans alone omit the coordinator's post-verification work.
            retired = time.monotonic_ns()
            points._deferred.update(result.deferred)
            timing.counters.update(result.counters)
            points._account_debt()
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
