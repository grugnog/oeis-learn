"""Prepare historical replacements, then retire originals under an exclusive pin."""

import os
import sys

import torch

from . import checkpoint_pages, checkpoint_staging, recovery_inventory
from .checkpoint_files import file_stamp, fsync_directory, observed, unchanged, verified_files
from .learning import compact_model
from .recovery_inventory import recent_generations


def defer(points, paths, reason):
    if not points.timing.enabled:
        return
    fresh = set(paths) - points._deferred.keys()
    for path in fresh.copy():
        try:
            path.lstat()
        except FileNotFoundError:
            fresh.remove(path)
        except OSError:
            pass
    points._deferred.update(dict.fromkeys(fresh, reason))
    points.timing.counters["checkpoint_defer_" + reason] += len(fresh)
    checkpoint_pages.account_originals(points.timing, fresh, "checkpoint_deferred_bytes")
    account_debt(points)


def account_debt(points):
    if points.timing.enabled:
        for path in list(points._deferred):
            try:
                path.lstat()
            except FileNotFoundError:
                del points._deferred[path]
            except OSError:
                pass
        checkpoint_pages.account_originals(points.timing, points._deferred, "checkpoint_outstanding_bytes", gauge=True)


def prepare(points, record, staging):
    """Prepare replacements, retaining two verified standalone pairs."""
    candidates = []
    if not points.head or not points.head.get("parent") or points.profile_only():
        return {}
    try:
        generation, work = points.head["parent"]
        # Identify superseded originals before proving their contents.
        # A failed proof is a reason to retain them, never to lose the cost.
        if work not in (points.head["work"], record["work"]):
            candidates.extend((points.root / work, points.root / (work + ".replica")))
        if points.timing.enabled:
            old = next((p for p in points._records() if int(p.name[:16]) == generation), None)
            if old is not None:
                row = points._marker(old)
                if ("compact_weights_sha256" in row and points.learner_path(row) not in
                        (points.learner_path(points.head), points.learner_path(record))):
                    candidates.append(points.learner_path(row))
        with points.timing.span("verify_prior"):
            prior = points._retained_pair(generation, require_learner=False)
        if prior["work"] != work:
            raise ValueError("changed checkpoint ancestry")
        # A fork can have other unrepaired dependencies. Defer all
        # reclamation on it to an explicit complete cleanup walk.
        if points.forked(record) or points.forked(points.head):
            raise ValueError("fallback history requires explicit complete cleanup")
        candidates.clear()
        if "ranges" not in prior and work not in (points.head["work"], record["work"]):
            path = points.work_path(prior)
            if path.is_file():
                candidates.append(path)
        old = points.learner_path(prior)
        if (old not in (points.learner_path(points.head), points.learner_path(record))
                and "compact_weights_sha256" in prior and old.is_file()):
            if points._frozen_learner is None:
                candidates.append(old)
            else:
                # Leave all PyTorch serialization to the coordinator.
                points._score_export = prior
    except points._damaged as exc:
        defer(points, candidates, "proof")
        print(f"Kept historical checkpoint assets ({exc})", file=sys.stderr)
        return {}
    return pack_originals(points, prior, staging, candidates, {})


def pack_originals(points, prior, staging, candidates, retire):
    checkpoint_pages.account_originals(points.timing, candidates, "checkpoint_packing_bytes")
    try:
        for path in candidates:
            retire[path] = replacement(points, prior, path, staging)
    except points._damaged as exc:
        affected = set(candidates).union(retire)
        if points._score_export:
            affected.add(points.learner_path(points._score_export))
        points._score_export = None
        defer(points, affected, "replacement")
        print(f"Kept historical checkpoint assets ({exc})", file=sys.stderr)
        return {}
    return retire


def replacement(points, row, path, staging):
    if not (stamp := checkpoint_pages.owned(path)):
        raise ValueError("unowned recovery asset")
    if path == points.work_path(row):
        previous = points.root / row["parent"][1] if row.get("parent") else None
        with points.timing.span("archive_ranges"), points.timing.scan("pack"):
            proof = checkpoint_pages.archive(path, retire=False, timing=points.timing, base=previous)
    else:
        export_model(points, row, staging)
        compact = points._compact_path(row)
        proof = {compact: file_stamp(compact.stat())}
    proof[path] = stamp
    return proof


def export_model(points, row, staging):
    """The publication pins the exact tensor digest before any rotation."""
    path = points._compact_path(row)
    if not path.exists():
        model = points._load_learner(row)["bundle"]["learner"]
        pending = staging / "scoring"
        with points.timing.span("export_model"):
            compact = compact_model(model, dict(model_version=model["version"]))
            with checkpoint_staging.create(pending) as stream:
                torch.save(compact, stream)
                stream.flush()
                os.fsync(stream.fileno())
                if points.timing.enabled:
                    points.timing.counters["export_written_bytes"] += stream.tell()
            os.replace(pending, path)
    fsync_directory(points.root)
    points._read_compact(row, path)


def reclaim(points, record, dependencies, pending):
    # Never upgrade a reader's shared lock in place. Recheck the whole
    # inventory after taking the exclusive lock on this side of commit.
    if pending:
        try:
            with points.timing.span("retire"), checkpoint_pages.pin(points.root, exclusive=True):
                points.check_writer()
                history = points.history(dependencies)
                if any(points.forked(row) for _, row in history):
                    raise ValueError("fallback history requires explicit complete cleanup")
                if history[-1][1] != record or not unchanged(dependencies):
                    raise ValueError("changed recovery pair")
                with verified_files(timing=points.timing):
                    recovery_inventory.pin_history(points, history, pending, dependencies)
                    recovery_inventory.pin_scores(points, history, pending, dependencies)
                retire(points, history, pending, dependencies=dependencies)
        except points._damaged as exc:
            defer(points, pending, "reader" if isinstance(exc, BlockingIOError) else "inventory")
            print(f"Checkpoint cleanup deferred ({exc})", file=sys.stderr)


def retire(points, history, pending, report=None, *, dependencies=None):
    """Unlink only verified, unchanged, superseded copies in the owned tree."""
    recent = recent_generations(history)
    keep = set()
    for _, row in history:
        if row["generation"] in recent or "compact_weights_sha256" not in row:
            keep.add(points.learner_path(row))
        if row["generation"] in recent:
            keep.update(points.work_paths(row))
    if not keep.isdisjoint(pending):
        raise ValueError("changed recovery inventory")
    for assets in pending.values():
        if any(file_stamp(path.lstat()) != stamp for path, stamp in assets.items()):
            raise ValueError("changed replacement after verification")
    try:
        for path, assets in pending.items():
            points.checkpoint_fault("before_unlink")
            if points.writer is not None:
                points.check_writer()
            if dependencies and not unchanged(dependencies):
                raise ValueError("changed recovery pair before retirement")
            if any(file_stamp(item.lstat()) != stamp for item, stamp in assets.items()):
                raise ValueError("changed recovery replacement")
            info = path.lstat()
            try:
                unlink(path, assets[path], report)
            finally:
                if points.timing.enabled and observed(path) is None:
                    points.timing.counters["checkpoint_reclaimed_bytes"] += info.st_size
                    points.timing.counters["checkpoint_reclaimed_allocated_bytes"] += info.st_blocks*512
                    points._deferred.pop(path, None)
    finally:
        fsync_directory(points.root)


def unlink(path, stamp, report):
    stat = path.lstat()
    try:
        checkpoint_pages.remove_owned(path, stamp)
    finally:
        # An interrupted cleanup may fail after an unlink already took
        # effect. Count only names observed absent, including on retry.
        if report is not None:
            try:
                path.lstat()
            except FileNotFoundError:
                report["removed_files"] += 1
                report["removed_bytes"] += stat.st_size
                report["removed_allocated_bytes"] += stat.st_blocks * 512
