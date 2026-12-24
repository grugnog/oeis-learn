"""Control worker count, continuation traffic and reuse on a shared multi-hit panel."""

import json
import sys
import tempfile
import time
from pathlib import Path

from replay import Result, Unit, capture, run
from oeis_learn import _native, attribution, evaluation, matching, native_workers

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests"))
from fixtures.catalog import fixture_catalog

ARMS = ("owner", "slices", "no-cache", "spill", "one", "three")
PROGRAMS = ("$index", "(int 1)", "(add $index $index)")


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
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        catalog = fixture_catalog(root)(rows)
        state = root / "state"
        with evaluation.FittedReplay(catalog, state, slice_limit=limit, max_pending=4) as replay:
            for wave, name in enumerate(("cold", "warm")):
                before = replay.stats()
                if arm == "no-cache" and wave:
                    replay.index = replay.worker.index = _native.CatalogIndex(
                        replay.worker_args[2], replay.worker_args[3], cache_bytes=0, cache_entries=0)
                    replay.worker.store.db.execute("DELETE FROM completed")
                    replay.worker.store.hot.clear()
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
                        reply = replay.execute(lease)
                        path = replay.spool / "trial"
                        maximum = native_workers.MAX
                        try:
                            native_workers.MAX = 1
                            assert native_workers.stage_frames(path, reply) is None
                        finally:
                            native_workers.MAX = maximum
                        work["staged_bytes"] += path.stat().st_size
                        replay.receive(lease, native_workers.read_frames(path))
                        path.unlink()
                else:
                    replay.drain(workers=workers)
                replay.claim = original
                duration = time.perf_counter() - start
                after = replay.stats()
                work[name] = dict(after - before, groups=groups, seconds=duration, fits_s=18/duration)
            start = time.perf_counter()
            replay.save({"model": unit.seed})
            work["save_s"] = time.perf_counter() - start
        start = time.perf_counter()
        with evaluation.FittedReplay(catalog, state, restore=True) as restored:
            work["restore_s"] = time.perf_counter() - start
            actual = dict(entries=restored.publisher.training().entry_ids, pending=restored.ledger.pending(),
                          model=restored.saved["model"], seen=restored.db.execute(
                              "SELECT count(*) FROM proposals_seen").fetchone()[0])
    return Result(work, actual, dict(entries=expected, pending=0, model=unit.seed, seen=36))


if __name__ == "__main__":
    files = [Path(m.__file__) for m in (evaluation, matching, native_workers, _native)] + [
        Path(__file__), ROOT / "tests/fixtures/catalog.py"]
    pins = dict(code=[capture.file_digest(p) for p in files], catalog=capture.digest(fixture()),
                model=None, guest=evaluation.address(_native.guest_bytes()), features="release CPU",
                split=matching.SPLIT, panel=capture.digest(PROGRAMS))
    units = [Unit("multi-hit", seed, ARMS if seed == 1 else ARMS[::-1]) for seed in (1, 2)]
    result = run(Path(sys.argv[1]), pins, dict(scope="full original with process startup"), units, execute)
    print(json.dumps({k: result[k] for k in ("unsafe", "pending", "timing_pairs", "retry_timing")}))
