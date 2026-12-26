"""Inspect existing training logs and latency pilots on the host. Prints aggregates only."""

import argparse
import json
import math
from pathlib import Path
import runpy
from statistics import median

from scripts.compare_storage import MIN_TAIL_SAMPLES, _quantile, summarize_pilot
from scripts.profile_workload import verification_period

# Load the same stdlib-only counter checks as the progress monitor without
# importing the installed learner, Torch or the native extension.
benchmark_window = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                       "src/oeis_learn/discovery_windows.py"))["benchmark_window"]


def pilot_stats(rows):
    """Separate chronological position from A/B labels without changing the estimator."""
    report = summarize_pilot(rows)
    if (len(rows) < 2*MIN_TAIL_SAMPLES
            or any("ratio" not in report.get(k, {}) for k in ("cpu", "wall", "save", "restore"))):
        raise ValueError("incomplete or unmatched latency pilot")
    for row in rows:
        times = [row[k] for k in ("wall", "routine", "final", "restore")]
        if (any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in times)
                or row["routine"] + row["final"] > row["wall"]):
            raise ValueError("invalid pilot clocks")
    wall = sum(r["wall"] for r in rows)
    result = dict(runs=len(rows), routine_pct=100*sum(r["routine"] for r in rows)/wall,
                  shutdown_pct=100*sum(r["final"] for r in rows)/wall)
    for metric, key in (("save", "routine"), ("restore", "restore")):
        cutoffs = report[metric]["reference"], report[metric]["observed"]
        positions = []
        for pos in range(2):
            values = [r[key]*1000 for r in rows if r["position"] == pos]
            positions.append((median(values), _quantile(values, .95)))
        counts, medians, peaks = [], [], []
        for pair in range(6):
            groups = [[r for r in rows if r["pair"] == pair and r["position"] == pos] for pos in range(2)]
            counts.append(tuple(sum(r[key] >= cutoffs[r["arm"]] for r in group) for group in groups))
            medians.append(tuple(median(r[key]*1000 for r in group) for group in groups))
            peaks.append(tuple(max(group, key=lambda r: r[key])["block"] + 1 for group in groups))
        result[metric] = dict(arms=tuple(c*1000 for c in cutoffs), positions=positions,
                              counts=counts, medians=medians, peaks=peaks)
    return result


def _sample(row):
    clock = row["discovery_clock"]
    active, stalls = clock["active_seconds"], clock["save_stalls"]
    verdicts = row.get("verification", {}).get("new_verdicts")
    steps, generation = row["training_metrics"]["optimizer_steps"], row["save_generation"]
    if (any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in (active, stalls))
            or any(type(v) is not int or v < 0 for v in (steps, generation))
            or verdicts is not None and (type(verdicts) is not int or verdicts < 0)):
        raise ValueError("invalid progress clock or counter")
    return active, stalls, steps, generation, verdicts


def _interval(start, end):
    seconds, stalls, steps, saves = (y-x for x, y in zip(start[:4], end[:4]))
    if seconds <= 0 or not 0 <= stalls <= seconds or min(steps, saves) < 0:
        raise ValueError("invalid active interval")
    checks = (end[4] - start[4])*3600/seconds if None not in (end[4], start[4]) else None
    return dict(seconds=seconds, stall_pct=100*stalls/seconds, stalls=stalls, saves=saves,
                stall_per_save=stalls/saves if saves else None,
                steps_h_ex_stalls=steps*3600/(seconds-stalls) if seconds > stalls else None,
                steps_h=steps*3600/seconds, verdicts_h=checks)


def progress_stats(rows):
    """Use the longest uninterrupted live period. Retain only small counter tuples."""
    current, longest = [], []
    previous = None
    segments = 0
    for row in rows:
        # Run.report emits these fields only on live reports. The last saved
        # summary may duplicate an hourly checkpoint or include an exit save.
        if "queued_by_stage" not in row and "worker_occupancy" not in row:
            previous = None
            continue
        sample = _sample(row)
        if previous is not None:
            try:
                benchmark_window(previous, row)
                verification_period(previous, row)
                _interval(current[-1], sample)
                if (row.get("worker_occupancy", {}).get("session_start_ns") !=
                        previous.get("worker_occupancy", {}).get("session_start_ns")
                        or (current[-1][4] is None) != (sample[4] is None)):
                    previous = None
            except ValueError:
                previous = None
        if previous is None:
            current = []
            segments += 1
        current.append(sample)
        previous = row
        if not longest or current[-1][0]-current[0][0] > longest[-1][0]-longest[0][0]:
            longest = current
    if len(longest) < 2:
        raise ValueError("no compatible active window")
    # No interpolation or credit for work completed before the late window.
    first, end = longest[0], longest[-1]
    cut = first[0] + 2*(end[0]-first[0])/3
    late = next((s for s in longest[:-1] if s[0] >= cut), None)
    return dict(segments=segments, reports=len(longest), whole=_interval(first, end),
                earlier=_interval(first, late) if late else None,
                late=_interval(late, end) if late else None)


def show_progress(report):
    def display(part, key):
        value = (part or {}).get(key)
        if value is None:
            return "n/a"
        return str(value) if key == "saves" else f"{value:.3f}"

    print(f"Training over {report['reports']} live reports")
    if report["segments"] > 1:
        print(f"Longest of {report['segments']} separate periods")
    print(f"{'':17}{'Whole':>10}{'Earlier':>10}{'Late':>10}")
    for key, label in (("seconds", "Active s"), ("steps_h", "Optimizer steps/h"),
                       ("verdicts_h", "Fresh verdicts/h"), ("saves", "Saves"),
                       ("stalls", "Save stalls s"), ("stall_pct", "Save stalls %"),
                       ("stall_per_save", "Stall s/save"), ("steps_h_ex_stalls", "Steps/h ex stalls")):
        print(f"{label:17} " + " ".join(f"{display(report[part], key):>9}" for part in ("whole", "earlier", "late")))


def show_pilot(report):
    print(f"CPU pilot, {report['runs']} replays")
    print(f"Routine save {report['routine_pct']:.2f}% of wall")
    print(f"Final stop   {report['shutdown_pct']:.2f}% of wall")
    for metric in ("save", "restore"):
        data = report[metric]
        a, b = data["arms"]
        print(f"{metric.title()} A/B p95 (ms) {a:.2f}/{b:.2f}")
        print("Position (ms)    median       p95")
        for label, (middle, tail) in zip(("First", "Second"), data["positions"]):
            print(f"{label:14}{middle:9.2f}{tail:10.2f}")
        print("Pair    medians ms   >=p95   peak index")
        for i, (times, counts, peaks) in enumerate(zip(data["medians"], data["counts"], data["peaks"])):
            order = "BA" if i % 2 else "AB"
            print(f"{i+1} {order} {times[0]:6.1f}/{times[1]:5.1f}   {counts[0]:2}/{counts[1]:2}"
                  f"     {peaks[0]:2}/{peaks[1]:2}")


def newest(paths):
    return max((p for p in paths if p.is_file()), key=lambda p: p.stat().st_mtime_ns)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--pilot", type=Path, help="directory printed by the Podman launcher")
    inputs.add_argument("--latest-pilot", action="store_true", help="most recently summarized pilot in HOME")
    parser.add_argument("--progress", type=Path, help="progress JSONL file or directory (newest file)")
    args = parser.parse_args()
    if not (args.progress or args.pilot or args.latest_pilot):
        parser.error("select --progress, --pilot, or --latest-pilot")
    # Handle inputs independently. Avoid echoing private paths, log lines or field values.
    errors = (OSError, KeyError, ValueError, TypeError, AttributeError, OverflowError)
    shown = False
    if args.progress:
        try:
            path = args.progress
            if path.is_dir():
                path = newest(path.glob("*.jsonl"))
            with path.open() as f:
                show_progress(progress_stats(json.loads(line) for line in f))
            shown = True
        except errors:
            print("Training unavailable (check log and live counters)")
    if args.pilot or args.latest_pilot:
        try:
            root = args.pilot or newest(Path.home().glob("oeis-storage-pilot.*/summary.json")).parent
            with (root / "paced/raw.jsonl").open() as f:
                show_pilot(pilot_stats([json.loads(line) for line in f]))
            shown = True
        except errors:
            print("Pilot unavailable (check path and matched replays)")
    return 0 if shown else 1


if __name__ == "__main__":
    raise SystemExit(main())
