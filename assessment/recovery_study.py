"""Study 5. Measure full recovery and the next save on disposable copies."""

import ctypes
import hashlib
import json
import mmap
import multiprocessing
import os
import shutil
import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

from .validation_progress import report


ROUTINE = dict(fast_workers=2, solver_workers=16, check_workers=12,
               proposal_batch_size=64, training_batch_size=32,
               archive_transfer=True, cross_target_matching=True)


def prepare_cache(files, requested):
    """Affect only private files. Never infer cold pages from a new process."""
    resident = pages = 0
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        for path in files:
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
                if requested == "cold":
                    os.posix_fadvise(stream.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
                else:
                    while stream.read(4 << 20):
                        pass
        for path in files:
            with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_COPY) as mapped:
                count = (len(mapped) + mmap.PAGESIZE - 1) // mmap.PAGESIZE
                vector = (ctypes.c_ubyte * count)()
                address = ctypes.addressof(ctypes.c_char.from_buffer(mapped))
                if libc.mincore(ctypes.c_void_p(address), ctypes.c_size_t(len(mapped)), vector):
                    raise OSError(ctypes.get_errno(), "mincore failed")
                resident += sum(b & 1 for b in vector)
                pages += count
    except (OSError, AttributeError, ValueError) as error:
        return dict(requested=requested, verified=False, error=str(error))
    return dict(requested=requested, pages=pages, resident=resident,
                verified=resident == (0 if requested == "cold" else pages))


def signature(run):
    """After timing, stream the ordered pool and sample the next work on the copy."""
    from oeis_learn.qualification import encode

    digest = hashlib.sha256()
    archive = run.archive
    for entry in archive.entry_ids:
        for structure, example in archive.examples[entry].items():
            key = entry, structure
            row = (key, example, archive.representatives[key], archive.origin_records[key])
            digest.update(encode(row).encode())
    for _ in range(6):
        digest.update(encode(list(archive.sample_examples(run.learning_rng, 2))).encode())
    digest.update(encode(run.learning_rng.getstate()).encode())
    return digest.hexdigest()


def trial(started, catalog, state, device, reader, generation, output, reduced, all_rules=False):
    os.environ.update(OEIS_RECOVERY_STUDY="1", OEIS_TRAINING_SNAPSHOT="0", OEIS_EXHAUSTIVE_RECOVERY=str(int(reader == "exhaustive")),
                      OEIS_HISTORY_DIR=str(state / "history"), OEIS_CONVERSION_HISTORY=str(state / "history"),
                      OEIS_TESTED_SEED="")
    from oeis_learn.run import Run

    settings = {} if reduced else ROUTINE
    index = state / "visible-index.sqlite"
    before = index.stat().st_ino if index.exists() else None
    with closing(Run(catalog, state, device, started=started, **settings)) as run:
        if all_rules:
            from .rewrite_validation import configure
            configure(run)
        if run.archive.generation != generation or not run.archive.entry_ids or not run.archive.compact:
            raise ValueError("recovery needs the intact compact head and a nonempty training pool")
        from oeis_learn import TRAINING_DRAW_SIZE
        # Include restored work and all pool startup. Do not require the
        # entire search backlog to finish before the next training step.
        pending = run.workers.depth()
        run.workers.dispatch()
        def update():
            prior = run.training_metrics["examples"]
            if reduced:
                run.update_learner(2)
            else:
                draws = run.pending_training_draws
                n = run.training_batch_size // TRAINING_DRAW_SIZE
                draws.extend([TRAINING_DRAW_SIZE] * (n - len(draws)))
                run.update_learner(*draws[:n])
                del draws[:n]
                run.learn_due = False
            return run.training_metrics["examples"] - prior
        examples = update()
        run.save()
        update()
        reused = before is not None and index.stat().st_ino == before and bool(run.index_info)
        timing = run.timing.snapshot()["recovery_study"]
        if timing["first_update_ns"] is None or timing["pause_union_ns"] is None:
            raise ValueError("no observed training updates around the save")
        result = dict(timing=timing, signature=signature(run), index_checks=run.archive.recovery_index_checks,
                      settings={key: getattr(run, key) for key in ROUTINE}, examples=examples,
                      pending=pending, pending_dispatched=True, index_reused=reused, index=run.index_info,
                      routine=not reduced and reused and examples == ROUTINE["training_batch_size"])
        if all_rules:
            result["rewrite_rules"] = run.workers.rewrite_rules
    output.write_text(json.dumps(result, allow_nan=False))


def run_recovery(args):
    from oeis_learn.archive_reader import latest, publication
    from oeis_learn.clean_state import lock, private_history
    from oeis_learn.state import source_snapshot

    trials = []
    arms = [(reader, cache) for cache in ("cold", "warm") for reader in ("direct", "exhaustive")]
    spawn = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        if args.fixture:
            from .storage_study import fixture
            catalog, source = root / "catalog", root / "source"
            with private_history(root / "lineage", root / "lineage"):
                fixture(catalog, source, args.events)
        else:
            catalog, source = args.catalog.resolve(), args.state.resolve()
        # A stopped input can contain committed WAL frames. Never open a trainer
        # against that input, or time a previously advanced copy.
        with lock(source / "writer.lock", shared=True), source_snapshot(source) as db:
            head = latest(db)
            if head is None:
                raise ValueError("no completed source generation")
            receipt, _, name = publication(db, head[0])
            if name != f"generation-{head[0]:08d}.pt" or (source / name).is_symlink():
                raise ValueError("invalid source bundle path")
            index_setup = None
            if not args.reduced:
                from oeis_learn.matching import prepare_index
                report("Preparing a separate visible index for routine recovery trials")
                started = time.monotonic()
                index, info = prepare_index(str(catalog), root, receipt["catalog_revision"], lambda: False)
                index_setup = dict(seconds=time.monotonic()-started, metadata=info,
                                   scope="one private build outside routine timing")
            clock = time.monotonic()
            count = len(arms) * args.repeats
            for repeat in range(args.repeats):
                for reader, cache in (arms if repeat % 2 == 0 else reversed(arms)):
                    label = f"{reader} {cache} recovery, repeat {repeat+1}/{args.repeats}"
                    report("Preparing " + label, started=clock, done=len(trials), total=count)
                    with tempfile.TemporaryDirectory(dir=root) as scratch:
                        state = Path(scratch)
                        archive = state / "archive.sqlite"
                        with closing(sqlite3.connect(archive)) as out:
                            db.backup(out)
                        bundle = state / name
                        shutil.copyfile(source / name, bundle)
                        files = [archive, bundle]
                        if index_setup:
                            files.append(state / "visible-index.sqlite")
                            shutil.copyfile(index, files[-1])
                        pages = prepare_cache(files, cache)
                        output = state / "trial.json"
                        report("Timing " + label, started=clock, done=len(trials), total=count)
                        child = spawn.Process(target=trial, args=(time.monotonic(), catalog, state,
                                                                 args.device, reader, head[0], output, args.reduced,
                                                                 getattr(args, "all_rules", False)))
                        child.start()
                        child.join()
                        if child.exitcode:
                            raise ValueError(f"{reader} recovery failed during {cache} trial {repeat + 1}")
                        row = json.loads(output.read_text())
                        if trials and row["signature"] != trials[0]["signature"]:
                            raise ValueError(f"recovery membership or draws differ in {reader} trial {repeat + 1}")
                        trials.append(dict(reader=reader, cache=pages, repeat=repeat + 1, **row))
                        seconds = row["timing"]["launch_to_update_ns"]/1e9
                        report(f"{label} to first update {seconds:.1f}s, cache verified={pages['verified']}",
                               started=clock, done=len(trials), total=count)
    medians = {}
    for reader, cache in arms:
        rows = [r["timing"] for r in trials if r["reader"] == reader and
                r["cache"]["requested"] == cache and r["cache"]["verified"]]
        if len(rows) == args.repeats:
            medians[f"{reader}-{cache}"] = {
                key.removesuffix("_ns"): statistics.median(t[key] for t in rows) / 1e6
                for key in ("launch_to_update_ns", "save_union_ns", "pause_union_ns")}
    return dict(publication=receipt, device=args.device, fixture=args.fixture, trials=trials,
                index_setup=index_setup, reduced=args.reduced,
                cache_scope="private archive, checkpoint and any visible index, sync then DONTNEED or read, mincore",
                medians_ms=medians)
