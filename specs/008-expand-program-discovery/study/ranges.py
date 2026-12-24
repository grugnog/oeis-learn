"""Exercise the shipped file builder and compare every ID with the separate row scan."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

from inputs import Export
from oeis_learn import _native, matching


def build(export, root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    source = root / "projection.jsonl"
    with zipfile.ZipFile(export.part(4)) as z, source.open("wb") as f:
        for name in z.namelist():
            with z.open(name) as chunk:
                shutil.copyfileobj(chunk, f)
    staged = root / "building"
    _native.build_ranges(str(source), str(staged))
    digest = matching._digest(staged)
    matching._publish(staged, root / digest)
    staged.unlink()
    receipt = dict(digest=digest, projection=matching._digest(source))
    (root / "receipt.json").write_text(json.dumps(receipt))
    return receipt


def verify(index, queries):
    summary = Counter()
    for q in queries:
        result = json.loads(index.probe(q["known"], q["outputs"]))
        if result["survivors"] != sorted(q["survivors"]) or result["unresolved"]:
            raise ValueError("independent row scan disagreed")
        if result["excluded"] + len(result["survivors"]) != 400794:
            raise ValueError("lost an entry")
        summary.update(queries=1, calls=result["calls"], recipients=len(result["survivors"]))
    return summary


if __name__ == "__main__":
    import sys
    export, root, fixture = map(Path, sys.argv[1:])
    receipt = build(Export(export), root)
    print("Index bytes", (root / receipt["digest"]).stat().st_size, receipt, flush=True)
    raw = fixture.read_bytes()
    queries = [json.loads(line) for line in raw.splitlines()]
    print("Fixture", hashlib.sha256(raw).hexdigest())
    with matching.open_ranges(root, receipt) as path:
        def read(items):
            return verify(_native.CatalogIndex(path, receipt["digest"]), items)

        with ThreadPoolExecutor(2) as pool:
            for result in pool.map(read, (queries[:64], queries[64:])):
                print(dict(result))
