"""Measure a fixed number of learner updates and saves on disposable format-6 inputs."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing, redirect_stdout
import json
import os
from pathlib import Path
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
                    if k.startswith(("verified_", "reused_verified_", "evidence_", "bundle_written_", "new_work_", "publication_"))})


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


def trial(root, shape, events, saves):
    """The learner advances once per generation. No live proposals are submitted."""
    from fixtures.catalog import fixture_catalog
    from fixtures.drivers import drain_run
    from fixtures.format6 import stopped
    from fixtures.storage_replay import learner_proof
    from oeis_learn import migration
    from oeis_learn.run import Run
    from scripts.evidence_pilot import _image_pages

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
        pages = _image_pages(points.work_path(head))[0]
        expected = learner_proof(run.learner, run.learning_rng, run.archive.view, start+1, start+saves)

    begin = time.monotonic_ns()
    with closing(Run(old.catalog, dest, "cpu", **workers)) as resumed:
        restore = time.monotonic_ns()-begin
        live = resumed.archive
        last, = live.db.execute("SELECT step FROM learning_state").fetchone()
        if (live.rejected or live.generation != saves+1 or last != start+saves or live.points.head != head
                or learner_proof(resumed.learner, resumed.learning_rng, live.view, start+1, last) != expected):
            raise ValueError("checkpoint recovery or continuation diverged")
        return dict(shape=shape, events=events, counts=counts, allocated_by_table=pages, saves=rows,
                    steps=last-start, resumed=live.generation, restore_ns=restore, proof=expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, nargs="+", default=[128, 1024])
    parser.add_argument("--saves", type=int, default=5)
    parser.add_argument("--shape", choices=("repeated", "distinct"), nargs="+", default=["repeated", "distinct"])
    args = parser.parse_args()
    for index, n in enumerate(args.events):
        for shape in reversed(args.shape) if index % 2 else args.shape:
            with tempfile.TemporaryDirectory() as work, redirect_stdout(sys.stderr):
                result = trial(Path(work), shape, n, args.saves)
            print(json.dumps(result, sort_keys=True, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
