"""Freeze panels before inspecting any gains. Run from an empty output directory."""

import collections
import hashlib
import heapq
import json
import os
from pathlib import Path

from assessment import encoder_panel, rewrite_study, study
from oeis_learn import _native as n

if not __debug__:
    raise RuntimeError("Run the experiment with Python assertions enabled")
ROOT = Path(os.environ["EVIDENCE"])
SEED = 405212


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def ranked(audit):
    return int(sha(f"{SEED}/sample/{audit}"), 16)


def save(rows, path):
    with open(path, "w") as f:
        for r in rows:
            print(json.dumps(r, separators=(",", ":"), sort_keys=True), file=f)
    print(path, study.digest(Path(path)), flush=True)


def records(path):
    with open(path) as f:
        yield from map(json.loads, f)


def load(path):
    with open(path) as f:
        return [json.loads(x) for x in f]


def freeze():
    inv = study.inventory(ROOT)
    rev = inv["publication"]["catalog_revision"]
    _events, history = study.history(ROOT)
    audits = [r["data"] for r in study.records(ROOT / "02-rewrites-001.zip")]
    orig = []
    source = {}
    for a in audits:
        if not a["history_ref"]:
            continue
        h = history[a["history_ref"]]
        orig.append(dict(a, **{k: h["original"][k] for k in ["structure", "assignment"]}))
        rewrite_study.package(h["original"])
        if a["entry"] in source:
            assert (
                a["qualification"]["source_id"] == source[a["entry"]]["qualification"]["source_id"]
            )
        source[a["entry"]] = a
    cat = Path("cat")
    cat.mkdir()
    missing = encoder_panel.recover_catalog(ROOT, cat, rev, source)
    ok = set(source) - set(missing)
    rd = n.CatalogReader(str(cat.resolve()))
    for e in ok:
        x = json.loads(rd.comparison_inputs(e, rev))
        assert x["source_id"] == source[e]["qualification"]["source_id"]
    print(
        "Authenticated catalog",
        len(ok),
        "of",
        len(source),
        "IDs",
        collections.Counter((r["entry"] in ok, r["qualification"]["eligible"]) for r in orig),
        flush=True,
    )
    Path("ids.json").write_text(json.dumps(sorted(ok)))
    save(orig, "original.jsonl")
    known = {a["audit_id"] for a in audits}
    strata = collections.defaultdict(list)
    counts = collections.Counter()
    total = 0
    for z in sorted(ROOT.glob("04-programs-*.zip")):
        for r in study.records(z):
            a = r["data"]
            assert r["kind"] == "full_match"
            total += 1
            if a["audit_id"] in known:
                continue
            s = a["structure"]
            kind = (
                "loop"
                if "(loop " in s
                else "if"
                if "(if " in s
                else "select"
                if "(select " in s
                else "scalar"
            )
            key = (
                kind,
                "fit" if a["assignment"] else "free",
                "rep" if a["representative"] else "other",
            )
            item = (-ranked(a["audit_id"]), a["audit_id"], a)
            keys = [(key, 400)]
            if a["entry"] in ok and a["qualified"] and a["representative"]:
                keys.append((("auth", a["entry"]), 8))
            for k, cap in keys:
                counts[k] += 1
                if len(strata[k]) < cap:
                    heapq.heappush(strata[k], item)
                elif item[0] > strata[k][0][0]:
                    heapq.heapreplace(strata[k], item)
        print(z.name, total, flush=True)
    assert total == 3122178
    sample = {t[1]: t[2] for k, h in strata.items() for t in h}
    print("counts", [(k, v) for k, v in counts.items() if len(k) == 3])
    save([sample[k] for k in sorted(sample)], "full.jsonl")
    Path("strata.json").write_text(
        json.dumps([[k, counts[k], len(v)] for k, v in sorted(strata.items())])
    )
    partition()


def partition():
    rows = []
    for kind in ["original", "full"]:
        for a in load(kind + ".jsonl"):
            s, b = a["structure"], a["assignment"]
            norm = json.loads(n.normalize(s, assignment=b))
            length = len(json.loads(n.tokens(s)))
            rows.append(
                {
                    "entry": a["entry"],
                    "id": a["audit_id"],
                    "raw": s,
                    "assignment": b,
                    "base": norm["structure"],
                    "source": kind,
                    "ref": a.get("history_ref"),
                    "version": a.get("version"),
                    "generation": a["generation"],
                    "prior": a.get("disposition", a.get("rewrite")),
                    "tier": a["qualification"]["band"] if kind == "original" else a["tier"],
                    "eligible": a["qualification"]["eligible"]
                    if kind == "original"
                    else a["qualified"],
                    "representative": a["representative"],
                    "rule": a["rule"],
                    "length": length,
                }
            )
    # Connected components cover exact first-use sources and default normalized structures, across origins.
    parents = {}

    def root(x):
        while parents.setdefault(x, x) != x:
            parents[x] = parents[parents[x]]
            x = parents[x]
        return x

    for a in rows:
        u, v = sorted((root(a["raw"]), root(a["base"])))
        parents[v] = u
    groups = {root(a["raw"]) for a in rows}
    old = {root(a["raw"]) for a in rows if a["entry"] == "A000004" and a["source"] == "original"}
    for a in rows:
        g = root(a["raw"])
        a["group"] = sha(g)
        part = int(sha(f"{SEED}/group/{g}"), 16) % 10
        a["split"] = "explore" if part < 6 or g in old else "hold" if part < 9 else "reserve"
    print(
        "groups", len(groups), "split", collections.Counter((r["source"], r["split"]) for r in rows)
    )
    save(rows, "manifest.jsonl")


if __name__ == "__main__":
    freeze()
