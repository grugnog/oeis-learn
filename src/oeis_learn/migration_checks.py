"""Read-only reassessment. Only the coordinator owns the migration databases."""

import json
import multiprocessing
import os
import signal
import sys
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial

from . import _native, evidence, matching, publication, qualification
from .tested import encode


@dataclass
class Checker:
    index: object
    snapshot: dict
    policy: str
    epoch: int
    model_version: int
    reader: object
    previous: object

    def prepare(self, identity, entry, data, check):
        """Create a detached receipt for the same executable without fitting it."""
        from .migration import provenance

        batch = matching.FittedBatch(self.index, self.snapshot, rules=[], policy=self.policy)
        origin, version, attempted = provenance(data, self.index, entry, self.model_version)
        owner = data.get("comparison_owner", identity)
        proposal = batch.register(run=f"reattest/{owner}/{attempted}", cursor=0, entry=attempted, origin=origin,
                                  model_version=version, solver="reattest", policy="reattest/v1",
                                  rng_ref=owner, **data["binding"])
        group, = batch.start()
        if group.binding != data["binding"]:
            raise ValueError("attestation would change the selected executable")
        group.recipients = (entry,)
        qualification.attest(group, entry, check)
        qualification.restore_extension(group, entry, check, data["qualification"].get("possible_extension"))
        return publication.prepare(group, {entry: check}, epoch=self.epoch), proposal

    def check(self, task, timings):
        start = time.monotonic() if timings is not None else None
        key, data, guest = task
        identity, _, entry, _ = key
        try:
            prompt = self.index.prompt(entry)
        except (KeyError, ValueError):
            prompt = None
        previous = data["qualification"]
        old = self.previous
        if old and previous.get("revision", (previous.get("coverage") or {}).get("revision")) != old.revision:
            old = None
        inputs = dict(previous_prompt=data["prompt"], previous_binding=data["binding"],
                      guest=_native.guest_bytes() if guest is None else guest,
                      history=data["history"], revoked=data["revoked"])
        result = evidence.reassess(self.reader, entry, prompt, data["binding"], previous, old_reader=old, **inputs)
        if old and result["reason"] == "source_unavailable":
            # A missing predecessor object need not prevent fresh qualification.
            result = evidence.reassess(self.reader, entry, prompt, data["binding"], previous, **inputs)
        if not prompt:
            result.update(status="unavailable", reason="prompt_unavailable")
        elif data["revoked"] or result["reason"] in {
                "incompatible_history", "changed_guest", "missing_selection", "changed_execution"}:
            result["status"] = "quarantined"
        check = result.pop("check", None)
        if timings is not None:
            checked = time.monotonic()
            timings["source_checks"] += checked - start
        prepared = self.prepare(identity, entry, data, check) if result["status"] == "reusable" else None
        if timings is not None:
            timings["proof_preparation"] += time.monotonic() - checked
        return key, result, prepared


def follow_parent(parent):
    """A killed supervisor must not strand a checker holding a mapped catalog."""
    if sys.platform == "linux":
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, int(signal.SIGKILL), 0, 0, 0):  # PR_SET_PDEATHSIG
            raise OSError(ctypes.get_errno(), "cannot bind checker lifetime")
        if os.getppid() != parent:  # The supervisor died before prctl.
            os._exit(1)


def stop_children(children):
    """Escalate only after cancellation. Healthy checks have no deadline."""
    for child in children:
        if child.is_alive():
            child.terminate()
    deadline = time.monotonic() + 2
    for child in children:
        child.join(max(0, deadline - time.monotonic()))
        if child.is_alive():
            child.kill()
            child.join()


def _start(catalog, snapshot, mapping, digest, policy, epoch, version, previous, revision, parent):
    global _checker
    follow_parent(parent)
    index = _native.CatalogIndex(mapping, digest)
    reader = _native.CatalogReader(catalog)
    old = _native.CatalogReader(str(previous)) if previous else None
    if (reader.revision != snapshot["revision"] or index.projection != snapshot["visible"]
            or old and old.revision != revision):
        raise ValueError("changed migration worker inputs")
    _checker = Checker(index, snapshot, policy, epoch, version, reader, old)


# Queue credit includes the coordinator's source, transport and worker
# copies, the retained envelope and the maximum possible reply. This is a
# canonical byte bound, not an estimate of Python heap or process RSS.
IN_FLIGHT_BYTES = 256 << 20


class Request(tuple):
    """Three checker inputs plus coordinator-only bookkeeping."""

    retained = 0


class Checked(tuple):
    """Canonical slices are consumed exactly once by the integrated writer."""

    def slices(self):
        parts = b"[", self.key, b",", self.source, b",", self.proof, b",", self.publication, b"]"
        del self.key, self.source, self.publication
        return parts


def budget_error(ordinal, kind):
    error = ValueError(f"migration occurrence {ordinal} exceeds evidence budget for {kind}, "
                       "preserve the cut and resume with sufficient resources")
    error.ordinal = ordinal
    return error


def _admit(task, ordinal):
    request = task if isinstance(task, Request) else Request(task)
    limit = _native.EVIDENCE_BYTES
    guest = len(request[2] or b"")
    if guest > limit or request.retained > 2*limit:
        raise budget_error(ordinal, "guest or envelope")
    request.source = encode(request[1])
    request.key = encode(request[0])
    if len(request.source) + len(request.key) > limit:
        raise budget_error(ordinal, "input")
    request.ordinal = ordinal
    request.size = len(request.source) + guest + request.retained
    request.credit = 3 * (len(request.key) + len(request.source) + guest + limit) + request.retained
    if request.credit > IN_FLIGHT_BYTES:
        raise budget_error(ordinal, "queue")
    return request


def _requests(tasks, progress):
    ordinal = progress.committed + 1
    records = iter(tasks)
    while True:
        progress.active_ordinal = ordinal
        try:
            task = next(records)
        except StopIteration:
            progress.active_ordinal = None
            return
        except ValueError as error:
            if getattr(error, "ordinal", None) == ordinal:
                raise
            # A missing object and an oversized object can share a bounded
            # lookup. Keep its actual explanation with the affected ordinal.
            failure = ValueError(f"migration occurrence {ordinal}: {error}")
            failure.ordinal = ordinal
            raise failure from error
        yield _admit(task, ordinal)
        ordinal += 1


def _serialized(decision, prepared, ordinal):
    proof = encode(decision)
    publication = encode(prepared) if prepared is not None else b"null"
    if len(proof) + (len(publication) if prepared is not None else 0) > _native.EVIDENCE_BYTES:
        raise budget_error(ordinal, "reply")
    return proof, publication


def _check_one(checker, task, timings, ordinal):
    try:
        key, decision, prepared = checker.check(task, timings)
        if key != task[0]:
            raise ValueError("out-of-order migration receipt")
    except ValueError as error:
        failed = ValueError(f"migration occurrence {ordinal}: {error}")
        failed.ordinal = ordinal
        raise failed from error
    return key, decision, prepared


def _check_batch(first, tasks, measure=False):
    timings = Counter()
    if measure:
        start = time.monotonic_ns()
    # Serialize the proof once, before placing the result on the return
    # queue. Never retain a batch of arbitrarily expanded Python proofs.
    replies = []
    with evidence.binding_cache():
        for i, task in enumerate(tasks, first):
            key, decision, prepared = _check_one(_checker, task, timings, i)
            replies.append((key, *_serialized(decision, prepared, i)))
    if measure:
        timings["interval"] = start, time.monotonic_ns()
    return replies, timings


def _batches(tasks, limit=2, budget=1 << 20):
    """Group by logical input size. An outlier within the hard limit travels alone."""
    batch, size, credit = [], 0, 0
    for ordinal, task in enumerate(tasks, 1):
        if not isinstance(task, Request) or not hasattr(task, "size"):
            task = _admit(task, ordinal)
        if batch and (size + task.size > budget or credit + task.credit > IN_FLIGHT_BYTES):
            yield batch
            batch, size, credit = [], 0, 0
        batch.append(task)
        size += task.size
        credit += task.credit
        if len(batch) == limit or size >= budget:
            yield batch
            batch, size, credit = [], 0, 0
    if batch:
        yield batch


def _record(task, result, prepared, proof, publication):
    record = Checked((task[0], task[1], result, prepared))
    record.key, record.source, record.proof, record.publication = task.key, task.source, proof, publication
    if prepared is not None:
        # The publication is [batch,proposal]. Debit just the batch in
        # migration._write, excluding the proposal and three delimiters.
        record.publication_bytes = len(publication) - len(encode(prepared[1])) - 3
    return record


class Usage:
    """Collect only for the bounded calibration cut. Never retain a full import timeline."""

    def __init__(self):
        self.intervals = []
        self.pending = self.credit = 0
        self.batches = Counter()

    def submit(self, count, depth, credit):
        self.batches[count] += 1
        self.pending = max(self.pending, depth)
        self.credit = max(self.credit, credit)

    def report(self):
        def peak(pairs):
            changes = Counter()
            for start, end in pairs:
                changes[start] += 1
                changes[end] -= 1
            high = current = 0
            for point in sorted(changes):
                current += changes[point]
                high = max(high, current)
            return high

        return dict(submitted=self.batches.total(), batches=dict(self.batches),
                    requests=sum(k*v for k, v in self.batches.items()),
                    peak_credit_bytes=self.credit, peak_pending=self.pending,
                    peak_waiting=peak((q, a) for q, a, _ in self.intervals),
                    peak_active=peak((a, b) for _, a, b in self.intervals))


def _ordered(pool, tasks, workers, progress, readers):
    usage = getattr(progress, "checker_usage", None)
    pending = deque()
    reserved = 0

    def stamps(batch):
        entries = sorted({key[2] for key, _, _ in batch})
        return [reader.reuse_identity(entry, reader.revision) for reader in readers for entry in entries]

    def drain():
        nonlocal reserved
        batch, before, future, credit, submitted = pending.popleft()
        progress.active_ordinal = batch[0].ordinal
        start = time.monotonic()
        try:
            while not future.done() and not wait([future], timeout=30).done:
                progress.emit(waiting_for=batch[0].ordinal, outstanding=len(pending)+1, credited_bytes=reserved)
            results, timings = future.result()
            if usage and (interval := timings.pop("interval", None)):
                usage.intervals.append((submitted, *interval))
        except ValueError as error:
            progress.active_ordinal = getattr(error, "ordinal", batch[0].ordinal)
            raise
        progress.nested["worker_wait"] += time.monotonic() - start
        progress.nested.update(timings)
        if stamps(batch) != before:
            raise ValueError("changed migration worker source")
        for task, (key, proof, publication) in zip(batch, results, strict=True):
            progress.active_ordinal = task.ordinal
            if key != task[0]:
                raise ValueError("out-of-order migration receipt")
            if not isinstance(proof, bytes):
                proof, publication = _serialized(proof, publication, task.ordinal)
            result, prepared = json.loads(proof), json.loads(publication)
            yield _record(task, result, tuple(prepared) if prepared is not None else None, proof, publication)
        reserved -= credit

    try:
        for batch in _batches(_requests(tasks, progress)):
            credit = sum(task.credit for task in batch)
            while pending and reserved + credit > IN_FLIGHT_BYTES:
                yield from drain()
            send = partial(_check_batch, batch[0].ordinal, measure=True) if usage else partial(_check_batch, batch[0].ordinal)
            before = stamps(batch)
            submitted = time.monotonic_ns() if usage else None
            pending.append((batch, before, pool.submit(send, list(map(tuple, batch))), credit, submitted))
            reserved += credit
            if usage:
                usage.submit(len(batch), len(pending), reserved)
            if len(pending) >= workers * 2:
                yield from drain()
        while pending:
            yield from drain()
    finally:
        for _, _, future, _, _ in pending:
            future.cancel()


def ordered(tasks, source, target, reader, workers, progress):
    epoch = target.publisher.epoch
    policy = target.configuration["policy"]
    version = source.receipt["model_version"]
    previous = getattr(source, "previous", None)
    if workers == 1:
        checker = Checker(target.index, target.snapshot, policy, epoch, version, reader, previous)
        for task in _requests(tasks, progress):
            timings = progress.nested if progress.enabled else None
            usage = getattr(progress, "checker_usage", None)
            if usage:
                usage.submit(1, 1, task.credit)
                start = time.monotonic_ns()
            _, result, prepared = _check_one(checker, task, timings, task.ordinal)
            if usage:
                usage.intervals.append((start, start, time.monotonic_ns()))
            yield _record(task, result, prepared, *_serialized(result, prepared, task.ordinal))
        return
    # The supervisor keeps the sealed mapping alive until every process exits.
    args = (*target.worker_args[:4], policy, epoch, version, source.previous_root,
            previous.revision if previous else None, os.getpid())
    old_inputs = matching._inputs(source.previous_root) if previous else None
    readers = [reader, previous] if previous and source.previous_root != target.catalog else [reader]
    with checker_pool(workers, _start, args) as pool:
        yield from _ordered(pool, tasks, workers, progress, readers)
    if previous and old_inputs != matching._inputs(source.previous_root):
        raise ValueError("changed migration predecessor inputs")


@contextmanager
def checker_pool(workers, initializer, args):
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                             initializer=initializer, initargs=args) as pool:
        try:
            yield pool
        except BaseException:
            # Python 3.12 shutdown(cancel_futures=True) joins running work.
            # Stop only this pool, before __exit__ releases shared resources.
            if hasattr(pool, "kill_workers"):
                pool.kill_workers()
            else:
                stop_children(tuple(pool._processes.values()))
            raise
