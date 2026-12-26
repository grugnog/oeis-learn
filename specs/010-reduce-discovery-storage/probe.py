"""Reproduce the storage arithmetic in research.md with Python's standard library.

This isolates one format-6 field in private in-memory SQLite databases.
It never opens a save and does not benchmark the production importer.
"""

import hashlib
import json
import sqlite3
import zlib
from contextlib import closing


EVENTS = 256
WIDTH = 5000


def layout(case, event):
    if case == "shared":
        positions = range(WIDTH)
    else:
        # Every event starts at a different negative index. The last value
        # is deliberately larger than a machine integer.
        offset = -event - 1
        positions = [offset + i + i // 31 for i in range(WIDTH - 1)]
        positions.append(10**50 + event)
    return json.dumps(list(map(str, positions)), separators=(",", ":")).encode()


def measure(case, variant):
    shared = layout("shared", 0)

    def original(event):
        return shared if case == "shared" else layout(case, event)

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA foreign_keys=ON")
        if variant == "inline":
            db.execute("CREATE TABLE inline_event(id INTEGER PRIMARY KEY, value BLOB NOT NULL)")
            db.executemany("INSERT INTO inline_event VALUES(?,?)",
                           ((i, original(i)) for i in range(EVENTS)))
            query = "SELECT id,value FROM inline_event ORDER BY id"
        else:
            db.execute("CREATE TABLE obj(id INTEGER PRIMARY KEY, digest BLOB UNIQUE, value BLOB)")
            db.execute("CREATE TABLE event(id INTEGER PRIMARY KEY, ref INTEGER REFERENCES obj)")
            for i in range(EVENTS):
                raw = original(i)
                digest = hashlib.sha256(raw).digest()
                row = db.execute("SELECT id,value FROM obj WHERE digest=?", (digest,)).fetchone()
                if row is None:
                    value = zlib.compress(raw, 1) if variant == "compressed" else raw
                    ref = db.execute("INSERT INTO obj(digest,value) VALUES(?,?)",
                                     (digest, value)).lastrowid
                else:
                    ref, value = row
                    if unpack(variant, value) != raw:
                        raise ValueError("conflicting object")
                db.execute("INSERT INTO event VALUES(?,?)", (i, ref))
            query = "SELECT e.id,o.value FROM event e JOIN obj o ON e.ref=o.id ORDER BY e.id"
        db.commit()
        for expected, (i, value) in zip(range(EVENTS), db.execute(query), strict=True):
            if i != expected or unpack(variant, value) != original(i):
                raise ValueError("round trip changed an occurrence")
        return db.execute("PRAGMA page_count").fetchone()[0] * db.execute(
            "PRAGMA page_size").fetchone()[0]


def unpack(variant, value):
    return zlib.decompress(value) if variant == "compressed" else value


def main():
    seconds = 11907.89 - 10012.50
    events = 436289 - 396189
    remaining = 29970545 - 436289
    slope = (24939197448 - 22586910136) / events
    print(f"{events / seconds:.2f} events/s, {slope / 1024:.2f} KiB/event, "
          f"{(11492.940 - 9632.124) / seconds:.2%} publication")
    print(f"Unchanged slope stress case {(24939197448 + slope * remaining) / 2**40:.2f} TiB")
    print(f"Free per remaining event before reserve {888625369088 / remaining / 1024:.2f} KiB")
    print(f"SQLite {sqlite3.sqlite_version}, {EVENTS} events, {WIDTH} indices/event")
    print("case       inline     shared     shared+zlib1 (bytes including schema)")
    for case in ("shared", "unique"):
        sizes = [measure(case, variant) for variant in ("inline", "shared", "compressed")]
        print(f"{case:8} " + " ".join(f"{size:10}" for size in sizes))


if __name__ == "__main__":
    main()
