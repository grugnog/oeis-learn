#!/usr/bin/env python3
"""Diagnose the completed Spec 007 screen or review its compact follow-up ZIP."""

import argparse
import json
import os
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assessment.focus import host, report  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screen", type=Path, default=Path("~/oeis-007-screen-v2"))
    parser.add_argument("--output", type=Path, default=Path("~/oeis-007-focus"))
    parser.add_argument("--state", type=Path, default=Path(os.getenv("OEIS_RUN") or "~/oeis-state"))
    parser.add_argument("--catalog", type=Path)
    parser.add_argument(
        "--review", type=Path, metavar="ZIP", help="offline only, print recomputed JSON"
    )
    args = parser.parse_args()
    output = args.output.expanduser().absolute()
    try:
        if args.review:
            result = report.read(args.review.expanduser())
            print(json.dumps(result, indent=2))
        else:
            print(
                f"{len(report.blocks())} blocks | one KB image, one tested-cache copy | "
                "Ctrl-C to stop, repeat unchanged to resume",
                flush=True,
            )
            print("Order | " + ", ".join(report.blocks()), flush=True)
            result = host.run(
                args.state.expanduser().absolute(),
                args.catalog.expanduser().absolute() if args.catalog else None,
                args.screen.expanduser().absolute(),
                output,
            )
            print(
                f"Diagnostic {'clean' if result['clean'] else 'with issues'} | "
                f"keep reference | {output / 'review.zip'}"
            )
        return 0 if result["complete"] else 1
    except KeyboardInterrupt:
        print(f"Interrupted | {output} | repeat the same command to resume", file=sys.stderr)
        return 130
    except (ValueError, TypeError, KeyError, FileNotFoundError) as exc:
        parser.error(str(exc))
    except Exception as exc:
        print(f"Stopped | {exc} | inspect {output}", file=sys.stderr)
        return 1


if __name__ == "__main__":

    def stop(*args):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    sys.exit(main())
