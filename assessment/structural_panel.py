"""CPU-only Phase 12 confirmation on fresh archived full-match starts.

Use the digest-checked exploration manifest only for exclusion. No held or
reserved program from it can enter this draw. Never infer live exposure.
"""

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from oeis_learn import _native
from oeis_learn.listing import index_hash

from . import rewrite_study, study

EXCLUDED = "ca6112e19ab29c54b74084e30c6c65fb1b9a8de77e5ff4e4902052ef18ea0de8"
SEED = 4052198


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sources(root, reader, revision):
    """Pin G52 catalog bytes independently of the exported full-match bindings."""
    result = {}
    for row in study.records(root / "02-rewrites-001.zip"):
        a = row["data"]
        if not a["history_ref"]:
            continue
        entry = a["entry"]
        expected = a["qualification"]["source_id"]
        if entry in result:
            if result[entry]["source_id"] != expected:
                raise ValueError("conflicting original source")
            continue
        try:
            prompt = json.loads(reader.prompt(entry))
        except ValueError:
            continue
        info = json.loads(reader.comparison_inputs(entry, revision))
        if (
            info["source_id"] != expected
            or prompt["revision"] != revision
            or prompt["terms"] != a["prompt"]
        ):
            raise ValueError(f"catalog source mismatch {entry}")
        result[entry] = info
    return result


def frozen_panel(root, reader, revision, manifest):
    import heapq

    if study.digest(manifest) != EXCLUDED:
        raise ValueError("wrong exclusion manifest")
    with manifest.open() as f:
        excluded = {r[k] for r in map(json.loads, f) for k in ("raw", "base")}
    old = {r["data"]["audit_id"] for r in study.records(root / "02-rewrites-001.zip")}
    inputs = sources(root, reader, revision)
    print("Authenticated sources", len(inputs), flush=True)
    groups = defaultdict(list)
    scanned = 0
    for part in sorted(root.glob("04-programs-*.zip")):
        for row in study.records(part):
            scanned += 1
            r = row["data"]
            identity, entry, src = r["audit_id"], r["entry"], r["structure"]
            if entry not in inputs or not r["qualified"] or identity in old or src in excluded:
                continue
            form = next((f for f in ("loop", "if", "select") if "(" + f + " " in src), "other")
            if form == "loop" and inputs[entry]["published"] > 1001:
                # Include inexpensive long windows. Never shorten an actual comparison.
                if "(to_control " in src or "(loop " not in src or src.count("(loop ") > 1:
                    continue
                form = "long"
            rank = int(digest(f"{SEED}/fresh/{identity}"), 16)
            heap = groups[entry, form]
            if len(heap) < 24:
                heapq.heappush(heap, (-rank, identity, r))
            elif rank < -heap[0][0]:
                heapq.heapreplace(heap, (-rank, identity, r))
        print(part.name, scanned, flush=True)
    if scanned != 3122178:
        raise ValueError("incomplete program export")
    rows, parents = [], {}

    def root_of(x):
        while parents.setdefault(x, x) != x:
            parents[x] = parents[parents[x]]
            x = parents[x]
        return x

    for (entry, form), items in sorted(groups.items()):
        seen = set()
        for _, key, r in sorted(items, reverse=True):
            src, binding = r["structure"], r["assignment"]
            norm = json.loads(_native.normalize(src, assignment=binding))["structure"]
            if norm in excluded or norm in seen:
                continue
            seen.add(norm)
            a, b = sorted(map(root_of, (src, norm)))
            parents[b] = a
            rows.append(
                dict(
                    id=key,
                    entry=entry,
                    source=src,
                    assignment=binding,
                    form=form,
                    baseline=norm,
                    rule=r["rule"],
                    matched=r["matched"],
                    index_hash=r["index_hash"],
                    source_id=inputs[entry]["source_id"],
                )
            )
            if len(seen) >= (1 if form == "long" else 4):
                break
    for row in rows:
        group = root_of(row["source"])
        row.update(
            group=digest(group),
            split=("evaluation" if int(digest(f"{SEED}/split/{group}"), 16) % 2 else "held_back"),
        )
    return rows


def resolve(root, reader, revision, panel):
    """Resolve only the explicitly selected, verified G52 export and its saved assignment."""
    inputs = sources(root, reader, revision)
    cases = []
    for row in panel:
        entry, src, binding = row["entry"], row["source"], row["assignment"]
        info = inputs[entry]
        prefix = info["indices"][: row["matched"]]
        exe = json.loads(_native.frozen_package(src, binding))
        if (
            info["source_id"] != row["source_id"]
            or len(prefix) != row["matched"]
            or index_hash(prefix) != row["index_hash"]
            or row["rule"] != digest(study.GUEST + json.dumps(exe["rules"], sort_keys=True))
            or _native.recover_assignment(src, bytes(exe["wasm"]), exe["literals"]) != binding
            or json.loads(_native.normalize(src, assignment=binding))["structure"] != row["baseline"]
        ):
            raise ValueError(f"frozen full-match mismatch {row['id']}")
        cases.append(
            dict(
                id=row["id"],
                split=row["split"],
                prompt=json.loads(reader.prompt(entry)),
                original=dict(structure=src, assignment=binding, executable=exe),
            )
        )
    return rewrite_study.structural_groups(cases, None)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("evidence", "catalog", "manifest", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    revision = study.inventory(args.evidence)["publication"]["catalog_revision"]
    reader = _native.CatalogReader(str(args.catalog))
    rows = frozen_panel(args.evidence, reader, revision, args.manifest)
    resolve(args.evidence, reader, revision, rows)
    with args.output.open("x") as out:
        for row in rows:
            print(json.dumps(row, sort_keys=True), file=out)
    print(study.digest(args.output), len(rows), Counter((r["split"], r["form"]) for r in rows))
