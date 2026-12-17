"""Local commands for a discovery run."""

import argparse
import time

from . import (
    DEFAULT_CHECK_WORKERS, DEFAULT_FAST_WORKERS, DEFAULT_PROPOSAL_BATCH_SIZE, DEFAULT_SOLVER_WORKERS,
    DEFAULT_SOLVER_FIT_SECONDS,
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
        if name in ("requalify", "clean-state"):
            command.add_argument("--rules", help="comma-separated rewrite rules; an empty selection preserves the original")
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
            command.add_argument("--details-file", help="new JSONL file for report-only records")
            command.add_argument("--watch-entry", action="append", help="include counts for this OEIS ID (repeatable)")
            command.add_argument("--entry")
            pin = command.add_mutually_exclusive_group()
            pin.add_argument("--generation", type=positive_integer)
            pin.add_argument("--advance-to", type=positive_integer)
            command.add_argument("--sample", type=positive_integer)
            command.add_argument("--seed", type=int)
            command.add_argument("--history-root", action="append", default=[])
            command.add_argument("--clean", action="store_true")
            command.add_argument("--withdraw-rule", action="append", default=[], metavar="NAME",
                                 help="requalify originals and disable this rule on restart (repeatable)")
            command.add_argument("--history")
            command.add_argument("--exhaustive", action="store_true",
                                 help="evaluate new and repaired originals without the tested cache")
            command.add_argument("--rebuild-workers", type=positive_integer, default=1, metavar="N",
                                 help="concurrent CPU evaluators (default: %(default)s)")
        if name == "run":
            command.add_argument("--cross-target-matching", action="store_true", help="check other entries matching a program’s visible outputs")
            command.add_argument("--archive-transfer", action="store_true", help="use verified donor programs in a share of edit slots")
            command.add_argument("--device", choices=("cpu", "hip"), required=True)
            command.add_argument("--solver-fit-seconds", type=solver_seconds, default=DEFAULT_SOLVER_FIT_SECONDS,
                                 help="deadline for each started solver fit (default: %(default)s seconds)")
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
            command.add_argument("--auto-workers", action=argparse.BooleanOptionalAction,
                                 help="size the pools at startup (default unless a count is given)")
            command.add_argument(
                "--fast-workers", type=positive_integer, metavar="N",
                help=f"number of CPU processes for fast constant fitting (fixed default: {DEFAULT_FAST_WORKERS})",
            )
            command.add_argument(
                "--solver-workers", type=positive_integer, metavar="N",
                help=f"number of CPU processes for full constant fitting, at least 1 (fixed default: {DEFAULT_SOLVER_WORKERS})",
            )
            command.add_argument(
                "--check-workers", type=positive_integer, metavar="N",
                help=f"number of CPU processes sharing visible scoring and admission checks (fixed default: {DEFAULT_CHECK_WORKERS})",
            )
        if name == "replay":
            command.add_argument("--generation", type=positive_integer)
        if name in ("status", "replay"):
            command.add_argument("--entry", required=name == "replay")
    from . import listing, qualification

    export = commands.add_parser("export-rewrite-failures", help="export distinct published simplifier failures")
    export.add_argument("--state", required=True)
    export.add_argument("--since-generation", type=int, required=True, metavar="N",
                        help="include saves strictly after N, or 0 for all completed saves")
    export.add_argument("--history-root", action="append", default=[], help="additional history root (repeatable)")
    export.add_argument("--output", required=True, help="new ZIP path or - for binary stdout")
    replay = commands.add_parser("replay-rewrite-failures", help="reproduce archived first differences on CPU")
    replay.add_argument("--input", required=True, help="trusted ZIP from export-rewrite-failures")
    reports = commands.add_parser("list", help="browse solutions from a completed save")
    kinds = reports.add_subparsers(dest="kind", required=True)
    for kind in ("sequences", "programs"):
        report = kinds.add_parser(kind)
        report.add_argument("--state", required=True, help="clean state directory")
        report.add_argument("--generation", type=positive_integer, help="completed save (default: latest)")
        report.add_argument("--category", choices=listing.CATEGORIES, default="qualified")
        report.add_argument("--tier", choices=qualification.BANDS, action="append", default=[],
                            help="include qualified programs in this tier (repeatable)")
        report.add_argument("--catalog", help="pinned catalog for keyword and score queries")
        report.add_argument("--include-keyword", action="append", default=[], help="require each keyword")
        report.add_argument("--exclude-keyword", action="append", default=[], help="exclude any keyword")
        report.add_argument("--min-savings", type=float, help="minimum magnitude proxy minus program bits")
        report.add_argument("--min-ratio", type=float, help="minimum magnitude proxy per program bit")
        report.add_argument("--rank", choices=("savings", "ratio"), help="rank by descending score")
        report.add_argument("--entry", action="append", default=[], metavar="A000000", help="OEIS ID (repeatable)")
        report.add_argument("--ids-file", metavar="FILE", help="one OEIS ID per line, or - for standard input")
        report.add_argument("--limit", type=positive_integer, help="maximum number of output rows")
        formats = ("table", "jsonl", "ids") if kind == "sequences" else ("table", "jsonl")
        report.add_argument("--format", choices=formats, default="table")
    build = commands.add_parser("build-catalog", help="fetch and verify a pinned OEIS Git/LFS catalog")
    build.add_argument("--config", required=True, help="oeis-corpus/v1 JSON configuration")
    args = parser.parse_args(argv)
    if args.command == "run":
        manual = any(n is not None for n in (args.fast_workers, args.solver_workers, args.check_workers))
        if args.auto_workers is None:
            args.auto_workers = not manual
        if args.auto_workers and manual:
            parser.error("--auto-workers cannot be combined with fixed worker counts")
        if not args.auto_workers:
            args.fast_workers = args.fast_workers or DEFAULT_FAST_WORKERS
            args.solver_workers = args.solver_workers or DEFAULT_SOLVER_WORKERS
            args.check_workers = args.check_workers or DEFAULT_CHECK_WORKERS
    if args.command == "requalify":
        if args.destination and args.details_file:
            parser.error("--details-file requires --report-only")
        if args.destination and (args.sample or args.entry):
            parser.error("--sample and --entry require --report-only")
        if (args.seed is None) != (args.sample is None):
            parser.error("supply --sample and --seed together")
        if args.clean != bool(args.history) or (args.clean and not args.destination):
            parser.error("--clean requires --destination and --history together")
        if args.advance_to and not args.destination:
            parser.error("--advance-to requires an existing --destination")
    if args.command == "build-catalog":
        import json
        from pathlib import Path
        from .catalog_build import prepare
        from .catalog_files import read
        report = prepare(Path.cwd(), read(args.config))
        print(json.dumps(report))
        return 0 if report["status"] == "COMPLETE" else 2
    if args.command == "list":
        return listing.run_listing(args)
    if args.command in ("export-rewrite-failures", "replay-rewrite-failures"):
        from .rewrite_failures import run_command
        return run_command(args)
    from .run import dispatch_command

    return dispatch_command(args, started=started)
