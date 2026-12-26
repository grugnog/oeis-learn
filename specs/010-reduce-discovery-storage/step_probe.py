"""Measure only the repeated learning boundary in synthetic SQLite step rows."""

import random
import sqlite3
import statistics
import struct
import time
from contextlib import closing

STEPS = 65_536
SNAPSHOT = "0123456789abcdef" * 4
EPOCH = 3
BASE = """CREATE TABLE learning_steps(
    step INTEGER PRIMARY KEY, consumed INTEGER NOT NULL, produced INTEGER NOT NULL,
    {} generation INTEGER NOT NULL, draws BLOB NOT NULL, refs BLOB NOT NULL)"""
BOUNDARY = "snapshot TEXT NOT NULL, epoch INTEGER NOT NULL"
HEADER = f"CREATE TABLE boundary(id INTEGER PRIMARY KEY CHECK(id=1), {BOUNDARY})"


def row(i):
    return (i, i - 1, i, SNAPSHOT, EPOCH, 1 + i // 1024,
            bytes((1, 1)), struct.pack(">qq", i % 256 + 1, (i + 7) % 256 + 1))


def measure(compact, original, reduced, lookups):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute(BASE.format("" if compact else BOUNDARY + ","))
        if compact:
            db.execute(HEADER)
            db.execute("INSERT INTO boundary VALUES(1,?,?)", (SNAPSHOT, EPOCH))
            db.commit()
            query = """SELECT step,consumed,produced,snapshot,epoch,generation,draws,refs
                       FROM boundary CROSS JOIN learning_steps WHERE id=1"""
            lookup = query + " AND step=?"
            insert = "INSERT INTO learning_steps VALUES(?,?,?,?,?,?)"
        else:
            query = "SELECT * FROM learning_steps"
            lookup = query + " WHERE step=?"
            insert = "INSERT INTO learning_steps VALUES(?,?,?,?,?,?,?,?)"
        start = time.process_time_ns()
        db.executemany(insert, reduced if compact else original)
        db.commit()
        write = time.process_time_ns() - start
        size = db.execute("PRAGMA page_count").fetchone()[0] * 4096
        start = time.process_time_ns()
        loaded = [db.execute(lookup, (i,)).fetchone() for i in lookups]
        read = time.process_time_ns() - start
        if loaded != [original[i - 1] for i in lookups]:
            raise ValueError("point lookup changed")
        for expected, actual in zip(original, db.execute(query + " ORDER BY step"), strict=True):
            if expected != actual:
                raise ValueError("step changed")
        return size, write / 1e6, read / 1e6


def main():
    original = [row(i) for i in range(1, STEPS + 1)]
    reduced = [r[:3] + r[5:] for r in original]
    lookups = random.Random(10).sample(range(1, STEPS + 1), 4096)
    samples = {False: [], True: []}
    for n in range(9):
        for compact in ((False, True) if n % 2 else (True, False)):
            result = measure(compact, original, reduced, lookups)
            if n:
                samples[compact].append(result)
    print(f"SQLite {sqlite3.sqlite_version}, {STEPS} steps, {len(lookups)} point reads")
    for compact, label in [(False, "repeated"), (True, "header")]:
        sizes, writes, reads = zip(*samples[compact])
        if len(set(sizes)) != 1:
            raise ValueError("unstable page allocation")
        print(f"{label}: {sizes[0]} bytes, median write {statistics.median(writes):.3f} ms, "
              f"read {statistics.median(reads):.3f} ms")


if __name__ == "__main__":
    main()
