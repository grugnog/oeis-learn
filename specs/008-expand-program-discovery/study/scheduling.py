"""Control worker count, continuation traffic and reuse on a shared multi-hit panel."""

import json
import sys
import tempfile
import time
from contextlib import ExitStack, closing
from pathlib import Path

from replay import Result, Unit, capture, run
from oeis_learn import _native, attribution, evaluation, matching, native_workers

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests"))
from fixtures.catalog import fixture_catalog

ARMS = ("owner", "slices", "no-cache", "spill", "one", "three")
PROGRAMS = ("$index", "(int 1)", "(add $index $index)")


class ColdReader(evaluation.EvaluationWorker):
    def committed(self, evaluation, entries, allowance):
        return {}


def fixture():
    rows, expected = {}, []
    for ordinal in range(1, 100):
        entry = f"A{ordinal:06}"
        pairs = []
        for n in range(80 + ordinal % 23):
            true = (n, 1, n * 2)[ordinal % 3]
            pairs.append((n, true + (n == (1 if ordinal == 1 else 50) and ordinal % 4 == 1)))
        rows[entry] = pairs
        if ordinal % 4 != 1:
            expected.append(entry)
    return rows, expected


def fits(seed, wave):
    for j in range(18):
        source = PROGRAMS[(seed + j) % 3]
        yield dict(run="cohort", cursor=wave * 18 + j, entry="A000001",
                   solver="fast", model_version=seed, policy="model", rng_ref=f"stream/{j}",
                   origin=attribution.origin("model"), structure=f"(program (return {source}))", assignment=[])


def execute(unit, arm):
    rows, expected = fixture()
    limit = 12 if arm == "slices" else 256
    workers = {"three": 3, "one": 1, "slices": 3}.get(arm, 0)
    work = dict(proposals=36, workers=workers, positions_per_slice=limit, oldest=0, peak_bytes=0,
                pressure=0, staged_bytes=0)
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as readers:
        root = Path(tmp)
        catalog = fixture_catalog(root)(rows)
        state = root / "state"
        with evaluation.FittedReplay(catalog, state, slice_limit=limit, max_pending=4) as replay:
            for wave, name in enumerate(("cold", "warm")):
                before = replay.stats()
                if arm == "no-cache" and wave:
                    # Retain proposals and publication history for exactly-once
                    # credit. Exclude every cross-wave shortcut to the answer.
                    # New index, execution pages and verdict store. Read only
                    # work cursors and ownership from the existing publisher.
                    fresh = ColdReader(*replay.worker_args[:4], root / "isolated" / "cache.sqlite",
                                       *replay.worker_args[5:])
                    fresh.publication = replay.worker.publication
                    replay.worker = readers.enter_context(closing(fresh))
                    replay.index = fresh.index
                start = time.perf_counter()
                groups = replay.enqueue(list(fits(unit.seed, wave)))
                original = replay.claim

                def sample(owner="local"):
                    stats = replay.ledger.stats()
                    work["oldest"] = max(work["oldest"], stats["oldest_age"])
                    work["peak_bytes"] = max(work["peak_bytes"], stats["bytes"])
                    work["pressure"] += int(stats["draining"])
                    return original(owner)

                replay.claim = sample
                if arm == "spill":
                    while lease := replay.claim():
                        # Force the production file path at a lower threshold.
                        path = replay.spool / "trial"
                        maximum = native_workers.MAX
                        try:
                            native_workers.MAX = 1
                            frames = replay.worker.advance(lease, staging=path)
                        finally:
                            native_workers.MAX = maximum
                        if frames is not None:
                            raise ValueError("expected staged evaluation frames")
                        size = path.stat().st_size
                        work["staged_bytes"] += size
                        replay.receive(lease, native_workers.read_frames(path), spilled=size)
                        path.unlink()
                else:
                    replay.drain(workers=workers)
                replay.claim = original
                delivered = sum(len(rows) for rows, _ in replay.deliveries())
                duration = time.perf_counter() - start
                after = replay.stats()
                work[name] = dict(after - before, groups=groups, seconds=duration, fits_s=18/duration,
                                  delivered=delivered)
            start = time.perf_counter()
            replay.save({"model": unit.seed})
            work["save_s"] = time.perf_counter() - start
        start = time.perf_counter()
        with evaluation.FittedReplay(catalog, state, restore=True) as restored:
            work["restore_s"] = time.perf_counter() - start
            actual = dict(entries=restored.publisher.training().entry_ids, pending=restored.ledger.pending(),
                          model=restored.saved["model"], seen=restored.db.execute(
                              "SELECT count(*) FROM proposals_seen").fetchone()[0])
    cold, warm = work["cold"], work["warm"]
    if arm == "no-cache":
        actual["control"] = (not warm.get("reused") and warm.get("guest_calls") == cold["guest_calls"]
                             and warm.get("pairs") == cold["pairs"])
    elif arm == "spill":
        actual["control"] = work["staged_bytes"] == cold["spill_bytes"] + warm["spill_bytes"] > 0
    else:
        actual["control"] = warm.get("reused") == cold["checked"]
    actual["delivered"] = cold["delivered"] + warm["delivered"]
    return Result(work, actual, dict(entries=expected, pending=0, model=unit.seed, seen=36,
                                     delivered=36, control=True))


if __name__ == "__main__":
    files = [Path(m.__file__) for m in (evaluation, matching, native_workers, _native)] + [
        Path(__file__), ROOT / "tests/fixtures/catalog.py"]
    pins = dict(code=[capture.file_digest(p) for p in files], catalog=capture.digest(fixture()),
                model=None, guest=evaluation.address(_native.guest_bytes()), features="release CPU",
                split=matching.SPLIT, panel=capture.digest(PROGRAMS))
    units = [Unit("multi-hit", seed, ARMS if seed == 1 else ARMS[::-1]) for seed in (1, 2)]
    result = run(Path(sys.argv[1]), pins, dict(scope="full original with process startup"), units, execute)
    print(json.dumps({k: result[k] for k in ("unsafe", "pending", "timing_pairs", "retry_timing")}))
