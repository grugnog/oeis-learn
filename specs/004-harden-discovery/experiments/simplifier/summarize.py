"""Report structures, executable checks and entry-balanced proxy draws separately."""

import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from oeis_learn.state import Archive

from freeze import SEED, load, n, records, rewrite_study
from run import length, panel

BUDGET = 4096


def outcomes(gains):
    g = list(gains)
    return [sum(a > 0 for a in g), g.count(0), sum(a < 0 for a in g)]


def candidate(a, c):
    result = c["exec"]
    s, b = (a["raw"], a["assignment"]) if result["fallback"] else (c["s"], c["b"])
    return {
        "entry": a["entry"],
        "id": a["id"],
        "structure": s,
        "assignment": b,
        "qualification": result["qual"],
        "target": json.loads(n.tokens(s)),
    }


def weighted(rows, entries):
    count = rewrite_study.round_tokens(rows, [])
    reps = set(count["winners"])
    pools = defaultdict(list)
    for r in rows:
        if r["id"] in reps:
            pools[r["entry"]].append(r["structure"])
    for p in pools.values():
        p.sort()
    archive = SimpleNamespace(
        entry_ids=sorted(entries), training_rows=pools, stateful_candidates={}, stateful_examples={}
    )
    # Independent identical per-draw seeds prevent a change in pool size
    # from changing which entries are drawn later.
    draws = (
        [next(Archive.sample_examples(archive, random.Random(SEED + i), 1)) for i in range(BUDGET)]
        if entries
        else []
    )
    scores = rewrite_study.round_tokens(rows, draws)
    expected = sum(sum(map(length, pools[e])) / len(pools[e]) for e in sorted(entries))
    return {
        "tokens": scores["tokens"],
        "merged": scores["merged"],
        "reps": len(reps),
        "draws": len(draws),
        "pool": len(pools),
        "expected": round(expected * BUDGET / len(entries), 2) if entries else None,
    }


def profile(rows):
    def f(a):
        return next((s for s in ["loop", "if", "select"] if "(" + s + " " in a["raw"]), "scalar")

    sizes = [a["length"] for a in rows]
    return {
        "rows": len(rows),
        "groups": len({a["group"] for a in rows}),
        "ids": len({a["entry"] for a in rows}),
        "shape": Counter(map(f, rows)),
        "fits": sum(bool(a["assignment"]) for a in rows),
        "repeats": sum(a["raw"].count("param.get") > len(a["assignment"]) for a in rows),
        "min": min(sizes),
        "median": median(sizes),
        "max": max(sizes),
        "long": sum(x >= 50 for x in sizes),
        "rejected": sum(a["prior"] == "rejected" for a in rows),
        "eligible": sum(a["eligible"] for a in rows),
    }


def summary(split, scope):
    data = defaultdict(dict)
    for c in records(scope + "-" + split + ".jsonl"):
        i = c["id"]
        arm = c["arm"]
        assert i not in data[arm]
        data[arm][i] = c
    rows = [a for a in load("manifest.jsonl") if a["split"] == split]
    if scope == "verified":
        rows = panel(rows)
    assert all(set(r) == {a["id"] for a in rows} for r in data.values())
    detail = {}
    for source in ["original", "full"]:
        sample = {a["id"]: a for a in rows if a["source"] == source}
        ids = list(sample)
        S = detail[source] = {"profile": profile(sample.values()), "arms": {}}
        if scope == "verified":
            pools = {
                arm: [candidate(a, vals[i]) for i, a in sample.items()]
                for arm, vals in data.items()
            }
            entries = set.intersection(
                *[
                    {r["entry"] for r in pool if r["qualification"]["eligible"]}
                    for pool in pools.values()
                ]
            )
            elig = {
                arm: {r["id"] for r in pool if r["qualification"]["eligible"]}
                for arm, pool in pools.items()
            }
            S["common"] = sorted(entries)
        for arm, vals in data.items():
            cs = [vals[i] for i in ids]
            work = [w for c in cs for w in c["work"]]
            micro = sorted(c["us"] for c in cs)
            baseline = [a["base"] for a in sample.values()]
            first = [c["s"] for c in cs]
            row = S["arms"][arm] = {
                "changed": sum(
                    (c["s"], c["b"]) != (data["base"][i]["s"], data["base"][i]["b"])
                    for i, c in zip(ids, cs)
                ),
                "wtl": outcomes(length(b) - length(s) for b, s in zip(baseline, first)),
                "tokens": sum(map(length, first)),
                "p50": median(micro),
                "p95": micro[int(0.95 * len(micro))],
                "limited": sum("budget" in c["trace"] for c in cs),
                "unstable": sum("unstable" in c["trace"] for c in cs),
                "declined": sum(any(w.get("declined") for w in c["work"]) for c in cs),
                "graphs": sum(w["graphs"] for w in work),
                "nodes": sum(w["nodes"] for w in work),
                "iters": sum(w["iters"] for w in work),
            }
            if scope != "verified":
                continue
            pool = pools[arm]
            results = [c["exec"] for c in cs]
            row.update(weighted(pool, entries))
            row.update(
                wtl=outcomes(
                    len(b["target"]) - len(r["target"]) for b, r in zip(pools["base"], pool)
                ),
                eligible=len(elig[arm]),
                gained=len(elig[arm] - elig["base"]),
                lost=len(elig["base"] - elig[arm]),
                fallback=sum(z["fallback"] for z in results),
                decisions=Counter(z["cmp"] for z in results),
                indices=sum(z["compared"] for z in results),
                qual_indices=sum(z["qual"]["executed"] for z in results),
                fresh=sum(not c["reused"] for c in cs),
                seconds=round(
                    sum(c["exec"]["comp_s"] + c["exec"]["qual_s"] for c in cs if not c["reused"]), 4
                ),
            )
    Path(scope + "-" + split + ".json").write_text(json.dumps(detail, indent=2) + "\n")
    print(scope, split)
    for source in detail:
        print(source, detail[source]["profile"])
    for arm in data:
        a, b = [s["arms"][arm] for s in detail.values()]
        print(
            arm,
            *[
                str(r["wtl"])
                + " "
                + str(r["tokens"])
                + (
                    " " + str([r[k] for k in ["eligible", "gained", "lost", "merged", "fallback"]])
                    if scope == "verified"
                    else " " + str([r[k] for k in ["changed", "limited", "unstable"]])
                )
                for r in (a, b)
            ],
        )


if __name__ == "__main__":
    for scope in ["screen", "verified"]:
        summary(sys.argv[1], scope)
