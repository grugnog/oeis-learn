"""Private selection and transport components. Every invocation uses a fresh root.

Run under one installed wheel, alone. In a verification pass use --verify,
which checks the same invariants on a reduced fixture without publishing times.
"""
import argparse
from collections import Counter, deque
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
from queue import Empty
import resource
import time

from oeis_learn import _native, native_workers
from oeis_learn.obligations import Lease, WorkLedger


def clocks():
    return time.monotonic_ns(), time.process_time_ns()


def record(counts, name, start):
    for field, high, low in zip(("wall_ns", "cpu_ns"), clocks(), start, strict=True):
        counts[f"{name}_{field}"] += high - low


def schedule(root, verify, order):
    # Same logical events and commit boundaries for both projections. The
    # index never supplies an authoritative claim, even in the trial.
    path = root / "current.sqlite"
    db = _native.Store(path)
    counts, trace, held = Counter(), [], deque()
    n, steps = (72, 48) if verify else (2048, 1024)
    queues = ("fresh", "group", "check", "rare", "maintenance")
    try:
        ledger = WorkLedger(db)
        db.execute("CREATE TABLE review_runnable(id TEXT,work TEXT PRIMARY KEY)")
        db.execute("BEGIN")
        for number in range(n):
            queue = queues[number % len(queues)]
            ident = f"w{number:05d}"
            # A common executable blocks many heads. Other groups have a
            # mix of older check siblings and independently runnable peers.
            execution = number % 43 if number % 3 else 0
            ledger.submit(ident, b"snapshot", [(0, 10)], queue=queue,
                          results=(b"shared", b"shared"), execution_key=str(execution).encode())
            if queue == "maintenance" and number % 2:
                db.execute("INSERT INTO review_runnable VALUES('review',?)", (ident,))
        db.commit()
        start = clocks()
        index = _native.ReadyIndex(db)
        record(counts, "build", start)
        batches = Counter()
        for step in range(steps):
            if step == steps // 2:
                before = clocks()
                db.close()
                db = _native.Store(path)
                ledger = WorkLedger(db)
                assert ledger.recover() == len(held)
                held.clear()
                record(counts, "reopen", before)
                start = clocks()
                index = _native.ReadyIndex(db)
                record(counts, "rebuild", start)
            only = "review" if step % 31 == 3 else None
            turn = ledger._clock()[1]
            choices = {}
            # Alternate call order to avoid always warming SQL first.
            for name in (("sql", "index") if (order + step) % 2 == 0 else ("index", "sql")):
                start = clocks()
                choices[name] = (_native.sql_ready(db, turn, True, only) if name == "sql"
                                 else index.select(turn, True, only))
                record(counts, name, start)
            assert choices["sql"] == choices["index"], (step, turn, choices)
            db.execute("BEGIN")
            lease = ledger.claim("checker", review=True, only_review=only)
            assert (lease.work_id if lease else None) == choices["sql"]
            trace.append([turn, choices["sql"]])
            if step % 29 == 0:
                db.rollback()
                counts["rollbacks"] += 1
                assert index.select(turn, True, only) == choices["sql"]
                continue
            touched = []
            if lease:
                held.append(lease)
                touched.append(lease.work_id)
                counts["claims"] += 1
                counts[f"claimed_{lease.queue}"] += 1
            if len(held) >= 8 or not lease and held:
                oldest = held.popleft()
                touched.append(oldest.work_id)
                if step % 13 == 0:
                    ledger.finish(oldest)
                elif step % 19 == 0:
                    ledger.interrupt(oldest)
                else:
                    ledger.yield_work(oldest, cursor=oldest.cursor + 1)
            db.commit()
            if touched:
                start = clocks()
                index.refresh(db, touched)
                record(counts, "refresh", start)
                batches[len(touched)] += 1
            if step % 64 == 0:
                rebuilt = _native.ReadyIndex(db)
                for priority in range(6):
                    for review in (None, "review", "paused"):
                        sql = _native.sql_ready(db, priority, True, review)
                        assert sql == rebuilt.select(priority, True, review) == index.select(priority, True, review)
        assert all(counts[f"claimed_{q}"] > 0 for q in queues)
        return dict(trace=hashlib.sha256(json.dumps(trace).encode()).hexdigest(), owners=n, steps=steps,
                    indexes=dict(refresh_batch_sizes=dict(batches)), results=counts,
                    sqlite_page_count=db.execute("PRAGMA page_count").fetchone()[0],
                    sqlite_page_size=db.execute("PRAGMA page_size").fetchone()[0],
                    balances=ledger.stats())
    finally:
        db.close()


class ByteCounter:
    def __init__(self, sock):
        self.sock, self.sent = sock, 0

    def recv(self, *args):
        return self.sock.recv(*args)

    def sendall(self, block):
        self.sock.sendall(block)
        self.sent += len(block)

    def close(self):
        self.sock.close()


def worker(pipe, catalog, handler):
    """Isolated sender with a separate, untimed control request for totals."""
    pipe.socket = ByteCounter(pipe.socket)
    counts = Counter()
    while True:
        stage, (job,), _ = pipe.recv()
        cursor = job["cursor"]
        pipe.send(("started", cursor, time.monotonic_ns()))
        if stage == "fast":
            if cursor == -1:
                pipe.send(("done", [None], time.monotonic_ns()))
                pipe.socket.sent = 0
            elif cursor == -2:
                counts["peak_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                pipe.send(("done", [dict(counts)], time.monotonic_ns()))
            else:
                # Leave a started request for an independently deliverable stop.
                time.sleep(300)
            continue
        start = clocks()
        payload = bytes([cursor % 251]) * job["size"]
        frames = native_workers.frame_advance(job["lease"], payload, staging=job["path"])
        record(counts, "prepare", start)
        stamp = time.monotonic_ns()
        before = pipe.socket.sent
        start = clocks()
        pipe.send(("done", [frames], stamp))
        record(counts, "encode_send", start)
        counts["completion_bytes"] += pipe.socket.sent - before
        counts["spilled"] += int(frames is None)
        counts["replies"] += 1
        counts["total_wire_bytes"] = pipe.socket.sent


def next_event(ep, expected):
    until = time.monotonic() + 60
    while time.monotonic() < until:
        try:
            kind, data, _ = ep.get(.25)
        except Empty:
            continue
        assert kind == expected, (kind, expected)
        return data
    raise RuntimeError("worker did not return a complete member")


def wire(root, verify, mode):
    io = _native.Supervisor()
    ep = native_workers.Endpoint(io, worker, None, None)
    try:
        counts, evidence = Counter(), hashlib.sha256()
        ep.send("fast", [{"cursor": -1}], wall=300)
        assert next_event(ep, "started") == -1
        next_event(ep, "done")
        sizes = [256, 8192, (1 << 20) + 3, 17 << 20] if verify else [
            *([256, 2048, 8192, 32768] * 24), *([128 << 10, (1 << 20) + 3] * 8), 17 << 20]
        jobs = [dict(cursor=i, size=size, path=root / f"spill-{i}",
                     lease=Lease(f"check-{i}", b"policy", "check", ((0, 1),), i, (),
                                 "pool", "leased", "claim", i + 1, 1, 1, 256, 0))
                for i, size in enumerate(sizes)]
        start = clocks()
        for first in range(0, len(jobs), 8):
            batch = jobs[first:first + 8]
            ep.send("evaluation", batch, wall=300, wire=mode)
            if first == 0:
                try:
                    ep.send("evaluation", batch, wall=300, wire=mode)
                except BufferError:
                    counts["blocked_dispatch"] += 1
                else:
                    raise AssertionError("busy seat accepted more work")
            for job in batch:
                assert next_event(ep, "started") == job["cursor"]
                (answer,) = next_event(ep, "done")
                if answer is None:
                    counts["spill_bytes"] += job["path"].stat().st_size
                    answer = native_workers.read_frames(job["path"])
                else:
                    assert isinstance(answer, _native.PreparedAdvance if mode else list)

                def persist(payload, checksum):
                    assert len(payload) == job["size"]
                    evidence.update(payload)
                    evidence.update(checksum)
                    return checksum

                native_workers.receive_advance(job["lease"], answer, persist)
                job["path"].unlink(missing_ok=True)
                counts["payload_bytes"] += job["size"]
                counts["received"] += 1
        record(counts, "interval", start)
        ep.send("fast", [{"cursor": -2}], wall=300)
        assert next_event(ep, "started") == -2
        (sender,) = next_event(ep, "done")
        assert sender["replies"] == counts["received"] == len(sizes)
        assert sender["spilled"] == 1 and not ep.requests
        ep.send("fast", [{"cursor": -3}], wall=300)
        assert next_event(ep, "started") == -3
        start = clocks()
        ep.stop()
        record(counts, "cancel", start)
        return dict(mode=mode, trace=evidence.hexdigest(), results=counts, sender=sender)
    finally:
        ep.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("case", choices=("schedule", "wire"))
    parser.add_argument("variant", type=int, choices=range(3))
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    root = args.directory.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.environ.update(TMPDIR=str(root), XDG_CACHE_HOME=str(root))
    run = schedule if args.case == "schedule" else wire
    result = run(root, args.verify, args.variant)
    result.update(case=args.case, variant=args.variant, build=_native.build_revision(),
                  driver=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    if args.verify:
        for group in ("results", "sender"):
            for key in list(result.get(group, {})):
                if key.endswith(("_ns", "_kib")):
                    del result[group][key]
    else:
        result["peak_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    partial = root / "trial.partial"
    partial.write_text(json.dumps(result, sort_keys=True))
    partial.replace(root / "trial.json")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    # Multiprocessing bootstrap imports a module, never a __main__ function.
    import worker_trials
    worker_trials.main()
