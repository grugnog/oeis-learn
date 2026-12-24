"""Exercise fixed CPU learner work while check workers consume the same fitted inputs."""

from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import torch

from oeis_learn import _native, evaluation, learning
from oeis_learn.workers import Workers
from replay import Result, capture, run
from store_controls import ROOT, SOURCE, fit, fixture_catalog
from workloads import paired


def panel():
    return {f"A{i+1:06}": [(n, n+i) for n in range(40)] for i in range(8)}


def execute(unit, arm):
    torch.manual_seed(unit.seed)
    rng = Random(unit.seed)
    learner = learning.Learner("cpu")
    rows = panel()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        catalog = fixture_catalog(root)(rows)
        with evaluation.FittedReplay(catalog, root / "state") as session:
            pool = Workers(str(catalog), fast_workers=1, solver_workers=1, check_workers=1)

            def advance(timeout=0):
                for _, job, result, error in pool.poll(timeout):
                    session.complete(job, result, error)
                session.dispatch(pool, int(arm))

            def drain():
                session.dispatch(pool, int(arm))
                while pool.depth():
                    advance(0.1)

            try:
                session.enqueue([fit(i, SOURCE, [str(i)]) for i in range(8)])
                drain()
                snapshot = session.publisher.training()
                learner.update(snapshot, rng, (8,))
                initial = session.stats()
                waiting, ages = [], []
                start = perf_counter()
                for offset in range(0, 128, 8):
                    # One repeat recipient and seven distinct misses, independent of worker speed.
                    session.enqueue([fit(k + 8, SOURCE, [str(k // 8 % 8 if k % 8 == 0 else k + 8)])
                                     for k in range(offset, offset+8)])
                    advance()
                    learner.update(snapshot, rng, (8,))
                    advance()
                    gauges = session.ledger.stats()
                    waiting.append(gauges["pending"])
                    ages.append(gauges["oldest_age"])
                cut = perf_counter()
                drain()
                end = perf_counter()
                counts = session.stats()
                outcomes = {k: counts[k] - initial[k] for k in ("groups", "programs", "checked", "used")}
                outcomes.update(pending=counts["pending"], entries=sorted(session.publisher.training().entry_ids))
                expected = dict(groups=128, programs=128, checked=16, used=128, pending=0, entries=sorted(rows))
                return Result(dict(active_s=end-start, drain_s=end-cut, waiting=waiting,
                                   age=ages, calls=counts["guest_calls"]-initial["guest_calls"]),
                              outcomes, expected)
            finally:
                pool.close()


if __name__ == "__main__":
    torch.set_num_threads(1)
    tests = list(paired(["overlap"], ("1", "4", "8")))
    if sys.argv[1:] == ["check"]:
        for arm in tests[0].order:
            result = execute(tests[0], arm)
            print(result, flush=True)
            assert result.expected == result.outcomes
    else:
        pins = {p.name: capture.file_digest(p) for p in
                [Path(__file__), ROOT/"tests/fixtures/catalog.py", Path(__file__).with_name("store_controls.py"),
                 Path(_native.__file__), *sorted((ROOT/"src/oeis_learn").glob("*.py"))]}
        receipts = dict(catalog=capture.digest(panel()), code=pins, guest=evaluation.address(_native.guest_bytes()),
                        features="CPU release", model="fresh CPU per seed", panel=capture.digest(SOURCE),
                        split="16 repeated matches, 112 distinct misses")
        result = run(Path(sys.argv[1]), receipts, dict(workers=[1, 1, 1]), tests, execute)
        print({k: result[k] for k in ("pending", "unsafe", "timing_pairs")})
