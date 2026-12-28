"""Read-only reassessment. Only the coordinator owns the migration databases."""

import multiprocessing
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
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


def _start(catalog, snapshot, mapping, digest, policy, epoch, version, previous, revision):
    global _checker
    index = _native.CatalogIndex(mapping, digest)
    reader = _native.CatalogReader(catalog)
    old = _native.CatalogReader(str(previous)) if previous else None
    if (reader.revision != snapshot["revision"] or index.projection != snapshot["visible"]
            or old and old.revision != revision):
        raise ValueError("changed migration worker inputs")
    _checker = Checker(index, snapshot, policy, epoch, version, reader, old)


def _check_one(checker, task, timings, ordinal):
    try:
        key, decision, prepared = checker.check(task, timings)
    except ValueError as error:
        raise ValueError(f"migration occurrence {ordinal}: {error}") from error
    if key != task[0]:
        raise ValueError(f"out-of-order migration receipt at occurrence {ordinal}")
    return key, decision, prepared


def _check_batch(first, tasks):
    timings = Counter()
    with evidence.binding_cache():
        return [_check_one(_checker, task, timings, i) for i, task in enumerate(tasks, first)], timings


def _batches(tasks, limit=16, budget=1 << 20):
    """Bound queued input by bytes as well as count. An outlier travels alone."""
    batch, size = [], 0
    for task in tasks:
        payload = len(encode(task[1]))
        guest = len(task[2] or b"")
        if max(payload, guest) > _native.EVIDENCE_BYTES:
            raise ValueError(f"migration occurrence {task[0][0]} exceeds evidence budget")
        weight = payload + guest
        if batch and (len(batch) >= limit or size + weight > budget):
            yield batch
            batch, size = [], 0
        batch.append(task)
        size += weight
    if batch:
        yield batch


def _ordered(pool, tasks, workers, progress, readers):
    pending = deque()

    def stamps(batch):
        entries = sorted({key[2] for key, _, _ in batch})
        return [reader.reuse_identity(entry, reader.revision) for reader in readers for entry in entries]

    def drain():
        batch, before, future = pending.popleft()
        start = time.monotonic()
        results, timings = future.result()
        progress.nested["worker_wait"] += time.monotonic() - start
        progress.nested.update(timings)
        if stamps(batch) != before:
            raise ValueError("changed migration worker source")
        for task, (key, result, prepared) in zip(batch, results, strict=True):
            if key != task[0]:
                raise ValueError("out-of-order migration receipt")
            yield key, task[1], result, prepared

    try:
        first = progress.committed + 1
        for batch in _batches(tasks):
            pending.append((batch, stamps(batch), pool.submit(partial(_check_batch, first), batch)))
            first += len(batch)
            if len(pending) >= workers * 2:
                yield from drain()
        while pending:
            yield from drain()
    finally:
        for _, _, future in pending:
            future.cancel()


def ordered(tasks, source, target, reader, workers, progress):
    epoch = target.publisher.epoch
    policy = target.configuration["policy"]
    version = source.receipt["model_version"]
    previous = getattr(source, "previous", None)
    if workers == 1:
        checker = Checker(target.index, target.snapshot, policy, epoch, version, reader, previous)
        for ordinal, task in enumerate(tasks, progress.committed + 1):
            progress.active_ordinal = ordinal
            key, result, prepared = _check_one(checker, task, progress.nested if progress.enabled else None, ordinal)
            yield key, task[1], result, prepared
        return
    # The supervisor keeps the sealed mapping alive until every process exits.
    args = (*target.worker_args[:4], policy, epoch, version, source.previous_root,
            previous.revision if previous else None)
    old_inputs = matching._inputs(source.previous_root) if previous else None
    readers = [reader, previous] if previous and source.previous_root != target.catalog else [reader]
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                             initializer=_start, initargs=args) as pool:
        yield from _ordered(pool, tasks, workers, progress, readers)
    if previous and old_inputs != matching._inputs(source.previous_root):
        raise ValueError("changed migration predecessor inputs")
