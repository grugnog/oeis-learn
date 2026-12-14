"""Validate independent panels. Export one row per arm, origin and split."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from oeis_learn.listing import index_hash

from freeze import ROOT, SEED, load, records, study
from run import inputs, panel

# One-based rows in frozen-arms.txt. These are ablations, not accepted baselines.
PARENT = {
    7: 19,
    17: 3,
    18: 17,
    19: 18,
    20: 7,
    21: 20,
    29: 21,
    30: 29,
    31: 30,
    22: 31,
    32: 22,
    23: 32,
    24: 19,
    27: 16,
    28: 23,
    34: 1,
    35: 16,
    36: 35,
    37: 23,
    38: 23,
    39: 37,
    40: 5,
    41: 40,
    42: 41,
    43: 42,
}
ARMS = Path(__file__).with_name("frozen-arms.txt").read_text().splitlines()


def reconcile(split, rows, full, history):
    counts = Counter()
    for a in panel(rows):
        info = inputs(a["entry"])
        if a["source"] == "full":
            rec = full[a["id"]]
            prefix = info["indices"][: rec["matched"]]
            assert index_hash(prefix) == rec["index_hash"]
            counts["full_prefix"] += 1
        else:
            archived = history[a["ref"]].get("inputs")
            if archived:
                assert all(info[k] == v for k, v in archived.items())
            counts["original_inputs" if archived else "original_source_only"] += 1
        counts["supplemental"] += info["supplemental"]
    seen = set()
    for r in records("verified-" + split + ".jsonl"):
        key = r["id"], r["s"], tuple(r["b"])
        if r["reused"]:
            assert key in seen
            continue
        assert key not in seen
        seen.add(key)
        z = r["exec"]
        if z["cmp"] in ("agreement", "improvement"):
            assert z["compared"] == z["window"]
        counts[z["cmp"]] += 1
        counts["comparison"] += z["compared"]
        counts["qualification"] += z["qual"]["executed"]
        counts["comparison_s"] += z["comp_s"]
        counts["qualification_s"] += z["qual_s"]
    print(SEED, split, dict(counts))


def report(split):
    screen, verified = [
        json.loads(Path(scope + "-" + split + ".json").read_text())
        for scope in ("screen", "verified")
    ]
    outcomes = defaultdict(dict)
    for r in records("boundary-" + split + ".jsonl"):
        outcomes[r["arm"]][r["id"]] = r["result"]["disposition"]
    for name in ("original", "full"):
        screen_rows = screen[name]["arms"]
        verified_rows = verified[name]["arms"]
        assert set(ARMS) == set(screen_rows) == set(verified_rows) == set(outcomes)
        for i, arm in enumerate(ARMS, 1):
            s = screen_rows[arm]
            a = verified_rows[arm]
            parent = PARENT.get(i, 1)
            diff = verified_rows[ARMS[parent - 1]]["tokens"] - a["tokens"]
            bw, bt, bl = s["wtl"]
            w, t, l = a["wtl"]
            fields = {
                k: a[k]
                for k in [
                    "eligible",
                    "gained",
                    "lost",
                    "merged",
                    "reps",
                    "pool",
                    "fallback",
                    "draws",
                    "tokens",
                    "expected",
                    "indices",
                    "qual_indices",
                ]
            }
            row = {
                "split": split,
                "source": name,
                "arm": i,
                "rules": arm,
                "vs": parent,
                "screen_changed": s["changed"],
                "screen_w": bw,
                "screen_t": bt,
                "screen_l": bl,
                "screen_tokens": s["tokens"],
                "declined": s["declined"],
                "limited": s["limited"],
                "unstable": s["unstable"],
                "graphs": s["graphs"],
                "nodes": s["nodes"],
                "iterations": s["iters"],
                "median_us": s["p50"],
                "p95_us": s["p95"],
                "proposal_changed": a["changed"],
                "w": w,
                "t": t,
                "l": l,
                **fields,
                "increment_saved": diff,
                "common_ids": len(verified[name]["common"]),
            }
            if name == "original":
                table = outcomes[arm]
                row.update(
                    {
                        "first_" + k: sum(v == k for v in table.values())
                        for k in [
                            "identical",
                            "agreement",
                            "improvement",
                            "rejected",
                            "inconclusive",
                        ]
                    }
                )
                row["new_rejections"] = sum(
                    v == "rejected" and outcomes["base"][key] != "rejected"
                    for key, v in table.items()
                )
            yield row


if __name__ == "__main__":
    _, history = study.history(ROOT)
    full = {a["audit_id"]: a for a in records("full.jsonl")}
    rows = load("manifest.jsonl")
    groups = {}
    for a in rows:
        for x in (a["raw"], a["base"], a["group"]):
            assert groups.setdefault(x, a["split"]) == a["split"]
    matrix = []
    for split in ("explore", "hold"):
        reconcile(split, [r for r in rows if r["split"] == split], full, history)
        matrix.extend(report(split))
    with open("matrix.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(matrix[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(matrix)
