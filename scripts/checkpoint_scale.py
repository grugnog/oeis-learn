"""Measure a fixed number of learner updates and saves on disposable format-6 inputs."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing, redirect_stdout
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch


def _io():
    # Linux rchar counts requested bytes, including cache hits and this probe.
    # read_bytes is physical input charged to the caller, often zero on warm files.
    try:
        data = Path("/proc/thread-self/io").read_text()
    except OSError:
        return None
    return Counter({k: int(v) for k, v in (line.split(": ") for line in data.splitlines())
                    if k in ("syscr", "syscw", "rchar", "wchar", "read_bytes", "write_bytes")})


def _counters(timing):
    return Counter({k: v for k, v in timing.counters.items()
                    if k.startswith(("verified_", "reused_verified_", "evidence_", "bundle_written_", "new_work_", "publication_",
                                     "background_", "checkpoint_", "settle_", "export_", "range_"))})


def _save(run):
    from oeis_learn import _native

    timer = run.timing
    switch = timer.switch
    before = pending = _counters(timer)
    work = defaultdict(Counter)
    io = defaultdict(Counter)
    decodes = defaultdict(Counter)
    boundaries = {}
    last = _io()

    def observe(phase):
        nonlocal last, pending
        previous = timer.phase
        counters = _counters(timer)
        work[previous].update(counters - pending)
        pending = counters
        now = _io()
        if last is not None and now is not None:
            io[previous].update(now - last)
        last = now
        values = _native.active_decodes(True)
        decodes[previous].update(dict(zip(("wasm", "offers", "proofs", "bytes"), values, strict=True)))
        switch(phase)
        if phase == "freeze_ledger":
            boundaries["begin"] = timer.wall
        if previous == "commit_generation":
            # The owner stays frozen from this ledger check through marker sync.
            boundaries["end"] = timer.wall

    with patch.object(timer, "switch", observe):
        _native.active_decodes(True)
        try:
            start, cpu = time.monotonic_ns(), time.process_time_ns()
            run.save()
            cpu, wall = time.process_time_ns()-cpu, time.monotonic_ns()-start
        finally:
            _native.active_decodes(False)
    item = timer.publications[-1]
    if item["outcome"] != "complete" or item["generation"] != run.archive.generation:
        raise ValueError("incomplete checkpoint measurement")
    phases = {name: dict(wall_ns=ns, thread_ns=thread, io=dict(io[name]) if name in io else None,
                         decodes=dict(decodes[name]), counters=dict(work[name]))
              for name, (ns, thread) in item["phases"].items()}
    counters = _counters(timer) - before
    return dict(generation=item["generation"], wall_ns=wall, cpu_ns=cpu,
                frozen_ns=boundaries["end"]-boundaries["begin"],
                work_bytes=counters["new_work_image_bytes"], phases=phases, counters=counters)


def _sample_peak(directory, done):
    # Allocation is sampled, not a bound. Renames can race an observation.
    peak = 0
    while True:
        size = 0
        for path in directory.rglob("*"):
            try:
                size += path.lstat().st_blocks * 512
            except FileNotFoundError:
                continue
        peak = max(peak, size)
        if done.wait(0.05):
            return peak


def _window(run, directory, saves, updates, periodic):
    """Identical training and worker intake between cuts, including final drain."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from fixtures.drivers import drain_run

    if updates < 1:
        raise ValueError("expected at least one update between checkpoints")
    prompt = json.loads(run.reader.prompt("A000001"))
    run.update_learner(8, 8)
    initial = run.workers.flow.copy()
    rows, done = [], Event()
    with ThreadPoolExecutor(max_workers=1) as sampler:
        peak = sampler.submit(_sample_peak, directory, done)
        try:
            start, cpu = time.monotonic_ns(), time.process_time_ns()
            for _ in range(saves):
                before = _counters(run.timing)
                examples = run.training_metrics["examples"]
                begin = time.monotonic_ns()
                run.save(periodic=periodic)
                capture = time.monotonic_ns()-begin
                item = run.timing.publications[-1]
                if periodic != (item["outcome"] == "pending"):
                    raise ValueError("unexpected checkpoint mode")
                # A deterministic miss exercises ordinary worker completions
                # without changing the set of available training examples.
                run.submit(prompt, "(program (return (int 1)))", fast_only=True)
                for _ in range(updates):
                    run.update_learner(8, 8)
                    run.settle_checkpoint(wait=False)
                drain_run(run, learn=False)
                run.settle_checkpoint()
                if item["outcome"] != "complete" or item["generation"] != run.archive.generation:
                    raise ValueError("incomplete training checkpoint")
                rows.append(dict(generation=item["generation"], outcome=item["outcome"],
                                 capture_ns=capture, settle_ns=item.get("settle_ns", 0),
                                 wall_ns=time.monotonic_ns()-begin, counters=_counters(run.timing)-before,
                                 examples=run.training_metrics["examples"]-examples))
            shutdown = time.monotonic_ns()
            run.finish()
            end, cpu = time.monotonic_ns(), time.process_time_ns()-cpu
        finally:
            done.set()
    flow = run.workers.flow - initial
    if flow["fast.completed"] != saves or any(v for k, v in flow.items() if k.endswith(".failed")):
        raise ValueError("different worker completions")
    return rows, dict(periodic=periodic, wall_ns=end-start, cpu_ns=cpu, shutdown_ns=end-shutdown,
                      peak_sample_bytes=peak.result(), drain_seconds=run.shutdown_timing["drain_seconds"],
                      completed={k: v for k, v in flow.items() if k.endswith(".completed")})


def trial(root, shape, events, saves, *, overlap_updates=None, periodic=False):
    """By default profile one synchronous save per update, without proposals."""
    from fixtures.catalog import fixture_catalog
    from fixtures.drivers import drain_run
    from fixtures.format6 import stopped
    from fixtures.storage_replay import learner_proof
    from oeis_learn import migration
    from oeis_learn.run import Run
    from scripts.profile_report import table_pages

    if shape not in ("repeated", "distinct") or events < 64 or saves < 1:
        raise ValueError("expected at least 64 events and one save")
    options = dict(shared=events) if shape == "repeated" else dict(additional=events-5)
    old = stopped(fixture_catalog(root), root, optional=True, **options)
    dest, stage = root/"new", root/"stage"
    args = old.state, old.catalog, dest
    report = migration.migrate(*args, stage=stage, layout="parquet", rows=128, shard_groups=8)
    migration.migrate(*args, report["digest"], stage=stage)
    workers = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with patch.dict(os.environ, OEIS_PHASE_TIMING="summary"), closing(Run(old.catalog, dest, "cpu", **workers)) as run:
        run.advance_evaluation([])
        drain_run(run, learn=False)
        db = run.archive.db
        start, = db.execute("SELECT step FROM learning_state").fetchone()
        counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                  for table in ("audit_events", "audit_profiles", "audit_order", "template_keys",
                                "fitted_evaluations", "fitted_proposals", "recipient_verdicts")}
        if counts["audit_events"] != events:
            raise ValueError("different import population")
        window = None
        steps = saves
        if overlap_updates is not None:
            rows, window = _window(run, dest, saves, overlap_updates, periodic)
            steps = 1 + saves * overlap_updates
        else:
            rows = []
            for _ in range(saves):
                before = run.training_metrics["examples"]
                run.update_learner(8, 8)
                examples = run.training_metrics["examples"] - before
                if not examples:
                    raise ValueError("missing learner update")
                rows.append(dict(_save(run), examples=examples))
        points = run.archive.points
        head = points.head
        if "ranges" in head:
            raise ValueError("expected standalone work image")
        uri = points.work_path(head).absolute().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            pages, _ = table_pages(db)
        expected = learner_proof(run.learner, run.learning_rng, run.archive.view, start+1, start+steps)

    begin = time.monotonic_ns()
    with closing(Run(old.catalog, dest, "cpu", **workers)) as resumed:
        restore = time.monotonic_ns()-begin
        live = resumed.archive
        last, = live.db.execute("SELECT step FROM learning_state").fetchone()
        if (live.rejected or live.generation != saves+1+int(window is not None) or last != start+steps or live.points.head != head
                or learner_proof(resumed.learner, resumed.learning_rng, live.view, start+1, last) != expected):
            raise ValueError("checkpoint recovery or continuation diverged")
        return dict(shape=shape, events=events, counts=counts, allocated_by_table=pages, saves=rows,
                    steps=last-start, resumed=live.generation, restore_ns=restore, proof=expected, window=window)


def learner_costs(root, mib, repeat):
    """Isolate the export I/O of an already authenticated CPU bundle."""
    import torch
    from oeis_learn.state import RecoveryPoints, _observed, verified_files
    from oeis_learn.timing import CoordinatorTiming

    path = root / "learner"
    weights = torch.arange(mib * (1 << 16), dtype=torch.float32)
    torch.save({"weights": weights, "optimizer": torch.zeros(3 * len(weights))}, path)
    digest = RecoveryPoints.digest(path)
    stamp = _observed(path)
    for i in range(repeat):
        for reuse in ((True, False) if i % 2 else (False, True)):
            timer = CoordinatorTiming("summary")
            start = time.perf_counter_ns()
            with verified_files(timing=timer, previous={stamp: digest} if reuse else {}):
                if RecoveryPoints.digest(path) != digest:
                    raise ValueError("changed learner")
            hashed = time.perf_counter_ns()
            model = torch.load(path, map_location="cpu", weights_only=True, mmap=True)
            loaded = time.perf_counter_ns()
            with (root / "export").open("wb") as dst:
                torch.save(model["weights"], dst)
                dst.flush()
                written = time.perf_counter_ns()
                os.fsync(dst.fileno())
            synced = time.perf_counter_ns()
            if not torch.equal(weights, torch.load(root/"export", weights_only=True)):
                raise ValueError("different exported weights")
            yield dict(reuse=reuse, bundle_bytes=stamp[4], reads=timer.counters["verified_files"],
                       read_bytes=timer.counters["verified_file_bytes"], hash_ns=hashed-start,
                       deserialize_ns=loaded-hashed, export_ns=written-loaded, sync_ns=synced-written)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, nargs="+", default=[128, 1024])
    parser.add_argument("--saves", type=int, default=5)
    parser.add_argument("--shape", choices=("repeated", "distinct"), nargs="+", default=["repeated", "distinct"])
    parser.add_argument("--overlap-updates", type=int, help="compare sync and periodic cuts with N updates after each")
    parser.add_argument("--repeat", type=int, default=1, help="alternate the first arm on successive pairs")
    parser.add_argument("--learner-mib", type=int, nargs="+",
                        help="only isolate learner hashing, deserialization, tensor export and file sync")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("expected positive repeat count")
    if args.learner_mib:
        for mib in args.learner_mib:
            if mib <= 0:
                parser.error("expected positive bundle size")
            with tempfile.TemporaryDirectory() as work:
                for row in learner_costs(Path(work), mib, args.repeat):
                    print(json.dumps(row, sort_keys=True))
        return
    for index, n in enumerate(args.events):
        for shape in reversed(args.shape) if index % 2 else args.shape:
            for iteration in range(args.repeat):
                expected = None
                arms = (False, True) if args.overlap_updates is not None else (False,)
                for periodic in reversed(arms) if iteration % 2 else arms:
                    with tempfile.TemporaryDirectory() as work, redirect_stdout(sys.stderr):
                        result = trial(Path(work), shape, n, args.saves, periodic=periodic,
                                       overlap_updates=args.overlap_updates)
                    if expected is not None and result["proof"] != expected:
                        raise ValueError("learning, RNG or continuation differs between arms")
                    expected = result["proof"]
                    print(json.dumps(result, sort_keys=True, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
