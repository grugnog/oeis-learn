#!/usr/bin/env python3
"""Compare discovery throughput on HIP or replay database fits on CPU."""

import argparse
import json
import os
import signal
import sys
from pathlib import Path
from zipfile import BadZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assessment.short import host, report  # noqa: E402


def absolute(path):
    return Path(path).expanduser().absolute()


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    for mode, name in (
        ("latency", "latency"),
        ("confirm", "confirm"),
        ("matched", "matched"),
        ("finalist", "finalist"),
        ("combined", "combined"),
        ("solver", "solver"),
    ):
        sub = commands.add_parser(
            mode,
            help={
                "latency": "short equal-work check, reuse and shared execution contrasts",
                "confirm": "one sustained comparison with routine saves and private restarts",
                "matched": "three sustained reference pairs with routine saves and private restarts",
                "finalist": "Rust pooled Z3, automatic versus fixed workers and private restarts",
                "combined": "HIP worker and pooling combinations with audit coverage",
                "solver": "CPU replay of archived visible successes",
            }[mode],
        )
        sub.add_argument(
            "--state",
            type=absolute,
            default=os.environ.get("OEIS_RUN") or "~/oeis-state",
        )
        sub.add_argument("--output", type=absolute, default=f"~/oeis-007-{name}")
        if mode != "solver":
            sub.add_argument("--catalog", type=absolute)
            if mode == "confirm":
                sub.add_argument(
                    "--reference",
                    type=absolute,
                    metavar="MATCHED_DIRECTORY",
                    help="verify and reuse the first historical reference on the same stopped inputs",
                )
            if mode in ("matched", "latency", "confirm"):
                continue
            sub.add_argument(
                "--pages",
                type=int,
                default=12000,
                help="measured page releases per arm, plus 10%% warm-up",
            )
        else:
            sub.add_argument(
                "--templates",
                type=int,
                default=2048,
                help="published entry/template pairs sampled before removing zero-slot programs",
            )
            sub.add_argument(
                "--requests",
                type=absolute,
                metavar="CASES.JSON",
                help="also replay a separate incoming prefix from this publication",
            )
    review = commands.add_parser("review", help="recompute the comparisons offline")
    review.add_argument("archive", type=absolute)
    review.add_argument(
        "--json", action="store_true", help="include per-arm counts, tails, and timings"
    )
    args = parser.parse_args(argv)
    if min(getattr(args, "templates", 1), getattr(args, "pages", 1)) <= 0:
        parser.error("work counts must be positive")
    return args


def _fraction(n, total):
    return f"{n}/{total} ({n / total:.2%})" if total else "n/a (0 cases)"


def _qualification(data):
    print(f"Matched independent qualification | {data['status']} | {data['n']} assignments")
    for name, arm in data["arms"].items():
        n = arm["eligible"]
        print(
            f"  {name} | qualified per assignment {_fraction(n, data['n'])} | "
            f"per full visible fit {_fraction(n, arm['full'])} | "
            f"{arm['unresolved']} unresolved | {arm['outcomes'].get('timeout', 0)} timeouts"
        )
    for key, label in (
        ("paired", "All assignments"),
        ("reference_calls", "Confirmed reference Z3 calls"),
        ("changed_bindings", "Different constants on full fits"),
    ):
        counts = data[key]
        total = sum(counts.values())
        ref = counts["both"] + counts["reference_only"]
        first = counts["both"] + counts["candidate_only"]
        delta = f"{100 * (first - ref) / total:+.2f} pp" if total else "n/a"
        print(
            f"  {label} | Z3 {_fraction(ref, total)} | cvc5-first {_fraction(first, total)} | "
            f"change {delta} | both qualified {counts['both']} | "
            f"Z3 only {counts['reference_only']} | cvc5-first only {counts['candidate_only']} | "
            f"neither {counts['neither']}"
        )


def _latency(m):
    from assessment.short.latency import rates

    costs = rates(m)

    def display(name, scale):
        v = costs[name]
        return "unknown" if v is None else f"{v / scale:.2f}"

    print(
        f"  Sampler {display('sample_ns_per_token', 1e3)} µs/token | "
        f"owner CPU {display('sample_cpu_ns_per_token', 1e3)} µs/token | "
        f"{display('sample_ns_per_step', 1e3)} µs/step"
    )
    print(
        f"  SQLite write {display('write_ns_per_publication', 1e6)} ms/publication | "
        f"shared execution hits {m['tested'].get('shared.hits', 0)}"
    )
    for key in ("comparison", "qualification"):
        hits = m["tested"].get(key + ".window_hits", 0)
        misses = m["tested"].get(key + ".window_misses", 0)
        if hits or misses:
            print(f"  {key} window hits {_fraction(hits, hits + misses)}")
    for stage, delay in m["coverage"]["delay"].items():
        n, queued, assigned = delay["tail"]
        waits = m["coverage"]["wait_ns"][stage]
        missing = m["coverage"]["unknown_waits"][stage] + delay["unknown"]
        print(
            f"  {stage} waits {waits[0]} | missing splits {missing} | "
            + (f"p95 {waits[2] / 1e6:.2f} ms" if waits[0] else "p95 unknown")
        )
        if n:
            print(
                f"  At or above p95 | {n} observations | mean queued {queued / n / 1e6:.2f} ms | "
                f"assigned to start {assigned / n / 1e6:.2f} ms"
            )
    print(
        f"  Cross-target draws {m['value']['cross_admit']['draws']} | "
        f"worker failures by cause {m['causes']}"
    )


def describe(result):
    print("Exploratory comparison | training defaults unchanged")
    if result["plan"]["mode"] == "solver":
        for row in result["rows"]:
            data = row["metrics"]
            print(row["name"], data["population"])
            if "solver_cpu" in data:
                cpu = data["solver_cpu"]
                print(
                    f"Logical CPU | {cpu}"
                    if cpu is not None
                    else "CPU unpinned | check timing noise"
                )
            if data["result"] is None:
                print("No parameterized cases | inconclusive")
                continue
            first = data["result"]["first_pass"]
            print(
                f"First-pass wins | fast only {first['fast_only']} | Rust specialist only "
                f"{first['bounded_only']} | both {first['shared']} | neither {first['neither']}"
            )
            z3_first = first["z3_wins"]
            print(
                f"Z3 wins recovered before fallback | Rust alone "
                f"{z3_first['bounded']}/{z3_first['n']} | fast then Rust "
                f"{z3_first['supplemented']}/{z3_first['n']}"
            )
            times = first.get("shared_time_ns")
            if times and times["fast"] and times["fast"]["mean"]:
                print(
                    "First-pass time ratio on shared fits (Rust / fast) | "
                    f"{times['bounded']['mean'] / times['fast']['mean']:.3f}"
                )
            print(
                "strategy | verified | retained reference wins | retained Z3 wins | "
                "Z3 shared service time ratio | service ms/verified | general engine calls | safety"
            )
            for name, m in data["result"]["arms"].items():
                common, z3 = m["reference_wins"], m["z3_wins"]
                ratio = z3["shared_service_ns"]["ratio"]
                cost = m["service_ns_per_solve"]
                print(
                    f"{name} | {m['verified']}/{m['n']} | {common['matched']}/{common['n']} | "
                    f"{z3['matched']}/{z3['n']} | "
                    + (f"{ratio:.3f}" if ratio is not None else "n/a")
                    + (" | n/a" if cost is None else f" | {cost / 1e6:.3f}")
                    + f" | {m['engine_calls']}"
                    + (" | ok" if m["safe"] else " | inspect failures")
                )
            print("A time ratio under 1 means faster on mutual Z3-dependent wins.")
    else:
        for row in result["rows"]:
            if row["name"] == "qualification":
                _qualification(row["metrics"]["result"])
            if row["name"].startswith("app-"):
                m = row["metrics"]
                seconds = m.get("active_s", m["ns"] / 1e9)
                print(
                    f"{row['name']} | {m['proposals'] / seconds:.1f} submissions/s | "
                    f"{m['pages'] / seconds:.1f} pages/s | {m['worker_failures']} failures"
                )
                if "historical" in row:
                    print("  Historical reference from verified prior study")
                if "coordinates" in m:
                    _latency(m)
                if "startup" in m:
                    sizing = m["startup"]["scaling"]
                    reason = sizing["reason"] if sizing else "fixed"
                    print(
                        f"  {m['split']} ({reason}) | {m['warmup']} startup pages | "
                        f"startup failures {m['warmup_worker_failures']}"
                    )
                    if "restart" in m:
                        print(
                            f"  Restart {m['restart']['pages']} pages | save/restart failures "
                            f"{m['checkpoint']['worker_failures']}/{m['restart']['worker_failures']}"
                        )
                    eligible = sum(
                        report.qualification_counts(m, stage)[0]
                        for stage in ("admit", "cross_admit")
                    )
                    print(
                        f"  Eligible {eligible / seconds:.2f}/s | {eligible / m['pages']:.3f}/page | "
                        f"first IDs {m['events']['first_ids']} | repeats {m['events']['repeats']}"
                    )
                    for label, window in (("startup", m["startup"]), ("measured", m)):
                        gap = window["stalls"]["longest"]
                        gc = "unknown" if gap["gc_ns"] is None else f"{gap['gc_ns'] / 1e9:.3f}s"
                        print(
                            f"  {label} longest gap {gap['ns'] / 1e9:.3f}s at page {gap['page']} | full GC overlap {gc}"
                        )
                if "routine" in m:
                    from assessment.short.matched import between_pauses

                    clear = between_pauses(m)
                    if clear:
                        print(
                            f"  Between pauses | {clear['proposals_per_second']:.1f} submissions/s "
                            f"over {clear['wall_s']:.1f}s (sensitivity only)"
                        )
                    else:
                        print("  Between pauses | unavailable")
                    cross = m["value"]["cross_admit"]
                    for label, part in (
                        ("warmup", m["startup"]),
                        ("training", m),
                        ("exit", m["checkpoint"]),
                        ("restart", m["restart"]),
                    ):
                        if part["causes"]:
                            print(f"  {label} worker failures | {part['causes']}")
                    print(
                        f"  Cross-target | {cross['first']} first, {cross['alternative']} alternatives, "
                        f"{cross['replacement']} replacements, {cross['unchanged']} unchanged, "
                        f"{cross['draws']} training draws from installed rows"
                    )
                    print(
                        f"  Routine saves {[round(s['ns'] / 1e9, 2) for s in m['routine']]} s | "
                        f"shared execution hits {m['tested'].get('shared.hits', 0)}"
                    )
                if "coverage" in m:
                    c = m["coverage"]
                    hits = c["matching"]
                    direct, cross = (m["stages"][s]["published"] for s in ("admit", "cross_admit"))
                    print(
                        f"  Published direct/cross {direct}/{cross} | "
                        f"exact hits {hits['exact_hits']} | admitted {hits['checks_submitted']} | "
                        f"capacity skips {hits['capacity_skips']}"
                    )
                    if "solver" in m:
                        for stage in ("admit", "cross_admit"):
                            n, total = report.qualification_counts(m, stage)
                            print(
                                f"  {m['solver']} | live {stage} qualified {_fraction(n, total)} | "
                                f"{n / seconds:.2f} qualified/s"
                            )
                    if "solver_activity" in m:
                        s = m["solver_activity"]
                        print(
                            f"  Completed replies | {s['cvc5_calls']} cvc5 calls | "
                            f"{s['fallbacks']} fallbacks | {s['rescued']} rescued"
                        )
        for contrast, values in result["comparisons"].items():
            if contrast == "reference":
                print(f"Reference spread {values['spread']:.2%}")
            else:
                print(
                    f"{contrast} | submissions/s "
                    + " / ".join(f"{n:+.2%}" for n in values["submissions_per_s_gain"])
                )
                if "cross_per_page_gain" in values:
                    for key in (
                        "direct_per_s",
                        "cross_per_s",
                        "cross_per_page",
                        "direct_p95_ns",
                        "cross_p95_ns",
                    ):
                        latency = key.endswith("_p95_ns")
                        changes = values[key + ("_change" if latency else "_gain")]
                        print(
                            " ",
                            key + (" (positive is slower)" if latency else ""),
                            " / ".join(f"{n:+.2%}" if n is not None else "n/a" for n in changes),
                        )
                if "single_gain" in values:
                    print(
                        f"  Single unreplicated observation {values['single_gain']:+.2%} | "
                        f"25% target reached {values['reached_target']} | review {values['review_flags']}"
                    )
                if contrast == "C/R" and "median_gain" in values:
                    print(
                        f"  Sustained median {values['median_gain']:+.2%} | "
                        f"reference variation {values['reference_spread']:.2%} | "
                        f"rate screen {values['rate_screen']} | review {values['review_flags']}"
                    )
                if contrast == "J/F":
                    print("  cvc5-first vs Z3 | Rust pooled, 12 check workers")
                    for route in ("direct", "cross"):
                        gains = values[route + "_qualified_per_s_gain"]
                        print(
                            f"  {route} qualified/s change | "
                            + " / ".join(f"{n:+.2%}" if n is not None else "n/a" for n in gains)
                        )
                        deltas = values[route + "_qualified_share_delta"]
                        print(
                            f"  {route} live qualification share change | "
                            + " / ".join(
                                f"{100 * n:+.2f} pp" if n is not None else "n/a" for n in deltas
                            )
                        )


def main():
    args = parse()
    try:
        if args.mode == "review":
            result = report.read(args.archive)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                describe(result)
        else:
            requests = getattr(args, "requests", None)
            plan = report.schedule(
                args.mode,
                pages=getattr(args, "pages", None),
                templates=getattr(args, "templates", None),
                incoming=bool(requests),
                reuse_reference=bool(getattr(args, "reference", None)),
            )
            print(
                f"{len(plan['arms'])} stages | Ctrl-C to stop, repeat unchanged to resume | "
                f"{args.output}",
                flush=True,
            )
            result = host.run(
                args.state,
                args.output,
                plan,
                catalog=getattr(args, "catalog", None),
                requests=requests,
                reference=getattr(args, "reference", None),
            )
            describe(result)
            print(f"Review | {args.output / 'review.zip'}")
        return 0 if result["complete"] else 1
    except KeyboardInterrupt:
        print("Interrupted | repeat the same command to resume", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, BadZipFile) as error:
        print(f"Stopped | {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    sys.exit(main())
