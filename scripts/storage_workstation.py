"""Installed-layout comparisons on private inputs. The packer needs only host Python."""

import argparse
from collections import deque
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile


def _write(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, allow_nan=False, indent=2)+"\n")
    temporary.replace(path)


def _summary(case):
    """Separate whole private images from marginal costs. Never infer a full-save fit."""
    result = {}
    for arm, row in case["arms"].items():
        first, second = row["first"], row["second"]
        if len(second["copies"]) != 2 or first["stage"] != second["stage"]:
            raise ValueError("inconsistent recovery allocation")
        wall = {k: median(w for w, _ in pairs)/1e6 for k, pairs in row["timing"].items()}
        result[arm] = dict(discovery_bytes=first["discovery_bytes"],
                           ratio_to_sample=first["discovery_bytes"]/case["source_bytes"],
                           installed_after_save=second["installed"]["allocated"],
                           shards=first["segment_count"], median_ms=wall,
                           proc_gaps={d: p["proc_gaps"] for d, p in row["peaks"].items() if p.get("proc_gaps")},
                           peak_extra_bytes={d: p["through_replay"] for d, p in row["peaks"].items()})
    return result


def _growth(cases):
    if "reuse" not in cases:
        return None
    small, large = cases["spread"], cases["reuse"]
    events = large["graph"]["events"]-small["graph"]["events"]
    if events <= 0 or small["graph"]["results"] != large["graph"]["results"]:
        raise ValueError("expected a nested sample sharing the result set")
    rates = {"format6": (large["source_bytes"]-small["source_bytes"])/events}
    for arm in small["arms"]:
        rates[arm] = (large["summary"][arm]["discovery_bytes"]-small["summary"][arm]["discovery_bytes"])/events
    return dict(additional_events=events, additional_templates=large["templates"]-small["templates"],
                discovery_bytes_per_additional_event=rates,
                scope="Same results, including different origins, templates, shard and page boundaries")


# Earlier stopped archive census, not counts inferred from the pilot.
_EVENTS, _RESULTS = 29_970_545, 3_540_593


def _retained(row):
    """The stage coexists with the install. Rollback and recovery are inside it."""
    first, second = row["first"], row.get("second")
    if not second:
        return None
    if (len(first["copies"]) != 1 or len(second["copies"]) != 2 or second["copies"][1] != first["copies"][0]
            or first["stage"] != second["stage"] or first["rollback"] != second["rollback"]):
        raise ValueError("inconsistent retained copies")
    stage = first["stage"]["allocated"]
    rollback = first["rollback"]["allocated"]
    initial = first["installed"]["allocated"]
    saved = second["installed"]["allocated"]
    recovery = first["recovery"]["allocated"]
    both = second["recovery"]["allocated"]
    if min(initial-recovery-rollback, saved-both-rollback, both-recovery) < 0:
        raise ValueError("inconsistent retained bytes")
    return dict(discovery=first["discovery_bytes"], stage=stage, rollback=rollback,
                first_recovery=recovery, both_recoveries=both,
                after_install=stage+initial, after_save=stage+saved, next_save_growth=saved-initial)


def _census_mix(cases, cuts, arm, events, results, *, population=None):
    """Two nested cuts identify a slope for siblings, not an independent result cost."""
    if "reuse" not in cases or not results:
        return None
    small, large = cases["spread"], cases["reuse"]
    n = small["graph"]["events"]
    added = large["graph"]["events"]-n
    shared = small["graph"].get("results")
    if added <= 0 or shared != large["graph"].get("results"):
        raise ValueError("expected a nested sample sharing the result set")
    if (not shared or not all(cuts[k]["retained_bytes"] for k in ("spread", "reuse"))
            or small["settings"] != large["settings"]
            or small["arms"][arm].get("revision") != large["arms"][arm].get("revision")):
        return None

    def fixed(rollback, oldest, newest):
        return dict(discovery=0, rollback=rollback, stage=oldest, first_recovery=oldest,
                    both_recoveries=oldest+newest, after_install=rollback+2*oldest,
                    after_save=rollback+2*oldest+newest)

    def observed(case):
        row = case["arms"][arm]
        rollback = row["first"]["rollback"]["allocated"]
        if population is None:
            # Earlier reviews provided only the sampled format-6 source.
            rollback -= case["source_bytes"]
        newest, oldest = (c["allocated"]["learner"] for c in row["second"]["copies"])
        return fixed(rollback, oldest, newest)

    left, right = observed(small), observed(large)
    if population is None:
        if left != right or min(left.values()) < 0:
            return None
        constant = left
        scope = "Sampled source scaled with discovery, fixed test bundles."
    else:
        # Remove both private rollback images and every test bundle before
        # fitting. The original rollback inventory already includes the head.
        if (not isinstance(population, dict)
                or any(type(population.get(k)) is not int for k in ("events", "results", "rollback", "learner"))
                or population["events"] != events or population["results"] != results
                or not 0 < population["learner"] <= population["rollback"]):
            return None
        constant = fixed(population["rollback"], population["learner"], population["learner"])
        scope = "Original rollback once, head size as a proxy in the stage and each recovery."
    a, b = (cuts[k]["retained_bytes"] for k in ("spread", "reuse"))
    per_event, per_result, retained = {}, {}, {}
    for key, base in constant.items():
        spread = a[key]-left[key]
        delta = b[key]-right[key]-spread
        residual = spread*added-delta*n
        if min(delta, residual) < 0:
            # Page boundaries or changes in mix can break this linear model.
            return None
        per_event[key] = delta/added
        per_result[key] = residual/(added*shared)
        retained[key] = base+round((delta*events*shared+residual*results)/(added*shared))
    retained["next_save_growth"] = retained["after_save"]-retained["after_install"]
    return dict(events_per_result=events/results, fixed_bytes=constant, per_event_bytes=per_event,
                per_result_bytes=per_result, retained_bytes=retained,
                scope=f"{scope} Conditional on unchanged sibling costs including templates and origins. "
                "Scale residuals per result. No transient costs.")


def _runtime(row, count, width, target):
    """Keep enclosing wall clocks, exclusive phases and nested commits separate."""
    clocks = row.get("timing", {})
    duration = (sum(clocks[k][0][0] for k in ("preview", "install"))/1e9
                if clocks.get("preview") and clocks.get("install") else None)
    item = dict(observed_machine_s=duration, next_save_s=clocks["save"][0][0]/1e9 if clocks.get("save") else None,
                phase_s=None, full_commits=None)
    timing = row.get("migration")
    if not timing:
        # Calibration measured only the enclosing wall and CPU clocks in ns.
        return item
    seconds = {f"{step}.{k}": v for step in ("preview", "install") for k, v in timing.get(step, {}).items()}
    item["phase_s"] = seconds
    item["proportional_phase_hours"] = {k: v*target/count/3600 for k, v in seconds.items()}
    if "preview.preparing_evidence" not in seconds:
        return item
    restore = seconds.get("install.fresh_restore")
    if restore is not None:
        item["fixed_restore_hours"] = ((sum(seconds.values())-restore)*target/count+restore)/3600
    commits = timing.get("commits")
    if commits is None:
        return item
    if sum(c["events"] for c in commits) != count:
        raise ValueError("missing migration commits")
    committed = sum(c["seconds"] for c in commits)
    if committed > seconds["preview.preparing_evidence"]:
        raise ValueError("commit time exceeds preparing_evidence")
    # A final partial group contributes to the observed time only.
    full = [c["events"]/c["seconds"] for c in commits if c["events"] == width and c["seconds"] > 0]
    item["full_commits"] = len(full)
    if len(full) < 2:
        return item
    # The last full group may drain work prepared by the pool.
    middle = full[1:-1]
    item.update(first_events_s=full[0], late_events_s=full[-1],
                interior_events_s=len(middle)/sum(1/r for r in middle) if middle else None,
                after_commits_s=seconds["preview.preparing_evidence"]-committed)
    if restore is not None:
        other = sum(seconds.values())-committed
        item["sensitivity_hours"] = {
            label: [(target/rate + other*factor)/3600 for rate in (max(full), min(full))]
            for label, factor in (("fixed_residual", 1), ("proportional_residual", target/count))}
    return item


def _forecast(cases, target=None, *, target_results=None, samples=None):
    """Keep subset observations separate from production bounds on the real learner."""
    from oeis_learn.migration_capacity import direct_forecast

    if target is None:
        target = _EVENTS
        if target_results is None:
            target_results = _RESULTS
    if target <= 0 or target_results is not None and not 0 < target_results <= target:
        raise ValueError("invalid forecast population")
    result = {}
    for arm in cases["spread"]["arms"]:
        cuts = {}
        for name, case in cases.items():
            graph = case["graph"]
            count, distinct = graph["events"], graph.get("results")
            row = case["arms"][arm]
            sample = (samples or {}).get(name, {})
            positions = case.get("positions", {})
            coverage = dict(events=count, results=distinct, events_per_result=count/distinct if distinct else None,
                            event_fraction=count/target,
                            result_fraction=distinct/target_results if distinct and target_results else None,
                            generations=positions.get("generations"), entries=positions.get("entries"),
                            layouts=positions.get("distinct_layouts"), checked=positions.get("sampled"),
                            rowid_thirds=sample.get("rowid_thirds"), largest_result_group=sample.get("largest_result_group"),
                            missing=graph.get("missing"), classification=row.get("work", {}).get("classification"))
            width = case["settings"]["rows"] * case["settings"]["shard_groups"]
            peaks = row.get("peaks", {})
            conversion = {d: p["conversion"] for d, p in peaks.items() if p.get("conversion") is not None}
            save = {d: p["next_save"] for d, p in peaks.items() if p.get("next_save") is not None}
            discovery = row["first"]["discovery_bytes"]
            cuts[name] = dict(
                coverage=coverage, retained_bytes=_retained(row), discovery_bytes_per_event=discovery/count,
                projected_discovery_if_unchanged_bytes=(discovery*target+count-1)//count,
                conversion_bytes=conversion, next_save_bytes=save,
                through_save_bytes={d: max(conversion[d], save[d]) for d in conversion if d in save},
                **_runtime(row, count, width, target))
        phases = {}
        if all("late_events_s" in cut for cut in cuts.values()):
            phases["publication"] = dict(total=target, completed=0, early=[c["first_events_s"] for c in cuts.values()],
                                         late=[c["late_events_s"] for c in cuts.values()])
        result[arm] = dict(target_events=target, target_results=target_results, cuts=cuts,
                           census_mix=_census_mix(cases, cuts, arm, target, target_results,
                                                  population=(samples or {}).get("spread", {}).get("population")),
                           machine=direct_forecast(phases), fit="unknown",
                           peak_upper_bytes=None, next_save_upper_bytes=None,
                           scope="Conditional rates only. Sampled peaks are lower bounds. Full data mix, "
                           "residual phase scaling and simultaneous device upper bounds are unknown.")
    return result


def _build():
    import pyarrow.parquet
    from scripts import profile_storage

    build = profile_storage.installed_build("cpu")
    if os.getenv("OEIS_CODE_REVISION", build["revision"]) != build["revision"]:
        raise ValueError("installed comparison wheel differs from checkout")
    return dict(build=build, pyarrow=pyarrow.__version__, image=os.environ.get("OEIS_IMAGE_DIGEST"))


def _comparison(output, root, state, catalog, size, held_out, rehearsal=False):
    from fixtures.format6_cut import capture
    from scripts import evidence_pilot, storage_peak

    installed = _build()
    started = time.monotonic()
    if rehearsal:
        from oeis_learn.migration_capacity import Guard
        from scripts import profile_storage, storage_rehearsal
        volume, = Guard({"work": root}).readings().values()
    print(f"Sampling up to {size} spread events and {size} additional occurrences", flush=True)
    cuts = capture(state, catalog, root, size=size, seed=evidence_pilot.SEED, held_out=held_out, rehearsal=rehearsal)
    result = dict(samples=cuts, **installed, capture_seconds=time.monotonic()-started, cases={}, matched=False,
                  scope="Sampled format-6 evidence, test optimizer, warm OS cache possible. No production fit decision.")
    report = output/"storage.json"
    forecast = {}
    if rehearsal:
        population = cuts["spread"]["population"]
        total, distinct = population["events"], population["results"]
        forecast = dict(target=total, target_results=distinct if 0 < distinct <= total else None)
        result["capacity"] = storage_rehearsal.capacity(root, population, volume=volume)
        largest = next(reversed(cuts))
        result["recovery"] = dict(case=largest, completed=False)
    _write(report, result)
    for name, sample in cuts.items():
        count = sample["events"]
        print(f"{name} | authenticating {count} sampled events and preparing the control", flush=True)
        case = result["cases"][name] = dict(arms={}, matched=False)

        def record(design, arm, row):
            source = design["source"]
            case.update(source_bytes=sum(f["allocated"] for f in source["files"]), graph=source["graph"],
                        templates=source["templates"], positions=design["positions"], settings=design["settings"],
                        source_digest=source["source"], oracle=design["oracle"])
            if rehearsal:
                case["control"] = design["control"]
            if row["revision"] != installed["build"]["revision"] or row["work"]["events"] != count:
                raise ValueError("changed installed wheel or work")
            case["arms"][arm] = row
            result["elapsed_seconds"] = time.monotonic()-started
            _write(report, result)
            print(f"{name} {arm} | saved at {result['elapsed_seconds']:.1f}s", flush=True)
            if any(p["proc_gaps"] for p in row["peaks"].values()):
                print(f"{name} {arm} | incomplete /proc access, peak may miss open deleted files", flush=True)

        probe = storage_rehearsal.sample_reads if rehearsal and name == largest else None
        storage_peak.installed_cut(root, name, count, captured=True, reverse=name == "reuse", record=record,
                                   rehearsal=rehearsal, show_progress=rehearsal, read_probe=probe)
        case["summary"] = _summary(case)
        case["matched"] = True
        _write(report, result)
        for arm, item in case["summary"].items():
            print(f"{name} {arm} | {item['discovery_bytes']:,} discovery bytes, "
                  f"{item['installed_after_save']:,} installed after save", flush=True)
    result["growth"] = _growth(result["cases"])
    result["forecast"] = _forecast(result["cases"], samples=cuts, **forecast)
    if rehearsal:
        def save_recovery(row):
            result["recovery"].update(row)
            result["elapsed_seconds"] = time.monotonic()-started
            _write(report, result)

        save_recovery({})
        print(f"{largest} | private interruption, reserve, resume, recovery and rollback", flush=True)
        case = result["cases"][largest]
        folder = root/str(cuts[largest]["events"])
        commits = case["arms"]["parquet"]["migration"]["commits"]
        storage_rehearsal.recover(folder, case["oracle"], case["settings"], commits=len(commits),
                                  record=save_recovery)
        if profile_storage.format6_inventory(folder/"source")["source"] != case["source_digest"]:
            raise ValueError("sample changed during recovery")
    result["matched"] = True
    result["elapsed_seconds"] = time.monotonic()-started
    _write(report, result)
    return result


def compare(output, state, catalog, *, size=256, held_out=False, rehearsal=False):
    """Put every spill, temporary install and restore on the measured device."""
    output = output.resolve()
    state, catalog = state.absolute(), catalog.absolute()
    if any(p.resolve() != p or output.is_relative_to(p) or p.is_relative_to(output) for p in (state, catalog)):
        raise ValueError("expected disjoint, direct source, catalog and output directories")
    output.mkdir(mode=0o700)
    from unittest.mock import patch

    try:
        with tempfile.TemporaryDirectory(dir=output) as folder:
            with patch.dict(os.environ, TMPDIR=folder, SQLITE_TMPDIR=folder), patch.object(tempfile, "tempdir", folder):
                return _comparison(output, Path(folder), state, catalog, size, held_out, rehearsal)
    except Exception as exc:
        # Include the failing catalog dependency and paths. Unrelated exceptions
        # can contain raw source values and stay in the local log.
        error = dict(error=type(exc).__name__, frames=[
            [f.filename, f.name, f.lineno] for f in traceback.extract_tb(exc.__traceback__)])
        if isinstance(exc, ValueError) and str(exc).startswith(
                ("retryable catalog read for ", "invalid sampled b-file path for ")):
            error["reason"] = str(exc)
        _write(output/"error.json", error)
        raise


def _monitor(output, case=None, command=None, env=None, *, migration=None):
    """Show liveness for a local child or a container log piped through the host."""
    started = time.monotonic()
    stage = f"{case} | building fixture" if case else "Opening stopped format-6 comparison"
    if migration:
        stage = f"{migration} | opening stopped format-6 publication"
    labels = (case+" ",) if case else ("Sampling ", "spread ", "reuse ")
    stopped = threading.Event()
    tail = deque(maxlen=12)

    def status(detail=""):
        elapsed = time.monotonic()-started
        free = shutil.disk_usage(output).free/2**30
        print(f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {stage}{detail} | "
              f"elapsed {elapsed:.0f}s, free {free:.1f} GiB", flush=True)

    def heartbeat():
        while not stopped.wait(60):
            if child is None:
                status()
                continue
            try:
                cpu = process(child.pid)[-1]["cpu_s"]
                status(f" | CPU {cpu:.0f}s")
            except OSError:
                status()

    status()
    with ExitStack() as stack:
        child = log = None
        stream = sys.stdin
        if command is not None:
            from scripts.profile_report import process
            log = stack.enter_context((output/"progress.jsonl").open("a"))
            child = stack.enter_context(subprocess.Popen(command, env=env, text=True,
                                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
            stream = child.stdout
        timer = threading.Thread(target=heartbeat)
        timer.start()
        try:
            for line in stream:
                if line.startswith(labels):
                    stage = line.strip()
                    status()
                    row = {}
                else:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        row = None
                    if not isinstance(row, dict) or "phase" not in row:
                        tail.append(line)
                        print(line, end="", flush=True)
                        continue
                    if migration:
                        stage = f"{migration} | {row['phase']}"
                        for unit in ("events", "bytes", "entries"):
                            if type(row.get(unit)) is int:
                                stage += f" {row[unit]:,}"
                                if row.get("total_" + unit):
                                    stage += f"/{row['total_' + unit]:,}"
                                stage += " " + unit
                                if unit + "_per_s" in row:
                                    stage += f", {row[unit + '_per_s']:,} {unit}/s"
                                break
                        if "phase_eta_s" in row:
                            stage += f", ~{row['phase_eta_s']}s left in phase"
                        if "last_committed_ordinal" in row:
                            stage += f" | committed {row['last_committed_ordinal']:,}"
                        status()
                    elif type(row.get("events")) is int:
                        detail = f" | {row['phase']} {row['events']:,}"
                        if row.get("total_events"):
                            detail += f"/{row['total_events']:,}"
                        if "events_per_s" in row:
                            detail += f", {row['events_per_s']} events/s"
                        if "phase_eta_s" in row:
                            detail += f", ~{row['phase_eta_s']}s left in phase"
                        status(detail)
                if log is not None:
                    print(json.dumps(dict(case=case, stage=stage, seconds=time.monotonic()-started,
                                          progress=row)), file=log, flush=True)
            if child is not None and child.wait():
                raise RuntimeError(f"{stage} exited {child.returncode}\n{''.join(tail)}")
        finally:
            stopped.set()
            timer.join()


def long_positions(output, counts):
    """Use the same fresh sources, independent checks and reducer as the local CPU command."""
    from scripts import storage_peak

    cases = [f"long-{n}" for n in counts]
    if not cases or len(set(cases)) != len(cases) or any(c not in storage_peak.LONG for c in cases):
        raise ValueError(f"choose distinct event cuts from {storage_peak.LONG_CUTS}")
    output.mkdir(mode=0o700)
    started = time.monotonic()
    try:
        result = dict(**_build(), events=counts, matched=False, case_seconds={}, free_bytes=shutil.disk_usage(output).free,
                      scope="Synthetic format-6 CPU comparison, sampled peaks, no workstation fit decision.")
        _write(output/"storage.json", result)
        print(f"CPU comparison | {counts} events | {result['free_bytes']/2**30:.1f} GiB free", flush=True)
        if 401000 in counts:
            print("Plan for about 30 GiB free including control scratch, indexing and reserve.", flush=True)
        cuts = output/"cuts"

        def run(case, command, env):
            # Check the short baseline before spending hours on the larger cut.
            before = time.monotonic()
            _monitor(output, case, command, env)
            elapsed = time.monotonic()-before
            summary = storage_peak.summarize(cuts, [*result["case_seconds"], case])
            raw = json.loads((cuts/f"{case}.json").read_text())
            for arm, row in summary["cases"][case].items():
                if raw["arms"][arm]["revision"] != result["build"]["revision"]:
                    raise ValueError("changed installed wheel")
                print(f"{case} {arm} | {row['d10']:,} discovery bytes ({row['raw']:.2%} of format 6), "
                      f"{row['after_save']:,} bytes installed after save", flush=True)
                if any(peak["proc_gaps"] for peak in row["peaks"].values()):
                    print(f"{case} {arm} | limited /proc access, peak may miss open deleted files", flush=True)
            result["case_seconds"][case] = elapsed
            result.update(summary=summary, elapsed_seconds=time.monotonic()-started)
            _write(output/"storage.json", result)

        storage_peak.run_cases(cuts, cases, monitor=run)
        result.update(matched=True, elapsed_seconds=time.monotonic()-started)
        _write(output/"storage.json", result)
        return result
    except Exception as exc:
        _write(output/"error.json", dict(error=type(exc).__name__, traceback=traceback.format_exc()))
        raise


def pack(output, storage_exit, trace_exit=None):
    """Explicit allowlist. No sampled database, catalog, checkpoint, private log or scratch files."""
    names = ["comparison/storage.json", "comparison/error.json"]
    if trace_exit is None:
        names.append("comparison/progress.jsonl")
        for path in sorted((output/"comparison/cuts").glob("long-*.json")):
            if re.fullmatch(r"long-[0-9]+(?:-inputs|-sqlite|-parquet)?\.json", path.name):
                names.append(f"comparison/cuts/{path.name}")
    else:
        names.extend(["trial/design.json", "trial/raw.jsonl", "trial/summary.json", "trial/attempt.json"])
    status = dict(storage_exit=storage_exit, trace_exit=trace_exit)
    with zipfile.ZipFile(output/"review.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("status.json", json.dumps(status))
        for name in names:
            path = output/name
            if path.is_file() and path.resolve() == path.absolute():
                archive.write(path, name)
    trace = "trace skipped" if trace_exit is None else f"trace exit {trace_exit}"
    print(f"Review {output/'review.zip'} | storage exit {storage_exit}, {trace}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compare", nargs=2, type=Path, metavar=("STOPPED_FORMAT6", "CATALOG"))
    sampling = parser.add_mutually_exclusive_group()
    sampling.add_argument("--held-out", action="store_true",
                          help="Sample up to 1,024 fresh results, excluding prior calibration results and templates")
    sampling.add_argument("--rehearse", action="store_true",
                          help="Compare larger private samples excluding both controls, then exercise recovery")
    mode.add_argument("--long-positions", type=int, nargs="+", metavar="EVENTS")
    mode.add_argument("--display", action="store_true", help="Show container progress from standard input")
    mode.add_argument("--migration-display", choices=("preflight", "prepare-if-ready", "prepare", "apply"))
    mode.add_argument("--pack", nargs="+", type=int, metavar="EXIT", help="storage exit and optional trace exit")
    args = parser.parse_args()
    if (args.held_out or args.rehearse) and not args.compare:
        parser.error("sampling options require --compare")
    if args.display or args.migration_display:
        _monitor(args.output, migration=args.migration_display)
        return
    if args.pack:
        if len(args.pack) > 2:
            parser.error("expected storage exit and optional trace exit")
        pack(args.output, *args.pack)
        return
    if args.long_positions:
        long_positions(args.output, args.long_positions)
        return
    compare(args.output, *args.compare, size=16_384 if args.rehearse else 1024 if args.held_out else 256,
            held_out=args.held_out, rehearsal=args.rehearse)


if __name__ == "__main__":
    main()
