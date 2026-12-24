"""Regenerate the historical packed panel and independent exact visible sets."""
from array import array
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

from inputs import Export, check

# These private files were packed by the planning experiments. Reproduce the
# byte identities before comparing against the historical call counts.
HISTORICAL = {
    "grid": "85f09d3a23e565f61616872e504a8ba71459abadb769b2fbda88513a3635c47f",
    "real": "2d60e3ac40196d95fdd3a41872c18a2202c530dc518aa94bbed086b6a4b1145a",
    "controls": "f660c5c87bde24ddba5cf8800a4f0770926ef215f18e252b41c2cf237ab06d81",
    "order": "0a2e9d9330797e76fc7bd7ff2f081144eaaee2e68eed504a259c518cb29d002f",
    "eporder": "c7e84af7492c07d28d44d44e40c8e758d16b4d1ef2c6d2e8f4ad3cc2d0abf17c",
    "idx.json": "ae2e0419c7a5fe230f0a7574bc0036f3aa567b02becc09a120aa5cb397cafa6e",
}
GUEST = "df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2"


def historical_parents(data, *, loops=False):
    """Reconstruct the original exploration-only split from measurements.md."""
    parent = {}

    def root(s):
        parent.setdefault(s, s)
        while s != parent[s]:
            parent[s] = parent[parent[s]]
            s = parent[s]
        return s

    candidates = []
    for row in data.programs():
        s = row["structure"]
        for side in ("original", "proposed"):
            if binding := row["rewrite"].get(side):
                parent[root(s)] = root(binding["structure"])
        if row["partition"] == "explore" and "uniform" in row["sampled"] and ("(loop " in s) == loops:
            candidates.append(row)
    excluded = {root(s) for s in parent if sha256(s.encode()).digest()[0] < 51}

    def rank(row):
        key = "0 " + row["entry"] + " " + row["structure"]
        return int.from_bytes(sha256(key.encode()).digest()[:8], "little")

    return sorted((r for r in candidates if root(r["structure"]) not in excluded), key=rank)[:64]


def queries(data, indices):
    from oeis_learn import _native

    if sha256(_native.guest_bytes()).hexdigest() != GUEST:
        raise ValueError("wrong guest")
    values = [[k] * len(indices) for k in range(-4, 9)]
    values.extend([a * i + b for i in indices] for a in (-2, -1, 1, 2, 3, 4, 5) for b in range(-2, 4))
    values.extend([i ** j for i in indices] for j in (2, 3, 4))
    values.extend([i % j for i in indices] for j in range(2, 8))
    positions = list(map(str, indices))
    for case in values:
        yield dict(known=list(map(str, range(1, 21))), outputs=dict(zip(positions, map(str, case))))
    for row in historical_parents(data):
        ground = _native.validate_assignment(row["structure"], row["assignment"])
        answers = json.loads(_native.execute(ground, positions))
        if ([a["index"] for a in answers] != positions
                or any(a["outcome"] not in ("value", "invalid_operation") for a in answers)):
            raise ValueError("unresolved or misplaced archived output")
        outputs = {a["index"]: a.get("value") for a in answers}
        if any(outputs[i] != x for i, x in row["prompt"]):
            raise ValueError("historical origin mismatch")
        yield dict(known=[i for i, _ in row["prompt"]], outputs=outputs)


def orders(layouts, idx):
    remaining = set(layouts)
    greedy = []
    while remaining:
        counts = Counter()
        for group in remaining:
            for pos in group:
                counts[pos] += layouts[group]
        chosen = min(counts, key=lambda p: (-counts[p], abs(idx[p]), idx[p]))
        greedy.append(chosen)
        remaining = {g for g in remaining if chosen not in g}
    greedy.extend(sorted(set(range(len(idx))) - set(greedy), key=lambda p: (abs(idx[p]), idx[p])))
    ends = []
    for group in sorted(layouts, key=lambda g: idx[g[-1]]):
        if not ends or ends[-1] not in group:
            ends.append(group[-1])
    coverage = Counter()
    for g, n in layouts.items():
        for i in g:
            coverage[i] += n
    ends.sort(key=lambda p: -coverage[p])
    # Production endpoint tie-breaks differ from the planning prototype.
    current = set()
    for g in sorted(layouts, key=lambda g: max(idx[i] for i in g)):
        if current.isdisjoint(g):
            current.add(max(g, key=idx.__getitem__))
    rank = sorted(greedy, key=lambda p: (p not in current, -coverage[p], abs(idx[p]), idx[p]))
    return dict(order=greedy, eporder=ends + [i for i in greedy if i not in ends],
                ascending=sorted(greedy, key=idx.__getitem__), current=rank,
                cost=[1 + abs(i).bit_length() for i in idx])


def reference(data, cases):
    # Compare original decimal strings, independently of all packed algorithms.
    # At each entry's first position discard only definite first-value misses.
    matching = defaultdict(list)
    for q, case in enumerate(cases):
        for item in case["outputs"].items():
            matching[item].append(q)
        case["survivors"] = []
    truth = [[] for _ in cases]
    for row, (entry, pairs) in enumerate(data.visible()):
        for q in matching.get(pairs[0], ()):
            if all(cases[q]["outputs"][i] == x for i, x in pairs):
                cases[q]["survivors"].append(entry)
                truth[q].append(row)
    for case in cases:
        case["survivors"].sort()
    return truth


def prepare(export, dest):
    if sys.byteorder != "little" or array("I").itemsize != 4:
        raise ValueError("requires little-endian u32")
    data = Export(export)
    dest.mkdir(exist_ok=True, parents=True)
    slots, values, layouts = {}, {}, Counter()
    grid = array("I")
    for _, pairs in data.visible():
        layout = tuple(slots.setdefault(i, len(slots)) for i, _ in pairs)
        layouts[layout] += 1
        grid.append(len(layout))
        for p, (_, value) in zip(layout, pairs, strict=True):
            grid.extend((p, values.setdefault(value, len(values) + 1)))
    (dest / "grid").write_bytes(grid.tobytes())
    del grid
    idx = list(map(int, slots))
    (dest / "idx.json").write_text(json.dumps(idx))
    for name, order in orders(layouts, idx).items():
        (dest / name).write_bytes(array("I", order).tobytes())
    cases = list(queries(data, idx))
    for name, subset in (("controls", cases[:64]), ("real", cases[64:])):
        packed = array("I")
        for case in subset:
            packed.append(len(case["known"]))
            packed.extend(slots[i] for i in case["known"])
            # 0 is a definitive miss only, never an unfinished evaluation.
            packed.extend(values.get(v, 0) for v in case["outputs"].values())
        (dest / name).write_bytes(packed.tobytes())
    for name, digest in HISTORICAL.items():
        check(dest / name, digest)
    truth = reference(data, cases)
    if [sum(map(len, block)) for block in (truth[:64], truth[64:])] != [8080, 6781]:
        raise ValueError("historical totals disagree")
    (dest / "truth.json").write_text(json.dumps(truth))
    with (dest / "queries.jsonl").open("w") as out:
        for row in cases:
            print(json.dumps(row, separators=(",", ":")), file=out)
    print(len(cases), "queries", sum(layouts.values()), "rows", len(layouts), "layouts")


if __name__ == "__main__":
    prepare(sys.argv[1], Path(sys.argv[2]))
