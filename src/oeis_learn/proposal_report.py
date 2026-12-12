"""Compare observation and redraw arms from a common saved checkpoint."""

import argparse
import json
import math
import sqlite3
import sys
from contextlib import closing



def compare(observe, redraw):
    reasons = []
    arms = {"observe": observe, "redraw": redraw}
    for policy, arm in arms.items():
        if arm["policy"] != policy:
            reasons.append(f"{policy} argument contains policy {arm['policy']}")
    if not observe["start"] or observe["start"] != redraw["start"]:
        reasons.append("starting checkpoint differs or is missing")

    def settings(arm):
        return {key: value for key, value in arm["settings"].items() if key != "random_proposal_policy"}

    if settings(observe) != settings(redraw):
        reasons.append("trial settings differ")
    if any(observe[k] != redraw[k] for k in ("version", "size_budget", "max_redraws")):
        reasons.append("proposal policy version or size budget differs")
    times = [arm["active_seconds"] for arm in arms.values()]
    if not all(math.isfinite(t) and t > 0 for t in times) or abs(times[0] - times[1]) > max(
        1, min(times) * 0.05
    ):
        reasons.append("actual active time differs or is missing")
    for policy, arm in arms.items():
        starts = arm.get("started_fits", {})
        completed = arm["completed_fits"]
        aborted = arm.get("aborted_fits", {})
        for stage in ("fast", "solver"):
            stopped = sum(n for cause, n in aborted.items() if cause.startswith(stage + "."))
            if starts.get(stage) != completed.get(stage, 0) + stopped:
                reasons.append(f"{policy} {stage} fitting workload has unreconciled starts")
        if arm.get("cutoff_fits"):
            reasons.append(f"{policy} fitting workload crossed the active time boundary")
        requested = arm["settings"].get("requested_seconds")
        if requested and arm["active_seconds"] < requested:
            reasons.append(f"{policy} did not complete its active time budget")
    if (
        observe["completed_fits"] != redraw["completed_fits"]
        or any(type(arm.get("native_fit_calls")) is not int or not {"aborted_fits", "started_fits"} <= arm.keys()
               for arm in arms.values())
        or observe.get("started_fits") != redraw.get("started_fits")
        or observe.get("aborted_fits") != redraw.get("aborted_fits")
        or observe.get("native_fit_calls") != redraw.get("native_fit_calls")
        or not sum(observe["completed_fits"].values())
    ):
        reasons.append("actual fitting workload differs or is empty")
    for policy, arm in arms.copy().items():
        hours = arm["active_seconds"] / 3600
        fits = sum(arm["completed_fits"].values())
        arms[policy] = dict(
            arm,
            entries_per_active_hour={
                band: count / hours for band, count in arm["newly_verified_by_band"].items()
            }
            if hours > 0
            else {},
            canonical_submissions_per_fit=arm["distinct_canonical_submissions"] / fits if fits else None,
        )
    return dict(comparable=not reasons, reasons=reasons, arms=arms)


def read_arm(path, start_generation):
    from .state import latest, open_reader, publication

    with closing(open_reader(path)) as db:
        db.execute("BEGIN")
        row = latest(db)
        if row is None:
            raise ValueError(f"no completed trial at {path}")
        arm = json.loads(row[1]).get("random_proposals")
        if arm is None:
            raise ValueError(f"no random proposal measurements at {path}")
        recorded_start = arm.get("start")
        baseline = {}
        if recorded_start:
            try:
                start, baseline, _ = publication(db, recorded_start["generation"])
            except ValueError:
                start = None
            if start != recorded_start or recorded_start["generation"] != start_generation:
                # Keep reporting the arm's workload when it began at another checkpoint.
                arm = dict(arm, start=None)
        _, after, _ = publication(db, row[0])
        summary = json.loads(row[1])
        return dict(
            arm,
            final_checkpoint=after,
            model_steps=after["model_version"] - baseline.get("model_version", 0),
            training_examples=summary.get("training_metrics", {}).get("examples", 0)
            - baseline.get("training_metrics", {}).get("examples", 0),
            positive_examples=summary["verified_structures"],
            eligible_entries=summary["sequences_solved"],
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observe")
    parser.add_argument("redraw")
    parser.add_argument("--start-generation", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        print(
            json.dumps(
                compare(
                    read_arm(args.observe, args.start_generation),
                    read_arm(args.redraw, args.start_generation),
                ),
                sort_keys=True,
            )
        )
    except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
