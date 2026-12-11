"""Local commands for a discovery run."""

import argparse
import time

from . import (
    DEFAULT_CHECK_WORKERS, DEFAULT_FAST_WORKERS, DEFAULT_PROPOSAL_BATCH_SIZE, DEFAULT_SOLVER_WORKERS,
    DEFAULT_SOLVER_FIT_SECONDS, DISCOVERY_POLICIES, INDEPENDENT_DRAW_RATES,
    TRAINING_BATCH_SIZES, TRAINING_DRAW_SIZE, validate_solver_fit_seconds,
)


def positive_integer(value):
    result = int(value)
    if result < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return result


def solver_seconds(value):
    try:
        return validate_solver_fit_seconds(float(value))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected positive finite seconds") from exc


def main(argv=None):
    started = time.monotonic()
    parser = argparse.ArgumentParser(prog="oeis-learn", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "status", "replay", "requalify", "clean-state"):
        command = commands.add_parser(name)
        command.add_argument("--state", required=True)
        if name in ("run", "replay", "requalify", "clean-state"):
            command.add_argument("--catalog", required=True)
        if name == "clean-state":
            command.add_argument("--destination", required=True)
            command.add_argument("--history", required=True)
            command.add_argument("--original-state")
            command.add_argument("--generation", type=positive_integer)
            mode = command.add_mutually_exclusive_group()
            mode.add_argument("--dry-run", action="store_true")
            mode.add_argument("--verify-only", action="store_true")
        if name == "requalify":
            mode = command.add_mutually_exclusive_group(required=True)
            mode.add_argument("--destination")
            mode.add_argument("--report-only", action="store_true")
            command.add_argument("--entry")
            command.add_argument("--generation", type=positive_integer)
            command.add_argument("--rebuild-workers", type=positive_integer, default=1, metavar="N",
                                 help="concurrent CPU evaluators (default: %(default)s)")
            command.add_argument("--rules", help="comma-separated rewrite rules; an empty selection preserves the original")
        if name == "run":
            command.add_argument("--cross-target-matching", action="store_true", help="check other entries matching a program’s visible outputs")
            command.add_argument("--archive-transfer", action="store_true", help="use verified donor programs in a share of edit slots")
            command.add_argument("--device", choices=("cpu", "hip"), required=True)
            command.add_argument("--solver-fit-seconds", type=solver_seconds, default=DEFAULT_SOLVER_FIT_SECONDS,
                                 help="deadline for each started solver fit (default: %(default)s seconds)")
            command.add_argument("--trial-generation", type=positive_integer,
                                 help="start or resume a proposal measurement anchored at this generation")
            command.add_argument("--random-proposal-policy", choices=("observe", "redraw"),
                                 help="independent draw policy (default: observe for a new run)")
            command.add_argument("--discovery-policy", choices=DISCOVERY_POLICIES, default="baseline")
            command.add_argument("--log-progress", action="store_true",
                                 help="also keep every JSONL report in a new file under STATE/progress/")
            command.add_argument("--assessment-dir", help="fresh directory for one short diagnostic capture")
            command.add_argument(
                "--run-seconds", type=positive_integer, metavar="SECONDS",
                help="save and exit after this many seconds of this invocation (default: run continuously)",
            )
            command.add_argument(
                "--proposal-batch-size", type=positive_integer, default=DEFAULT_PROPOSAL_BATCH_SIZE, metavar="N",
                help="maximum number of programs sampled together by the model (default: %(default)s)",
            )
            command.add_argument(
                "--training-batch-size", type=int, choices=TRAINING_BATCH_SIZES, default=TRAINING_DRAW_SIZE,
                help="maximum verified examples per optimizer step, grouped from draws of up to eight (default: %(default)s)",
            )
            command.add_argument(
                "--independent-draw-rate", type=float, choices=INDEPENDENT_DRAW_RATES, default=1.0,
                help="probability of an independent grammar draw per usable prompt visit (default: %(default)s)",
            )
            command.add_argument(
                "--fast-workers", type=positive_integer, default=DEFAULT_FAST_WORKERS, metavar="N",
                help="number of CPU processes for fast constant fitting (default: %(default)s)",
            )
            command.add_argument(
                "--solver-workers", type=int, default=DEFAULT_SOLVER_WORKERS, metavar="N",
                help="number of CPU processes for full constant fitting, at least 1 (default: %(default)s)",
            )
            command.add_argument(
                "--check-workers", type=positive_integer, default=DEFAULT_CHECK_WORKERS, metavar="N",
                help="number of CPU processes sharing visible scoring and admission checks (default: %(default)s)",
            )
        if name == "replay":
            command.add_argument("--generation", type=positive_integer)
        if name in ("status", "replay"):
            command.add_argument("--entry", required=name == "replay")
    args = parser.parse_args(argv)
    from .run import dispatch_command

    return dispatch_command(args, started=started)
