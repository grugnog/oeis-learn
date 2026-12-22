"""CPU-only replay of tested-cache arrivals against fresh private WAL databases."""

import json
import os
import sqlite3
from collections import Counter
from contextlib import closing, suppress
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns, sleep

from oeis_learn.tested import TestedStore, encode
from scripts.profile_report import capacity

from . import cache

# Rounded counts per 3.13 s of the 17 short HIP application windows.
# Treat each miss as one publishable result. The archive lacks timestamps.
MIX = {
    "comparison": (75, 52),
    "qualification": (33, 128),
    "extension": (7, 9),
    "loop_witness": (5, 3),
}
LOADS = ("sparse", "mixed", "burst")


def _order(row):
    # The qualification key embeds a stamp of the new fixture file. Order
    # these records by unique prompt entry. Never alter a stored identity.
    stage, key, _ = row
    if stage == "qualification":
        return key[1]["entry"]
    if stage == "extension":
        return key[3]["entry"]
    return sha256(encode(key)).hexdigest()


def _fixtures(root):
    """Exercise real encoders and independently checked, settled records."""
    from oeis_learn import _native

    from ..cache_trial.admission_cases import _IDENTITY, _LOOP
    from ..trial_fixtures import fixture_catalog

    terms = {}
    for i in range(1, 111):
        size = 32 if i <= 12 else (20, 100, 1000, 1000, 10001)[i % 5]
        start = i if i <= 12 else -i
        terms[f"A{i:06}"] = [(n, n) for n in range(start, start + size)]
    catalog = fixture_catalog(root)(terms)
    reader = _native.CatalogReader(str(catalog))
    jobs = []
    for i, entry in enumerate(terms, 1):
        structure = _LOOP if i <= 12 else _IDENTITY
        job = {
            "prompt": json.loads(reader.prompt(entry)),
            "fit": {"structure": structure, "assignment": []},
            "executable": json.loads(_native.frozen_package(structure, [])),
            "cursor": i,
        }
        jobs.append(("admit", job))
    cases = {"revision": reader.revision, "jobs": jobs}
    rows, source = cache._records(cases, catalog, root / "source")
    rows.sort(key=_order)
    return rows, source


def _workload(rows):
    rng = Random(262)
    seed, work = [], []
    for stage, (writes, hits) in MIX.items():
        records = [row for row in rows if row[0] == stage]
        if len(records) <= writes:
            raise ValueError(f"insufficient {stage} records")
        rng.shuffle(records)
        old = records[writes:]
        seed.extend(old)
        work.extend((True, row) for row in records[:writes])
        work.extend((False, old[i % len(old)]) for i in range(hits))
    rng.shuffle(work)
    return seed, work


def _arrivals(load, count):
    # Keep work and order fixed, vary only release offsets. The mixed
    # offsets are a Poisson process conditioned on a fixed event count.
    duration = count * 10_050_000
    if load == "sparse":
        return list(range(0, duration, 10_050_000))
    if load == "mixed":
        rng = Random(262)
        return sorted(rng.randrange(duration) for _ in range(count))
    if load == "burst":
        return [0] * count
    raise ValueError("unknown arrival pattern")


def _check(db):
    if db.execute("PRAGMA journal_mode").fetchone() != ("wal",) or (
        db.execute("PRAGMA synchronous").fetchone() != (2,)
    ):
        raise ValueError("expected WAL and FULL synchronous commits")


def _exercise(store, events, start):
    reads, writes, lag, completion = [], [], [], []
    cpu = process_time_ns()
    for offset, (publish, (stage, identity, value)) in events:
        due = start + offset
        delay = due - monotonic_ns()
        if delay > 0:
            sleep(delay / 1e9)
        t = monotonic_ns()
        lag.append(t - due)
        actual = store.get(stage, identity)
        reads.append(monotonic_ns() - t)
        if publish:
            if actual is not None:
                raise ValueError("expected a miss before publication")
            t = monotonic_ns()
            actual = store.put(stage, identity, value)
            writes.append(monotonic_ns() - t)
        completion.append(monotonic_ns() - due)
        if value != actual:
            raise ValueError("worker observed different evidence")
    counts = Counter()
    for key, count in store.stats.items():
        counts[key.split(".")[-1]] += count
    hits = counts["durable_hits"] + counts["hot_hits"]
    if counts["misses"] != len(writes) or hits != len(reads) - len(writes):
        raise ValueError("cache outcomes do not balance")
    return {
        "start": start,
        "end": monotonic_ns(),
        "cpu": process_time_ns() - cpu,
        "read": reads,
        "write": writes,
        "lag": lag,
        "completion": completion,
        "hot_bytes": store.size,
        "hot_hits": counts["hot_hits"],
        "durable_hits": counts["durable_hits"],
    }


def _worker(pipe, work, rank, workers):
    shard = work[rank::workers]
    while settings := pipe.recv():
        path, dedicated, load = settings
        offsets = _arrivals(load, len(work))[rank::workers]
        with closing(TestedStore(path)) as store:
            _check(store.db)
            if dedicated:
                store.db = cache._DirectReader(store.db, pipe)
            pipe.send(("ready", os.getpid()))
            pipe.send(_exercise(store, zip(offsets, shard, strict=True), pipe.recv()))
            pipe.recv()
        pipe.send(("closed", os.getpid()))


def _barrier(peers, expected):
    pids = []
    for peer in peers:
        if not peer.poll(60):
            raise TimeoutError(f"cache worker did not signal {expected}")
        event, pid = peer.recv()
        if event != expected:
            raise RuntimeError(f"cache worker did not signal {expected}")
        pids.append(pid)
    return pids


def _cpu_sample(pids, proc=Path("/proc")):
    """Read cumulative counters at the barriers, outside the operation timers."""
    stats = capacity(None)
    sample = {
        k: stats[k]
        for k in (
            "cgroup_nr_periods",
            "cgroup_nr_throttled",
            "cgroup_usage_usec",
            "cgroup_throttled_usec",
        )
        if k in stats
    }
    with suppress(OSError, ValueError, IndexError), (proc / "stat").open() as stream:
        ticks = list(map(int, stream.readline().split()[1:9]))
        sample.update(total_ticks=sum(ticks), steal_ticks=ticks[7], iowait_ticks=ticks[4])
    with suppress(OSError, ValueError, IndexError):
        sample["runnable_ns"] = sum(
            int((proc / str(pid) / "schedstat").read_text().split()[1]) for pid in pids
        )
    return sample


def _arm(peers, path, seed, load, dedicated):
    with closing(TestedStore(path, entries=0)) as owner:
        _check(owner.db)
        with owner.db:
            owner.db.execute("BEGIN IMMEDIATE")
            for row in seed:
                owner.put(*row)
    start = monotonic_ns()
    with closing(TestedStore(path, entries=0)) as owner:
        _check(owner.db)
        for peer in peers:
            peer.send((path, dedicated, load))
        pids = [os.getpid(), *_barrier(peers, "ready")]
        setup = monotonic_ns() - start
        before = _cpu_sample(pids)
        metrics = cache._phase(peers, owner.db if dedicated else None, scheduled=True)
        after = _cpu_sample(pids)
        stop = monotonic_ns()
        for peer in peers:
            peer.send("stop")
        _barrier(peers, "closed")
    return dict(
        metrics,
        cpu_context={
            k: after[k] - before[k] for k in before.keys() & after.keys() if after[k] >= before[k]
        },
        setup_ns=setup,
        shutdown_ns=monotonic_ns() - stop,
        synchronous=2,
        load=load,
        dedicated=dedicated,
    )


def _panel(seed, work, *, workers=12, repeats=4):
    rows = seed + [row for publish, row in work if publish]
    results = []
    order = [(load, d) for load in LOADS for d in (False, True)]
    with cache._clients(work, workers, target=_worker) as peers:
        for repeat in range(repeats):
            for load, dedicated in order:
                with TemporaryDirectory() as scratch:
                    path = Path(scratch, "private")
                    arm = _arm(peers, path, seed, load, dedicated)
                    cache._verify(path, rows)
                    results.append(dict(arm, repeat=repeat))
            order.reverse()
    return results


def run():
    with TemporaryDirectory() as scratch:
        rows, source = _fixtures(Path(scratch))
    seed, work = _workload(rows)
    schedule = [(write, row[0], _order(row)) for write, row in work]
    source["schedule"] = sha256(encode(schedule)).hexdigest()
    start = monotonic_ns()
    arms = _panel(seed, work)
    return dict(
        source,
        sqlite=sqlite3.sqlite_version,
        seeded=len(seed),
        workers=12,
        arms=arms,
        panel_ns=monotonic_ns() - start,
    )


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
