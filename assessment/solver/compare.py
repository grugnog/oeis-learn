"""CPU-only development replay of the opt-in visible export from Spec 007."""

import argparse
import fcntl
import json
import os
import re
import sys
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from zipfile import ZipFile

from oeis_learn import _native
from scripts.profile_report import distribution

from ..sampler_files import file_digest, write_json
from ..short.guest import solver_cpu
from ..trial_records import digest, freeze
from ..trial_workstation import milestone
from . import cases, policies, replay, reporting


def load(path):
    """Read data only. Reconstruct input identities and keep routing flags out of workers."""
    with ZipFile(path) as z:
        if z.namelist() != ["visible.json"] or z.infolist()[0].file_size > 256 << 20:
            raise ValueError("unexpected visible upload")
        data = json.loads(z.read("visible.json"))
    if data.get("format") != "visible-007-v1" or not data["archive"] or not data["requests"]:
        raise ValueError("both archive and requests are required")
    seen = set()
    for panel in ("archive", "extra", "requests"):
        flags = {"assigned", "retry", "skipped"} if panel == "requests" else set()
        for row in data[panel]:
            if (
                row.keys() != {"id", "group", "structure", "terms", "subset"} | flags
                or not isinstance(row["id"], str)
                or not re.fullmatch("[a-f0-9]{64}", row["id"])
                or row["id"] in seen
                or type(row["group"]) is not int
                or row["group"] < 0
                or not isinstance(row["structure"], str)
                or "(param.get " not in row["structure"]
                or any(type(row[k]) is not bool for k in flags)
                or (row.get("skipped") and row.get("assigned"))
                or (not flags and row["subset"] != list(range(len(row["terms"]))))
            ):
                raise ValueError("malformed visible case")
            seen.add(row["id"])
    p = data["population"]
    if (
        p.keys()
        != {"incoming", "sampled", "without_parameters", "capacity_skips", "distinct_templates"}
        or any(type(n) is not int or n < 0 for n in p.values())
        or p["incoming"] != p["sampled"]
        or p["sampled"] - p["without_parameters"] != len(data["requests"])
    ):
        raise ValueError("invalid capture counts")
    data["pilot"] = policies.pilot(data["archive"], data["requests"], data.pop("extra"))
    for panel in ("archive", "pilot", "requests"):
        rows = data[panel]
        if not rows:
            continue
        # Only the subset selected by the capture is passed to the engines.
        # The independent verifier also reports full visible coverage.
        inputs = replay._inputs(
            [
                dict(
                    cases._case(
                        panel,
                        i,
                        str(row["group"]),
                        "visible",
                        row["structure"],
                        row["terms"],
                        row["subset"],
                    ),
                    known=panel != "requests",
                )
                for i, row in enumerate(rows)
            ]
        )
        for row, case in zip(rows, inputs, strict=True):
            for flag in ("assigned", "retry", "skipped"):
                case[flag] = row.get(flag, False)
        data[panel] = inputs
    return data


def engines(rows):
    calls = Counter(z3=0, cvc5=0)
    second = rescued = 0
    overruns = []
    outcomes = Counter()
    services = {"z3": [], "cvc5": []}
    for row in rows:
        last = row["stages"][-1]
        attempts = last.get("attempts", [])
        if len(attempts) == 2:
            second += 1
            rescued += row["status"] == "verified"
        if not attempts and last["mode"] == "z3":
            calls["z3"] += last["calls"] or 0
            if last["calls"]:
                outcomes["z3_" + last["outcome"]] += 1
                services["z3"].append(last["ns"])
        for attempt in attempts:
            engine = attempt["engine"]
            calls[engine] += attempt["calls"]
            if attempt["calls"]:
                outcomes[engine + "_" + attempt["outcome"]] += 1
                services[engine].append(attempt["ns"])
            if attempt["overrun_ns"]:
                overruns.append(attempt["overrun_ns"])
    return dict(
        calls=dict(calls),
        called_stage_ns={name: distribution(values) for name, values in services.items()},
        outcomes=dict(outcomes),
        second_attempts=second,
        rescued=rescued,
        overruns=len(overruns),
        overrun_ns=distribution(overruns),
        nonwin_service_ns=sum(r["service_ns"] for r in rows if r["status"] != "verified"),
    )


def summary(inputs, arms):
    known = {c["id"]: c["structure"] for c in inputs if c["known"]}
    witnessed = set(known) | {
        r["id"] for rows in arms.values() for r in rows if r["status"] == "verified"
    }
    metrics = {}
    for name, rows in arms.items():
        pairs = list(zip(arms["reference"], rows, strict=True))
        if any(
            c["id"] != a["id"] or c["id"] != b["id"]
            for c, (a, b) in zip(inputs, pairs, strict=True)
        ):
            raise ValueError("unpaired solver receipts")
        m = reporting._arm(pairs, witnessed, known)
        m.update(engines(rows))
        # Preserve a contradiction even if a cooperative timeout discarded
        # the engine reply before the outer worker could accept it.
        m["late_contradictions"] = sum(
            r["id"] in witnessed
            and any(
                a["overrun_ns"] and a["outcome"] == "inconsistent"
                for a in r["stages"][-1].get("attempts", [])
            )
            for r in rows
        )
        m["safe"] &= not m["late_contradictions"]
        m["service_total_ns"] = sum(r["service_ns"] for r in rows)
        m["reference_checks"] = reporting._row(
            [pair for pair in pairs if pair[0]["stages"][-1]["calls"] == 1]
        )
        m["retries"] = reporting._row(
            [pair for case, pair in zip(inputs, pairs, strict=True) if case["retry"]]
        )
        m["skipped_at_capture"] = sum(c["skipped"] for c in inputs)
        if sum(m["calls"].values()) != m["engine_calls"]:
            raise ValueError("inconsistent engine counts")
        metrics[name] = m
    return dict(arms=metrics)


def _measure(inputs, folder, plans, key, reverse=False):
    order = list(plans)
    if reverse:
        order.reverse()
    return {
        name: replay._arm(
            inputs,
            name,
            folder,
            digest([key, folder.parent.name, folder.name, plans, name]),
            30,
            plan=plans[name],
        )
        for name in order
    }


def _run(path, root, orders):
    if not hasattr(_native, "trial_fit") or _native.solver_work_limit() != 1_000_000:
        raise ValueError("requires the cache-trial wheel and the original Z3 work limit")
    if version("cvc5") != "1.4.0" or version("z3-solver") != "5.4.1.0":
        raise ValueError("unexpected engine versions")
    identity = dict(
        visible=file_digest(path),
        orders=orders,
        pin=replay._pin([], 30),
        code={p.name: file_digest(p) for p in Path(__file__).parent.glob("*.py")},
        python=sys.version,
        cpu=sorted(os.sched_getaffinity(0)),
    )
    key = freeze(root / "manifest.json", identity)["id"]
    data = load(path)
    if file_digest(path) != identity["visible"]:
        raise ValueError("visible export changed")
    pilot = data["pilot"]
    arms = _measure(pilot, root / "pilot", policies.pilot_plans(), key) if pilot else {}
    pilot_result = summary(pilot, arms) if pilot else None
    if pilot_result and not all(m["safe"] for m in pilot_result["arms"].values()):
        raise ValueError("unsafe calibration outcome")
    calibration = policies.calibrate(pilot, arms)
    # The persisted identity distinguishes tuples from lists. Freeze JSON
    # shapes here so a decoded calibration has exactly the same identity.
    plans = {
        k: list(v) for k, v in policies.plans(calibration["units"], calibration["rule"]).items()
    }
    freeze(root / "calibration.json", dict(source=key, calibration=calibration, plans=plans))
    milestone(f"locked calibration | {calibration}")
    result = dict(
        status="exploratory",
        source=key,
        engine_versions={k: version(k) for k in ("z3-solver", "cvc5")},
        cpu=identity["cpu"],
        calibration=calibration,
        orders=orders,
        population=data["population"],
        pilot=pilot_result,
        plans=plans,
        archive=[],
        requests=[],
        assigned=[],
    )
    for i in range(orders):
        for panel in ("archive", "requests"):
            inputs = data[panel]
            folder = root / panel / str(i)
            milestone(f"{panel} | pass {i + 1}/{orders}")
            arms = _measure(inputs, folder, plans, key, reverse=bool(i % 2))
            result[panel].append(summary(inputs, arms))
            if panel == "requests":
                # Freeze membership from the capture, independent of either solver's success.
                assigned = [k for k, c in enumerate(inputs) if c["assigned"]]
                if assigned:
                    result["assigned"].append(
                        summary(
                            [inputs[k] for k in assigned],
                            {name: [rows[k] for k in assigned] for name, rows in arms.items()},
                        )
                    )
            write_json(root / "progress.json", result)
    write_json(root / "summary.json", result)
    return json.loads((root / "summary.json").read_bytes())


def run(path, root, *, orders=2):
    """Private, content-checked batch receipts allow an interrupted replay to resume."""
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any(root.iterdir()) and not (root / "manifest.json").is_file():
            raise ValueError("use a fresh comparison directory")
        return _run(path, root, orders)
    finally:
        os.close(fd)


def describe(result):
    print(
        "population | pass | strategy | verified | + / - | Z3 / cvc5 calls | rescued | service s | safety"
    )
    for panel in ("archive", "requests", "assigned"):
        for i, block in enumerate(result[panel], 1):
            for name, m in block["arms"].items():
                print(
                    f"{panel} | {i} | {name} | {m['verified']}/{m['n']} | "
                    f"{m['wins']} / {m['losses']} | {m['calls']['z3']} / {m['calls']['cvc5']} | "
                    f"{m['rescued']} | {m['service_total_ns'] / 1e9:.3f} | "
                    + ("ok" if m["safe"] else "unsafe")
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("visible", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    solver_cpu()
    result = run(args.visible, args.output)
    describe(result)
    print(f"Aggregate evidence | {args.output / 'summary.json'}")


if __name__ == "__main__":
    main()
