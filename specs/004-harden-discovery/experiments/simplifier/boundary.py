"""One recorded comparison index only. Never used for eligibility or admission."""

import json
import sys
from collections import Counter, defaultdict

from freeze import ROOT, load, n, records, study
from run import GUEST, pack, rewrite


def boundary(split):
    _, history = study.history(ROOT)
    rows = {
        a["id"]: a
        for a in load("manifest.jsonl")
        if a["source"] == "original"
        and a["split"] == split
        and a["prior"] in ("rejected", "inconclusive")
    }
    memo = {}
    counts = defaultdict(Counter)
    n.start_indexed(GUEST, True)
    with open("boundary-" + split + ".jsonl", "w") as out:
        for r in records("screen-" + split + ".jsonl"):
            a = rows.get(r["id"])
            if a is None:
                continue
            h = history[a["ref"]]
            idx = h["comparison"]["first_difference"][0]["index"]
            left = pack(a["raw"], tuple(a["assignment"]))
            right = pack(r["s"], tuple(r["b"]))
            key = (a["id"], right, idx)
            if key not in memo:
                result = {"disposition": "identical", "executed": 0}
                if left != right:
                    result = json.loads(n.compare_frozen(left, right, GUEST, [idx]))
                    assert rewrite.valid_comparison(result, [idx]) and result["executed"] == 1
                memo[key] = result
            result = memo[key]
            counts[r["arm"]][result["disposition"]] += 1
            print(
                json.dumps(
                    {
                        "id": a["id"],
                        "entry": a["entry"],
                        "arm": r["arm"],
                        "index": idx,
                        "prior": a["prior"],
                        "result": result,
                    },
                    separators=(",", ":"),
                ),
                file=out,
            )
    print(len(rows), len(memo))
    for k, v in counts.items():
        assert sum(v.values()) == len(rows)
        print(k, dict(v))


if __name__ == "__main__":
    boundary(sys.argv[1])
