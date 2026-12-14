#!/usr/bin/env python3
"""Run bounded CPU studies on external evidence without modifying the trainer."""
import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from assessment import study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=["inventory", "windows"])
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--evidence", type=Path)
    inputs.add_argument("--state", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=4052)
    parser.add_argument("--from-generation", type=int, default=34)
    parser.add_argument("--generation", type=int, default=52)
    args = parser.parse_args()
    started = time.monotonic()
    try:
        if args.state and args.study != "windows":
            parser.error("--state applies to windows only")
        out = study.output_root(args.output, [args.evidence or args.state])
        evidence = study.inventory(args.evidence) if args.evidence else None
        result = dict(study=args.study, version=1, seed=args.seed, evidence=evidence,
                      command=sys.argv, code=subprocess.check_output(
                          ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
        if args.state:
            result.update(study.state_windows(args.state, args.from_generation, args.generation))
        elif args.study == "windows":
            result.update(study.historical_windows(args.evidence, evidence["publication"],
                                                   args.from_generation, args.generation))
        else:
            result.update(decision="open" if evidence["missing"] else "keep",
                          reason="Missing subsets are unavailable for dependent studies."
                          if evidence["missing"] else "Verified against pinned receipts.")
        result["wall_seconds"] = time.monotonic() - started
        (out / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        print(out / "result.json")
    except (OSError, sqlite3.Error, KeyError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
