"""Paired lower-is-better analysis. No filtering or pooling opposite orders."""
import json
import math
from pathlib import Path
import random
from statistics import median, median_low
import sys


def paired(obs, key="wall"):
    order = [[], []]
    for p, (a, b) in enumerate(obs):
        order[p % 2].append(math.log(a[key] / b[key]))
    rng = random.Random(8181)
    boot = sorted(median([v for group in order for v in rng.choices(group,k=len(group))])
                  for _ in range(20000))
    values = sum(order, [])
    return dict(orders=[median(g) for g in order],
                change=median(values), mad0=median(map(abs, values)), ci=[boot[500],boot[19499]])


def trials(folder):
    files = list(Path(folder).glob("*.json"))
    assert len(files) % 4 == 0
    records = {}
    for file in files:
        case = json.loads(file.read_text())["data"]
        result = case["result"]
        def value(when, key):
            return int(dict(line.split() for line in case[when]["cpu.stat"].splitlines())[key])
        for key in ("nr_throttled","throttled_usec"):
            result[key] = value("after",key) - value("before",key)
        result["steal"] = case["after"]["steal"] - case["before"]["steal"]
        result["load"] = case["before"]["load"][0]
        records[case["pair"],case["arm"]] = result
    return [(records[i,0], records[i,1]) for i in range(len(records)//2)]


if __name__ == "__main__":
    t = trials(sys.argv[1])
    print("| Order | R s | B s | R CPU | B CPU | R child | B child | R restore | B restore | Throttled ms | Steal ticks |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for n, pair in enumerate(t):
        cells = [f"{a[k]:.3f}" for k in ("wall","cpu","children","restore") for a in pair]
        cells += ["/".join(str(round(a[k] / d,1)) for a in pair) for k,d in (("throttled_usec",1000),("steal",1))]
        print("|", " | ".join([("RB","BR")[n % 2],*cells]),"|")
    print()
    p = paired(t)
    print("Log ratios × 100, median %.2f, orders %.2f and %.2f, typical absolute %.2f, stratified 95%% interval [%.2f, %.2f]." %
          tuple(x*100 for x in (p["change"],*p["orders"],p["mad0"],*p["ci"])))
    for key in ("wall","cpu","children","restore","bytes","peak_kib","routine","final","guest_calls","pairs","usage","pending","failed","resolved","verdicts","load"):
        print(key,[median_low(r[key] for r in group) for group in zip(*t)], file=sys.stderr)
