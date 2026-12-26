"""Exercise the Spec 010 paired estimator on historical Spec 009 measurements.

Only per-run scalar ratios are available. This is a diagnostic, never a
release verdict, a p95 estimate or a benchmark of a Spec 010 implementation.
"""

import csv
import math
import random
import statistics
from pathlib import Path

ARCHIVE = Path(__file__).resolve().parents[1] / "009-migrate-coordinator-to-rust" / "phase-9-pairs.csv"
DRAWS = 10_000


def orders(rows, metric):
    pairs = {}
    revisions = {}
    for row in rows:
        arm = int(row["arm"])
        pair = pairs.setdefault(row["pair"], {})
        if arm not in (0, 1) or arm in pair:
            raise ValueError("duplicate or invalid arm")
        if revisions.setdefault(arm, row["revision"]) != row["revision"]:
            raise ValueError("mixed revisions")
        pair[arm] = row
    logs = [[], []]
    for pair in pairs.values():
        if set(pair) != {0, 1} or {r["position"] for r in pair.values()} != {"0", "1"}:
            raise ValueError("incomplete or unordered pair")
        a, b = pair[0], pair[1]
        if any(not a[k] or a[k] != b[k] for k in ("group", "generation", "membership")):
            raise ValueError("incomparable historical endpoints")
        x, y = float(a[metric]), float(b[metric])
        if not all(math.isfinite(v) and v > 0 for v in (x, y)):
            raise ValueError("invalid timing")
        logs[int(a["position"])].append(math.log(y / x))
    if len(logs[0]) != len(logs[1]) or min(map(len, logs)) < 2:
        raise ValueError("unbalanced or insufficient orders")
    return logs


def estimate(logs):
    rng = random.Random(10)
    point = math.exp(statistics.fmean(map(statistics.fmean, logs)))
    medians = [math.exp(statistics.median(group)) for group in logs]
    draws = sorted(
        (sum(rng.choices(logs[0], k=len(logs[0]))) / len(logs[0])
         + sum(rng.choices(logs[1], k=len(logs[1]))) / len(logs[1])) / 2
        for _ in range(DRAWS)
    )
    upper = math.exp(draws[math.ceil(0.95 * DRAWS) - 1])
    return point, *medians, upper


def controls(rows):
    repeated = [dict(row, wall="1") for row in rows]
    if estimate(orders(repeated, "wall")) != (1.0,) * 4:
        raise ValueError("equal timings must tie")
    delayed = [dict(r, wall="1.06" if r["arm"] == "1" else "1") for r in repeated]
    if min(estimate(orders(delayed, "wall"))) <= 1.03:
        raise ValueError("missed a controlled slowdown")
    for invalid in (rows[1:], rows + rows[:1], [dict(rows[0], membership="altered"), *rows[1:]],
                    [dict(rows[0], wall="nan"), *rows[1:]]):
        try:
            orders(invalid, "wall")
        except ValueError:
            continue
        raise ValueError("accepted invalid comparison")


def main():
    with ARCHIVE.open(newline="", encoding="utf-8") as source:
        data = list(csv.DictReader(source))
    print("Historical diagnostic only. Ratios are arm 1 / arm 0.")
    print("Group     Metric   Pairs  Geomean   A first   B first  Upper 95%")
    for name, count in (("reference", 6), ("optimized", 10)):
        rows = [r for r in data if r["group"] == name]
        if len(rows) != 2 * count:
            raise ValueError("unexpected sample count")
        controls(rows)
        for metric in ("wall", "routine", "restore"):
            values = estimate(orders(rows, metric))
            print(f"{name:9} {metric:7} {count:5} " + " ".join(f"{v:9.4f}" for v in values))


if __name__ == "__main__":
    main()
