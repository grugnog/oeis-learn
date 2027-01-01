"""Synchronous test drivers for the real archive and training loop."""

from oeis_learn import matching
from oeis_learn.evaluation import _ArchiveSession, group_payload
from oeis_learn.obligations import WorkPressure


def corrupt_publication(run, bundle, monkeypatch):
    """Prove writer rejection, then simulate a pre-validation save for the reader."""
    import pytest

    prior = run.archive.points.record()[0]
    with pytest.raises((ValueError, RuntimeError)):
        run.archive.publish(bundle, run.progress(), run.elapsed)
    assert run.archive.points.record()[0] == prior
    with monkeypatch.context() as patch:
        patch.setattr(run.archive.points, "_verify_new", lambda row: ({}, None, None))
        run.archive.publish(bundle, run.progress(), run.elapsed)


class FittedReplay(_ArchiveSession):
    """Drive a single stage with explicit recovery and small resource limits."""

    def __init__(self, catalog, root, *, restore=False, rules=None, epoch=None, compare_rewrites=False,
                 detailed=False, timing=None, execution_bytes=128 << 20, **limits):
        self._restore = restore
        if rules is not None:
            self.rules = tuple(rules)
        self.compare_rewrites = compare_rewrites
        self.execution_target = execution_bytes
        super().__init__(catalog, root, epoch=epoch, detailed=detailed, timing=timing, limits=limits)

    def _recovering(self):
        return self._restore


def open_groups(batch):
    """Reopen frozen fits at the same boundary as an evaluation worker."""
    for group in batch.start():
        snapshot = {"snapshot": group.snapshot, "visible": group.index.projection}
        yield matching.reopen_group(group.index, snapshot, group_payload(group, group.proposals))


def advance_check(archive):
    lease = archive.claim()
    if lease is None:
        return False
    try:
        archive.receive(lease, archive.worker.advance(lease))
    except BaseException:
        archive.ledger.interrupt(lease)
        raise
    return True


def drain_checks(archive, *, workers=0):
    if not workers:
        while advance_check(archive):
            pass
        return
    from oeis_learn.workers import Workers
    pool = Workers(str(archive.catalog), fast_workers=1, solver_workers=1, check_workers=workers)
    try:
        while True:
            archive.dispatch(pool, workers)
            if not pool.depth():
                break
            for _, job, result, error in pool.poll(0.1):
                archive.complete(job, result, error)
    finally:
        pool.close()
        archive.ledger.recover()


def next_page(run, *, wrap=True):
    pages = run.catalog_pages(1, wrap=wrap)
    return pages[0] if pages else None


def drain_run(run, learn=True):
    """Finish submitted worker jobs without releasing another catalog page."""
    run.accept_results([])
    while run.workers.depth() or run.ready_fits or run.archive.feedback_ready():
        if not run.workers.depth() and run.archive.feedback_ready():
            run.accept_results([])
            continue
        if run.ready_fits and not run.workers.depth():
            raise WorkPressure("intake suspended with no runnable workers")
        run.poll_results(0.1)
    if learn:
        run.train_pending()


def reclaimed_bytes(points):
    report = points.cleanup_report(apply=True)
    assert report["status"] == "complete", report
    return report["removed_bytes"]
