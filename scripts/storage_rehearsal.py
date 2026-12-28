"""Diagnostics for installed, disposable format-6 samples only."""

from collections import defaultdict
from contextlib import closing
from hashlib import sha256
import math
import os
from pathlib import Path
from random import Random
import shutil
import sqlite3
from statistics import median
import tempfile
import time

from oeis_learn import evidence_store, migration, migration_capacity, retained, state
from oeis_learn.tested import encode

from scripts import evidence_pilot as pilot


def capacity(root, population, *, volume=None, rows=128, shard_groups=2):
    """Project all roles on the output volume, relative to retaining the stopped source."""
    if volume is None:
        volume, = migration_capacity.Guard({"work": root}).readings().values()
    report = dict(status="unknown", **volume, scope="Planning only. All new files on one volume, "
                  "row limits filled, original learner and inventory size proxies. No upper bound.")
    missing = [k for k in ("events", "results", "templates", "learner", "prompts", "rollback")
               if population.get(k) is None]
    if missing or not 0 < population["results"] <= population["events"]:
        report["missing"] = missing or ["reachable result count"]
        return report
    for layout in pilot.ARMS:
        report[layout] = {}
        for name in ("census", "low_sharing"):
            case = migration_capacity.compact_scenario(
                layout, **population, rows=rows, shard_groups=shard_groups,
                block_size=os.statvfs(root).f_frsize, low_sharing=name == "low_sharing")
            phases = {p: sum(roles.values()) for p, roles in case["phases"].items()
                      if p not in ("rotation", "maintenance")}
            peak = max(phases.values())
            report[layout][name] = dict(case, through_save_bytes=peak, margin_at_peak_bytes=volume["margin_bytes"]-peak,
                                        peak_phase=max(phases, key=phases.get))
    return report


def sample_reads(session, seed, *, requests=100):
    """Compare a fresh application reader, immediate reuse and persistent random reads.

    All three use the same restored SQLite connection and OS cache. A page
    deliberately resolves 64 full refits, including repeats in request order.
    """
    reader = session.points.evidence
    keys = sorted(session.view.support)
    rng = Random(seed)
    count = reader.report["events"]
    probes = {"point": [rng.randrange(1, count+1) for _ in range(requests)]}
    if keys:
        probes["refit"] = [rng.choice(keys) for _ in range(requests)]
        probes["donor_page"] = [[rng.choice(keys) for _ in range(64)] for _ in range(requests)]
        for page in probes["donor_page"][::2]:
            page[-1] = page[0]
    proof = dict(choices=len(keys), requests=requests, inputs=sha256(encode(probes)).hexdigest())
    timings = {}

    def read(name, request, source):
        if name == "point":
            return source.page([request])[0]

        def parent(key):
            if source is reader:
                return session.donor_parent(*key)
            return retained.live_donor_parent(session.view, session.db, *key, source)

        return parent(request) if name == "refit" else [parent(k) for k in request]

    for name, batch in probes.items():
        observations = defaultdict(list)
        answers = {phase: sha256() for phase in ("fresh", "repeat", "scattered")}
        for request in batch:
            with evidence_store.Reader.bind(session.db, reader) as fresh:
                for phase, source in (("fresh", fresh), ("repeat", fresh), ("scattered", reader)):
                    with pilot._clock(observations, phase):
                        result = read(name, request, source)
                    answers[phase].update(encode(result))
        if len({h.digest() for h in answers.values()}) != 1:
            raise ValueError(f"changed scattered {name} responses")
        proof[name] = answers["fresh"].hexdigest()
        timings[name] = {}
        for phase, rows in observations.items():
            wall, cpu = zip(*rows, strict=True)
            timings[name][phase] = dict(wall_ns=wall, cpu_ns=cpu, median_ns=median(wall),
                                        p95_ns=sorted(wall)[math.ceil(.95*len(wall))-1])
    return timings, proof


class _PlannedStop(Exception):
    """Only this exact fault represents a successful interruption exercise."""


def _prefix(scratch):
    with closing(sqlite3.connect((scratch/"work.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        committed, = db.execute("SELECT max(ordinal) FROM migration_cut").fetchone()
        if not committed or db.execute("SELECT count(*) FROM evidence_occurrences").fetchone() != (committed,):
            raise ValueError("incomplete committed prefix")
    return committed, {p.name: state.RecoveryPoints.digest(p) for p in scratch.glob("events-*.parquet")}


def _resume(args, options, stop_at, report, record, progress):
    stage = options["stage"]
    partial = stage.with_name("."+stage.name+".preparing")
    commits = 0

    def interrupt(phase):
        nonlocal commits
        if phase == "committed":
            commits += 1
            if commits == stop_at:
                raise _PlannedStop

    try:
        migration.migrate(*args, **options, fault=interrupt, progress=progress)
    except _PlannedStop:
        if stage.exists() or args[-1].exists():
            raise ValueError("interrupted preview became visible")
    else:
        raise ValueError("missed the planned interruption")
    done, prefix = _prefix(partial)
    if len(prefix) != commits:
        raise ValueError("prefix and shard count disagree")
    report.update(committed=done, shards=commits)
    record(report)

    # Exercise the real free-space check without writing a filler file.
    try:
        pressure = dict(options, reserve_bytes=max(options.get("reserve_bytes",0), shutil.disk_usage(stage.parent).total+1))
        migration.migrate(*args, **pressure, resume=True)
    except ValueError as error:
        if not str(error).startswith("insufficient space on device "):
            raise
    else:
        raise ValueError("reserve allowed unexpected writes")
    if _prefix(partial) != (done, prefix) or stage.exists() or args[-1].exists():
        raise ValueError("pressure changed a committed prefix")
    report["pressure"] = "stopped safely"
    record(report)
    clock = pilot._ImportClock(progress)
    preview = migration.migrate(*args, **options, resume=True, progress=clock)
    resumed = sum(c["events"] for c in clock.commits)
    if (done+resumed != preview["historical"]["events"] or
            any(state.RecoveryPoints.digest(stage/"shards"/name) != digest for name, digest in prefix.items())):
        raise ValueError("resume lost or repeated work")
    report.update(resumed=resumed, resume_seconds=clock.finish())
    record(report)
    return preview


def _reopen(catalog, destination, pins, check):
    check("recovery restore")
    with closing(migration.CurrentArchive(catalog, destination)) as session:
        first = session.points.head
        if session.rejected or first["generation"] != 1:
            raise ValueError("unexpected recovery fallback")
        ordered, _ = pilot._ordered(session.points.evidence.records())
        if ordered != pins["ordered"]:
            raise ValueError("resumed order differs from the control")
        summary = session.saved["summary"]
        check("recovery next save")
        session.publish(session.saved["bundle"], summary, lambda: summary["elapsed_seconds"])
        second = session.points.head
    points = state.RecoveryPoints(destination)
    copies, _ = pilot._recovery_copies(points, second)
    if [row["generation"] for row in copies] != [2, 1] or any(row["shared"] for row in copies):
        raise ValueError("expected two independent recoveries")

    # Only move a private replica created here. Restore the file even if
    # opening its partner fails. Keep the pinned source and stage intact.
    for unavailable, expected in ((first, second), (second, first)):
        path = points.evidence_paths(unavailable)[-1]
        if not path.resolve().is_relative_to(destination) or path.stat().st_nlink != 1:
            raise ValueError("unexpected replica location")
        check("recovery replica")
        missing = path.rename(destination.parent/"unavailable")
        try:
            with closing(migration.CurrentArchive(catalog, destination)) as session:
                if (session.points.head != expected or
                        session.publisher.verify() != pins["expected"]["roots"] or
                        migration._continuation(session.saved["bundle"]) != pins["expected"]["continuation"]):
                    raise ValueError("independent restore disagrees with control")
                session.points.evidence.verify()
        finally:
            missing.rename(path)
    return [row["generation"] for row in copies]


def recover(folder, pins, settings, *, commits, record, progress=True, space=None):
    """Run one separate restart rehearsal. Never interrupt either measured arm."""
    report = dict(completed=False)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="rehearse-", dir=folder) as scratch:
        root = Path(scratch)
        source, catalog, destination = folder/"source", folder/"catalog", root/"install"
        args = source, catalog, destination
        options = dict(settings, stage=root/"stage", layout="parquet")
        if space:
            options["reserve_bytes"] = space.reserve

        def check(phase):
            if space:
                space.checkpoint(phase,options["stage"])

        preview = _resume(args, options, max(1, commits//2), report, record, progress)
        if preview["historical"] != pins["historical"] or preview["expected"] != pins["expected"]:
            raise ValueError("resumed preview differs from control")
        saved = migration.migrate(*args, preview["digest"], stage=options["stage"], progress=progress,
                                  reserve_bytes=space.reserve if space else 0)
        if saved["reconciled"] != pins["expected"]:
            raise ValueError("restored publication differs from control")
        report["copies"] = _reopen(catalog, destination, pins, check)
        record(report)

        # Relocate the complete retained predecessor. No missing files
        # may be supplied by the rehearsal or by the original publication.
        retained_root = destination/"history"/"epoch-0"
        assets = preview["rollback"]["assets"]
        if any((retained_root/key).samefile(source/key) for key in assets):
            raise ValueError("dependent rollback files")
        check("recovery rollback")
        rollback = retained_root.rename(root/"rollback")
        with migration._read(rollback) as restored:
            if restored.assets != assets:
                raise ValueError("changed rollback image")
        report["rollback"] = True
    report.update(completed=True, seconds=time.monotonic()-start)
    record(report)
    return report
