"""Local commands for a discovery run."""

import argparse
import time

from .writer_variants import VARIANTS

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


def sample_hours(value):
    if not value.isascii() or not value.isdecimal():
        raise argparse.ArgumentTypeError("expected nonnegative whole hours")
    return int(value)


def solver_seconds(value):
    try:
        return validate_solver_fit_seconds(float(value))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected positive finite seconds") from exc


def main(argv=None):
    from .evidence_parquet import BackendUnavailable
    try:
        return _dispatch(argv)
    except BackendUnavailable as error:
        import json
        import sys
        print(json.dumps(dict(error="storage_backend_unavailable", message=str(error))), file=sys.stderr)
        return 2


def _dispatch(argv):
    started = time.monotonic()
    parser = argparse.ArgumentParser(prog="oeis-learn", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "status", "replay"):
        command = commands.add_parser(name)
        command.add_argument("--state", required=True)
        if name in ("run", "replay"):
            command.add_argument("--catalog", required=True)
        if name == "status":
            command.description = ("Read the last completed save. New summaries include verification, "
                                   "worker capacity and next actions for blocked work.")
        if name == "run":
            command.description = ("Submit new fits directly by default. Pending comparisons keep their "
                                   "recorded policy. Inspect progress with scripts/monitor-progress.py.")
            command.add_argument("--maintenance", choices=("off", "follow"),
                                 help="new runs default to off, resume keeps the saved policy")
            command.add_argument("--retry-verification", action="store_true",
                                 help="retry opening suspensions once after repairing sources or storage")
            command.add_argument("--extra-fuel-tiers", type=int, choices=range(4), default=0,
                                 help="retry opening suspensions once with N additional fourfold fuel tiers")
            command.add_argument("--drain", action="store_true",
                                 help="settle outstanding work without submitting new pages, save and exit")
            command.add_argument("--review-workers", type=positive_integer)
            command.add_argument("--review-bytes", type=positive_integer)
            command.add_argument("--archive-transfer", action="store_true", default=None,
                                 help="enable verified donor edits on a new run, preserved on resume")
            checks = command.add_mutually_exclusive_group()
            checks.add_argument("--guard-rewrites", action="store_true",
                                help="compare visible executions and run full comparisons on matches")
            checks.add_argument("--compare-rewrites", action="store_true",
                                help="also compare full origin files on visible misses")
            command.add_argument("--device", choices=("cpu", "hip"), required=True)
            command.add_argument("--writer-backend", choices=("reference", "device"), default="reference",
                                 help="select the reference writer or request the HIP writer")
            command.add_argument("--writer-variant", choices=VARIANTS,
                                 help="device writer (default compiled). The Rust graph keeps the native grammar.")
            command.add_argument("--solver-fit-seconds", type=solver_seconds, default=DEFAULT_SOLVER_FIT_SECONDS,
                                 help="deadline for each started solver fit (default: %(default)s seconds)")
            command.add_argument("--attempt-sample-hours", type=sample_hours, default=24, metavar="H",
                                 help="keep optional local no-assignment examples for H hours (24, 0 disables)")
            command.add_argument("--log-progress", action="store_true",
                                 help="also keep every JSONL report in a new file under STATE/progress/")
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
                                 help="size pools at startup with up to 16 solvers and 16 checkers. "
                                      "Any explicit worker count fixes all pool sizes")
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

    related = commands.add_parser("related", help="rank donor programs in one saved publication")
    related.add_argument("--state", required=True)
    related.add_argument("--generation", required=True, type=positive_integer)
    related.add_argument("--catalog", required=True)
    query = related.add_mutually_exclusive_group(required=True)
    query.add_argument("--entry", metavar="A000000")
    query.add_argument("--program", metavar="FILE", help="legal structure or JSON with structure and optional assignment")
    related.add_argument("--target", metavar="A000000", help="visible prompt for a program query")
    related.add_argument("--mode", choices=("structure", "encoder", "writer", "combined"), default="combined")
    related.add_argument("--group", choices=("entry", "program"), default="entry")
    related.add_argument("--limit", type=positive_integer, default=20)
    related.add_argument("--format", choices=("text", "json"), default="text")
    score = commands.add_parser("score-model", help="verify and score generation weights on CPU")
    score.add_argument("--state", required=True)
    score.add_argument("--generation", required=True, type=positive_integer)
    export = commands.add_parser("export-rewrite-failures", help="export published simplifier failures and recoveries")
    export.add_argument("--state", required=True)
    export.add_argument("--since-generation", type=int, required=True, metavar="N",
                        help="include saves strictly after N, or 0 for all completed saves")
    export.add_argument("--output", required=True, help="new ZIP path or - for binary stdout")
    replay = commands.add_parser("replay-rewrite-failures", help="reproduce archived first differences on CPU")
    replay.add_argument("--input", required=True, help="trusted ZIP from export-rewrite-failures")
    migrate = commands.add_parser("migrate", help="preview or activate a stopped publication")
    migrate.add_argument("--state", required=True)
    migrate.add_argument("--catalog", required=True)
    migrate.add_argument("--previous-catalog", help="pin the prior catalog for a changed revision (repeat for apply). Same revision uses --catalog")
    migrate.add_argument("--destination", required=True)
    migrate.add_argument("--stage", metavar="PATH",
                         help="seal a reusable preview in a fresh directory, or reuse it with --apply")
    migrate.add_argument("--resume", action="store_true",
                         help="continue a partial preview or verify a sealed one and finish scratch cleanup")
    migrate.add_argument("--workers", type=positive_integer, metavar="N",
                         help="proof workers for staged preparation (default one)")
    migrate.add_argument("--progress", action=argparse.BooleanOptionalAction, default=True,
                         help="emit migration phases and progress to stderr (default on)")
    migrate.add_argument("--template-count", choices=["estimated"],
                         help="explicitly stage estimated future template reporting, repeat on apply")
    migrate.add_argument("--archive-transfer", action=argparse.BooleanOptionalAction,
                         help="explicitly change donor availability for the new epoch")
    mode = migrate.add_mutually_exclusive_group(required=True)
    migrate.add_argument("--reserve-bytes", type=positive_integer, default=0,
                         help="minimum additional free bytes to protect on each device")
    mode.add_argument("--estimate", action="store_true", help="assess stopped storage without staging or approval")
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--apply", metavar="DIGEST")
    history = commands.add_parser("history", help="authenticate retained epochs and locate their original readers")
    history.add_argument("--state", required=True)
    cleanup = commands.add_parser("cleanup", help="inspect or reclaim unreferenced recovery files")
    cleanup.add_argument("--state", required=True)
    cleanup.add_argument("--apply", action="store_true", help="remove proven unreferenced files")
    repack = commands.add_parser("repack", help="repack a stopped installed epoch into a new directory")
    repack.add_argument("--state", required=True)
    repack.add_argument("--destination", required=True)
    repack.add_argument("--page-size", type=positive_integer)
    reports = commands.add_parser("list", help="browse solutions from a completed save")
    kinds = reports.add_subparsers(dest="kind", required=True)
    for kind in ("sequences", "programs"):
        report = kinds.add_parser(kind)
        report.add_argument("--state", required=True, help="state directory")
        report.add_argument("--generation", type=positive_integer, help="completed save (default: latest)")
        report.add_argument("--category", choices=listing.CATEGORIES, default="qualified")
        report.add_argument("--tier", choices=qualification.CURRENT_BANDS,
                            action="append", default=[],
                            help="include qualified programs in this tier (repeatable)")
        report.add_argument("--catalog", help="pinned catalog for keyword filters")
        report.add_argument("--include-keyword", action="append", default=[], help="require each keyword")
        report.add_argument("--exclude-keyword", action="append", default=[], help="exclude any keyword")
        report.add_argument("--entry", action="append", default=[], metavar="A000000", help="OEIS ID (repeatable)")
        report.add_argument("--ids-file", metavar="FILE", help="one OEIS ID per line, or - for standard input")
        report.add_argument("--limit", type=positive_integer, help="maximum number of output rows")
        formats = ("table", "jsonl", "ids") if kind == "sequences" else ("table", "jsonl")
        report.add_argument("--format", choices=formats, default="table")
    benchmark = commands.add_parser("benchmark", help="compare throughput between two saved generations")
    benchmark.add_argument("--state", required=True)
    benchmark.add_argument("--start", type=positive_integer, required=True)
    benchmark.add_argument("--end", type=positive_integer, required=True)
    build = commands.add_parser("build-catalog", help="fetch and verify a pinned OEIS Git/LFS catalog")
    build.add_argument("--config", required=True, help="oeis-corpus/v1 JSON configuration")
    from . import review
    review.register(commands, positive_integer)
    convert = commands.add_parser("consolidate", help="inspect or prepare a private same-catalog recovery copy")
    convert.add_argument("--state", required=True)
    convert.add_argument("--catalog", required=True)
    choice = convert.add_mutually_exclusive_group(required=True)
    choice.add_argument("--inspect", action="store_true")
    choice.add_argument("--destination", metavar="NEW")
    convert.add_argument("--expect", metavar="DIGEST")
    args = parser.parse_args(argv)
    if args.command == "consolidate":
        from . import consolidate
        if bool(args.destination) != bool(args.expect):
            parser.error("use --destination and --expect together")
        return consolidate.command(args)
    if args.command == "history":
        import json
        from .migration_source import history
        print(json.dumps(history(args.state), sort_keys=True))
        return 0
    if args.command in ("cleanup", "repack"):
        import json
        from pathlib import Path
        from . import archive_reader, repack, state
        from .migration_io import locked_directory

        root = Path(args.state).resolve()
        try:
            if args.command == "repack":
                result = repack.repack(root, Path(args.destination), page_size=args.page_size)
            else:
                with archive_reader.stopped(root), locked_directory(root):
                    result = state.RecoveryPoints(root).cleanup_report(apply=args.apply)
        except (BlockingIOError, ValueError) as error:
            if not isinstance(error, BlockingIOError) and not isinstance(error.__cause__, BlockingIOError):
                raise
            print(json.dumps(dict(status="deferred", reasons=["publisher or reader is busy"])))
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0
    if args.command == "review":
        return review.dispatch(args)
    if args.command == "run":
        from pathlib import Path
        if args.maintenance is None and not (Path(args.state) / "recovery").is_dir():
            args.maintenance = "off"
        manual = any(n is not None for n in (args.fast_workers, args.solver_workers, args.check_workers))
        if args.auto_workers is None:
            args.auto_workers = not manual
        if args.auto_workers and manual:
            parser.error("--auto-workers cannot be combined with fixed worker counts")
        if not args.auto_workers:
            args.fast_workers = args.fast_workers or DEFAULT_FAST_WORKERS
            args.solver_workers = args.solver_workers or DEFAULT_SOLVER_WORKERS
            args.check_workers = args.check_workers or DEFAULT_CHECK_WORKERS
    if args.command == "build-catalog":
        import json
        from pathlib import Path
        from .catalog_build import prepare
        from .catalog_files import read
        report = prepare(Path.cwd(), read(args.config))
        print(json.dumps(report))
        return 0 if report["status"] == "COMPLETE" else 2
    if args.command == "related":
        if args.entry and args.target:
            parser.error("--target requires --program")
        return listing.run_related(args)
    if args.command == "migrate":
        from . import migration
        return migration.command(args)
    if args.command == "list":
        return listing.run_listing(args)
    if args.command in ("export-rewrite-failures", "replay-rewrite-failures"):
        from .rewrite_failures import run_command
        return run_command(args)
    from .run import dispatch_command

    return dispatch_command(args, started=started)
