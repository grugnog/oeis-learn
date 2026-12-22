"""Read-only CPU replay of two Phase 17 request arms. Emit aggregates only."""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from heapq import heapreplace
from itertools import batched
from pathlib import Path
from random import Random
from types import SimpleNamespace

from oeis_learn import _native
from oeis_learn.attribution import Attribution
from oeis_learn.run import Run, exact_error
from oeis_learn.workers import native_stage
from scripts import profile_capture
from scripts.profile_report import distribution

from ..sampler_files import file_digest
from ..trial_fitting import FIT_OUTCOMES, verify
from ..trial_records import digest
from . import compare, policies

ARMS = ("reference", "cv100_z3")
TERMINAL = (FIT_OUTCOMES - {"needs_solver", "fitted"}) | {"verified", "timeout"}
SEED = 731
SEATS = 12
# Phase 16 pooled count of solver exits over the 17 measured windows.
PACED_NS = round(4973 * 10**9 / 3_023_402)


def receipts(cases, folder, arm, pin):
    """Read complete replay._arm batches without opening or starting a fitter."""
    paths = sorted((folder / arm).glob("*.json"))
    result = []
    for i, (path, chunk) in enumerate(zip(paths, batched(cases, 64), strict=True)):
        batch = json.loads(path.read_bytes())
        rows = batch["rows"]
        if (
            path.name != f"{i:06}.json"
            or batch["seal"] != digest(((pin, arm, i), rows))
            or [r["id"] for r in rows] != [c["id"] for c in chunk]
        ):
            raise ValueError("unpaired or damaged solver receipts")
        result.extend(rows)
    return result


@dataclass
class Decision:
    retry: list | None = None
    score: dict | None = None
    admit: bool = False


class _Replay(Run):
    """Only the coordinator state used by accept_results and edit_proposals."""

    def __init__(self):
        self.rng = Random(SEED)
        self.parents = {}
        self.tags = Attribution({}, 0)
        self.counts = _native.BestCounts()
        self.execution_failures = Counter()
        self.timing = SimpleNamespace(enabled=False)
        self.archive_transfer = self.cross_target_matching = False
        self.pending = []
        self.workers = SimpleNamespace(submit=lambda stage, job: self.pending.append((stage, job)))

    def step(self, cursor, case, row):
        status, binding = row["status"], row["binding"]
        if case["id"] != row["id"] or status not in TERMINAL:
            raise ValueError("unpaired or unsafe solver result")
        source = case["structure"]
        fit = {"outcome": status, "ground": None}
        if status == "verified":
            if verify(case, binding) != {"status": "verified", "full": row["full"]}:
                raise ValueError("unverified solver binding")
            fit.update(
                outcome="fitted",
                structure=source,
                assignment=binding,
                ground=_native.validate_assignment(source, binding),
            )
        elif binding is not None or row["full"]:
            raise ValueError("unscored solver binding")
        if status == "timeout":
            # Both a discarded late proof and a killed worker leave no answer to edit.
            return Decision()

        prompt = {"entry": case["entry"], "terms": case["terms"]}
        job = {"prompt": prompt, "cursor": cursor, "structure": source, "subset": case["subset"]}
        stage = "solver" if case["assigned"] else "fast"
        self.accept_results([(stage, job, fit, None)])
        if not self.pending:
            if status == "verified":
                raise ValueError("missing visible handoff")
            return Decision()
        [(next_stage, work)] = self.pending
        self.pending.clear()
        if next_stage == stage:
            # Record the draw. Never substitute it for a captured request or solve it here.
            return Decision(retry=work["subset"])
        if next_stage != "visible":
            raise ValueError("unexpected fit handoff")
        [(exe, score)] = native_stage(None, "visible", [work])
        mask = score["match_mask"]
        if (
            score["failures"].get("worker_failure")
            or not all(mask[i] for i in case["subset"])
            or all(mask) != row["full"]
        ):
            raise ValueError("visible score disagrees with independent execution")
        self.accept_results([("visible", work, (exe, score), None)])
        if not self.pending:
            return Decision(score=score)
        [(stage, audit)] = self.pending
        self.pending.clear()
        if stage != "admit":
            raise ValueError("unexpected visible handoff")
        _native.validate_assignment(source, binding, fit["ground"], json.dumps(audit["executable"]))
        return Decision(score=score, admit=True)


def _edits(cases, left, right):
    # One subsequent edit on each common entry, in first request order, continuing
    # each arm's RNG. Keep a one-sided opportunity out of the paired denominator.
    prompts = {c["entry"]: {"entry": c["entry"], "terms": c["terms"]} for c in cases}
    common = [p for e, p in prompts.items() if e in left.parents and e in right.parents]
    changes = [arm.edit_proposals(common, range(len(common))) for arm in (left, right)]

    def identity(parent):
        return parent["structure"], parent["assignment"]

    m = Counter()
    for i, prompt in enumerate(common):
        a, b = (arm.parents[prompt["entry"]] for arm in (left, right))
        m["winner_changed"] += identity(a.winner) != identity(b.winner)
        m["choices_changed"] += list(map(identity, a.choices())) != list(map(identity, b.choices()))
        (_, x, p), (_, y, q) = (edits[i] for edits in changes)
        m["edit_parent_changed"] += p["parent"] != q["parent"]
        m["edit_operation_changed"] += p["operation"] != q["operation"]
        m["edit_changed"] += x != y
        m["edit_structure_changed"] += (x and x[0]) != (y and y[0])
    return dict(
        edit_entries=[len(left.parents), len(right.parents)],
        common_edits=len(common),
        edit_rng_equal_at_end=left.rng.getstate() == right.rng.getstate(),
        **m,
    )


def decisions(cases, reference, candidate):
    """Hold request order and membership fixed even after retry or RNG divergence."""
    left, right = _Replay(), _Replay()
    verified, retries, admit = [0, 0], [0, 0], [0, 0]
    m = Counter()
    for i, (case, x, y) in enumerate(zip(cases, reference, candidate, strict=True), 1):
        a, b = left.step(i, case, x), right.step(i, case, y)
        for j, step in enumerate((a, b)):
            verified[j] += step.score is not None
            retries[j] += step.retry is not None
            admit[j] += step.admit
        m["admit_changed"] += a.admit != b.admit
        m["admit_binding_changed"] += a.admit and b.admit and x["binding"] != y["binding"]
        m["retry_added"] += a.retry is None and b.retry is not None
        m["retry_removed"] += a.retry is not None and b.retry is None
        m["retry_subset_changed"] += (
            a.retry is not None and b.retry is not None and a.retry != b.retry
        )
        m["rng_different_after"] += left.rng.getstate() != right.rng.getstate()
        if a.score and b.score:
            m["shared"] += 1
            m["alternate"] += x["binding"] != y["binding"]
            m["mask_changed"] += a.score["match_mask"] != b.score["match_mask"]
            m["exact_more"] += a.score["exact"] < b.score["exact"]
            m["exact_less"] += a.score["exact"] > b.score["exact"]
            u, v = (exact_error(*s.score["error_ratio"]) for s in (a, b))
            m["error_better"] += v < u
            m["error_worse"] += v > u
    return dict(
        n=len(cases),
        verified=verified,
        retries=retries,
        admit=admit,
        retry_rng_equal_at_end=left.rng.getstate() == right.rng.getstate(),
        **m,
        **_edits(cases, left, right),
    )


def queue(cases, rows, *, gap_ns, seats=SEATS, group=1, exclude=frozenset()):
    """FIFO sensitivity with warm seats, observed service and no deadline spent waiting."""
    if seats < 1 or group < 1 or gap_ns < 0:
        raise ValueError("invalid queue parameters")
    available = [0] * seats
    waits = []
    service = recovery = replacements = timeouts = 0
    for i, (case, row) in enumerate(zip(cases, rows, strict=True)):
        if not case["assigned"] or i in exclude:
            continue
        arrival = (len(waits) // group) * group * gap_ns
        start = max(arrival, available[0])
        waits.append(start - arrival)
        occupied = row["service_ns"]
        if occupied <= 0 or row["retirement_ns"] < 0:
            raise ValueError("invalid service cost")
        service += occupied
        timeouts += row["status"] == "timeout"
        # A killed process is replaced on the next raw request, even if that
        # request was outside the assigned cohort. Exclude the final close.
        if row["retirement_ns"] and i + 1 < len(rows):
            setup = rows[i + 1]["setup_ns"]
            if row["status"] != "timeout" or setup <= 0:
                raise ValueError("unexplained solver retirement")
            replacements += 1
            recovery += row["retirement_ns"] + setup
            occupied += row["retirement_ns"] + setup
        heapreplace(available, start + occupied)
    return {
        "n": len(waits),
        "service_ns": service,
        "replacement_ns": recovery,
        "timeouts": timeouts,
        "replacements": replacements,
        "wait_ns": distribution(waits),
        "drain_ns": max(available),
    }


def _panel(cases, arms, indices):
    def select(rows):
        return [rows[i] for i in indices]

    return decisions(select(cases), select(arms["reference"]), select(arms["cv100_z3"]))


def run(visible, root):
    manifest = json.loads((root / "manifest.json").read_bytes())
    prior = json.loads((root / "summary.json").read_bytes())
    key = manifest["id"]
    inputs, plans = manifest["inputs"], prior["plans"]
    if (
        manifest["schema"] != 1
        or profile_capture.digest(inputs) != key
        or inputs["visible"] != file_digest(visible)
        or inputs["orders"] != 2
        or prior["orders"] != 2
        or len(prior["requests"]) != 2
        or prior["source"] != key
        or prior["engine_versions"] != {"z3-solver": "5.4.1.0", "cvc5": "1.4.0"}
        or any(plans[name] != list(policies.plans()[name]) for name in ARMS)
    ):
        raise ValueError("incompatible Phase 17 study")
    data = compare.load(visible)
    cases = data["requests"]
    if inputs["visible"] != file_digest(visible) or data["population"] != prior["population"]:
        raise ValueError("visible export changed")
    assigned = [i for i, c in enumerate(cases) if c["assigned"]]
    routed = [i for i, c in enumerate(cases) if not c["skipped"]]
    if not assigned:
        raise ValueError("no assigned cases")
    orders = []
    for order in range(2):
        folder = root / "requests" / str(order)
        arms = {
            name: receipts(cases, folder, name, digest([key, "requests", str(order), plans, name]))
            for name in ARMS
        }
        measured = compare.summary(cases, arms)["arms"]
        if any(
            not m["safe"] or m != prior["requests"][order]["arms"][name]
            for name, m in measured.items()
        ):
            raise ValueError("unsafe or inconsistent Phase 17 summary")

        long = {i for i in assigned if arms["reference"][i]["service_ns"] > 10**9}
        queues = {}
        for name, rows in arms.items():
            if any(
                not cases[i]["assigned"] and rows[i]["stages"][-1]["mode"] != "fast" for i in routed
            ):
                raise ValueError("unassigned request used solver service")
            queues[name] = {
                "paced": queue(cases, rows, gap_ns=PACED_NS),
                "grouped": queue(cases, rows, gap_ns=PACED_NS, group=16),
                "burst": queue(cases, rows, gap_ns=0),
                "burst_without_long": queue(cases, rows, gap_ns=0, exclude=long),
            }
        orders.append(
            {
                "assigned": _panel(cases, arms, assigned),
                # Compare like-for-like clocks including setup and teardown.
                # Service alone omits time charged to the killed process.
                "assigned_cost": {
                    name: {
                        key: sum(rows[i][key] for i in assigned) for key in ("total_ns", "cpu_ns")
                    }
                    for name, rows in arms.items()
                },
                "routed": _panel(cases, arms, routed),
                "queues": queues,
            }
        )
    return {
        "source": key,
        "skipped": len(cases) - len(routed),
        "assigned_retries": sum(cases[i]["retry"] for i in assigned),
        "seed": SEED,
        "seats": SEATS,
        "paced_ns": PACED_NS,
        "orders": orders,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("visible", type=Path)
    parser.add_argument("study", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.visible, args.study), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
