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
    parser.add_argument("study", choices=["inventory", "windows", "replay", "round", "rates", "recipients", "workers", "ranking", "encoder"])
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--evidence", type=Path)
    inputs.add_argument("--state", type=Path)
    parser.add_argument("--panel", type=Path)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--guest", type=Path)
    parser.add_argument("--baseline-model", type=Path, help="earlier CPU weights at --from-generation (encoder)")
    parser.add_argument("--isolate", action="store_true",
                        help="probe each enabled rule alone and omitted after historical replay")
    parser.add_argument("--rules", help="comma-separated rewrite probe after historical replay")
    parser.add_argument("--structural", action="store_true",
                        help="round only, use Phase 12 weighted token acceptance")
    parser.add_argument("--families", help="comma-separated structural trial switches")
    parser.add_argument("--draw-budget", type=int, help="structural draws per split (default 4096)")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=4052)
    parser.add_argument("--from-generation", type=int, default=34)
    parser.add_argument("--generation", type=int, default=52)
    parser.add_argument("--run-seconds", type=int, help="per-arm worker budget, default 60 seconds")
    args = parser.parse_args()
    started = time.monotonic()
    try:
        if args.structural and args.study != "round":
            parser.error("--structural requires round")
        if not args.structural and (args.families is not None or args.draw_budget is not None):
            parser.error("--families and --draw-budget require --structural")
        if args.draw_budget is not None and args.draw_budget <= 0:
            parser.error("--draw-budget must be positive")
        if args.baseline_model and args.study != "encoder":
            parser.error("--baseline-model applies to encoder only")
        if args.study == "encoder" and (not args.guest or args.panel and not args.catalog):
            parser.error("encoder requires --guest, and --catalog with a custom --panel")
        if args.study == "workers":
            if (any((args.state, args.evidence, args.guest, args.catalog, args.panel))
                    or args.run_seconds is not None and args.run_seconds <= 0):
                parser.error("workers creates its own fixture and needs a positive arm budget")
        elif args.run_seconds is not None:
            parser.error("--run-seconds applies to workers only")
        if not args.evidence and not args.state and args.study not in ("recipients", "workers"):
            parser.error("supply --evidence or --state")
        if args.state and args.study != "windows":
            parser.error("--state applies to windows only")
        if args.study == "replay" and not args.guest:
            parser.error("replay requires --guest")
        if args.study == "recipients" and (not args.panel or not args.catalog or bool(args.guest) != bool(args.evidence)):
            parser.error("recipients requires --panel and --catalog. For G52 include both --evidence and --guest")
        if args.study in ("round", "rates") and not (args.guest and args.catalog and args.panel):
            parser.error("study requires --guest --panel --catalog")
        if (args.study not in ("replay", "round", "rates", "recipients", "encoder") and args.guest
                or args.study not in ("replay", "round", "rates") and (args.rules is not None or args.isolate)):
            parser.error("incompatible guest or rewrite options for this study")
        sources = (args.evidence, args.state, args.guest, args.catalog, args.panel, args.baseline_model)
        out = study.output_root(args.output, [p for p in sources if p])
        models = {}
        if args.study == "encoder":
            evidence = study.inventory(args.evidence, models=models)
        else:
            evidence = study.inventory(args.evidence) if args.evidence else None
        result = dict(study=args.study, version=1, seed=args.seed, evidence=evidence,
                      command=sys.argv, code=subprocess.check_output(
                          ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
        if args.state:
            result.update(study.state_windows(args.state, args.from_generation, args.generation))
        elif args.study == "encoder":
            from assessment import encoder_study
            result.update(encoder_study.run(args, out, evidence, models))
        elif args.study == "ranking":
            from assessment import ranking_study
            result.update(ranking_study.run(args.evidence, args.catalog,
                                            evidence["publication"]["catalog_revision"], args.seed, args.panel))
        elif args.study == "workers":
            from assessment import recipient_study
            result.update(recipient_study.cpu_workers(out, args.run_seconds or 60, args.seed))
        elif args.study == "recipients":
            from assessment import recipient_study, rewrite_study
            from oeis_learn import _native
            reader = _native.CatalogReader(str(args.catalog))
            revision = evidence["publication"]["catalog_revision"] if evidence else reader.revision
            guest = rewrite_study.guest_bytes(args.guest) if evidence else _native.guest_bytes()
            result.update(recipient_study.recipients(reader, revision, args.panel, guest, out, args.catalog))
        elif args.study in ("round", "rates"):
            from assessment import rewrite_study
            from oeis_learn import _native
            reader = _native.CatalogReader(str(args.catalog))
            guest = rewrite_study.guest_bytes(args.guest)
            panel = rewrite_study.load_panel(args.evidence, args.panel, reader,
                                             evidence["publication"]["catalog_revision"])
            result.update(panel=study.panel(args.panel), origins=[c["id"] for c in panel],
                          guest_sha256=study.GUEST)
            rules = args.rules.split(",") if args.rules else ([] if args.rules == "" else None)
            if args.study == "rates":
                from assessment import comparison_rates
                result.update(comparison_rates.trials(reader, panel, guest, rules, args.evidence))
            elif args.structural:
                result.update(rewrite_study.structural_rounds(
                    reader, panel, guest, args.seed, rules,
                    candidates=args.families.split(",") if args.families is not None else None,
                    budget=args.draw_budget or 4096))
            else:
                result.update(rewrite_study.rounds(reader, panel, guest, args.seed, rules))
        elif args.study == "replay":
            from assessment import rewrite_study
            rules = args.rules.split(",") if args.rules is not None else None
            result.update(rewrite_study.replay(args.evidence, args.guest, out, rules, isolation=args.isolate))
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
