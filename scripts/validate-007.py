#!/usr/bin/env python3
"""Collect or review a frozen discovery comparison without changing the installation."""

import argparse
import json
import os
import shlex
import signal
import sys
from pathlib import Path
from zipfile import BadZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assessment import trial_review  # noqa: E402
from assessment import trial_workstation as trials


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="mode", required=True)
    for mode in ("cpu", "screen", "qualify", "review"):
        sub = commands.add_parser(mode)
        sub.add_argument("--output", type=Path, required=True)
        if mode == "review":
            sub.add_argument("archive", type=Path)
        if mode in ("screen", "qualify"):
            sub.add_argument("--state", type=Path, default=Path(os.getenv("OEIS_RUN") or "~/oeis-state"))
            sub.add_argument("--catalog", type=Path)
    args = p.parse_args(argv)
    out = args.output.expanduser().absolute()
    plan = None
    try:
        if args.mode == "review":
            summary = trial_review.review(args.archive, out)
            print(f"Review in {out} | keep reference")
            return 0 if summary["complete"] else 1
        plan = trials.schedule(args.mode)
        count = trials.arm_count(plan, allocation=False)
        maximum = trials.arm_count(plan, allocation=True)
        extra = f", {maximum} if allocation triggers" if maximum > count else ""
        print(
            f"{args.mode} | {count} scheduled runs including panels{extra}"
            f" | manual stop with Ctrl-C, then repeat the same command to resume | {out}",
            flush=True,
        )
        print(json.dumps(plan, sort_keys=True), flush=True)
        if args.mode == "cpu":
            complete = trials.rehearse(out, plan)
        else:
            from assessment.trial_hip import screen

            complete = screen(args.state.expanduser().absolute(), args.catalog, out, plan)
        if complete:
            print(f"Collected {out / 'review.zip'} | keep reference")
            return 0
        code = 1
    except (ValueError, KeyError, TypeError, FileExistsError, FileNotFoundError, BadZipFile) as exc:
        p.error(str(exc))
    except KeyboardInterrupt:
        code = 130
    except Exception as exc:
        print(exc, file=sys.stderr)
        code = 1
    last, fresh = trials.resume_state(out, plan) if plan else ("none", False)
    command = shlex.join(["python3", sys.argv[0], *(sys.argv[1:] if argv is None else argv)])
    step = "fresh output required" if fresh else f"resume with {command}"
    print(f"Incomplete | last valid {last} | inspect {out} | {step}", file=sys.stderr)
    return code


if __name__ == "__main__":

    def stop(*args):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    sys.exit(main())
