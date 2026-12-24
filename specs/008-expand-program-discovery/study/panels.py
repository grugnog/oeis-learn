"""Freeze cohort membership before inspecting outcomes. Write only to private storage."""
from hashlib import sha256
from pathlib import Path
import json

from inputs import Export, MANIFEST

SEEDS = (8, 19, 31, 53)
# Independent of ranking features. Known relatives are illustrations only.
FAMILIES = (("A317439", "A317440"), ("A277614", "A362276", "A362281"), ("A397776", "A345887"))
INSPECTED = {"A342168", "A108982", "A123680", "A213190", "A092038", "A225686", "A305459", "A096053"}
INSPECTED.update(e for group in FAMILIES for e in group)


def partition(data):
    # Keep exact text as the key, even for a collision in a split hash.
    parent = {}

    def root(key):
        parent.setdefault(key, key)
        while key != parent[key]:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(a, b):
        parent[root(b)] = root(a)

    for family in FAMILIES:
        for e in family[1:]:
            union(family[0], e)
    rows = []
    for r in data.programs():
        e, s = r["entry"], r["structure"]
        union(e, s)
        for side in ("original", "proposed"):
            if binding := r["rewrite"].get(side):
                union(e, binding["structure"])
        # Every inspected membership stays outside the reserve. Even strata
        # without individual measurements may have informed the design.
        rows.append((e, r["partition"], "uniform" in r["sampled"]))
    development = {root(e) for e, split, _ in rows if split == "explore" or e in INSPECTED}
    labels = {}
    for e in sorted({row[0] for row in rows}):
        labels.setdefault(root(e), e)
    panels = {k: [] for k in ("exploration", "representative", "reserved", "mixed")}
    for i, (e, split, uniform) in enumerate(rows):
        if root(e) not in development:
            name = "reserved"
        elif split == "holdout":
            name = "mixed"  # exclude from both sides
        elif uniform:
            name = "representative"
        else:
            name = "exploration"
        panels[name].append(i)
    first = {}
    for g, e, _ in data.memberships():
        first[e] = min(first.get(e, g), g)
    cuts = {}
    for g in (1, 18):
        cuts[g] = sorted(e for e, when in first.items() if when > g and e not in INSPECTED)
    return dict(manifest=MANIFEST, seeds=SEEDS, panels=panels, cuts=cuts,
                families={e: labels[root(e)] for e, _, _ in rows})


if __name__ == "__main__":
    import sys
    frozen = partition(Export(sys.argv[1]))
    payload = json.dumps(frozen, sort_keys=True, separators=(",", ":")).encode()
    with Path(sys.argv[2]).open("xb") as f:
        f.write(payload)
    print(sha256(payload).hexdigest(), {k: len(v) for k, v in frozen["panels"].items()},
          {g: len(v) for g, v in frozen["cuts"].items()})
