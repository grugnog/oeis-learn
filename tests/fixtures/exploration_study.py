"""Frozen CPU prefixes for paired allocation experiments. No training save is modified."""
from collections import Counter, deque
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from oeis_learn import _native
from oeis_learn.allocation import Allocation
from oeis_learn.novelty import Novelty
from oeis_learn.run import Run
from oeis_learn.workers import native_stage

from .catalog import fixture_catalog
from .drivers import drain_run, next_page

CONTROL = "A000001"
ARMS = (None, "maturity", "stateful", "double")
IDENTITY = "(program (return $index))"


def panel(holdout):
    """One shared control and the first seven distinct polynomial families per partition."""
    powers = [1]
    for degree in range(100):
        if degree == 1:
            continue
        key = sha256(f"holdout/v1/power/{degree}".encode()).hexdigest()
        if (int(key, 16) % 5 == 0) == holdout:
            powers.append(degree)
        if len(powers) == 8:
            break
    return {(CONTROL if degree == 1 else f"A{100 + degree:06}"): [(i, i**degree) for i in range(-9, 15)] for degree in powers}


def verify(fit, indices, expected, guest):
    if fit["assignment"] is None:
        return None
    raw = _native.frozen_package(fit["structure"], fit["assignment"])
    results = json.loads(_native.execute_frozen(raw, guest, indices))
    values = tuple(row["value"] for row in results)
    if any(row["outcome"] != "value" for row in results):
        return None
    return expected.get(values)


def prefix(run, seed, arm, pages, sources, mature):
    """Use production release, edit, transfer, fit and retry logic with frozen visible state."""
    run.rng = random.Random(seed)
    run.ordinal = 0
    run.allocation = Allocation(seed, study=arm)
    if mature:
        for _ in range(512):
            run.allocation.model(True)
    run.transfer_ready.clear()
    run.ready_fits.clear()
    run.novelty = Novelty()
    run.novelty.attach(run.archive)
    guest = _native.guest_bytes()
    indices = [str(n) for n, _ in sources[CONTROL]]
    expected = {tuple(str(v) for _, v in rows): name for name, rows in sources.items()}
    jobs = deque()
    records = []
    _native.clear_tested()
    with (patch.object(run.workers, "submit", lambda stage, job: jobs.append((stage, job))),
          patch.object(run.workers, "dispatch", lambda: None)):
        start, cpu = perf_counter_ns(), process_time_ns()
        for page in pages:
            run.decoded_history = {p["entry"]: run.tags.milestones.get(p["entry"], {}) for p, _ in page}
            run.decoded_pages.append(page)
            run.release_page()
            while jobs:
                stage, job = jobs.popleft()
                tick = perf_counter_ns()
                result, = native_stage(None, stage, [job])
                fit_ns = perf_counter_ns() - tick
                run._fit_result(stage, job, result)
                entry = None
                fit = run.ready_fits.pop() if run.ready_fits else None
                if fit:
                    entry = verify(fit, indices, expected, guest)
                records.append(dict(ns=perf_counter_ns() - start, fit_ns=fit_ns, stage=stage, submitted=run.ordinal,
                                    cursor=job["cursor"], structure=job["structure"], origin=job["prompt"]["entry"],
                                    operation=job["origin"]["operation"], result=result["outcome"],
                                    assigned=result["assignment"] if result["ground"] is not None else None,
                                    subset=job["subset"], complete=bool(fit), recipient=entry,
                                    version=job["model_version"], retry=bool(job.get("fit_retry")),
                                    chain=bool(job["origin"].get("edits"))))
        elapsed, active = perf_counter_ns() - start, process_time_ns() - cpu
    assert run.writer.version == run.proposal_version
    stats = run.allocation.report()
    assert stats["counts"]["fit_attempts"] == sum(r["result"] != "needs_solver" for r in records)
    return dict(seed=seed, arm=arm, mature=mature, allocation=stats, ns=elapsed, cpu_ns=active,
                events=records, cache=json.loads(_native.tested_stats())["fit"])


def study(holdout, seeds, pages=4):
    sources = panel(holdout)
    with TemporaryDirectory() as scratch:
        path = Path(scratch)
        catalog = fixture_catalog(path)(sources)
        with closing(Run(catalog, path / "run", "cpu", archive_transfer=True, seed=511,
                         fast_workers=1, solver_workers=1, check_workers=1)) as run:
            prompts = next_page(run)
            assert len(prompts) == 8
            decoded = [run._sample_prompts(prompts) for _ in range(pages)]
            for mature in (False, True):
                if mature:
                    for prompt in prompts:
                        run.submit(prompt, IDENTITY, source="model")
                    drain_run(run, learn=False)
                    assert len(run.parents) == 8 and run.archive.entry_ids == [CONTROL]
                else:
                    assert not run.parents and not run.archive.entry_ids
                prefix(run, 510, None, decoded[:1], sources, mature)  # Prime the guest and native solver.
                order = [(None, True), *((arm, False) for arm in ARMS)]
                for step, seed in enumerate(seeds):
                    for arm, repeat in order if step % 2 == 0 else reversed(order):
                        yield dict(prefix(run, seed, arm, decoded, sources, mature), repeat=repeat)


def summary(events, *, mature, attempts=None, ns=None):
    """Truncate chronologically at a common effort or active-time cutoff."""
    counts = Counter()
    programs, structures, entries, completed = (set() for _ in range(4))
    for row in events:
        if counts["attempts"] == attempts or ns is not None and row["ns"] > ns:
            break
        counts["submitted"] = row["submitted"]
        structures.add(row["structure"])
        counts["solver_ns"] += row["fit_ns"] if row["stage"] == "solver" else 0
        counts["solver_calls"] += row["stage"] == "solver"
        counts["attempts"] += row["result"] != "needs_solver"
        counts["successful"] += row["result"] == "fitted"
        counts["ns"] = row["ns"]
        if row["complete"]:
            completed.add(row["cursor"])
        if row["assigned"] is not None:
            programs.add((row["structure"], tuple(row["assigned"])))
        if entry := row["recipient"]:
            counts["cross_target"] += row["origin"] != entry
            if mature and entry == CONTROL:
                counts["seeded"] += 1
            else:
                entries.add(entry)
    return dict(counts, programs=len(programs), structures=len(structures), entries=sorted(entries),
                pending=counts["submitted"] - len(completed))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panel", choices=("dev", "holdout"))
    parser.add_argument("--seeds", type=int, default=6)
    parser.add_argument("--pages", type=int, default=4)
    args = parser.parse_args()
    for row in study(args.panel == "holdout", range(511, 511 + args.seeds), args.pages):
        print(json.dumps(row), flush=True)
