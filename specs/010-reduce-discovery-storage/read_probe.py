"""Count training and deliberate cold reads on disposable installed CPU fixtures."""

import argparse
from collections import Counter
from contextlib import ExitStack, closing, contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import torch

from fixtures.catalog import fixture_catalog
from fixtures.format6 import stopped
from fixtures.storage_oracle import digest
from fixtures.storage_replay import learner_proof
from oeis_learn import _native, migration, review
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.evidence_store import Reader
from oeis_learn.publication import Publisher
from oeis_learn.run import Run


READS = ("donor", "receipt", "verified_receipt", "review", "selection", "audit", "page", "verify")
LIVE = ("training", "edit", "update", "save")


class Reads:
    """Logical calls at each boundary. A donor can request a selection, for example."""

    def __init__(self):
        names = ("open", *LIVE, "restore", "cold", "warm", "lookahead")
        self.counts = {phase: Counter() for phase in names}
        self.events = {phase: [] for phase in names}
        self.phase = "open"
        self.fits = []

    @contextmanager
    def observe(self):
        with ExitStack() as stack:
            def watch(cls, method, name):
                original = getattr(cls, method)

                def traced(owner, *args, **kwargs):
                    request = digest((args, kwargs))
                    answer = original(owner, *args, **kwargs)
                    self.counts[self.phase][name] += 1
                    self.events[self.phase].append((name, request, digest(answer)))
                    return answer

                stack.enter_context(patch.object(cls, method, traced))

            watch(CurrentArchive, "donor_parent", "donor")
            watch(Publisher, "verdict", "receipt")
            watch(Publisher, "verified_receipt", "verified_receipt")
            watch(review.Service, "_input", "review")
            for method in ("selection", "audit", "page", "verify"):
                watch(Reader, method, method)
            yield

    def during(self, phase, function, *args):
        previous, self.phase = self.phase, phase
        try:
            return function(*args)
        finally:
            self.phase = previous


def drain(run, trace):
    """Accept real replies in fixed rounds so relative process speeds cannot reorder work."""
    workers = run.workers
    while workers.depth() or run.ready_fits or run.archive.feedback_ready():
        if run.execution_full or (run.ready_fits and not workers.depth() and not run.archive.feedback_ready()):
            raise ValueError("stalled training replay")
        results = []
        while workers.depth():
            results.extend(workers.poll(0.1))
        if any(error is not None for _, _, _, error in results):
            raise ValueError("failed or interrupted training worker")
        results.sort(key=lambda row: (row[0], row[1]["cursor"]))
        for stage, job, answer, _ in results:
            if stage in ("fast", "solver"):
                trace.fits.append(digest((stage, job, answer)))
        run.accept_results(results)
    if run.execution_full or run.archive.ledger.pending():
        raise ValueError("training did not drain")


def fallback(run, trace, imported):
    """Exercise rare paths separately. Fresh readers drop application caches only."""
    archive = run.archive
    # New live structures can sort ahead of every imported donor.
    keys = sorted(imported) + sorted(archive.view.support.keys() - imported)
    sources = [source for source, *_ in review.sources(archive.db, "both") if not source.startswith("current/")]
    reader = archive.points.evidence
    for phase in ("cold", "warm"):
        trace.phase = phase
        for key in keys[:4]:
            archive.publisher.verdict(archive.view.support[key], supporting_only=True)
            archive.donor_parent(*key)
        for source in sources[:4]:
            run.service._input(source)
        reader.page([1, reader.report["events"], 1])
    if not all(trace.counts["cold"][name] for name in ("receipt", "selection", "review", "audit", "page")):
        raise ValueError("missing cold evidence requests")
    if trace.events["cold"] != trace.events["warm"]:
        raise ValueError("unequal fresh and repeated historical requests or responses")


def trial(catalog, path, pages):
    options = dict(fast_workers=1, solver_workers=1, check_workers=1, proposal_batch_size=8)
    trace = Reads()
    with trace.observe(), closing(Run(catalog, path, "cpu", **options)) as run:
        archive = run.archive
        if archive.rejected:
            raise ValueError("unexpected recovery fallback")
        imported = set(archive.view.support)
        initial = archive.stats()
        first = initial["learning_step"]
        restored = run.workers.depth("fast", "solver")
        opening = run.training_metrics.copy()
        before = run.submitted
        generation = archive.generation
        saves = []
        edit, update = run.edit_proposals, run.update_learner
        run.edit_proposals = lambda *args: trace.during("edit", edit, *args)
        run.update_learner = lambda *args: trace.during("update", update, *args)
        trace.phase = "training"
        drain(run, trace)
        for page in range(1, pages+1):
            run.batch()
            drain(run, trace)
            if page in (pages//2, pages):
                run.train_pending()
                trace.during("save", run.save)
                saves.append(digest(run.capture()))
        stats = archive.stats()
        work = dict(restored_jobs=restored, edit_slots=run.allocation.counts["visible_parents"],
                    fit_requests=len(trace.fits), fits=run.allocation.counts["fitted"],
                    new_verdicts=stats["new_verdicts"] - initial["new_verdicts"],
                    new_eligible=stats["new_eligible"] - initial["new_eligible"],
                    pages=run.training_metrics["released_pages"] - opening["released_pages"],
                    submissions=run.submitted - before, saves=archive.generation - generation,
                    updates=run.training_metrics["optimizer_steps"] - opening["optimizer_steps"],
                    examples=run.training_metrics["examples"] - opening["examples"],
                    transfer_refits=run.transfer_metrics["refits"], transfer_mutations=run.transfer_metrics["mutations"],
                    **{name: row["submitted"] for name, row in run.proposal_sources.items()})
        if work["pages"] != pages or work["saves"] != 2 or not work["updates"]:
            raise ValueError(f"incomplete training workload: {work}")
        roots = archive.publisher.verify()
    trace.phase = "restore"
    with trace.observe(), closing(Run(catalog, path, "cpu", **options)) as resumed:
        archive = resumed.archive
        if (archive.rejected or archive.generation != generation+2 or archive.publisher.verify() != roots
                or saves[-1] != digest(resumed.capture())):
            raise ValueError("restored training differs from saved work")
        fallback(resumed, trace, imported)
        trace.phase = "lookahead"
        learner = learner_proof(resumed.learner, resumed.learning_rng, archive.view, first+1, first+work["updates"])
    proof = {name: digest(events) for name, events in trace.events.items()}
    proof.update(saves=saves, learner=learner, roots=roots, fits=digest(trace.fits))
    counts = sum((trace.counts[phase] for phase in LIVE), Counter())
    rates = {key: 1000 * counts[key] / work["submissions"] for key in READS}
    unique = {key: len({request for phase in LIVE for name, request, _ in trace.events[phase] if key == name})
              for key in READS}
    return dict(work=work, reads=trace.counts, distinct_live_requests=unique, per_1000_submissions=rates, proof=proof)


def reconcile(left, right):
    if left != right:
        raise ValueError("unequal requests, outcomes or training work")


def compare(root, *, pages, transfer=True):
    def catalog(rows):
        # Retain a verified donor alongside visible hits and near misses.
        for i in range(2, 17):
            rows[f"A{i:06d}"] = [(n, n + int(n == i+10)) for n in range(32)]
        return fixture_catalog(root)(rows)

    old = stopped(catalog, root, additional=27, simplified=True)
    result = dict(revision=_native.build_revision(), transfer=transfer)
    for layout in ("sqlite", "parquet"):
        with TemporaryDirectory(dir=root) as folder:
            path = Path(folder)/"state"
            args = old.state, old.catalog, path
            settings = dict(stage=Path(folder)/"stage", workers=1, archive_transfer=transfer)
            preview = migration.migrate(*args, layout=layout, rows=4, shard_groups=4, **settings)
            installed = migration.migrate(*args, preview["digest"], **settings)
            reconcile(preview["expected"], installed["reconciled"])
            with torch.random.fork_rng(devices=[]):
                result[layout] = trial(old.catalog, path, pages)
            result[layout]["proof"]["import"] = digest(preview["expected"])
    reconcile(result["sqlite"], result["parquet"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=16)
    parser.add_argument("--no-transfer", action="store_true", help="disable transfer at import for a control")
    args = parser.parse_args()
    if args.pages < 2:
        parser.error("at least two pages required")
    torch.set_num_threads(1)
    with TemporaryDirectory() as folder:
        print(json.dumps(compare(Path(folder), pages=args.pages, transfer=not args.no_transfer), indent=2))
