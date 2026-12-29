"""Account for cleanup. The caller owns the inventory pin and all deletion decisions."""

from collections import Counter
from contextlib import closing

from . import _native, recovery_inventory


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
