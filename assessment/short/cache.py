"""Replay independently checked admission records on disposable SQLite databases."""

import json
from collections import Counter
from contextlib import closing, contextmanager
from hashlib import sha256
from multiprocessing import get_context
from multiprocessing.connection import wait
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns, thread_time_ns
from types import SimpleNamespace

from oeis_learn.tested import TestedStore, encode

CAPACITIES = ((0, 8 << 20), (256, 8 << 20), (1024, 32 << 20))


def _records(cases, catalog, path):
    from oeis_learn import _native
    from oeis_learn.workers import audit_job

    from ..trial_checks import audit_check

    reader = _native.CatalogReader(str(catalog))
    if reader.revision != cases["revision"]:
        raise ValueError("wrong cache replay catalog")
    routes = Counter()
    rows = []
    size = 0
    with closing(TestedStore(path, entries=0)) as store:
        for i, (route, job, *_) in enumerate(cases["jobs"]):
            if route not in ("admit", "cross_admit") or routes[route] >= 256:
                continue
            evidence, _ = audit_job(reader, job, cache=store)
            audit_check(reader, route, i, job, evidence)
            routes[route] += 1
            if store.db.total_changes >= 384:
                break
        # The primary key collapses repeated admissions. Only settled,
        # persistable records enter the replay, with a fixed order and bound.
        for key, packed in store.db.execute(
            "SELECT identity,value FROM completed ORDER BY fingerprint,identity LIMIT 384"
        ):
            if size + len(key) + len(packed) > 16 << 20:
                break
            version, stage, identity = json.loads(key)
            value = store.get(stage, identity)
            if version != "tested/v2" or value is None or encode(value) != packed[32:]:
                raise ValueError("invalid source evidence")
            rows.append((stage, identity, value))
            size += len(key) + len(packed)
    if not rows:
        raise ValueError("no settled cache records")
    return rows, {
        "routes": dict(routes),
        "records": len(rows),
        "bytes": size,
        "signature": sha256(encode(rows)).hexdigest(),
        "stages": dict(Counter(stage for stage, *_ in rows)),
    }


def _verify(path, rows):
    with closing(TestedStore(path, entries=0)) as store:
        if (
            store.db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
            or store.db.execute("SELECT count(*) FROM completed").fetchone() != (len(rows),)
            or any(encode(store.get(stage, key)) != encode(value) for stage, key, value in rows)
        ):
            raise ValueError("reopened evidence mismatch")


class _DirectReader:
    """Route mutations to the owner. Keep lookups, validation and reuse local."""

    def __init__(self, db, pipe):
        self.db = db
        self.pipe = pipe
        db.execute("PRAGMA query_only=ON")

    def execute(self, sql, params=()):
        # TestedStore.reject wraps one conditional DELETE. The writer holds
        # BEGIN IMMEDIATE for that statement, never the read-only connection.
        if sql == "BEGIN IMMEDIATE":
            return
        if not sql.startswith(("INSERT", "DELETE")):
            return self.db.execute(sql, params)
        self.pipe.send((sql, params))
        receipt = self.pipe.recv()
        if receipt is not True and receipt != "unchanged":
            raise ValueError("unacknowledged cache write")
        return SimpleNamespace(rowcount=int(receipt is True))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self.db.__exit__(*exc)

    def close(self):
        self.db.close()


def _commit(db, batch, *, strict=True):
    # The original short panel requires disjoint first publications. The
    # writer study also exercises TestedStore's unchanged-row handling.
    receipts = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        for peer, (sql, params) in batch:
            changed = db.execute(sql, params).rowcount
            if changed != 1 and (strict or changed != 0):
                raise ValueError("conflicting cache write")
            receipts.append((peer, True if changed else "unchanged"))
    for peer, result in receipts:
        peer.send(result)


def _exercise(store, rows, warm):
    reads, writes = [], []
    store.stats.clear()
    start, cpu = monotonic_ns(), process_time_ns()
    for stage, identity, value in rows:
        if not warm:
            t = monotonic_ns()
            previous = store.get(stage, identity)
            reads.append(monotonic_ns() - t)
            if previous is not None:
                raise ValueError("expected a cold miss")
            t = monotonic_ns()
            actual = store.put(stage, identity, value)
            writes.append(monotonic_ns() - t)
            if actual != value:
                raise ValueError("cache write drift")
        for _ in range(1 if warm else 2):
            t = monotonic_ns()
            actual = store.get(stage, identity)
            reads.append(monotonic_ns() - t)
            if actual != value:
                raise ValueError("cache read drift")
    counts = Counter()
    for key, value in store.stats.items():
        counts[key.split(".")[-1]] += value
    return {
        "start": start,
        "end": monotonic_ns(),
        "cpu": process_time_ns() - cpu,
        "read": reads,
        "write": writes,
        "hot_bytes": store.size,
        "hot_hits": counts["hot_hits"],
        "durable_hits": counts["durable_hits"],
    }


def _worker(pipe, rows, rank, workers):
    # Stripe publications without collisions. Rotate the warm sweep so every
    # worker sees the full capacity test, starting at a different offset.
    mixed = rows[rank::workers]
    offset = rank * len(rows) // workers
    # A late commit can invalidate an entire local cache on its next
    # hot lookup. Include refill and a further full pass after that.
    warm = (rows[offset:] + rows[:offset]) * 3
    while settings := pipe.recv():
        path, dedicated, entries, budget = settings
        with closing(TestedStore(path, entries=entries, budget=budget)) as store:
            if dedicated:
                store.db = _DirectReader(store.db, pipe)
            pipe.send("ready")
            pipe.recv()
            pipe.send(_exercise(store, mixed, False))
            pipe.recv()
            pipe.send(_exercise(store, warm, True))
        pipe.send("closed")


@contextmanager
def _clients(rows, workers, *, target=_worker):
    ctx = get_context("spawn")
    peers, processes = [], []
    try:
        for rank in range(workers):
            parent, child = ctx.Pipe()
            process = ctx.Process(target=target, args=(child, rows, rank, workers))
            peers.append(parent)
            with child:
                process.start()
            processes.append(process)
        yield peers
        for peer in peers:
            peer.send(None)
        for process in processes:
            process.join()
            if process.exitcode:
                raise RuntimeError(f"cache reader exit {process.exitcode}")
    finally:
        for peer in peers:
            peer.close()
        for process in processes:
            if process.is_alive():
                process.kill()
            process.join()


def _phase(peers, db, *, scheduled=False):
    from ..trial_device import summary_ns

    active = set(peers)
    reports = []
    transactions = 0
    cpu = thread_time_ns()
    start = monotonic_ns() + 10_000_000 if scheduled else "go"
    for peer in peers:
        peer.send(start)
    while active:
        batch = []
        ready = wait(active, timeout=60 if scheduled else None)
        if not ready:
            raise TimeoutError("cache clients stalled")
        for peer in ready:
            msg = peer.recv()
            if isinstance(msg, dict):
                reports.append(msg)
                active.remove(peer)
            else:
                batch.append((peer, msg))
        if batch:
            if db is None:
                raise ValueError("unexpected writer request")
            _commit(db, batch, strict=not scheduled)
            transactions += 1
    owner = thread_time_ns() - cpu
    reads = [t for r in reports for t in r["read"]]
    writes = [t for r in reports for t in r["write"]]
    timing = {}
    if scheduled:
        timing = {
            "completion_ns": summary_ns([t for r in reports for t in r["completion"]]),
            "lag_ns": summary_ns([t for r in reports for t in r["lag"]]),
            "service_ns": sum(reads) + sum(writes),
        }
    return {
        **timing,
        "ns": max(r["end"] for r in reports) - min(r["start"] for r in reports),
        "cpu_ns": owner + sum(r["cpu"] for r in reports),
        "owner_cpu_ns": owner,
        "read": summary_ns(reads),
        "write": summary_ns(writes),
        "hot_hits": sum(r["hot_hits"] for r in reports),
        "hot_bytes": sum(r["hot_bytes"] for r in reports),
        "durable_hits": sum(r["durable_hits"] for r in reports),
        "transactions": transactions if db is not None else len(writes),
    }


def _arm(peers, path, dedicated, entries, budget):
    # The guest's calling thread is the dedicated writer. No worker has
    # more than one outstanding mutation and no writes overlap the warm sweep.
    with closing(TestedStore(path)) as owner:
        for peer in peers:
            peer.send((path, dedicated, entries, budget))
        if any(p.recv() != "ready" for p in peers):
            raise RuntimeError("cache startup failed")
        mixed = _phase(peers, owner.db if dedicated else None)
        warm = _phase(peers, None)
        if any(p.recv() != "closed" for p in peers):
            raise RuntimeError("cache shutdown failed")
        sync = owner.db.execute("PRAGMA synchronous").fetchone()[0]
    return {
        "dedicated": dedicated,
        "entries": entries,
        "budget": budget,
        "synchronous": sync,
        "mixed": mixed,
        "warm": warm,
    }


def run(cases, state, workers, *, catalog, repeats=3):
    """The caller verifies the opening. Never attach to or copy its live tested cache."""
    if any(type(n) is not int or n < 1 for n in (workers, repeats)):
        raise ValueError("invalid cache panel dimensions")
    if Path.cwd().is_relative_to(Path(state).resolve()):
        raise ValueError("cache scratch must be outside the stopped state")
    start = monotonic_ns()
    arms = []
    with TemporaryDirectory(dir=Path.cwd()) as tmp:
        rows, result = _records(cases, catalog, Path(tmp, "source"))
        order = [(d, *capacity) for capacity in CAPACITIES for d in (False, True)]
        with _clients(rows, workers) as peers:
            for repeat in range(repeats):
                for settings in order:
                    with TemporaryDirectory(dir=tmp) as scratch:
                        path = Path(scratch, "trial")
                        arm = _arm(peers, path, *settings)
                        _verify(path, rows)
                        arms.append(dict(arm, repeat=repeat))
                order.reverse()
    return dict(result, workers=workers, arms=arms, ns=monotonic_ns() - start)
