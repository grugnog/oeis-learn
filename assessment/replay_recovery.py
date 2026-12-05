"""Time the two recovery reads on the same published archive prefix, without opening a writer."""

import argparse
import hashlib
import json
import sqlite3
import time
import tracemalloc
from contextlib import closing
from pathlib import Path


def measure(db, generation, rows, rounds, *, retained=False):
    tail = " WHERE d.generation<=? ORDER BY d.generation,d.rowid LIMIT ?"
    discoveries = " FROM discoveries d"
    seals = " LEFT JOIN evidence_seals s USING(revision,entry,structure)"
    tags = " LEFT JOIN solution_tags t USING(revision,entry,structure)"
    args = generation, rows
    expected = None
    for repeat in range(rounds):
        for joined in ((False, True) if repeat % 2 == 0 else (True, False)):
            if retained:
                tracemalloc.start()
            examples, origins = {}, {}
            start = time.monotonic()
            seal_hash, tag_hash = hashlib.sha256(), hashlib.sha256()
            fields = ",t.first_solution,t.record" if joined else ""
            count = 0
            for row in db.execute("SELECT d.*,s.digest" + fields + discoveries + seals + (tags if joined else "") + tail, args):
                seal_hash.update(row[12].encode())
                if retained:
                    examples.setdefault(row[1], {})[row[2]] = None
                    if joined:
                        origins[row[1], row[2]] = None
                if joined:
                    tag_hash.update(json.dumps((row[1], row[2], *row[13:])).encode())
                count += 1
            if not joined:
                for row in db.execute("SELECT d.entry,d.structure,t.first_solution,t.record" + discoveries + tags + tail, args):
                    tag_hash.update(json.dumps(row).encode())
                    if retained:
                        origins[row[0], row[1]] = None
            fingerprint = count, seal_hash.hexdigest(), tag_hash.hexdigest()
            if expected is not None and fingerprint != expected:
                raise ValueError("recovery evidence or tag order changed")
            expected = fingerprint
            memory = {}
            if retained:
                memory["retained_key_bytes"] = tracemalloc.get_traced_memory()[0]
                tracemalloc.stop()
            yield dict(**memory, round=repeat + 1, joined=joined, rows=count, seconds=time.monotonic() - start,
                       seals_sha256=fingerprint[1], tags_sha256=fingerprint[2])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--generation", required=True, type=int)
    parser.add_argument("--rows", type=int, default=16384)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--retained-keys", action="store_true", help="measure allocated key memory separately from wall timing")
    args = parser.parse_args()
    if min(args.rows, args.rounds, args.generation) < 1:
        parser.error("supply positive bounds")
    with closing(sqlite3.connect(args.archive.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("""SELECT 1 FROM generations WHERE id=? AND summary IS NOT NULL
                AND id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)""", (args.generation,)).fetchone():
            raise ValueError("missing published generation")
        with db:
            db.execute("BEGIN")
            if not args.retained_keys:
                for _ in measure(db, args.generation, args.rows, 1):
                    pass  # Warm both access patterns on the same snapshot before comparing them.
            for result in measure(db, args.generation, args.rows, args.rounds, retained=args.retained_keys):
                print(json.dumps(result), flush=True)
