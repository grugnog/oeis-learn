"""Isolated CPU observations of overlapping storage on disposable stopped copies."""

import argparse
from contextlib import closing, contextmanager
from itertools import islice
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import tracemalloc

from scripts.profile_report import storage_cut
from scripts.profile_storage import open_deleted


def _family(pid):
    pending = [str(pid)]
    seen = set()
    while pending:
        item = pending.pop()
        if item in seen:
            continue
        seen.add(item)
        proc = Path("/proc")/item
        yield proc
        try:
            for file in (proc/"task").glob("*/children"):
                pending.extend(file.read_text().split())
        except (FileNotFoundError, ProcessLookupError):
            continue


def capture(roots, pid):
    """One simultaneous allocation sample, including the restore subprocess."""
    seen = set()
    cut = storage_cut(roots, seen=seen)
    if cut["symlinks"]:
        raise ValueError("indirect peak input")
    volumes = cut["volumes"]
    for path in roots.values():
        key = str(path.stat().st_dev)
        if key not in volumes:
            volumes[key] = dict(files=0, logical=0, allocated=0, categories={}, free=shutil.disk_usage(path).free)
    for row in volumes.values():
        row.update(deleted=0, vanished=cut["vanished"])
    for proc in _family(pid):
        try:
            for info in open_deleted(proc, roots.values(), seen):
                row = volumes[str(info.st_dev)]
                row["deleted"] += info.st_blocks * 512
                row["allocated"] += info.st_blocks * 512
                row["logical"] += info.st_size
                row["files"] += 1
        except (FileNotFoundError, ProcessLookupError):
            continue
    return volumes


def _sample(roots, pid, pipe):
    # The sampler has its own interpreter. Native SQLite and learner work
    # may hold the coordinator GIL throughout a transient allocation.
    rows = {}
    phase = None
    previous = time.monotonic()
    while True:
        transition = phase is None or pipe.poll(.01)
        requested = pipe.recv() if transition else phase
        snapshot = capture(roots, pid)
        now = time.monotonic()
        for label in ([phase, requested] if transition else [phase]):
            if label is None:
                continue
            for device, sample in snapshot.items():
                r = rows.setdefault(label, {}).setdefault(device, dict(
                    first=sample, peak=sample, samples=0, min_free=sample["free"], max_deleted=0, max_gap_s=0))
                r["samples"] += 1
                r["last"] = sample
                r["min_free"] = min(r["min_free"], sample["free"])
                if label == phase:
                    r["max_gap_s"] = max(r["max_gap_s"], now-previous)
                r["max_deleted"] = max(r["max_deleted"], sample["deleted"])
                if sample["allocated"] > r["peak"]["allocated"]:
                    r["peak"] = sample
                r["additional"] = r["peak"]["allocated"] - r["first"]["allocated"]
        previous = now
        if requested is None:
            break
        if transition:
            phase = requested
            pipe.send(None)
    pipe.send(rows)


@contextmanager
def observe(roots):
    if not Path("/proc/self/fd").is_dir():
        raise ValueError("peak observation requires Linux procfs")
    ctx = multiprocessing.get_context("spawn")
    owner, sampler = ctx.Pipe()
    child = ctx.Process(target=_sample, args=(roots, os.getpid(), sampler))
    result = {}
    child.start()
    sampler.close()

    def mark(name):
        owner.send(name)
        owner.recv()

    try:
        yield mark, result
    finally:
        with owner:
            if child.is_alive():
                owner.send(None)
                result.update(owner.recv())
        child.join()
        if child.exitcode:
            raise ValueError("peak observer failed")


def first_page(source):
    """Measure just the first 16 occurrences after the normal authenticated open."""
    from oeis_learn import migration

    from unittest.mock import patch

    def read():
        with closing(migration._active_events(source)) as events:
            page = list(islice(events, 16))
        if len(page) != 16:
            raise ValueError("incomplete opening page")

    times = []
    for _ in range(5):
        start = time.perf_counter_ns()
        read()
        times.append(time.perf_counter_ns()-start)
    with patch.object(source.evidence, "_block", wraps=source.evidence._block) as blocks:
        tracemalloc.start()
        try:
            read()
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        if blocks.call_count != 1:
            raise ValueError("first page read past the opening block")
    return dict(events=16, blocks=blocks.call_count, ns=times, python_peak=peak)


def _inputs(root, case):
    from fixtures.catalog import fixture_catalog
    from fixtures.format6 import stopped
    from fixtures.storage import occurrences

    build = fixture_catalog(root)
    if case == "distinct":
        old = stopped(build, root, length=40, additional=296)
        targets = {"A000001": [(i, i) for i in range(41)]}
    else:
        old = stopped(build, root, shared=int(case))
        targets = {}
        for item in islice(occurrences("legacy"), 64):
            pairs = list(item.pairs())
            n = pairs[-1][0] + 1
            targets[item.name] = pairs + [(n, n)]
    return old, build(targets, name="longer", revision="extended")


def trial(root, case):
    from fixtures.drivers import drain_run
    from oeis_learn import _native, migration, state
    from oeis_learn.repack import repack
    from oeis_learn.run import Run

    old, longer = _inputs(root, case)
    roles = dict(source=old.state, catalog=old.catalog, extended=longer)
    for name in ("stage", "installed", "first", "second", "activation", "activated", "scratch"):
        roles[name] = root/name
        roles[name].mkdir(exist_ok=name == "scratch")
    stage, installed = roles["stage"]/"stage", roles["installed"]/"save"
    args = old.state, old.catalog, installed
    settings = dict(layout="sqlite", rows=64, shard_groups=2, workers=1)
    estimate = migration.migrate(*args, stage=stage, estimate=True)
    images = []
    with observe(roles) as (mark, readings):
        mark("preview")
        preview = migration.migrate(*args, stage=stage, **settings)
        mark("apply")
        applied = migration.migrate(*args, preview["digest"], stage=stage)
        if applied["reconciled"] != preview["expected"]:
            raise ValueError("independent restore differs from preview")
        mark("open")
        with closing(Run(old.catalog, installed, "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
            # Finish the pending format-6 fit before the subsequent catalog change.
            mark("drain")
            run.advance_evaluation([])
            drain_run(run, learn=False)
            version = run.writer.version
            mark("train")
            run.update_learner(8, 8)
            mark("save")
            run.save()
        mark("verify_save")
        record = state.RecoveryPoints(installed).record()[0]
        if record["generation"] != 2 or record["summary"]["model_version"] != version + 1:
            raise ValueError("missing trained save")
        source = installed
        for name in ("first", "second", "verify_repack"):
            mark(name)
            points = state.RecoveryPoints(source)
            images.append([(points.root / points._marker(m)["work"]).stat().st_size for m in points._records()])
            if name != "verify_repack":
                dest = roles[name]/"save"
                repack(source, dest)
                source = dest
        with migration._read(source) as restored:
            mark("first_page")
            page = first_page(restored)
            if restored.receipt["generation"] != 2 or restored.summary["model_version"] != version + 1:
                raise ValueError("repack changed trained save")
        stage, dest = roles["activation"]/"stage", roles["activated"]/"save"
        activate = source, longer, dest
        options = dict(stage=stage, previous_catalog=old.catalog)
        mark("activate_estimate")
        later = migration.migrate(*activate, **options, estimate=True)
        mark("activate_preview")
        changed = migration.migrate(*activate, **settings, **options)
        if not changed.get("digest") or not changed["historical"]["extensions"]:
            raise ValueError(f"no new catalog obligations, pending {changed.get('pending')}")
        mark("activate_apply")
        updated = migration.migrate(*activate, changed["digest"], **options)
        if updated["reconciled"] != changed["expected"]:
            raise ValueError("changed catalog restore differs from preview")
    return dict(revision=_native.build_revision(), case=case, readings=readings, settings=settings,
                forecast=estimate["volumes"], activation_forecast=later["volumes"],
                images=images, first_page=page, original=preview["historical"],
                changed=changed["historical"], bounds="sampled lower bounds on private allocated file bytes")


SAMPLES = ("balanced", "skewed", "reuse")


def sample(root, case):
    """Size installed cuts independently of the short and 5,000-position controls."""
    from fixtures.catalog import fixture_catalog
    from fixtures.format6 import stopped
    from oeis_learn import migration
    from scripts import evidence_pilot as pilot, profile_storage as profile

    # 1,069 results at the full archive's observed 8.46 events per result.
    count = 9049 if case == "reuse" else 2048
    folder = root/str(count)
    folder.mkdir()
    old = stopped(fixture_catalog(folder), folder, shared=count,
                  sample="skewed" if case == "skewed" else "balanced")
    inventory = profile.format6_inventory(old.state)
    with migration._read(old.state) as source:
        layouts = profile.checked_layouts(source.db, probes=count)
    ordered, _ = pilot._oracle(folder, count)
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        control = migration.migrate(old.state, old.catalog, Path(scratch)/"reference")
    pins = dict(ordered=ordered, expected=control["expected"], historical=control["historical"])
    settings = dict(rows=128, shard_groups=2, workers=1)
    design = dict(case=case, events=count, source=inventory, positions=layouts, settings=settings,
                  oracle=pins, seed=pilot.SEED, bounds="synthetic, sampled lower bounds")
    with (root.parent/f"{case}-inputs.json").open("x") as stream:
        json.dump(design, stream, indent=2)

    results = {}
    for arm in pilot.ARMS:
        print(f"{case} {arm} | checking {count} events against the frozen control", file=sys.stderr, flush=True)
        with observe({"work": root}) as (mark, readings):
            result = pilot._installed(root, {str(count): pins}, arm, count, pilot.SEED, settings, mark=mark)
        results[arm] = dict(result, readings=readings)
    pilot.match(*results.values())
    if profile.format6_inventory(old.state)["source"] != inventory["source"]:
        raise ValueError("format-6 source changed during comparison")
    return dict(design, arms=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cases", nargs="+", choices=("64", "640", "distinct", *SAMPLES), default=["64", "640", "distinct"])
    args = parser.parse_args()
    if len(set(args.cases)) != len(args.cases):
        parser.error("use each case once per private directory")
    output = args.output.resolve()
    output.mkdir(mode=0o700, parents=True)
    for case in args.cases:
        print(f"Observing {case} on a fresh copy", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(dir=output) as folder:
            root = Path(folder)
            scratch = root/"scratch"
            scratch.mkdir()
            # Start the interpreter with both SQLite and Python scratch pinned.
            import subprocess
            env = dict(os.environ, TMPDIR=str(scratch), SQLITE_TMPDIR=str(scratch))
            subprocess.run([sys.executable, "-m", "scripts.storage_peak", "--trial", str(root), case],
                           env=env, check=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--trial"]:
        folder = Path(sys.argv[2])
        case = sys.argv[3]
        report = sample(folder, case) if case in SAMPLES else trial(folder, case)
        with (folder.parent/f'{report["case"]}.json').open("x") as stream:
            json.dump(report, stream, indent=2)
    else:
        main()
