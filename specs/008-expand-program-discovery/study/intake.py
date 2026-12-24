"""Same four prompts through both real CPU worker pools, publication and restart."""

import json
from pathlib import Path
from random import Random
import sys
import tempfile
from time import perf_counter

import torch

from oeis_learn import _native, evaluation
from oeis_learn.run import Run
from replay import Result, capture, run
from store_controls import ROOT, fixture_catalog
from workloads import paired


def panel():
    # Eight IDs per distinct function. No parameter solver or source gaps.
    tree = ("$index", "(add $index (int 1))", "(mul $index $index)", "(sub (int 1) $index)")
    rows = {f"A{k + 1:06}": [(n, (n, n+1, n*n, 1-n)[k % 4]) for n in range(100 + k)]
            for k in range(32)}
    return rows, [(entry, f"(program (return {expr}))") for entry, expr in zip(rows, tree)]


def execute(unit, arm):
    rows, proposals = panel()
    Random(unit.seed).shuffle(proposals)
    with tempfile.TemporaryDirectory() as temp:
        catalog = fixture_catalog(Path(temp))(rows)
        state = Path(temp) / "learner"
        current = arm == "universal"
        opts = dict(fast_workers=1, solver_workers=1, check_workers=1, current=current,
                    seed=unit.seed, cross_target_mode="full")
        t = perf_counter()
        session = Run(catalog, state, "cpu", **opts)
        try:
            begin = perf_counter()
            for key, tree in proposals:
                session.submit(json.loads(session.reader.prompt(key)), tree, source="model")
            submitted = perf_counter()
            session.drain()
            drained = perf_counter()
            before = session.progress()
            ids = set(session.archive.entry_ids)
            receipt = session.learning_rng.getstate()
            n = session.writer.version
            metrics = before.get("verification", {})
            live = dict(startup_s=begin-t, submit_s=submitted-begin, active_s=drained-begin,
                        inputs=len(proposals), qualified=len(ids), missed=len(rows)-len(ids),
                        pressure=before["proposal_deferrals"], failures=before["worker_failures"],
                        check_calls=metrics.get("guest_calls"), indexed_pairs=metrics.get("pairs"),
                        backlog=metrics.get("oldest_age"), matching=before.get("matching_metrics"),
                        updates=n, examples=before["training_metrics"]["examples"])
            t = perf_counter()
            session.finish()
            live["save_s"] = perf_counter() - t
        finally:
            session.close()
        live["bytes_on_disk"] = sum(p.stat().st_size for p in state.rglob("*") if p.is_file())
        t = perf_counter()
        restored = Run(catalog, state, "cpu", **opts)
        try:
            live["restore_s"] = perf_counter() - t
            pending = restored.workers.depth() + (restored.archive.ledger.pending() if current else 0)
            outcomes = dict(pending=pending, accepted=restored.submitted, updated=n > 0,
                            same=restored.writer.version == n and restored.learning_rng.getstate() == receipt
                            and set(restored.archive.entry_ids) == ids, valid=ids <= set(rows),
                            complete=set(rows) == ids, origins=all(key in ids for key, _ in proposals),
                            failures=before["worker_failures"])
        finally:
            restored.close()
    expected = dict(pending=0, accepted=4, updated=True, same=True, valid=True, origins=True, failures=0)
    if current:
        expected["complete"] = True
    return Result(live, outcomes, expected)


if __name__ == "__main__":
    torch.set_num_threads(1)
    units = list(paired(["intake"], ("restricted", "universal"), seeds=(8, 19)))
    if sys.argv[1:] == ["check"]:
        for arm in units[0].order:
            result = execute(units[0], arm)
            print(arm, result, flush=True)
            assert result.expected.items() <= result.outcomes.items()
    else:
        code = {p.name: capture.file_digest(p) for p in [
            Path(__file__), Path(_native.__file__), ROOT/"tests/fixtures/catalog.py",
            *sorted((ROOT/"src/oeis_learn").glob("*.py"))]}
        pins = dict(code=code, catalog=capture.digest(panel()[0]), panel=capture.digest(panel()[1]),
                    model="fresh CPU model per seed", guest=evaluation.address(_native.guest_bytes()),
                    split="all 32 eligible, four direct", features="release CPU")
        results = run(Path(sys.argv[1]), pins, dict(workers=[1,1,1]), units, execute)
        print(json.dumps({k:results[k] for k in ("timing_pairs", "pending", "unsafe")}))
