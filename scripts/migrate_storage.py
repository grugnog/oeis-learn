"""Operate a stopped format-6 conversion in a single private directory."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time
import traceback
import zipfile

from oeis_learn import evidence_store, format6, migration, migration_io, migration_stage, state
from oeis_learn.tested import encode
from scripts.storage_workstation import _build


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"missing or indirect {path.name}")
    return json.loads(path.read_bytes())


def failure_review(work, error, phase):
    """The local log retains the exception text, which can contain raw evidence."""
    path = work/"review.zip"
    if not path.exists():
        frames = [[Path(f.filename).name, f.name, f.lineno] for f in traceback.extract_tb(error.__traceback__)]
        with zipfile.ZipFile(path, "x") as archive:
            archive.writestr("status.json", encode(dict(exit=1, error=type(error).__name__, phase=phase, frames=frames)))


def _report(forecast, settings, elapsed, work):
    """Only summaries go in the upload. Never include the pinned publication or files."""
    fields = ("sample", "counts", "scenarios", "volumes", "blockers", "conversion", "next_save",
              "training", "uncertainty", "basis", "deferred", "advice", "rollback_bytes")
    capacity = {name: forecast[name] for name in fields}
    generation = forecast["source"]["generation"]
    assets = forecast["assets"]
    capacity["source_bytes"] = dict(archive=assets["archive.sqlite"],
                                    lineage=assets.get("history/lineage.sqlite", 0),
                                    checkpoint=assets[f"generation-{generation:08d}.pt"],
                                    model=assets.get(f"model-{generation:08d}.pt", 0))
    central = capacity["scenarios"]["central"]
    count = central["events"]
    shards = central["shards"]
    fs = os.statvfs(work)
    # Two nested format-6 cuts, including verification and first fresh restore.
    # Keep this sensitivity separate from live phase ETA and the adoption gates.
    hours = [round(count*seconds/events/3600, 2) for seconds, events in ((64.211, 18122), (34.437, 9061))]
    return dict(operation="preflight", build=forecast["build"], generation=generation,
                settings=settings, seconds=elapsed, capacity=capacity,
                files=dict(shards=shards, stage_and_two_recoveries=3*shards,
                           free_inodes=fs.f_favail if fs.f_files else None),
                duration=dict(operation="preview through first fresh restore", proportional_hours=hours,
                              upper_bound_hours=None,
                              basis="Two-group workstation cuts scaled by event count. Excludes operator wait. "
                                    "Full catalog, data skew, eight-group commits and restart cost may differ."))


def _rehearsal(publication, capacity):
    """Reproduce the spread sample's full source census, independent of cut size and build."""
    central = capacity["scenarios"]["central"]
    population = dict(events=central["events"], results=capacity["sample"].get("result_rows", central["result_rows"]),
                      templates=central["templates"], rollback=capacity["rollback_bytes"],
                      learner=capacity["source_bytes"]["checkpoint"], prompts=central["bytes"]["prompts"])
    return hashlib.sha256(encode(dict(publication=publication, population=population))).hexdigest()


def _refusals(report, rehearsal, guard):
    capacity = report["capacity"]
    if report["rehearsal"] != rehearsal:
        yield "rehearsal publication or source census changed"
    if capacity["blockers"]:
        yield "outstanding work"
    if any(capacity[k] not in ("fit", "unknown") for k in ("conversion", "next_save")):
        yield "insufficient capacity"
    sample = capacity["sample"]
    if not sample["sampled"] or sample["unknown_layouts"] or sample["missing_history"]:
        yield "incomplete layout or history sample"
    free = report["files"]["free_inodes"]
    if free is not None and free < 3*capacity["scenarios"]["upper"]["shards"]:
        yield "insufficient inodes for staged and recovery shards"
    # The stress scenario is a projection. Check both its original margin and
    # current space after catalog authentication, retaining the initial reserve.
    guard.observe()
    for device, volume in capacity["volumes"].items():
        needed = volume["through_save_bytes"]["upper"]
        if needed and (volume["through_save_margin_bytes"]["upper"] < 0 or
                       guard.volumes[device]["free"] - volume["reserve"] < needed):
            yield f"stress case exceeds space after reserve on device {device}"


def run(action, source, catalog, work, *, digest=None, rehearsal=None, reserve=0, progress=False, paths=None):
    """Only an explicit apply with a reviewed stage digest can install."""
    guarded = action == "prepare-if-ready"
    if action not in ("preflight", "prepare-if-ready", "prepare", "apply") or (action == "apply") != (digest is not None):
        raise ValueError("only apply requires a reviewed digest")
    if guarded != (rehearsal is not None) or (guarded and not re.fullmatch("[0-9a-f]{64}", rehearsal)):
        raise ValueError("prepare-if-ready requires a rehearsal fingerprint")
    if digest is not None and not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("expected a reviewed digest")
    for path in (source, catalog, work):
        if path.resolve() != path or not path.is_dir():
            raise ValueError("missing or indirect migration directory")
    for path in (source, catalog):
        if path.is_relative_to(work) or work.is_relative_to(path):
            raise ValueError("workspace overlaps pinned inputs")
    if (source/"recovery").exists() or (source/"history").is_symlink() or (source/"switch.pending").exists():
        raise ValueError("expected settled standalone format-6 publication")
    stage, new = work/"stage", work/"new"
    partial, preparing = work/".new.migrating", work/".stage.preparing"
    if any(path.is_symlink() for path in (stage, new, partial, preparing)):
        raise ValueError("indirect stage or destination")
    if action != "apply" and (new.exists() or partial.exists()):
        raise ValueError("destination already exists")
    if action == "apply" and new.is_dir() and not any(new.iterdir()):
        raise ValueError("refusing existing empty destination")
    preflight = action == "preflight"
    record = work/"preflight-pins.json"
    fresh = preflight or guarded
    if fresh and any(p.exists() or p.is_symlink() for p in (record, work/"review.zip", stage, preparing)):
        raise ValueError("use a fresh workspace for preflight")
    if not isinstance(progress, migration_io.Progress):
        progress = migration_io.Progress(progress)
    started = time.monotonic()
    settings = dict(layout="parquet", rows=128, shard_groups=evidence_store.SHARD_GROUPS, workers=1)
    request = dict(settings=settings, paths=paths or list(map(str, (source, catalog, work))),
                   build=_build(), device=work.stat().st_dev, directory=work.stat().st_ino)
    pins = {}
    if not fresh:
        pins = _read(record)
        if pins["request"] != request:
            raise ValueError("changed build, geometry, volume or paths since preflight")
        reserve = max(reserve, pins["reserve"])

    def record_preflight(forecast):
        progress.begin("preflight_complete")
        report = _report(forecast, settings, round(time.monotonic()-started, 3), work)
        report["phase_seconds"] = dict(progress.timings)
        report["publication"] = pins["publication"]
        report["rehearsal"] = _rehearsal(pins["publication"], report["capacity"])
        reasons = []
        if guarded:
            reasons = list(_refusals(report, rehearsal, progress.guard))
            report["automatic_preparation"] = dict(allowed=not reasons, reasons=reasons)
        with zipfile.ZipFile(work/"review.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("preflight.json", encode(report))
        if reasons:
            raise ValueError("Refused guarded preparation: " + ", ".join(reasons))
        if not forecast["blockers"] and "insufficient" not in (forecast["conversion"], forecast["next_save"]):
            volume = forecast["volumes"][str(work.stat().st_dev)]
            pins["reserve"] = volume["reserve"]
            migration_io.write_marker(record, pins)
            state.fsync_directory(work)
            if guarded:
                print(f"Guard passed | projected stress margin through save "
                      f"{volume['through_save_margin_bytes']['upper']/2**30:.1f} GiB after reserve "
                      f"| starting private preparation only", flush=True)
        return report

    def check_inputs(old, catalogs, *, forecast=None):
        stamp = hashlib.sha256(encode([old.receipt, old.assets, catalogs])).hexdigest()
        if fresh:
            pins.update(inputs=stamp, request=request)
            # Same head fingerprint as the private rehearsal, without exposing the run id.
            pins["publication"] = hashlib.sha256(encode(format6.publication(old.db)[0])).hexdigest()
            if guarded:
                if forecast is None:
                    raise ValueError("missing forecast for guarded preparation")
                record_preflight(forecast)
        elif pins["inputs"] != stamp:
            raise ValueError("changed source or catalog since preflight")

    inspect = action == "prepare" and stage.exists()
    if inspect:
        digest = _read(stage/migration_stage.MARKER)["digest"]
    resume = action == "prepare" and not inspect and preparing.exists()
    result = migration.migrate(source, catalog, new, digest=digest, previous_catalog=catalog, stage=stage,
                               estimate=preflight, reserve_bytes=reserve, check_inputs=check_inputs,
                               progress=progress, resume=resume, inspect_only=inspect, **settings)
    if preflight:
        return record_preflight(result)
    elapsed = round(time.monotonic()-started, 3)
    return dict(operation="installed" if action == "apply" else "prepared", digest=result["digest"],
                blockers=result["pending"]["blockers"], seconds=elapsed, resumed=resume, inspected=inspect,
                events=result["historical"]["events"], stage_bytes=result["stage"]["bytes"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "prepare-if-ready", "prepare", "apply"))
    parser.add_argument("key", nargs="?")
    args = parser.parse_args()
    work = Path("/out")
    paths = [os.environ[name] for name in ("OEIS_SOURCE_PATH", "OEIS_CATALOG_PATH", "OEIS_WORK_PATH")]
    progress = migration_io.Progress(True)
    try:
        guarded = args.action == "prepare-if-ready"
        report = run(args.action, Path("/source"), Path("/catalog"), work, progress=progress,
                     digest=None if guarded else args.key, rehearsal=args.key if guarded else None,
                     paths=paths, reserve=int(os.getenv("OEIS_RESERVE_BYTES", "0")))
    except Exception as error:
        if args.action in ("preflight", "prepare-if-ready"):
            failure_review(work, error, progress.phase)
        raise
    if args.action == "preflight":
        capacity = report["capacity"]
        volume, = (v for v in capacity["volumes"].values() if "work" in v["roles"])
        print(f"Preflight | {capacity['sample']['events']:,} events | {report['files']['shards']:,} projected shards"
              f" | conversion {capacity['conversion']}, next save {capacity['next_save']}"
              f" | central margin through save {volume['through_save_margin_bytes']['central']/2**30:.1f} GiB"
              f" | stress margin {volume['through_save_margin_bytes']['upper']/2**30:.1f} GiB"
              f" | reserve {volume['reserve']/2**30:.1f} GiB")
        if not (work/"preflight-pins.json").exists():
            raise SystemExit(f"Blocked preflight. Check capacity and outstanding work {capacity['blockers']}")
        print("No stage or destination created. Review estimates and uncertainties before deciding.")
    else:
        print(json.dumps(report, sort_keys=True))
        if args.action in ("prepare", "prepare-if-ready"):
            print("Inactive. Review stage/preview.json before any separate installation decision.")


if __name__ == "__main__":
    main()
