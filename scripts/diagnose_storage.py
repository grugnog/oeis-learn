"""Inspect existing training logs on the host. Prints aggregates only."""

import argparse
import json
import math
from pathlib import Path
import runpy
from scripts.profile_workload import verification_period

# Load the same stdlib-only counter checks as the progress monitor without
# importing the installed learner, Torch or the native extension.
benchmark_window = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                       "src/oeis_learn/discovery_windows.py"))["benchmark_window"]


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


def newest(paths):
    return max((p for p in paths if p.is_file()), key=lambda p: p.stat().st_mtime_ns)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--progress", type=Path, required=True, help="progress JSONL file or directory (newest file)")
    args = parser.parse_args()
    errors = (OSError, KeyError, ValueError, TypeError, AttributeError, OverflowError, IndexError, ZeroDivisionError)
    try:
        path = args.progress
        if path.is_dir():
            path = newest(path.glob("*.jsonl"))
        with path.open() as f:
            show_progress(progress_stats(json.loads(line) for line in f))
    except errors:
        print("Training unavailable (check log and live counters)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
