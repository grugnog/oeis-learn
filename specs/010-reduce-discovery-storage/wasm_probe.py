"""Compare storage and reads for a toy module in three in-memory layouts."""

import json
import sqlite3
import statistics
import time
from contextlib import closing

ROWS = 4096
DRAWS = 64
REPEATS = 12


def module(value):
    """A valid () -> i32 function exported as f, with a one-byte signed literal."""
    if not 0 <= value < 64:
        raise ValueError("expected a nonnegative one-byte signed literal")
    return bytes.fromhex(
        "0061736d01000000 0105016000017f 03020100 07050101660000 0a0601040041"
    ) + bytes((value, 11))


def setup(db):
    db.execute("PRAGMA page_size=4096")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE program(id INTEGER PRIMARY KEY, code BLOB NOT NULL UNIQUE)")
    db.execute("CREATE TABLE attempt(id INTEGER PRIMARY KEY, program INTEGER REFERENCES program)")
    db.executemany("INSERT INTO program VALUES(?,?)", ((i, module(i)) for i in range(DRAWS)))
    db.executemany("INSERT INTO attempt VALUES(?,?)", ((i, i % DRAWS) for i in range(ROWS)))
    db.commit()


def prepare(db, variant):
    if variant == "shared":
        setup(db)
        return "SELECT a.id,p.code FROM attempt a JOIN program p ON p.id=a.program ORDER BY a.id"
    db.execute("PRAGMA page_size=4096")
    db.execute("CREATE TABLE attempt(id INTEGER PRIMARY KEY, code NOT NULL)")
    modules = [module(i) for i in range(DRAWS)]
    if variant == "json":
        modules = [json.dumps(list(b), separators=(",", ":")) for b in modules]
    db.executemany("INSERT INTO attempt VALUES(?,?)", ((i, modules[i % DRAWS]) for i in range(ROWS)))
    db.commit()
    return "SELECT id,code FROM attempt ORDER BY id"


def main():
    variants = ("json", "blob", "shared")
    with closing(sqlite3.connect(":memory:")) as db1, closing(
        sqlite3.connect(":memory:")
    ) as db2, closing(sqlite3.connect(":memory:")) as db3:
        layouts = {v: (db, prepare(db, v)) for v, db in zip(variants, (db1, db2, db3), strict=True)}
        expected = [(i, module(i % DRAWS)) for i in range(ROWS)]
        samples = {v: [] for v in variants}
        for run in range(REPEATS + 1):
            for v in (variants if run % 2 else reversed(variants)):
                db, query = layouts[v]
                start = time.process_time_ns()
                if v == "json":
                    result = [(i, bytes(json.loads(raw))) for i, raw in db.execute(query)]
                else:
                    result = list(db.execute(query))
                elapsed = time.process_time_ns() - start
                if result != expected:
                    raise ValueError("changed executable or occurrence")
                del result
                if run:
                    samples[v].append(elapsed / 1e6)
        print(f"SQLite {sqlite3.sqlite_version}, {ROWS} reads, {DRAWS} distinct modules")
        for v, (db, _) in layouts.items():
            size = db.execute("PRAGMA page_count").fetchone()[0] * 4096
            print(f"{v:6} {size:7} bytes, median CPU {statistics.median(samples[v]):.3f} ms")


if __name__ == "__main__":
    main()
