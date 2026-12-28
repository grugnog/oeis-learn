"""Operate a stopped format-6 conversion in a single private directory."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import signal
import time
import traceback
import zipfile

from oeis_learn import evidence_store, format6, migration, migration_io, migration_stage, state
from oeis_learn import migration_evidence
from oeis_learn.evidence_scratch import publish
from oeis_learn.tested import encode
from scripts.storage_runtime import checked_build as _build, drivers


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"missing or indirect {path.name}")
    return json.loads(path.read_bytes())


def recovery_state(work, phase):
    """Report observations only. Every retry must authenticate the cut anew."""
    if (work/"new").is_dir():
        return "check_installed", "--apply DIRECTORY REVIEWED_DIGEST"
    if (work/".new.migrating").exists():
        return "private_restore", "--apply DIRECTORY REVIEWED_DIGEST"
    if not (work/"preflight-pins.json").is_file():
        return "no_authority", "--preflight"
    scratch = work/".stage.preparing"
    if (work/"stage"/migration_stage.MARKER).is_file():
        status = "sealed_with_scratch" if scratch.exists() else "sealed"
    elif not scratch.exists():
        status = "pinned"
    elif phase in ("audit_order", "audit_indexes", "verify_completed_indexes"):
        status = "incomplete_indexes"
    elif (scratch/"ready").is_file():
        status = "verified_publication"
    else:
        status = "interrupted_range"
    return status, "--prepare DIRECTORY"


def _owner(work, contents):
    stat = work.stat()
    entries = sorted((name, hashlib.sha256(data).hexdigest()) for name, data in contents.items())
    return hashlib.sha256(encode([stat.st_dev, stat.st_ino, entries])).hexdigest().encode()


def _prior(work, path):
    if not os.path.lexists(path):
        return None, {}
    stamp = path.lstat()
    if path.is_symlink() or not path.is_file() or stamp.st_nlink != 1 or stamp.st_size > 8 << 20:
        raise ValueError("unrecognized review")
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if (not set(names) <= {"preflight.json", "status.json", "failures.json"}
                or len(set(names)) != len(names) or sum(i.file_size for i in z.infolist()) > 8 << 20):
            raise ValueError("unexpected review entries")
        contents = {name: z.read(name) for name in names}
        if z.comment != _owner(work, contents):
            raise ValueError("review is unbound or changed")
    return (stamp.st_dev, stamp.st_ino, stamp.st_size, stamp.st_ctime_ns), contents


def _write_review(work, contents, *, previous=None, separate=False):
    path = work/"review.zip"
    with tempfile.TemporaryDirectory(dir=work) as folder, (Path(folder)/"review").open("xb") as tmp:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for key, data in contents.items():
                archive.writestr(key, data)
            archive.comment = _owner(work, contents)
        tmp.flush()
        os.fsync(tmp.fileno())
        now = path.lstat() if previous and os.path.lexists(path) else None
        if now and (now.st_dev, now.st_ino, now.st_size, now.st_ctime_ns) == previous:
            os.replace(tmp.name, path)
        else:
            if separate or previous:
                path = work/f"review-failure-{secrets.token_hex(6)}.zip"
            publish(tmp.name, path)
    state.fsync_directory(work)
    return path


def failure_review(work, error, phase, progress=None):
    """Keep raw exception text private, even after a successful guarded preflight."""
    status, command = recovery_state(work, phase)
    path = work/"review.zip"
    frames = [[Path(f.filename).name, f.name, f.lineno] for f in traceback.extract_tb(error.__traceback__)]
    row = dict(exit=130 if isinstance(error, KeyboardInterrupt) else 1, error=type(error).__name__,
               phase=phase, frames=frames, state=status, next_command="./scripts/migrate-storage.sh " + command,
               last_committed_ordinal=getattr(progress, "committed", 0),
               last_committed_templates=getattr(progress, "committed_templates", 0),
               failing_ordinal=getattr(progress, "active_ordinal", None))
    # A signal can arrive between the SQL commit and its progress callback.
    # Never open a dirty journal here or interpret a hint as resume authority.
    if status in ("interrupted_range", "verified_publication", "incomplete_indexes"):
        from contextlib import closing
        import sqlite3
        from oeis_learn import archive_reader
        try:
            image = work/".stage.preparing"/"work.sqlite"
            with closing(archive_reader.immutable_image(image)) as db:
                row["last_committed_ordinal"] = db.execute("SELECT coalesce(max(ordinal),0) FROM migration_cut").fetchone()[0]
                if db.execute("SELECT 1 FROM sqlite_schema WHERE name='migration_ranges'").fetchone():
                    row["last_committed_templates"] = db.execute("SELECT n FROM migration_ranges").fetchone()[0]
        except (OSError, ValueError, sqlite3.Error):
            row["cut_requires_recovery"] = True
    separate = False
    try:
        previous, contents = _prior(work, path)
        history = json.loads(contents.get("failures.json", b"[]"))
        if not isinstance(history, list):
            raise ValueError("invalid failure history")
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError):
        previous, contents, history, separate = None, {}, [], True
    contents.update({"status.json": encode(row), "failures.json": encode((history + [row])[-8:])})
    output = _write_review(work, contents, previous=previous, separate=separate)
    print(json.dumps(row, sort_keys=True), flush=True)
    print(f"Review {output.name}", flush=True)
    return output


def report_error(work, error, progress):
    try:
        failure_review(work, error, progress.phase, progress)
    except (KeyboardInterrupt, Exception) as secondary:
        error.add_note(f"Could not record migration status ({type(secondary).__name__})")


def _cancel(signum, frame):
    raise KeyboardInterrupt(signal.Signals(signum).name)


def _report(forecast, settings, elapsed, work):
    """Only summaries go in the upload. Never include the pinned publication or files."""
    fields = ("sample", "counts", "mandatory", "scenarios", "volumes", "blockers", "conversion", "next_save",
              "training", "uncertainty", "basis", "deferred", "advice", "rollback_bytes")
    capacity = {name: forecast[name] for name in fields}
    capacity["loop_probes"] = forecast.get("loop_probes")
    capacity["queue_validation"] = forecast.get("queue_validation")
    generation = forecast["source"]["generation"]
    assets = forecast["assets"]
    capacity["source_bytes"] = dict(archive=assets["archive.sqlite"],
                                    lineage=assets.get("history/lineage.sqlite", 0),
                                    checkpoint=assets[f"generation-{generation:08d}.pt"],
                                    model=assets.get(f"model-{generation:08d}.pt", 0))
    # Keep the rehearsal census reproducible. Additional scoring dependencies
    # are real rollback costs even though the spread cut counted only the head.
    capacity["source_bytes"]["prior_scoring"] = sum(assets.values()) - sum(capacity["source_bytes"].values())
    capacity["scoring_gaps"] = [n for n, path in forecast["source"].get("scoring", {}).items() if path is None]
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
                           rotation_with_inputs=central["files"]["rotation"] + len(assets),
                           per_retired_generation=central["files"]["per_retired_generation"],
                           stress_with_inputs=capacity["scenarios"]["upper"]["files"]["rotation"] + len(assets),
                           free_inodes=fs.f_favail if fs.f_files else None),
                duration=dict(operation="preview through first fresh restore", proportional_hours=hours,
                              upper_bound_hours=None,
                              basis="Two-group workstation cuts scaled by event count. Excludes operator wait. "
                                    "Full catalog, data skew, eight-group commits and restart cost may differ."))


def _rehearsal(publication, capacity):
    """Reproduce the spread sample's full source census, independent of cut size and build."""
    central = capacity["scenarios"]["central"]
    population = dict(events=central["events"], results=capacity["sample"].get("result_rows", central["result_rows"]),
                      templates=central["templates"], rollback=capacity["rollback_bytes"] - capacity["source_bytes"]["prior_scoring"],
                      learner=capacity["source_bytes"]["checkpoint"], prompts=central["bytes"]["prompts"])
    return hashlib.sha256(encode(dict(publication=publication, population=population))).hexdigest()


def _refusals(report, rehearsal, guard):
    capacity = report["capacity"]
    if rehearsal is not None and report["rehearsal"] != rehearsal:
        yield "rehearsal publication or source census changed"
    if capacity["blockers"]:
        yield "outstanding work"
    if any(capacity[k] not in ("fit", "unknown") for k in ("conversion", "next_save")):
        yield "insufficient capacity"
    sample = capacity["sample"]
    if not sample["sampled"] or sample["unknown_layouts"] or sample["missing_history"]:
        yield "incomplete layout or history sample"
    free = report["files"]["free_inodes"]
    if free is not None and free < max(report["files"]["stress_with_inputs"],
                                      3*capacity["scenarios"]["upper"]["shards"]):
        yield "insufficient inodes for staged and recovery shards"
    # The stress scenario is a projection. Check both its original margin and
    # current space after catalog authentication, retaining the initial reserve.
    guard.observe()
    for device, volume in capacity["volumes"].items():
        needed = volume["through_save_bytes"]["upper"]
        if needed and (volume["through_save_margin_bytes"]["upper"] < 0 or
                       guard.volumes[device]["free"] - max(volume["reserve"], guard.volumes[device]["reserve"]) < needed):
            yield f"stress case exceeds space after reserve on device {device}"


def run(action, source, catalog, work, *, digest=None, rehearsal=None, reserve=0, progress=False, paths=None,
        retire_loop_probes=False, observe_pins=None, workers=None):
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
    if workers is not None and (type(workers) is not int or workers < 1):
        raise ValueError("expected a positive checker count")
    settings = dict(layout="parquet", rows=128, shard_groups=evidence_store.SHARD_GROUPS, workers=workers or 1)
    request = dict(settings=settings, paths=paths or list(map(str, (source, catalog, work))),
                   build=_build(), drivers=drivers(), device=work.stat().st_dev, directory=work.stat().st_ino)
    pins = {}
    if not fresh:
        pins = _read(record)
        if (not isinstance(pins, dict) or type(pins.get("retire_loop_probes")) is not bool
                or type(pins.get("reserve")) is not int or pins.get("reserve", -1) < 0
                or pins.pop("seal", None) != hashlib.sha256(encode(pins)).hexdigest()):
            raise ValueError("invalid preflight choices or seal")
        if workers is None:
            settings["workers"] = pins["request"]["settings"]["workers"]
        if pins["request"] != request:
            raise ValueError("changed build, geometry, volume or paths since preflight")
        progress.reserve_floors = pins["reserve_floors"]
        reserve = max(reserve, pins["reserve"])
        retire_loop_probes = pins["retire_loop_probes"]

    def record_preflight(forecast, old, catalogs):
        progress.begin("preflight_complete")
        report = _report(forecast, settings, round(time.monotonic()-started, 3), work)
        report["phase_seconds"] = dict(progress.timings)
        report["source_digest"] = forecast["authenticated_inputs"]
        report["publication"] = pins["publication"]
        report["rehearsal"] = _rehearsal(pins["publication"], report["capacity"])
        reasons = list(_refusals(report, rehearsal, progress.guard))
        report["refusals"] = reasons
        if guarded:
            report["automatic_preparation"] = dict(allowed=not reasons, reasons=reasons)
        _write_review(work, {"preflight.json": encode(report)})
        if reasons and guarded:
            raise ValueError("Refused guarded preparation: " + ", ".join(reasons))
        if not reasons:
            if catalogs != migration_stage.pins(old, catalog, progress):
                raise ValueError("changed catalog before preflight pins")
            migration._unchanged(old)
            volume = forecast["volumes"][str(work.stat().st_dev)]
            pins.update(reserve=volume["reserve"], retire_loop_probes=retire_loop_probes)
            pins["reserve_floors"] = {d: v["reserve"] for d, v in forecast["volumes"].items()}
            pins["seal"] = hashlib.sha256(encode(pins)).hexdigest()
            migration_io.write_marker(record, pins)
            state.fsync_directory(work)
            if guarded:
                print(f"Guard passed | projected stress margin through save "
                      f"{volume['through_save_margin_bytes']['upper']/2**30:.1f} GiB after reserve "
                      f"| starting private preparation only", flush=True)
        return report

    preflight_report = None

    def check_inputs(old, catalogs, *, forecast=None):
        nonlocal preflight_report
        stamp = hashlib.sha256(encode([old.receipt, old.assets, catalogs, old.loop_probes, retire_loop_probes, request])).hexdigest()
        if fresh:
            pins.update(inputs=stamp, request=request)
            # Same head fingerprint as the private rehearsal, without exposing the run id.
            pins["publication"] = hashlib.sha256(encode(format6.publication(old.db)[0])).hexdigest()
            if observe_pins is not None:
                observe_pins(old, catalogs)
            if guarded or preflight:
                if forecast is None:
                    raise ValueError("missing forecast for guarded preparation")
                preflight_report = record_preflight(forecast, old, catalogs)
        elif pins["inputs"] != stamp:
            raise ValueError("changed source or catalog since preflight")
        elif forecast is not None and not resume:
            current = _report(forecast, settings, 0, work)
            reasons = list(_refusals(current, None, progress.guard))
            if reasons:
                raise ValueError("Refused preparation after preflight: " + ", ".join(reasons))

    if type(retire_loop_probes) is not bool:
        raise ValueError("invalid preflight retirement")
    if fresh:
        migration_evidence.check_scratch(work)
    inspect = action == "prepare" and stage.exists()
    if inspect:
        digest = _read(stage/migration_stage.MARKER)["digest"]
    resume = action == "prepare" and not inspect and preparing.exists()
    result = migration.migrate(source, catalog, new, digest=digest, previous_catalog=catalog, stage=stage,
                               estimate=preflight, reserve_bytes=reserve, check_inputs=check_inputs,
                               retire_loop_probes=retire_loop_probes,
                               progress=progress, resume=resume, inspect_only=inspect, **settings)
    if preflight:
        return preflight_report
    elapsed = round(time.monotonic()-started, 3)
    cleanup = (migration_evidence.cleanup(stage, result, stamps=progress.stage_stamps)
               if inspect else result.get("cleanup"))
    return dict(cleanup=cleanup, operation="installed" if action == "apply" else "prepared", digest=result["digest"],
                blockers=result["pending"]["blockers"], seconds=elapsed, resumed=resume, inspected=inspect,
                events=result["historical"]["events"], stage_bytes=result["stage"]["bytes"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "prepare-if-ready", "prepare", "apply"))
    parser.add_argument("key", nargs="?")
    parser.add_argument("--retire-loop-probes", action="store_true")
    parser.add_argument("--workers", type=int)
    args = parser.parse_args()
    work = Path("/out")
    paths = [os.environ[name] for name in ("OEIS_SOURCE_PATH", "OEIS_CATALOG_PATH", "OEIS_WORK_PATH")]
    progress = migration_io.Progress(True)
    signal.signal(signal.SIGTERM, _cancel)
    signal.signal(signal.SIGINT, _cancel)
    try:
        guarded = args.action == "prepare-if-ready"
        report = run(args.action, Path("/source"), Path("/catalog"), work, progress=progress,
                     retire_loop_probes=args.retire_loop_probes, workers=args.workers,
                     digest=None if guarded else args.key, rehearsal=args.key if guarded else None,
                     paths=paths, reserve=int(os.getenv("OEIS_RESERVE_BYTES", "0")))
    except (KeyboardInterrupt, Exception) as error:
        report_error(work, error, progress)
        if isinstance(error, KeyboardInterrupt):
            raise SystemExit(130) from None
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
            raise SystemExit(f"Blocked preflight. Check {report['refusals']}")
        print("No stage or destination created. Review estimates and uncertainties before deciding.")
    else:
        print(json.dumps(report, sort_keys=True))
        if args.action in ("prepare", "prepare-if-ready"):
            print("Inactive. Review stage/preview.json before any separate installation decision.")


if __name__ == "__main__":
    main()
