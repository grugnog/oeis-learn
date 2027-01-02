"""Inspect and retry deferred retirements under the recovery inventory pin."""

from collections import Counter
from contextlib import closing
from pathlib import Path

from . import _native, checkpoint_pages, checkpoint_rotation, checkpoint_staging, recovery_inventory
from .checkpoint_files import file_stamp, fsync_directory, unchanged, verified_files
from .recovery_inventory import recent_generations


# Each deletion must recheck the full dependency graph including in-place
# writes, which a directory timestamp alone cannot detect. Bound that work
# independently of a backlog left by an interrupted publication.
CLEANUP_BATCH = 32
ORPHAN_BATCH = 65536


def start(*, apply):
    return dict(status="complete" if apply else "inspection", reasons=[], expected_allocated_bytes=0,
                removed_bytes=0, removed_allocated_bytes=0, removed_files=0, sqlite_free_pages=None,
                sqlite_free_pages_scope="unavailable without an authenticated standalone head",
                staged_allocated_bytes=0, cache_allocated_bytes=0, scratch_allocated_bytes=0,
                unowned_allocated_bytes=0, remaining_allocated_bytes=0, rewritten=0,
                live_allocated_bytes=0, created_allocated_bytes=0, cache_recomputations=0,
                inventory_complete=False, retained=[])


def observe_history(report, points, history):
    head = history[-1][1]
    if "ranges" not in head and points.work_path(head).is_file():
        with closing(_native.Store(points.work_path(head), readonly=True, immutable=True)) as db:
            report["sqlite_free_pages"] = db.execute("PRAGMA freelist_count").fetchone()[0]
            report["sqlite_free_pages_scope"] = "latest committed work image"
    report["generations"] = len(history)
    report["fallbacks"] = [
        dict(generation=row["generation"], parent=row["parent"][0],
             rejected=row.get("rejected"), reasons_recorded="rejected" in row)
        for _, row in history if points.forked(row)]


def observe_cache(report, root, damaged):
    """Observe cache pressure without opening a writer or evicting any rows."""
    from .evaluation import CurrentArchive

    cache = root / "executions.sqlite"
    if cache.is_symlink() or not cache.is_file():
        return
    try:
        with closing(_native.Store(cache, readonly=True, immutable=True)) as db:
            size, owners, idle = db.execute("""SELECT bytes,
                    (SELECT count(*) FROM owners), (SELECT count(*) FROM idle)
                    FROM usage WHERE singleton=1""").fetchone()
            report["execution_cache"] = dict(
                logical_bytes=size, owners=owners, idle=idle, target_bytes=CurrentArchive.execution_target,
                overage_bytes=max(0, size - CurrentArchive.execution_target))
    except damaged as exc:
        # A disposable cache with a pending WAL cannot serve as an
        # immutable observation. Its contents never grant delete rights.
        report["execution_cache"] = dict(unavailable=str(exc))


def finish(report, root, before, keep, reclaimable, *, apply):
    try:
        # Include partially installed files after a failed replacement,
        # even when verification never authorized a single deletion.
        observed = (before if before and not apply else
                    recovery_inventory.census(root, keep, reclaimable, verified=report["inventory_complete"]))
        report.update(observed)
        if apply and report["status"] == "complete" and report["remaining_files"]:
            report["status"] = "deferred"
            report["reasons"].append("Cleanup batch complete. Repeat cleanup --apply to continue.")
        groups = Counter(observed["allocation_by_role"])
        scratch = groups["scratch"] + report.get("external_scratch_allocated_bytes", 0)
        report.update(unowned_allocated_bytes=groups["unknown"], staged_allocated_bytes=groups["staged"],
                      pinned_allocated_bytes=groups["pinned"], cache_allocated_bytes=groups["cache"],
                      live_allocated_bytes=groups["live"] + groups["pinned"],
                      scratch_allocated_bytes=scratch,
                      remaining_allocated_bytes=groups["reclaimable"] + groups["staged"] + groups["unknown"]
                      + scratch)
        if before and apply:
            report["created_allocated_bytes"] = max(0, observed["physical_allocated_bytes"]
                    - before["physical_allocated_bytes"] + report["removed_allocated_bytes"])
    except OSError as exc:
        report.update(status="deferred", inventory_complete=False)
        report["reasons"].append(f"Physical census incomplete ({exc})")
    report["net_reclaimed_allocated_bytes"] = report["removed_allocated_bytes"] - report["created_allocated_bytes"]
    if report["unowned_allocated_bytes"]:
        report["retained"].append("unknown file ownership")
    if report["staged_allocated_bytes"]:
        report["retained"].append("unverified staging files")
    if report["scratch_allocated_bytes"]:
        report["retained"].append("scratch files are checked on exclusive publisher startup")
    return report


def _candidates(points, history):
    recent = recent_generations(history)
    keep_learners = {points.learner_path(row) for _, row in history
                     if row["generation"] in recent or "compact_weights_sha256" not in row}
    keep_work = {row["work"] for _, row in history if row["generation"] in recent}
    seen = set()
    for _, row in history:
        if row["generation"] in recent:
            continue
        paths = []
        if "ranges" not in row and row["work"] not in keep_work:
            paths.append(points.work_path(row))
        if points.learner_path(row) not in keep_learners:
            paths.append(points.learner_path(row))
        for path in paths:
            if path not in seen and path.exists():
                seen.add(path)
                yield row, path


def retirement_candidates(points, cut):
    """Keep unowned originals pinned even when a replacement exists."""
    candidates, reserved, unowned = {}, set(), set()
    for row, path in _candidates(points, cut.history):
        if path == points.work_path(row):
            reserved.add(row["work"])
        stamp = checkpoint_pages.owned(path)
        if stamp:
            candidates[path] = row, stamp
        else:
            unowned.add(path)
    cut.paths.update(unowned)
    return candidates, reserved, unowned


def run(points, *, apply):
    """Inspect a complete inventory before the first destructive operation."""
    from .recovery_inventory import Purpose, census, walk

    report = start(apply=apply)
    keep, reclaimable, pending = set(), {}, {}
    before = None
    try:
        with checkpoint_pages.pin(points.root, exclusive=True), verified_files(timing=points.timing):
            if apply:
                checkpoint_staging.sweep(points.root)
            cut = walk(points, Purpose.RETIREMENT if apply else Purpose.INSPECTION)
            report["evidence_check"] = "full" if apply else "replica hashes, no Parquet payload audit"
            history, keep = cut.history, cut.paths
            guard = {p: file_stamp(p.lstat()) for p in keep}
            prompts = {}
            for _, row in history:
                if row["generation"] in recent_generations(history):
                    points._pin_inputs(row, prompts)
            observe_history(report, points, history)
            candidates, reserved, unowned = retirement_candidates(points, cut)
            if unowned:
                report["retained"].append("missing retirement ownership")
                if apply:
                    report["status"] = "deferred"
                    report["reasons"].append("Verified original retained without ownership attributes.")
            # These packs may be partially installed. The exact retry
            # must finish them before either source can be retired.
            transactions = {}
            orphans = checkpoint_pages.orphans(points.root, keep, reserved=reserved,
                                                directories=transactions)
            observe_cache(report, points.root.parent, points._damaged)
            report["external_scratch_allocated_bytes"] = checkpoint_pages.sweep_scratch(points.root, remove=False)
            reclaimable = dict(orphans)
            reclaimable.update((p, stamp) for p, (_, stamp) in candidates.items())
            before = census(points.root.parent, keep, reclaimable, verified=True)
            report["expected_allocated_bytes"] = before["allocation_by_role"].get("reclaimable", 0)
            report["inventory_complete"] = True
            if apply:
                with checkpoint_staging.directory(points.root) as tmp:
                    for path, (row, stamp) in candidates.items():
                        if len(pending) >= CLEANUP_BATCH:
                            break
                        if stamp != file_stamp(path.lstat()):
                            raise ValueError("changed retirement candidate")
                        if path == points.work_path(row):
                            checkpoint_pages.repair_partial(
                                path, keep, lambda p, st: checkpoint_rotation.unlink(p, st, report))
                        pending[path] = checkpoint_rotation.replacement(points, row, path, Path(tmp))
                        keep.update(pending[path])
                        # A completed replacement can borrow a range
                        # which had no consumers during the first census.
                        for item in pending[path]:
                            if item in orphans:
                                del orphans[item]
                                del reclaimable[item]
                        report["rewritten"] += 1
                if history != points.history() or not unchanged(guard):
                    raise ValueError("changed recovery inventory")
                prompts.update((p, stamp) for p, stamp in guard.items() if p not in pending)
                for assets in pending.values():
                    for path, stamp in assets.items():
                        if path not in pending and prompts.setdefault(path, stamp) != stamp:
                            raise ValueError("changed shared replacement")
                checkpoint_rotation.retire(points, history, pending, report, dependencies=prompts)
                changed = set()
                try:
                    # The pin excludes legitimate publishers. Check the large
                    # immutable shard set at both boundaries and the small
                    # current cut and each target before every unlink.
                    critical = {p: guard[p] for marker, row in history
                                if row["generation"] in recent_generations(history)
                                for p in (marker, points.learner_path(row), points.work_path(row)) if p in guard}
                    removed = 0
                    if not unchanged(prompts):
                        raise ValueError("changed recovery dependency during cleanup")
                    for group in checkpoint_pages.orphan_groups(points.root, orphans):
                        if removed and removed + len(group) > ORPHAN_BATCH:
                            break
                        for path in group:
                            if not unchanged(critical):
                                raise ValueError("changed recovery dependency during cleanup")
                            checkpoint_pages.check_orphan_parent(path.parent, transactions)
                            changed.add(path.parent)
                            checkpoint_rotation.unlink(path, orphans[path], report)
                            removed += 1
                    if not unchanged(prompts):
                        raise ValueError("changed recovery dependency during cleanup")
                finally:
                    for directory in changed:
                        fsync_directory(directory)
                checkpoint_pages.discard_empty(transactions)
    except points._damaged as exc:
        report["status"] = "deferred"
        report["reasons"].append("reader or publisher holds a pin" if isinstance(exc, BlockingIOError)
                                 else f"{exc}. Repair the exact damaged assets from backup before retrying.")
    checkpoint_rotation.account_debt(points)
    return finish(report, points.root.parent, before, keep, reclaimable, apply=apply)
