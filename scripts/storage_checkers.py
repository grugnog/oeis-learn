"""Stopped-source CPU calibration on the HIP workstation. No full conversion."""

import argparse
from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
import resource
import signal
from statistics import median
import tempfile
import time
import traceback

from oeis_learn import _native, evidence_store, matching, migration, migration_capacity, migration_checks, migration_io, review, state
from oeis_learn.tested import encode
from scripts import evidence_pilot as pilot, migrate_storage as operator, storage_peak, storage_rehearsal
from scripts.profile_storage import fingerprint
from scripts.storage_checker_records import binding, census, fresh, previous as _previous, save
from scripts.storage_runtime import checked_build, drivers

ORDER = (1, 2, 4, 8, 8, 4, 2, 1)
GEOMETRY = dict(rows=128, shard_groups=8)
REHEARSAL = "7cdf8f01f24dea0072a172933ecf7203b3c75054dca50803065518759e39fd8f"


def rates(commits):
    if not commits or any(c["events"] <= 0 or c["seconds"] <= 0 for c in commits):
        raise ValueError("missing or empty commit")
    middle = commits[1:-1]
    width = max(1, len(middle)//3)

    def rate(rows):
        if rows:
            return sum(c["events"] for c in rows)/sum(c["seconds"] for c in rows)

    return dict(interior=rate(middle), early=rate(middle[:width]), late=rate(middle[-width:]),
                events=sum(c["events"] for c in middle))


def compare(arms):
    if tuple(row["workers"] for row in arms) != ORDER or len({r["work"] for r in arms}) != 1:
        raise ValueError("incomplete or unmatched checker trials")
    summary = {}
    for n in sorted(set(ORDER)):
        rows = [r for r in arms if r["workers"] == n]
        speeds = [r["rates"]["interior"] for r in rows]
        summary[n] = dict(preview_s=median(r["preview_s"] for r in rows),
                          interior=median(speeds) if all(speeds) else None,
                          both_orders=speeds,
                          observed_peaks=[r.get("concurrency", {}).get("peak_active") for r in rows])
    fastest = max(summary, key=lambda n: summary[n]["interior"]) if all(r["interior"] for r in summary.values()) else None
    return dict(by_checkers=summary, fastest_interior=fastest,
                fastest_preview=min(summary, key=lambda n: summary[n]["preview_s"]),
                production_workers=1, decision="operator review", caveat="Two orders on a warm sample. No release inference.")


def _cpu():
    def seconds(kind):
        usage = resource.getrusage(kind)
        return usage.ru_utime + usage.ru_stime
    return seconds(resource.RUSAGE_SELF), seconds(resource.RUSAGE_CHILDREN)


def preview(folder, count, workers, control, reserve_bytes=0):
    """One fresh process and fresh stage. Time import separately from independent export."""
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix="position-") as private:
        stage = Path(private)/"stage"
        started = time.monotonic()
        parent, children = _cpu()
        progress = pilot._ImportClock(True)
        progress.checker_usage = migration_checks.Usage()
        report = migration.migrate(folder/"source", folder/"catalog", Path(private)/"new", stage=stage,
                                   layout="parquet", workers=workers, progress=progress,
                                   reserve_bytes=reserve_bytes, **GEOMETRY)
        elapsed = time.monotonic()-started
        end, waited = _cpu()
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        child = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        phases = progress.finish()
        inventory = report["storage"]["inventory"]
        if (report["pending"]["blockers"] or inventory["events"] != count
                or sum(c["events"] for c in progress.commits) != count):
            raise ValueError("unreconciled checker work")
        with (closing(_native.Store(stage/"work.sqlite", readonly=True, immutable=True)) as db,
              evidence_store.Reader.embedded(db, stage/"shards", inventory, None) as reader):
            observed = dict(ordered=pilot._ordered(reader.records())[0], expected=report["expected"],
                            historical=report["historical"], ranked=pilot._ordered(review.sources(db, "both"))[0])
        if observed != control:
            raise ValueError("checker evidence differs from the independent importer")
        return dict(workers=workers, work=fingerprint(observed), preview_s=elapsed,
                    coordinator_cpu_s=end-parent, child_cpu_s=waited-children,
                    peak_parent_kib=peak, largest_child_kib=child,
                    concurrency=progress.checker_usage.report(),
                    commits=progress.commits, rates=rates(progress.commits), phases=phases,
                    nested=dict(progress.nested), stage_bytes=report["stage"]["bytes"],
                    shards=inventory["shards"], groups=inventory["blocks"],
                    volume=progress.guard.readings())


def _child(connection, parent, *args):
    migration_checks.follow_parent(parent)
    signal.signal(signal.SIGTERM, operator._cancel)
    with connection:
        try:
            connection.send((preview(*args), None))
        except BaseException:
            connection.send((None, traceback.format_exc()))
            raise


def position(*args):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_child, args=(child, os.getpid(), *args))
    with parent:
        process.start()
        child.close()
        try:
            result, error = parent.recv()
        except BaseException:
            migration_checks.stop_children([process])
            raise
        finally:
            process.join()
    if error or process.exitcode:
        raise ValueError(error or f"checker exited {process.exitcode}")
    return result


def start(root, pins, resume):
    _, prior = _previous(root)
    if prior:
        if not resume or prior["pins"] != pins:
            raise ValueError("changed checker study or inputs")
        if "sample" in prior:
            folder = root/prior["sample_root"]/str(prior["sample"]["events"])
            if _seal(folder) != prior["sample_seal"]:
                raise ValueError("changed private sample on resume, preserve it and use a fresh workspace")
        return prior
    fresh(root)
    return dict(version=2, sequence=0, simulation_only=True, pins=pins, status="running", phase="initial",
                arms=[], failures=[], holds=[
        "Full installation and deployment require separate decisions",
        "Sample learner and continuation do not qualify the full save",
        "Release calibration, long matched imports and sustained training remain separate"])


class _Inputs:
    """Retain only private stamps from the authenticated preflight, including expected absences."""

    def observe(self, old, catalogs):
        self.digest = fingerprint([old.assets, catalogs])
        self.paths = {old.root/name: pin[0] if pin else None for name,pin in old.stamps.items()}
        for catalog in catalogs:
            root = Path(catalog["path"])
            inputs, originals, receipt = old._catalog_pins[root]
            if receipt != catalog:
                raise ValueError("changed preflight catalog")
            self.paths.update({root/name:pin for name,pin in inputs.items()})
            self.paths.setdefault(root/"result.json", None)
            self.paths.update(originals)
        for path in list(self.paths):
            if path.suffix == ".sqlite":
                for suffix in ("-journal", "-wal"):
                    sidecar = path.with_name(path.name+suffix)
                    self.paths[sidecar] = matching._stamp(sidecar) if sidecar.exists() else None

    def check(self, preflight):
        if getattr(self, "digest", None) != preflight["source_digest"]:
            raise ValueError("missing or changed preflight inputs")
        for path,pin in self.paths.items():
            if path.is_symlink() or path.resolve() != path or (matching._stamp(path) if path.exists() else None) != pin:
                raise ValueError("changed preflight dependency during checker capture")


class _Space(migration_io.Progress):
    """Hold the sample's device floors across phases, even across a restart."""

    def __init__(self, root, report):
        super().__init__()
        self.report = report
        python_temp, sort = migration_capacity.scratch_paths()
        self.guard = migration_capacity.Guard(dict(work=root, temp=sort, python_temp=python_temp),
                                              reserve=report["pins"]["reserve"])
        if "allowance" in report:
            self.guard.retain({k:v["reserve_bytes"] for k,v in report["allowance"].items()})

    @property
    def reserve(self):
        return max(v["reserve"] for v in self.guard.volumes.values())

    def check(self, phase, *args, **kwargs):
        self.report["space_phase"] = phase
        try:
            super().check(phase, *args, **kwargs)
        finally:
            self.report["allowance"] = self.guard.readings()

    def checkpoint(self, phase, stage):
        image = (stage/"work.sqlite").stat().st_size
        learner = (stage/"bundle.pt").stat().st_size
        segments = sum(p.stat().st_size for p in (stage/"shards").glob("*.parquet"))
        # Work image, copy, checkpoint, sealed files and independent read scratch.
        self.check(phase, 2*image+learner+segments+migration_capacity.CHUNK,
                   sort=image+learner, indivisible=max(image,learner,migration_capacity.CHUNK))


def _seal(root):
    """Bind the private fixture, including every catalog and model dependency."""
    if not root.is_dir() or root.resolve() != root:
        raise ValueError("missing or indirect sample directory")
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("indirect sample dependency")
        if path.is_file():
            if path.stat().st_nlink != 1:
                raise ValueError("aliased sample dependency")
            files[str(path.relative_to(root))] = state.RecoveryPoints.digest(path)
    return fingerprint(files)


def exercise(root, report, folder, count, space):
    """Only the disposable fixture enters the installation and damage tests."""
    def phase(name):
        report["phase"] = name
        space.check(name)
        save(root, report)
        print(f"Checker study | {name}", flush=True)

    if "control" not in report:
        phase("independent ordered control")
        then = time.monotonic()
        report["control"] = pilot.streamed_control(folder, count, show_progress=True, reserve_bytes=space.reserve)
        report["control_s"] = time.monotonic()-then
        save(root, report)
    control = report["control"]
    for index, workers in enumerate(ORDER):
        if index < len(report["arms"]):
            prior = report["arms"][index]
            if prior["work"] != fingerprint(control) or prior["workers"] != workers:
                raise ValueError("changed calibration position")
            continue
        phase(f"position {index+1}/{len(ORDER)} | {workers} checkers")
        row = position(folder, count, workers, control, space.reserve)
        report["arms"].append(row)
        save(root, report)
        print(f"Completed in {row['preview_s']:.1f}s | interior events/s {row['rates']['interior']}", flush=True)
    report["comparison"] = compare(report["arms"])
    settings = dict(workers=1, **GEOMETRY)
    for layout in ("sqlite", "parquet"):
        if layout in report:
            continue
        phase(f"{layout} sample install, cold restore, ordered reads, next update and save")
        with storage_peak.observe({"private": root}) as (mark, readings):
            result = pilot._installed(folder.parent, {str(count): control}, layout, count, pilot.SEED,
                                      settings, mark=mark, execute_program=False, show_progress=True,
                                      measure_phases=True, read_probe=storage_rehearsal.sample_reads, space=space)
        result["peaks"] = storage_peak.peak_summary(readings)
        report[layout] = result
        save(root, report)
    pilot.match(report["sqlite"], report["parquet"])
    if not report.get("recovery", {}).get("completed"):
        phase("interrupted preparation, pressure, resume, both recovery slots and rollback")

        def record(row):
            report["recovery"] = row
            save(root, report)
        storage_rehearsal.recover(folder, control, settings, commits=len(report["arms"][0]["commits"]),
                                  record=record, space=space)
    if _seal(folder) != report["sample_seal"]:
        raise ValueError("changed private sample")
    phase("checks complete")


def check_preflight(report):
    """Display the full-run constraints before any disposable calibration work."""
    preflight = report["preflight"]
    capacity = preflight["capacity"]
    work, = (v for v in capacity["volumes"].values() if "work" in v["roles"])
    print(f"Stopped generation {preflight['generation']} | {capacity['sample']['events']:,} events"
          f" | prior rehearsal match {report['matches_prior_rehearsal']}"
          f" | stress margin through save {work['through_save_margin_bytes']['upper']/2**30:.1f} GiB"
          f" | later maintenance margin {work['maintenance_margin_bytes']/2**30:.1f} GiB", flush=True)
    probes = capacity["loop_probes"]
    if probes:
        total = probes["waiting"] + probes["dispatched"]
        print(f"Optional probes {total} (previously 107) | {probes['waiting']} waiting"
              f" | {probes['dispatched']} dispatched | {probes['live']} live"
              f" | {probes['consumed']} consumed | no change to the stopped save", flush=True)
    print("Mandatory queues | " + json.dumps(capacity["mandatory"], sort_keys=True), flush=True)
    if not report["matches_prior_rehearsal"]:
        print("Stopped save differs from the prior rehearsal. Review the new census.", flush=True)

    # Only space projections for the full conversion are independent of
    # this diagnostic. Never use a blocked check as preparation authority.
    refusals = preflight["refusals"]
    if refusals:
        print("Full migration blocked | " + ", ".join(refusals), flush=True)
        space = ("insufficient capacity", "insufficient inodes for staged and recovery shards",
                 "stress case exceeds space after reserve on device ")
        if any(not reason.startswith(space) for reason in refusals):
            raise ValueError(f"preflight refused: {refusals}")


def study(source, catalog, root, *, resume=False, size=16384):
    from fixtures.format6_cut import capture

    identity = dict(build=checked_build(), drivers=drivers(), order=list(ORDER), geometry=GEOMETRY, size=size,
                    reserve=int(os.environ.get("OEIS_RESERVE_BYTES", "0")))
    # Include the private study code as well as the installed package and operator drivers.
    scripts = Path(__file__).resolve().parent
    sources = [scripts/name for name in ("storage_checkers.py", "storage_checker_records.py", "evidence_pilot.py",
                                         "storage_rehearsal.py", "storage_peak.py", "check-storage-hip.sh")]
    sources.append(scripts.parent/"tests/fixtures/format6_cut.py")
    identity["study"] = {p.name:state.RecoveryPoints.digest(p) for p in sources}
    report = start(root, identity, resume)
    inputs = _Inputs()
    space = _Space(root, report)
    report.update(status="running", phase="full read-only preflight")
    save(root, report)
    try:
        space.check(report["phase"])
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            preflight = operator.run("preflight", source, catalog, Path(tmp), progress=True,
                                     reserve=space.reserve, retire_loop_probes=True, observe_pins=inputs.observe)
        inputs.check(preflight)
        probes = preflight["capacity"]["loop_probes"]
        if probes is not None:
            probes["would_retire"] = probes.pop("retired")
            probes["retired"] = False
        current = census(preflight)
        if report.get("census", current) != current:
            raise ValueError("changed census or mandatory queues since the earlier check")
        if "preflight" in report and any(report["preflight"][k] != preflight[k]
                                          for k in ("rehearsal", "source_digest")):
            raise ValueError("changed stopped publication since the earlier check")
        report.update(preflight=preflight, census=current, matches_prior_rehearsal=preflight["rehearsal"] == REHEARSAL)
        check_preflight(report)
        if "sample" not in report:
            report["phase"] = "capture"
            space.check("capture")
            save(root, report)
            print("Sampling the stopped save into a private format-6 fixture", flush=True)
            # Keep only the selected copy. A partial capture is never a resumable sample.
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                samples = capture(source, catalog, Path(tmp), size=size, seed=pilot.SEED, rehearsal=True, progress=space)
                inputs.check(preflight)
                name = next(reversed(samples))
                sample = samples[name]
                if sample["publication"] != preflight["publication"]:
                    raise ValueError("changed publication at capture")
                selected = Path(tmp)/str(sample["events"])
                sample_root = Path(tempfile.mkdtemp(prefix="cut-", dir=root))
                folder = selected.rename(sample_root/selected.name)
                migration.migration_stage.sync_tree(folder)
                state.fsync_directory(sample_root)
                state.fsync_directory(root)
                seal = _seal(folder)
                inputs.check(preflight)
                report.update(sample=sample, sample_root=sample_root.name, sample_seal=seal)
                report["binding"] = binding(report)
                save(root, report)
        count = report["sample"]["events"]
        folder = root/report["sample_root"]/str(count)
        if folder.resolve().parent.parent != root or _seal(folder) != report["sample_seal"]:
            raise ValueError("changed private sample on resume")
        exercise(root, report, folder, count, space)
        report["status"] = "complete"
    except (Exception, KeyboardInterrupt) as error:
        frames = [[Path(f.filename).name, f.name, f.lineno] for f in traceback.extract_tb(error.__traceback__)]
        report["failures"] = (report["failures"] + [dict(error=type(error).__name__, phase=report["phase"],
                                                        frames=frames)])[-8:]
        report["status"] = "incomplete"
        try:
            save(root, report)
        except Exception as other:
            error.add_note(f"Could not save study status ({type(other).__name__})")
        raise
    save(root, report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fresh", "resume"))
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, operator._cancel)
    result = study(Path("/source"), Path("/catalog"), Path("/out"), resume=args.mode == "resume")
    print(json.dumps(result["comparison"], sort_keys=True), flush=True)
