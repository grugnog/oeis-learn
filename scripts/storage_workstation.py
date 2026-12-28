"""Installed-layout comparisons on private inputs. The packer needs only host Python."""

import argparse
from collections import deque
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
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


def _forecast(cases, target=29_970_545):
    """Keep subset observations separate from production bounds on the real learner."""
    from oeis_learn.migration_capacity import direct_forecast

    result = {}
    for arm in cases["spread"]["arms"]:
        cuts, early, late = {}, [], []
        for name, case in cases.items():
            count = case["graph"]["events"]
            row = case["arms"][arm]
            timing = row["migration"]
            commits = timing["commits"]
            if sum(c["events"] for c in commits) != count:
                raise ValueError("missing migration commits")
            width = case["settings"]["rows"] * case["settings"]["shard_groups"]
            full = [c["events"]/c["seconds"] for c in commits if c["events"] == width and c["seconds"] > 0]
            item = cuts[name] = dict(
                discovery_bytes_per_event=row["first"]["discovery_bytes"]/count,
                projected_discovery_if_unchanged_bytes=(row["first"]["discovery_bytes"]*target+count-1)//count,
                conversion_bytes={d: p["conversion"] for d, p in row["peaks"].items()},
                next_save_bytes={d: p["next_save"] for d, p in row["peaks"].items()},
                full_commits=len(full))
            if len(full) < 2:
                continue
            # A final partial group has different fixed costs. Charge it in
            # measured wall time but never treat it as a mature full group.
            early.append(full[0])
            late.append(full[-1])
            # A pool can drain already-prepared work in the last group.
            # Report the intervening throughput and charge teardown too.
            middle = full[1:-1]
            item.update(first_events_s=full[0], late_events_s=full[-1],
                        interior_events_s=len(middle)/sum(1/r for r in middle) if middle else None,
                        after_commits_s=timing["preview"]["preparing_evidence"]-sum(c["seconds"] for c in commits))
            other = (sum(timing["preview"].values()) + sum(timing["install"].values())
                     - sum(c["seconds"] for c in commits))
            # Sensitivity to all residual work, including index builds,
            # verification, sealing, installation and fresh-process restore.
            # Neither assumption bounds nonlinear work or full-volume space.
            item["sensitivity_hours"] = {
                label: [(target/rate + other*factor)/3600 for rate in (max(full), min(full))]
                for label, factor in (("fixed_residual", 1), ("proportional_residual", target/count))}
        phases = {}
        if len(late) == len(cases):
            phases["publication"] = dict(total=target, completed=0, early=early, late=late)
        result[arm] = dict(target_events=target, cuts=cuts, machine=direct_forecast(phases),
                           peak_upper_bytes=None, scope="Conditional rates only. Sampled peaks are lower bounds. "
                           "Full data mix, residual phase scaling and simultaneous device upper bounds are unknown.")
    return result


def _build():
    import pyarrow.parquet
    from scripts import profile_storage

    build = profile_storage.installed_build("cpu")
    if os.getenv("OEIS_CODE_REVISION", build["revision"]) != build["revision"]:
        raise ValueError("installed comparison wheel differs from checkout")
    return dict(build=build, pyarrow=pyarrow.__version__, image=os.environ.get("OEIS_IMAGE_DIGEST"))


def _comparison(output, root, state, catalog, size, held_out):
    from fixtures.format6_cut import capture
    from scripts import evidence_pilot, storage_peak

    installed = _build()
    started = time.monotonic()
    print(f"Sampling up to {size} spread events and {size} additional occurrences", flush=True)
    cuts = capture(state, catalog, root, size=size, seed=evidence_pilot.SEED, held_out=held_out)
    result = dict(samples=cuts, **installed, capture_seconds=time.monotonic()-started, cases={}, matched=False,
                  scope="Sampled format-6 evidence, test optimizer, warm OS cache possible. No production fit decision.")
    report = output/"storage.json"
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
            if row["revision"] != installed["build"]["revision"] or row["work"]["events"] != count:
                raise ValueError("changed installed wheel or work")
            case["arms"][arm] = row
            result["elapsed_seconds"] = time.monotonic()-started
            _write(report, result)
            print(f"{name} {arm} | saved at {result['elapsed_seconds']:.1f}s", flush=True)
            if any(p["proc_gaps"] for p in row["peaks"].values()):
                print(f"{name} {arm} | incomplete /proc access, peak may miss open deleted files", flush=True)

        storage_peak.installed_cut(root, name, count, captured=True, reverse=name == "reuse", record=record)
        case["summary"] = _summary(case)
        case["matched"] = True
        _write(report, result)
        for arm, item in case["summary"].items():
            print(f"{name} {arm} | {item['discovery_bytes']:,} discovery bytes, "
                  f"{item['installed_after_save']:,} installed after save", flush=True)
    result["growth"] = _growth(result["cases"])
    result["forecast"] = _forecast(result["cases"])
    result["matched"] = True
    result["elapsed_seconds"] = time.monotonic()-started
    _write(report, result)
    return result


def compare(output, state, catalog, *, size=256, held_out=False):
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
                return _comparison(output, Path(folder), state, catalog, size, held_out)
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


def _monitor(output, case, command, env):
    """Keep the sampler independent and show liveness even during long reads without counters."""
    from scripts.profile_report import process

    started = time.monotonic()
    stage = f"{case} | building fixture"
    stopped = threading.Event()
    tail = deque(maxlen=12)

    def status(detail=""):
        elapsed = time.monotonic()-started
        free = shutil.disk_usage(output).free/2**30
        print(f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {stage}{detail} | "
              f"elapsed {elapsed:.0f}s, free {free:.1f} GiB", flush=True)

    def heartbeat():
        while not stopped.wait(60):
            try:
                cpu = process(child.pid)[-1]["cpu_s"]
                status(f" | CPU {cpu:.0f}s")
            except OSError:
                status()

    status()
    with (output/"progress.jsonl").open("a") as log, subprocess.Popen(
            command, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        timer = threading.Thread(target=heartbeat)
        timer.start()
        try:
            for line in child.stdout:
                if line.startswith(case+" "):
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
                    if "events" in row:
                        detail = f" | {row['phase']} {row['events']:,}"
                        if row.get("total_events"):
                            detail += f"/{row['total_events']:,}"
                        if "events_per_s" in row:
                            detail += f", {row['events_per_s']} events/s"
                        if "phase_eta_s" in row:
                            detail += f", ~{row['phase_eta_s']}s left in phase"
                        status(detail)
                print(json.dumps(dict(case=case, stage=stage, seconds=time.monotonic()-started,
                                      progress=row)), file=log, flush=True)
            if child.wait():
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
    parser.add_argument("--held-out", action="store_true",
                        help="Sample up to 1,024 fresh results, excluding prior calibration results and templates")
    mode.add_argument("--long-positions", type=int, nargs="+", metavar="EVENTS")
    mode.add_argument("--pack", nargs="+", type=int, metavar="EXIT", help="storage exit and optional trace exit")
    args = parser.parse_args()
    if args.held_out and not args.compare:
        parser.error("--held-out requires --compare")
    if args.pack:
        if len(args.pack) > 2:
            parser.error("expected storage exit and optional trace exit")
        pack(args.output, *args.pack)
        return
    if args.long_positions:
        long_positions(args.output, args.long_positions)
        return
    compare(args.output, *args.compare, size=1024 if args.held_out else 256, held_out=args.held_out)


if __name__ == "__main__":
    main()
