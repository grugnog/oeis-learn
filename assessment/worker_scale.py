"""Compare settled automatic and fixed pools on disposable training states."""

import argparse
from collections import Counter
from contextlib import closing
import json
import math
import os
from pathlib import Path
import shutil
from statistics import median
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from .recipient_study import (fingerprint, frozen_streams, order, prepare_workers,
                              validate_trial, worker_evidence, worker_stream)
from .storage_study import fixture


def fixed(budget):
    # Scale the workstation's 16:12 reference to the same local process limit.
    solvers = round((budget - 2) * 16 / 28)
    return [2, solvers, budget - 2 - solvers]


def options(split):
    fast, solver, check = split
    return dict(fast_workers=fast, solver_workers=solver, check_workers=check)


def valid_split(split, budget):
    return (len(split) == 3 and sum(split) <= budget and split[0] == 2
            and all(type(n) is int and 1 <= n <= 16 for n in split))


def set_split(run, split, budget):
    """Study only, after the last save. Keep the resident learner and idle workers."""
    pool = run.workers
    if pool.depth() or run.worker_scaler is not None:
        raise ValueError("drain the fixed restart before switching pools")
    if not valid_split(split, budget) or run.fast_workers != 2:
        raise ValueError("invalid split or worker budget")
    target = Counter(dict(zip(("fast", "solver", "check"), split, strict=True)))
    sizes = Counter(slot.lane for slot in pool.slots)
    # Remove excess processes first, including when exchanging checkers for solvers.
    for slot in reversed(pool.slots.copy()):
        if sizes[slot.lane] > target[slot.lane]:
            pool.slots.remove(slot)
            if pool.retire(slot, stopping=True):
                raise ValueError("unexpected result retiring an idle worker")
            sizes[slot.lane] -= 1
    for lane in (target - sizes).elements():
        pool.add_worker(lane)
    if Counter(slot.lane for slot in pool.slots) != target:
        raise ValueError("worker split differs from requested counts")
    run.fast_workers, run.solver_workers, run.check_workers = split


def train(run, seconds):
    """Exercise normal scheduling, including the actual transition out of startup."""
    from oeis_learn.timing import WorkerResources

    scaler = run.worker_scaler
    start = time.monotonic()
    while time.monotonic() - start < 40 or (scaler and not scaler.settled):
        run.batch()
    run.drain()
    run.drain(learn=False)  # The last training draw can request a witness.
    warm = time.monotonic() - start
    if run.timing.handoffs is not None:
        raise ValueError("startup instrumentation still active")
    split = [run.fast_workers, run.solver_workers, run.check_workers]
    print(f"  settled {split} after {warm:.1f}s including warmup, measuring {seconds}s", flush=True)
    submitted = run.submitted
    steps = run.training_metrics["optimizer_steps"]
    deferred = run.proposal_deferral_seconds
    resources = WorkerResources()
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        run.batch()
        resources.sample(run.workers.slots)
    run.drain()
    run.drain(learn=False)
    elapsed = time.monotonic() - start
    resources.sample(run.workers.slots, force=True)
    proposals = run.submitted - submitted
    updates = run.training_metrics["optimizer_steps"] - steps
    return dict(split=split, scaling=scaler.report() if scaler else None, warm_s=warm, seconds=elapsed,
                proposals=proposals, optimizer_steps=updates, proposals_s=proposals/elapsed,
                updates_s=updates/elapsed, resources=resources.snapshot(), pending=run.workers.depth(),
                deferral_s=run.proposal_deferral_seconds - deferred, worker_failures=run.worker_failures,
                causes=run.worker_failure_causes, source_errors=run.source_errors,
                solver_capacity_skips=run.solver_capacity_skips)


def replay(run, *, proposals=960, synchronize=lambda: None):
    """Recreate the settled split on a fresh pin so the work matches across arms."""
    from oeis_learn.handoffs import percentile

    settings = dict(wave=96, proposals_per_stream=proposals)
    restored = prepare_workers(run)
    streams = frozen_streams(run, settings)
    # Warm every lane before collecting direct latency or throughput.
    synchronize()
    warm = worker_stream(run, "warm", streams["mixed"][:192], settings, synchronize)
    validate_trial(warm)
    waits, rows = [], []
    steps = run.training_metrics["optimizer_steps"]
    for name, jobs in streams.items():
        row = worker_stream(run, name, jobs, settings, synchronize)
        validate_trial(row)
        if row["split"] != [run.fast_workers, run.solver_workers, run.check_workers]:
            raise ValueError("worker counts changed during controlled replay")
        waits.extend(run.timing.handoffs.latencies["direct", "wait_ns"])
        rows.append(row)
    elapsed = sum(row["seconds"] for row in rows)
    updates = run.training_metrics["optimizer_steps"] - steps
    if not waits or updates != sum(len(row["waves"]) for row in rows):
        raise ValueError("missing direct admissions or training steps")
    # Per-wave digests distinguish fit, visibility, probe, admission and draw
    # differences without collecting prompts or an additional worker log.
    return dict(evidence=fingerprint(worker_evidence(dict(restored=restored, streams=[warm, *rows]))),
                restored=restored, warmup_waves=warm["waves"],
                proposals_s=sum(row["completed"] for row in rows) / elapsed,
                updates_s=updates/elapsed, optimizer_steps=updates, warmup=warm["completed"], direct_samples=len(waits),
                direct_p95_ms=percentile(waits, .95), peak_rss=max(row["peak_rss"] for row in rows),
                streams=[{k: v for k, v in row.items() if k != "counts"} for row in rows])


def compare(pairs, budget):
    if len(pairs) != 3 or any(set(pair) != {"fixed", "auto"} for pair in pairs):
        raise ValueError("expected three complete pairs")
    arms = [row for pair in pairs for row in pair.values()]
    checks = dict(
        outcomes=len({row["replay"]["evidence"] for row in arms}) == 1,
        failures=all(not (row["pending"] or row["worker_failures"] or row["source_errors"]) for row in arms),
        budget=all(valid_split(row["split"], budget) for row in arms),
        reference=all(pair["fixed"]["split"] == fixed(budget) for pair in pairs),
        settled=all(row["scaling"]["settled"] and not row["scaling"]["error"]
                    and row["split"] == row["scaling"]["split"] for row in (p["auto"] for p in pairs)))
    def positive(value):
        return value is not None and math.isfinite(value) and value > 0

    rates = {}
    for key, rate in (("proposals_s", lambda r: r["proposals_s"]),
                      ("updates_s", lambda r: r["updates_s"]),
                      ("replay_proposals_s", lambda r: r["replay"]["proposals_s"]),
                      ("replay_updates_s", lambda r: r["replay"]["updates_s"])):
        ratios = [rate(p["auto"]) / rate(p["fixed"]) if positive(rate(p["fixed"])) else None for p in pairs]
        central = median(ratios) if all(map(positive, ratios)) else None
        rates[key] = dict(ratios=ratios, median=central)
        checks[key] = central is not None and central >= .95
    guards = {}
    for key, measure in (("direct_p95_ms", lambda r: r["replay"]["direct_p95_ms"]),
                         ("peak_rss", lambda r: r["replay"]["peak_rss"]),
                         ("training_peak_rss", lambda r: r["resources"]["peak_rss"])):
        samples = {arm: [measure(p[arm]) for p in pairs] for arm in ("fixed", "auto")}
        values = {arm: median(v) if all(map(positive, v)) else None for arm, v in samples.items()}
        ratio = values["auto"] / values["fixed"] if all(values.values()) else None
        guards[key] = dict(**values, ratio=ratio)
        checks[key] = ratio is not None and ratio <= 1.05
    return dict(checks=checks, passed=all(checks.values()), rates=rates, guards=guards)


def main():
    from oeis_learn.autoscale import StartupScaler
    from oeis_learn.run import Run
    from oeis_learn.timing import WorkerResources

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    for name in ("OEIS_HISTORY_DIR", "OEIS_CONVERSION_HISTORY", "OEIS_TESTED_SEED", "OEIS_HISTORY_ROOTS",
                 "OEIS_PHASE_TIMING", "OEIS_HANDOFF_METRICS", "OEIS_RECOVERY_STUDY"):
        os.environ.pop(name, None)
    cores = WorkerResources.cpu_capacity()
    budget = StartupScaler(cores or 1).budget
    common = dict(training_batch_size=32, cross_target_matching=True, archive_transfer=True)
    pairs = []
    with args.output.open("x") as output, TemporaryDirectory() as temp:
        root = Path(temp)
        catalog, pin = root / "catalog", root / "pin"
        fixture(catalog, pin, 32)
        for repeat, arm in order(("fixed", "auto")):
            if repeat == len(pairs):
                pairs.append({})
            print(f"Pair {repeat+1} {arm}", flush=True)
            launch = dict(auto_workers=True) if arm == "auto" else options(fixed(budget))
            with TemporaryDirectory(dir=root) as tmp:
                state = shutil.copytree(pin, Path(tmp) / "train")
                with closing(Run(catalog, state, "cpu", **common, **launch)) as run:
                    row = train(run, 20)
                state = shutil.copytree(pin, Path(tmp) / "replay")
                with patch.dict(os.environ, OEIS_PHASE_TIMING="1", OEIS_HANDOFF_METRICS="1"):
                    with closing(Run(catalog, state, "cpu", **common, **options(row["split"]))) as run:
                        row["replay"] = replay(run)
                pairs[-1][arm] = row
                print(f"  {row['proposals_s']:.1f} proposals/s, {row['updates_s']:.2f} steps/s, "
                      f"replay direct p95 {row['replay']['direct_p95_ms']:.1f} ms", flush=True)
        summary = compare(pairs, budget)
        json.dump(dict(scope="CPU, two artificial sequences, alternating pairs", cpu_capacity=cores,
                       budget=budget, pairs=pairs, summary=summary), output, indent=2, allow_nan=False)
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
