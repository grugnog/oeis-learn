"""Inspect existing training logs and latency pilots on the host. Prints aggregates only."""

import argparse
import json
import math
from pathlib import Path
import runpy
from statistics import mean, median

from scripts.compare_storage import MIN_TAIL_SAMPLES, _quantile, summarize_pilot
from scripts.profile_storage import LIVE_VARIANTS
from scripts.profile_workload import verification_period

# Load the same stdlib-only counter checks as the progress monitor without
# importing the installed learner, Torch or the native extension.
benchmark_window = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                       "src/oeis_learn/discovery_windows.py"))["benchmark_window"]


def live_stats(rows):
    """Pool equal work through all five saves. Keep each round's residual time."""
    n = len(LIVE_VARIANTS)
    if not rows or len(rows) % n:
        raise ValueError("incomplete live rounds")
    reference = rows[0]
    work = reference["training"]
    if (any(type(work[k]) is not int or work[k] <= 0 for k in ("steps", "fresh", "attempts"))
            or not all(work[k] for k in ("chain", "learner", "rng"))):
        raise ValueError("missing live work or receipts")
    arms = {v: [] for v in LIVE_VARIANTS}
    for i, r in enumerate(rows):
        iteration, slot = divmod(i, n)
        v = LIVE_VARIANTS[slot if iteration % 2 == 0 else -1-slot]
        if ("excluded" in r or r["variant"] != v or r["iteration"] != iteration
                or r["settings"] != dict(reference["settings"], variant=v)
                or any(r[k] != reference[k] for k in ("revision", "device", "training"))):
            raise ValueError("unmatched live comparison")
        saves, phases = r["save_ns"], r["checkpoint_phases"]
        if (len(saves) != 5 or len(phases) != 5 or any(type(x) is not int or x <= 0 for x in saves)
                or any(type(r[k]) not in (int, float) or not math.isfinite(r[k]) or r[k] <= 0
                       for k in ("wall", "cpu", "restore", "peak_bytes", "image_bytes", "recovery_bytes"))):
            raise ValueError("invalid counters or durations")
        for elapsed, costs in zip(saves, phases):
            if (any(len(pair) != 2 or any(type(x) is not int or x < 0 for x in pair) for pair in costs.values())
                    or sum(w for w, _ in costs.values()) != elapsed):
                raise ValueError("inconsistent checkpoint phases")
        outside = round(r["wall"] * 1e9) - sum(saves)
        # Original diagnostics only have the aggregate residual.
        measured = r.get("outside_save_ns", {"unattributed": outside})
        if (any(type(x) is not int or x < 0 for x in measured.values()) or sum(measured.values()) != outside):
            raise ValueError("inconsistent training clock")
        if "space" in r:
            space = r["space"]
            sizes = list(space["allocated"].values())
            if space["tables"] is not None:
                sizes.extend(n for table in space["tables"].values() for n in table.values())
            if any(type(n) is not int or not 0 <= n < 2**63 for n in sizes):
                raise ValueError("invalid storage bytes")
        arms[v].append(r)
    result = {}
    for v, arm in arms.items():
        seconds = mean(r["wall"] for r in arm)
        keys = {k for r in arm for phase in r["checkpoint_phases"] for k in phase}
        result[v] = dict(
            steps_h=work["steps"]*3600/seconds, checks_h=work["fresh"]*3600/seconds,
            save_ms=mean(sum(r["save_ns"]) for r in arm)/1e6,
            outside_ms=[(round(r["wall"]*1e9)-sum(r["save_ns"]))/1e6 for r in arm],
            phases_ms={k: mean(sum(p.get(k, (0, 0))[0] for p in r["checkpoint_phases"]) for r in arm)/1e6
                       for k in keys},
            **{k: mean(r[k] for r in arm) for k in ("image_bytes", "recovery_bytes", "peak_bytes", "restore", "cpu")})
        if all("outside_save_ns" in r for r in arm):
            result[v]["outside_phases_ms"] = {
                k: mean(r["outside_save_ns"].get(k, 0) for r in arm)/1e6
                for k in ("worker_poll", "handle_results", "training_draw", "forward_loss", "backward",
                          "optimizer", "other")}
        if all("space" in r for r in arm):
            result[v]["allocated_kib"] = {
                k: mean(r["space"]["allocated"].get(k, 0) for r in arm)/1024
                for k in ("live", "journal", "cache", "images", "learners", "models", "ranges", "manifests")}
            if all(r["space"]["tables"] is not None for r in arm):
                result[v]["tables_kib"] = {
                    k: mean(sum(r["space"]["tables"].get(k, {}).values()) for r in arm)/1024
                    for k in ("proposals_seen", "fitted_proposals", "origin_summary", "fitted_evaluations",
                              "recipient_verdicts", "recipient_sources", "learning_steps", "learning_supports",
                              "learning_boundary_v1")}
    return result


def show_live(stats):
    print("Five saves per run, diagnostic only. Rates include saves. Times in ms and sizes in KiB.")
    print("Variant             Steps/h  Fresh/h    Saves   Restore    Image  Recovery   Outside saves by round")
    for name, r in stats.items():
        other = " / ".join(f"{x:.1f}" for x in r["outside_ms"])
        print(f"{name:18} {r['steps_h']:8.0f} {r['checks_h']:8.0f} {r['save_ms']:8.1f} {r['restore']*1e3:9.1f}"
              f" {r['image_bytes']/1024:8.1f} {r['recovery_bytes']/1024:9.1f}   {other}")
    for field, title in (("phases_ms", "Checkpoint phases per run (ms)"),
                         ("outside_phases_ms", "Selected phases outside saves (ms)"),
                         ("allocated_kib", "Selected files after shutdown (allocated KiB)"),
                         ("tables_kib", "Tables with indexes within the newest image (KiB)")):
        if not all(field in r for r in stats.values()):
            continue
        print(title)
        print(" "*22, *(f"{name:>17}" for name in stats))
        keys = ("sqlite_backup", "archive_ranges", "verify_ranges", "verify_prior", "verify_fallback",
                "verify_new", "compact_weights", "rotate") if field == "phases_ms" else stats["original"][field]
        for key in keys:
            if all(key in r[field] for r in stats.values()):
                print(f"{key:22}", *(f"{r[field][key]:17.1f}" for r in stats.values()))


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
    inputs.add_argument("--live", type=Path, help="live.jsonl or directory from the five-save trial")
    parser.add_argument("--progress", type=Path, help="progress JSONL file or directory (newest file)")
    args = parser.parse_args()
    if not (args.progress or args.pilot or args.latest_pilot or args.live):
        parser.error("select --progress, --pilot, --latest-pilot or --live")
    # Handle inputs independently. Avoid echoing private paths, log lines or field values.
    errors = (OSError, KeyError, ValueError, TypeError, AttributeError, OverflowError, IndexError, ZeroDivisionError)
    shown = False
    if args.live:
        try:
            path = args.live
            if path.is_dir():
                path = path / "trial/live.jsonl" if (path / "trial").is_dir() else path / "live.jsonl"
            with path.open() as f:
                show_live(live_stats([json.loads(line) for line in f]))
            shown = True
        except errors:
            print("Live comparison unavailable (check file, clocks, matched work and complete rounds)")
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
