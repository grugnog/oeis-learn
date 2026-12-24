"""Build the visible-only loop panel. Run the release test binary in separate processes."""
import argparse
from array import array
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import subprocess

from inputs import Export, MANIFEST, REVISION, check
from probe_inputs import historical_parents, GUEST, HISTORICAL


def prepare(export, packed, panel):
    from oeis_learn import _native

    if sha256(_native.guest_bytes()).hexdigest() != GUEST:
        raise ValueError("guest mismatch")
    data = Export(export)
    cases = []
    for row in historical_parents(data, loops=True):
        case = {k: row[k] for k in ("structure", "entry", "assignment", "prompt")}
        case["exe"] = json.loads(_native.frozen_package(row["structure"], row["assignment"]))
        cases.append(case)
    if len(cases) != 64 or len({(r["structure"], tuple(r["assignment"])) for r in cases}) != 64:
        raise ValueError("wrong archived cohort")
    order = array("I")
    order.frombytes(check(packed / "eporder", HISTORICAL["eporder"]).read_bytes())
    positions = json.loads(check(packed / "idx.json", HISTORICAL["idx.json"]).read_bytes())
    indices = [str(positions[i]) for i in order[:92]]
    recipients = {i: [] for i in indices if 10_000 <= int(i) <= (1 << 31) - 1}
    if len(recipients) != 24 or len(set(indices)) != 92:
        raise ValueError("wrong endpoint selection")
    for entry, pairs in data.visible():
        for i, _ in pairs:
            if i in recipients:
                recipients[i].append(dict(revision=REVISION, entry=entry, terms=pairs))
    if not all(recipients.values()):
        raise ValueError("missing visible requirements")
    payload = dict(indices=indices, cases=cases, recipients=recipients)
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    with panel.open("xb") as f:
        f.write(raw)
    print(sha256(raw).hexdigest(), len(cases), len(indices), sum(map(len, recipients.values())))


def invoke(binary, panel, arm):
    env = dict(os.environ, OEIS_EXCLUSION_PANEL=str(panel.resolve()), OEIS_EXCLUSION_ARM=arm)
    output = subprocess.check_output(
        [binary, "--exact", "study::stress", "--nocapture", "--test-threads=1"], text=True, env=env)
    line, = [line for line in output.splitlines() if "PROOF_RESULT=" in line]
    return json.loads(line.partition("PROOF_RESULT=")[2])


def receipts(binary, panel):
    def digest(path):
        with path.open("rb") as f:
            return file_digest(f, "sha256").hexdigest()

    return dict(panel=digest(panel), code=digest(binary), guest=GUEST, model=None,
                features=digest(Path(__file__)), catalog=MANIFEST, split=HISTORICAL["eporder"])


def compare(binary, panel, validation, directory):
    from replay import Result, run
    from workloads import paired

    reference = json.loads(validation.read_bytes())
    inputs = receipts(binary, panel)
    if inputs != reference["receipts"]:
        raise ValueError("panel or test build changed after validation")

    def arm(_, name):
        actual = invoke(binary, panel, name)
        work = actual["work"]
        return Result(work=work, outcomes={"coverage": work["executed"] + work.get("avoided", 0),
                                          "retained": actual["signatures"][name]},
                      expected={"coverage": 64 * 92, "retained": reference["signatures"][name]})

    units = paired(["archived-loops"], ["direct", "simple", "proof"])
    result = run(directory, inputs, dict(fuel=16_000_000, case_count=64, probes=92), units, arm)
    print(json.dumps({k: result[k] for k in ("timing_pairs", "retry_timing", "unverified_timing", "unsafe")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    build = sub.add_parser("prepare")
    build.add_argument("export", type=Path)
    build.add_argument("packed", type=Path)
    compare_cmd = sub.add_parser("compare")
    for cmd in (build, sub.add_parser("validate"), compare_cmd):
        cmd.add_argument("panel", type=Path)
        if cmd != build:
            cmd.add_argument("binary", type=Path)
    compare_cmd.add_argument("validation", type=Path)
    compare_cmd.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.operation == "prepare":
        prepare(args.export, args.packed, args.panel)
    elif args.operation == "validate":
        result = invoke(args.binary, args.panel, "validate")
        result["receipts"] = receipts(args.binary, args.panel)
        print(json.dumps(result, sort_keys=True))
    else:
        compare(args.binary, args.panel, args.validation, args.directory)
