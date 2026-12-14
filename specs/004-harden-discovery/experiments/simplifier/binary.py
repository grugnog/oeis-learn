"""Individual Binaryen passes on temporary files. Never execute the output."""
# Binaryen 120, Apache-2.0. Per-pass source links and credits in THIRD_PARTY_NOTICES.md.

import collections
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from statistics import median

from freeze import load, n, ranked, save

opt = os.environ.get("WASM_OPT", "wasm-opt")
flags = [
    "dce",
    "vacuum",
    "simplify-locals",
    "rse",
    "coalesce-locals",
    "precompute-propagate",
    "code-folding",
    "local-cse",
    "reorder-locals",
]


def trial(src, assignment, temp):
    p = Path(temp) / "in.wasm"
    out = Path(temp) / "out.wasm"
    pack = json.loads(n.frozen_package(src, assignment))
    p.write_bytes(bytes(pack["wasm"]))
    result = {}
    for flag in ["copy"] + flags:
        start = time.monotonic()
        run = subprocess.run(
            [opt, str(p), *(["--" + flag] if flag != "copy" else []), "-o", str(out), "--metrics"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        data = out.read_bytes()
        metrics = {
            k: int(v)
            for k, v in re.findall(r"^\s*([A-Za-z.]+)\s*:\s*(\d+)", run.stdout, re.MULTILINE)
        }
        if flag == "copy":
            ref = data
        result[flag] = {
            "bytes": len(data),
            "changed": data != ref,
            "ms": round(1000 * (time.monotonic() - start), 3),
            "metrics": metrics,
        }
    return result


if __name__ == "__main__":
    groups = collections.defaultdict(list)
    for r in load("manifest.jsonl"):
        if r["split"] != "explore":
            continue
        form = next((s for s in ["loop", "if", "select"] if "(" + s + " " in r["raw"]), "scalar")
        groups[r["source"], form].append(r)
    sample = []
    for group, items in sorted(groups.items()):
        sample.extend(sorted(items, key=lambda r: ranked(r["id"]))[:10])
    trials = []
    os.environ["BINARYEN_CORES"] = "1"
    with tempfile.TemporaryDirectory() as tmp:
        for r in sample:
            base = json.loads(n.normalize(r["raw"], assignment=r["assignment"]))
            for stage, s, b in [
                ("raw", r["raw"], r["assignment"]),
                ("base", base["structure"], base["assignment"]),
            ]:
                trials.append(
                    {
                        "stage": stage,
                        "id": r["id"],
                        "entry": r["entry"],
                        "source": r["source"],
                        "data": trial(s, b, tmp),
                    }
                )
    save(trials, "binary.jsonl")
    for phase in ["raw", "base"]:
        data = [t["data"] for t in trials if t["stage"] == phase]
        print(phase, len(data), data[0]["copy"])
        for flag in flags:
            print(
                flag,
                sum(r[flag]["changed"] for r in data),
                sum(r[flag]["bytes"] < r["copy"]["bytes"] for r in data),
                sum(
                    r[flag]["metrics"].get("LocalSet", 0) < r["copy"]["metrics"].get("LocalSet", 0)
                    for r in data
                ),
                sum(
                    r[flag]["metrics"].get("If", 0) < r["copy"]["metrics"].get("If", 0)
                    for r in data
                ),
                round(median(r[flag]["ms"] for r in data), 2),
            )
