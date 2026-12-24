"""Run the archived control programs in the new reader. No comparison clocks."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from inputs import Export
from oeis_learn import _native, matching
from probe_inputs import GUEST, historical_parents


def verify(index, query, row, summary, digest):
    source, params = row["structure"], row["assignment"]
    entry = row["entry"]
    prompt = index.prompt(entry)
    if prompt != list(map(tuple, row["prompt"])) or query["known"] != [i for i, _ in prompt]:
        raise ValueError("changed origin prompt")
    frozen = _native.frozen_package(source, params)
    work = index.start(source, params, frozen, [entry])
    while True:
        delta = json.loads(work.advance(7))
        if (delta["new_calls"] > 7 or
                len(delta["survivors"]) + delta["unresolved"] + delta["excluded"] != 400794):
            raise ValueError("invalid slice")
        if delta["complete"]:
            break
        if not delta["new_calls"]:
            raise ValueError("unresolved historical execution")
    if (delta["unresolved"] or delta["survivors"] != sorted(query["survivors"])
            or not all(delta["origins"][entry]["match_mask"])):
        raise ValueError("changed recipients")
    answers = {a["index"]: a for a in delta["answers"]}
    if len(answers) != delta["calls"] or len(answers) != len(delta["answers"]):
        raise ValueError("repeated execution")
    for i, answer in answers.items():
        expected = query["outputs"][i]
        if (answer["value"] != expected or
                answer["outcome"] != ("value" if expected is not None else "invalid_operation")):
            raise ValueError("changed WASM result")
    summary.update(bindings=1, calls=delta["calls"], origins=len(prompt),
                   recipients=len(delta["survivors"]), extra=delta["calls"] - len(prompt))
    # Drop the local owner before replay to exercise the independent warm-set path.
    del work
    repeated = index.start(source, params, frozen, [entry])
    warm = json.loads(repeated.advance(len(prompt)))
    if (not warm["reused_set"] or not warm["complete"] or warm["calls"] != len(prompt)
            or warm["survivors"] != delta["survivors"] or warm["origins"] != delta["origins"]):
        raise ValueError("incompatible completed match set")
    summary.update(repeat_calls=warm["calls"])
    digest.update(json.dumps([entry, delta, warm], separators=(",", ":"), sort_keys=True).encode())
    digest.update(b"\n")


if __name__ == "__main__":
    import sys
    export, root, fixture = map(Path, sys.argv[1:])
    receipt = json.loads((root / "receipt.json").read_bytes())
    contents = fixture.read_bytes()
    if (hashlib.sha256(_native.guest_bytes()).hexdigest() != GUEST
            or hashlib.sha256(contents).hexdigest() != "a3f89d0a5020120b6b8e718c0509a515044249f0f591a01ca7efe952271e103e"):
        raise ValueError("wrong archive controls")
    summary = Counter()
    digest = hashlib.sha256()
    with matching.open_ranges(root, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
        for line, row in zip(contents.splitlines()[64:], historical_parents(Export(export)), strict=True):
            verify(index, json.loads(line), row, summary, digest)
    print(json.dumps(dict(summary, result_digest=digest.hexdigest())))
