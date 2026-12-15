"""Score the predeclared v5 CPU experiments. No production admission or trust changes."""

import argparse
import json
import time
from collections import Counter
from pathlib import Path

from oeis_learn import _native
from . import rewrite_study as study2, structural_panel as panels, study

FRESH = "5a7af567198513ab80cf4ef0a3e418e97f4777c25566901a4b563b9ec341b9ec"
DEFAULT = list(_native.DEFAULT_REWRITE_RULES)


def variants(families):
    if not families or len(set(families)) != len(families) or set(families) - set(study2.FORMS):
        raise ValueError("duplicate or unknown trial")
    arms = {"v4": DEFAULT}
    for family in families:
        arms[family] = DEFAULT + [family]
    arms["combined"] = DEFAULT + families
    for name in families:
        arms["without-" + name] = DEFAULT + [r for r in families if r != name]
    return arms


def minimize(row, record, guest, rules, same_input):
    """Find a 1-minimal failing set of optional rules at this frozen index."""
    keep = [r for r in rules if r not in DEFAULT]
    # Retain the cost policy even if the last v5 transformation disappears.
    gate = ["strict-cost"] if set(rules).intersection(_native.STRUCTURAL_REWRITE_RULES) else []
    while True:
        for name in keep:
            trial = [r for r in keep if r != name]
            probe = study2.trial(row, record, guest, DEFAULT + trial + gate, same_input=same_input)
            if probe["comparison"]["disposition"] == "rejected":
                keep = trial
                break
        else:
            return keep


def history(root, guest, manifest, arms, changes, failures):
    if study.digest(manifest) != panels.EXCLUDED:
        raise ValueError("wrong exclusion manifest")
    with manifest.open() as f:
        protected = {r["id"] for r in map(json.loads, f) if r["split"] == "reserve"}
    events, records = study.history(root)
    rows = list(study2.reproduce(events, records, guest))
    counts = {k: Counter() for k in arms}
    added = {k: [] for k in arms}
    resolved = {k: [] for k in arms}
    if Counter(r["disposition"] for r in rows) != {"rejected": 574, "inconclusive": 256}:
        raise ValueError("historical count mismatch")
    for row in rows:
        key = row["audit_id"]
        if key in protected:
            continue
        record = records[row["history_ref"]]
        left = study2.package(record["original"])
        memo = {left: {"disposition": "identical", "executed": 0}}
        distinct = {}
        for name, rules in arms.items():
            probe = study2.trial(row, record, guest, rules, same_input=(left, memo))
            verdict = probe["comparison"]["disposition"]
            counts[name][verdict] += 1
            if name == "v4":
                baseline = verdict
            if verdict != baseline:
                print(
                    json.dumps(
                        dict(probe, arm=name, entry=row["entry"], baseline=baseline),
                        separators=(",", ":"),
                    ),
                    file=changes,
                )
            if verdict == "rejected" and baseline != verdict:
                added[name].append(key)
                # Preserve the original trace and pair before minimizing the
                # participating families. Different ablations may share a pair.
                target = (probe["structure"], tuple(probe["assignment"]))
                if target not in distinct:
                    original = record["original"]
                    distinct[target] = dict(
                        entry=row["entry"],
                        audit_id=key,
                        history_ref=row["history_ref"],
                        index=row["index"],
                        original=original["structure"],
                        assignment=original["assignment"],
                        limits=original["executable"]["rules"],
                        proposal=probe["structure"],
                        values=probe["assignment"],
                        trace=probe["trace"],
                        outcomes=[o["outcome"] for o in probe["comparison"]["first_difference"]],
                        arms=[],
                        minimal=minimize(row, record, guest, rules, (left, memo)),
                    )
                distinct[target]["arms"].append(name)
            if baseline == "rejected" and verdict in ("identical", "agreement", "improvement"):
                resolved[name].append(key)
        for pair in distinct.values():
            print(json.dumps(pair, separators=(",", ":")), file=failures)
    return dict(
        scope="historical first index only",
        counts=counts,
        new_rejections=added,
        resolved=resolved,
        replayed=len(rows),
    )


def reduced(row):
    q, a = row["qualification"], row["rewrite"]
    return dict(
        id=row["id"],
        entry=row["entry"],
        structure=row["structure"],
        assignment=row["assignment"],
        target=row["target"],
        qualification={k: q[k] for k in ("matched", "eligible", "executed", "stop_reason")},
        rewrite=dict(
            disposition=a["disposition"],
            retry=a["retry"],
            coverage=a["coverage"],
            version=a["version"],
            trace=a["trace"],
            slot_map=a["slot_map"],
            declined=a.get("declined"),
            comparison={
                k: v
                for k, v in a.get("comparison", {}).items()
                if k in ("executed", "improvements", "stop_reason", "first_difference")
            },
        ),
    )


def measure(reader, cases, guest, arms, output):
    timings, rows = Counter(), {name: [] for name in arms}
    with output.open("x") as f:
        for number, case in enumerate(cases, 1):
            if number == 1 or number % 10 == 0:
                print(
                    output.stem,
                    number,
                    "/",
                    len(cases),
                    round(sum(timings.values()), 1),
                    "s",
                    flush=True,
                )
            # Indexed reuse is for exact executions. Each ordered arm gets its own review.
            for name, rules in arms.items():
                values, cost = study2.structural_measure(reader, [case], guest, rules)
                timings[name] += cost[case["id"]]
                row = reduced(values[0])
                row["elapsed"] = cost[case["id"]]
                rows[name].append(row)
                print(json.dumps(dict(arm=name, **row), separators=(",", ":")), file=f)
    results = {}
    for name, values in rows.items():
        score = study2.structural_score(rows["v4"], values, panels.SEED, 4096)
        score.update(
            seconds=timings[name],
            fired=sum(name in r["rewrite"]["trace"] for r in values),
            declines=dict(
                Counter(r["rewrite"]["declined"] for r in values if r["rewrite"]["declined"])
            ),
        )
        if name in study2.FORMS:
            score["opportunity"] = study2.opportunity(
                name,
                DEFAULT,
                cases,
                {r["id"]: r["elapsed"] for r in rows["v4"]},
                score["baseline"]["fallback"],
            )
        results[name] = score
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("evidence", "guest", "catalog", "panel", "manifest", "output"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--families", required=True, help="comma-separated opt-ins")
    parser.add_argument("--split", choices=["evaluation", "held_back", "history"], required=True)
    args = parser.parse_args()
    out = study.output_root(
        args.output, [args.evidence, args.guest, args.catalog, args.panel, args.manifest]
    )
    inv = study.inventory(args.evidence)
    guest = study2.guest_bytes(args.guest)
    _native.start_indexed(guest, True)
    arms = variants(args.families.split(","))
    if args.split == "history":
        with (
            (out / "changes.jsonl").open("x") as changes,
            (out / "failures.jsonl").open("x") as failures,
        ):
            result = history(args.evidence, guest, args.manifest, arms, changes, failures)
    else:
        if study.digest(args.panel) != FRESH:
            raise ValueError("wrong fresh panel")
        with args.panel.open() as f:
            panel = list(map(json.loads, f))
        reader = _native.CatalogReader(str(args.catalog))
        groups = panels.resolve(args.evidence, reader, inv["publication"]["catalog_revision"], panel)
        result = measure(reader, groups[args.split], guest, arms, out / "selected.jsonl")
    (out / "result.json").write_text(
        json.dumps(
            dict(
                split=args.split,
                arms=arms,
                results=result,
                decision="defer",
                seed=panels.SEED,
                guest=study.GUEST,
                panel=FRESH,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
