"""Fail-closed paired reductions. No trainer or accelerator imports."""

from math import isfinite
from statistics import median

from scripts.profile_report import distribution, work_balance


def positive(x):
    return type(x) in (int, float) and isfinite(x) and x > 0


def paired(rows):
    result = dict(status="inconclusive", pairs=rows)
    if len(rows) < 3:
        return result
    unit = rows[0]["unit"]
    gains, refs = [], []
    for i, row in enumerate(rows):
        r, c = row["reference"], row["candidate"]
        if (unit not in ("cost", "rate") or row["unit"] != unit
                or row["order"] != ("cr" if i % 2 else "rc")
                or row.get("disrupted") or not positive(r) or not positive(c)
                or len(row["work"]) != 2 or not positive(row["work"][0])
                or row["work"][0] != row["work"][1]):
            return result
        gains.append(((r-c) if unit == "cost" else (c-r)) / r)
        refs.append(r)
    spread, gain = (max(refs)-min(refs))/median(refs), median(gains)
    status = "rejected" if gain <= .03 else "inconclusive" if gain <= spread else "supported"
    if any(row.get("guard") is False for row in rows):
        status = "rejected"
    return dict(result, status=status, gain=gain, gains=gains, spread=spread)


def choose(combo, simpler):
    """Only keep a prerequisite if its combination beats the best simpler path."""
    return (combo["status"] == "supported" and "gain" in simpler
            and combo["gain"] - max(0, simpler["gain"]) > max(combo["spread"], simpler["spread"]))


def tails(reference, candidate, counts, tolerance=0, minimum=100):
    """An interval straddling the boundary or a conflicting repeat blocks a pass."""
    if (len(reference) < 3 or len(candidate) != len(reference)
            or len(counts) != len(reference)*2 or min(counts) < minimum):
        return "uncertain"
    def interval(v):
        return v if isinstance(v, (list,tuple)) else (v,v)
    r, c = list(map(interval, reference)), list(map(interval, candidate))
    if any(hi is None or not (0 <= lo <= hi and isfinite(hi)) for lo,hi in r+c):
        return "uncertain"
    if median(lo for lo,_ in c) > median(hi for _,hi in r)*(1+tolerance):
        return "failed"
    if all(hi <= lo*(1+tolerance) for (lo,_),(_,hi) in zip(r,c)):
        return "pass"
    return "uncertain"


def window(rows):
    from oeis_learn.discovery_windows import benchmark_window, occupancy_window
    for left, right in zip(rows, rows[1:]):
        benchmark_window(left, right)
    a, b = rows[0], rows[-1]
    work = work_balance(a, b)
    if any(x["residual"] != 0 for x in work["stages"].values()):
        raise ValueError("unreconciled stage")
    return dict(benchmark_window(a,b), work=work, occupancy=occupancy_window(a,b),
                intervals=distribution([r["elapsed_seconds"]-l["elapsed_seconds"]
                                        for l,r in zip(rows,rows[1:])]))
