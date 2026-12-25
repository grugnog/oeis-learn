"""Sanitize the local receipts. Run from the comparison worktree."""
import csv
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median
import sys

from measure import paired, trials


def table(path, rows):
    with path.open("w") as stream:
        out = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def ratio(obs, key):
    p = paired(obs, key)
    print(key, *(round(median(r[key] for r in group), 5) for group in zip(*obs)),
          "orders, med, typical abs, ci", *(round(x * 100, 2)
          for x in (*p["orders"], p["change"], p["mad0"], *p["ci"])))


def mixed(base, folders):
    rows = []
    fields = ("startup", "wall", "cpu", "children", "routine", "drain", "final", "restore",
              "peak_kib", "bytes", "load", "steal", "nr_throttled", "throttled_usec")
    fixed = ("schedule", "verdicts", "pending", "pending_visible", "version", "eligible", "programs",
             "guest_calls", "pairs", "checked", "reused", "failed", "usage", "resolved", "work_added", "work_removed")
    truth = None
    for folder in folders:
        obs = trials(base / folder)
        print(folder)
        for i, pair in enumerate(obs):
            for arm, r in enumerate(pair):
                work = {k: r[k] for k in fixed}
                if truth is None:
                    print(work)
                    truth = work
                assert truth == work, (truth, work, folder, i, arm)
                record = dict(group=folder, pair=i, position=(arm+i)%2, arm=arm, revision=r["revision"])
                record.update({k: r[k] for k in fields})
                r["tree"] = r["children"] + r["cpu"]
                record.update(queue=" ".join(map(str, r["queue"])), **r["roots"])
                rows.append(record)
        for k in ("wall","cpu","children","tree","restore","routine","final","drain","bytes","peak_kib"):
            ratio(obs,k)
        for col in ("membership", "evidence", "learning"):
            print(col,"distinct",len({x[col] for x in rows if x["group"]==folder}))
    table(base / "mixed.csv", rows)


def fixed(folder):
    pairs = defaultdict(dict)
    rows = []
    for path in sorted(folder.glob("*.json")):
        n,pos,arm = map(int, path.stem.split("-"))
        for record in json.loads(path.read_text()):
            case = tuple(record[k] for k in ("case", "size", "group"))
            times = sorted(record.pop("commit"))
            assert len(times) == record["replies"]
            record["median_ns"] = median(times)
            record["p95_ns"] = times[math.ceil(.95*len(times))-1]
            rows.append(dict(pair=n, position=pos, arm=arm, **record))
            pairs[(case, record["mode"], arm)][n] = record
    for case, mode, arm in sorted(pairs):
        if arm or mode != "sample":
            continue
        a,b = (pairs[case, mode, side] for side in (0,1))
        obs = [(a[i],b[i]) for i in range(len(a))]
        print(case)
        for key in ("roots", "wire", "replies", "pairs", "programs", "resolved", "guest_calls"):
            assert len({rec[key] for pair in obs for rec in pair})==1
        for k in ("cpu", "wall", "median_ns", "p95_ns"):
            ratio(obs,k)
        if case[1:] == (256,8):
            for k in ("sample","off","python"):
                print(k, [median(r["cpu"] for r in pairs[case,k,side].values())/1e6
                          for side in (0,1) if (case,k,side) in pairs])
    table(folder.parent / "components.csv", rows)


if __name__ == "__main__":
    root=Path(sys.argv[1])
    if sys.argv[2]=="fixed":
        fixed(root/"comp")
    else:
        mixed(root, sys.argv[2:])
