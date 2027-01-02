"""Replay selected, observed failures without reconstructing absent queue events.

Run locally as `python tests/qualification_study.py /private/evaluation.zip`.
Only aggregate counts are printed. Synthetic controls test ordered settlement
independently of these selected failure labels and their missing histories.
See qualification_bench for publication and screen timings, qualification_flow
for demand and learning, qualification_upgrade for predecessor recovery, and
fixtures/*_study for isolated scheduling, rewriting and exploration trials.
"""

import csv
import hashlib
import io
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

from oeis_learn import _native, qualification

VARIANTS = ("ordered", "reuse", "thousand", "last", "both", "geometric")


def sources(archive, entries=None):
    result = {}
    for side in ("backlog", "direct"):
        with zipfile.ZipFile(io.BytesIO(archive.read(f"{side}/sources.zip"))) as samples:
            for entry, digest in json.loads(samples.read("panel.json"))["files"].items():
                if entries is not None and entry not in entries:
                    continue
                data = samples.read(entry + ".txt")
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("wrong source checksum")
                rows = [text.split("#", 1)[0].split() for text in data.decode(errors="replace").splitlines()]
                rows = [row for row in rows if row]
                if any(len(row) != 2 for row in rows):
                    continue
                pairs = [(str(int(i)), str(int(v))) for i, v in rows]
                if (all(int(a[0]) < int(b[0]) for a, b in zip(pairs, pairs[1:]))
                        and result.setdefault(entry, pairs) != pairs):
                    raise ValueError("changed sampled source")
    return result


def failures(archive, catalog=None):
    period = json.loads(archive.read("direct/study.json"))["interval"]
    jobs = {job["id"]: job for job in json.loads(archive.read("direct/jobs.json"))}
    selected = {job["execution"]: job["selected"] for job in jobs.values() if "selected" in job}
    claims = {}
    with archive.open("direct/outcomes.csv") as raw:
        for row in csv.DictReader(io.TextIOWrapper(raw)):
            if (row["stop_reason"] != "mismatch" or catalog is not None and row["entry"] not in catalog
                    or not period["start_ns"] < int(row["observed_ns"]) <= period["end_ns"]):
                continue
            execution = jobs[int(row["work"])]["execution"]
            if execution in selected:
                key = (execution, row["entry"])
                matched = int(row["matched"])
                if claims.setdefault(key, matched) != matched:
                    raise ValueError("conflicting failure at repeated input")
    return selected, claims


class Observations:
    def __init__(self, selected):
        self.guest = _native.guest_bytes()
        self.selected = selected
        self.versions = {}
        self.answers = {}

    def observe(self, execution, index, factor):
        key = execution, index, factor
        if key not in self.answers:
            if (execution, factor) not in self.versions:
                package = json.loads(_native.frozen_package(*self.selected[execution][:2]))
                package["rules"]["fuel"] *= factor
                self.versions[execution, factor] = json.dumps(package)
            raw = _native.execute_frozen(self.versions[execution, factor], self.guest, [index])
            self.answers[key], = json.loads(raw)
        return self.answers[key]


def classify(catalog, claims, eligible, observe, variant, factor):
    mandatory = {(exe, i) for (exe, entry), n in claims.items() for i, _ in catalog[entry][:n+1]}
    # All recipients have confirmed 100 in this sensitivity exercise. Only
    # these answers are preloaded. Future ordered demands are never lookups.
    available = {(exe, i): v for exe, entry in eligible for i, v in catalog[entry][:100]}
    probes = set()
    outcomes = Counter()
    for exe, entry in eligible:
        matched = claims[exe, entry]
        pairs = catalog[entry]
        for ordinal in qualification.probe_ordinals(variant, 100, len(pairs)):
            index, expected = pairs[ordinal]
            key = exe, index
            outcomes["requests"] += 1
            outcomes["past_first"] += int(ordinal > matched)
            probes.add(key)
            if key in available:
                outcomes["hits"] += 1
                actual = available[key]
            elif variant == "reuse":
                continue
            else:
                answer = observe(exe, index, factor)
                outcomes["calls"] += 1
                if answer["outcome"] not in ("value", "invalid_operation"):
                    outcomes["resource"] += 1
                    continue
                actual = available[key] = answer.get("value")
            if expected != actual:
                outcomes["thousand" if ordinal == 999 else "other"] += 1
                break
    return dict(outcomes, ordered_keys=len(mandatory), keys=len(probes), marginal=len(probes - mandatory),
                cases=len(eligible), entries=len({e for _, e in eligible}), programs=len({x for x, _ in eligible}))


def replay(path):
    with zipfile.ZipFile(path) as archive:
        selected, observed_failures = failures(archive)
        catalog = sources(archive, {e for _, e in observed_failures})
        claims = {k: n for k, n in observed_failures.items() if k[1] in catalog}
    observed = Observations(selected)
    cases = [key for key, n in claims.items() if n >= 100 and len(catalog[key[1]]) >= 1000]
    for name, panel in [("all", cases), ("A361338", [key for key in cases if key[1] == "A361338"]),
                        ("remaining", [key for key in cases if key[1] != "A361338"])]:
        for variant, factor in [("both", 1), *((v, 4) for v in VARIANTS)]:
            result = classify(catalog, claims, panel, observed.observe, variant, factor)
            print(json.dumps(dict(panel=name, policy=variant, factor=factor, labels=len(claims), **result)))


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
