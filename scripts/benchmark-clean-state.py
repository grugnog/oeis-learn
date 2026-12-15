#!/usr/bin/env python3
"""Measure the format-6 writer and indexed lookup with repeated selected executables."""

import argparse
import hashlib
import json
import resource
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from oeis_learn import compact, qualification


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=50000)
    parser.add_argument("--batch", type=int, default=128)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--study", type=Path, help="new directory for study 3 reports")
    modes.add_argument("--storage", action="store_true", help="compare private cache layouts and allocated growth")
    parser.add_argument("--cache", type=Path, help="closed tested.sqlite for --storage")
    parser.add_argument("--cache-sample", type=int, help="take the first N cache rows by fingerprint for --storage")
    modes.add_argument("--recovery", action="store_true", help="compare direct and exhaustive recovery on copies")
    parser.add_argument("--state", type=Path, help="stopped compact input for --recovery")
    parser.add_argument("--all-rules", action="store_true", help="exercise the full rule list during disposable recovery")
    parser.add_argument("--reduced", action="store_true", help="diagnostic recovery with default pools and two examples")
    parser.add_argument("--device", choices=("cpu", "hip"), default="cpu")
    parser.add_argument("--fixture", action="store_true", help="use artificial indexed workloads")
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--panel", action="append", default=[], metavar="N=PATH",
                        help="stopped source archive containing exactly N originals")
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 300, 1000, 1200])
    parser.add_argument("--workers", nargs="+", type=int, default=[1, 2, 4])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--originals", type=int)
    parser.add_argument("--arrival", type=float, help="upper bound on arrivals in originals per second")
    parser.add_argument("--backlog", type=int)
    parser.add_argument("--continuation", type=float, help="measured clone validation seconds")
    parser.add_argument("--rollback", type=float, help="measured rollback seconds")
    args = parser.parse_args()
    if args.all_rules and not args.recovery:
        parser.error("--all-rules requires --recovery")
    if min(args.events, args.batch) < 1:
        parser.error("events and batch must be positive")
    if args.cache_sample is not None and (not args.storage or args.cache_sample < 1):
        parser.error("--cache-sample requires --storage and a positive size")
    if args.storage:
        if args.repeats < 1 or (args.fixture and any((args.catalog, args.state, args.cache))) or (
                not args.fixture and not all((args.catalog, args.state, args.cache))):
            parser.error("--storage needs --fixture or --catalog, --state and --cache, with positive repeats")
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from assessment.storage_study import run_storage
        print(json.dumps(run_storage(args), allow_nan=False))
        return
    if args.recovery:
        if args.repeats < 1 or (args.fixture and (args.catalog or args.state)) or (
                not args.fixture and not (args.catalog and args.state)):
            parser.error("--recovery needs --fixture or both --catalog and --state, and positive --repeats")
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from assessment.recovery_study import run_recovery
        print(json.dumps(run_recovery(args), allow_nan=False))
        return
    if args.study:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from assessment.storage_study import run_study
        return run_study(args)
    wasm = bytes(range(256)) * 96
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        active = directory / "archive.sqlite"
        history = directory / "history"
        started = time.monotonic()
        peak_bytes = 0
        logical = 0
        with closing(sqlite3.connect(active)) as db, closing(compact.Lineage(history)) as archive:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 65536)
            db.executescript("CREATE TABLE generations(id INTEGER PRIMARY KEY);"
                             "CREATE TABLE info(key,value);CREATE TABLE rules(id TEXT PRIMARY KEY);" + compact.SCHEMA)
            db.execute("INSERT INTO generations VALUES(1)")
            db.execute("INSERT INTO rules VALUES('rule')")
            receipt = archive.store({"disposition":"equivalent", "version":"fixture", "original":"raw", "selected":"index"})
            archive.flush()
            for i in range(args.events):
                entry = f"A{i % 256:06}"
                verdict = dict(held_out=4, band="20-99", stop_reason="source_end", checked_indices=list(range(24)))
                payload = qualification.encode(dict(storage_format=6, assignment=[], literals=[], target=[1], prompt=[],
                                                    qualification=verdict, rewrite=receipt, attempt=i))
                ident = qualification.identifier(entry, "$index", "rule", wasm, payload)
                logical += len(wasm) + len(payload)
                compact.put(db, qualification.AuditRow(ident, 1, entry, "$index", "rule", wasm, payload, int(i<256)))
                if (i+1) % args.batch == 0 or i+1 == args.events:
                    peak_bytes = max(peak_bytes, sum(p.stat().st_size for p in directory.rglob("*") if p.is_file()))
                    db.commit()
        elapsed = time.monotonic() - started
        start_read = time.monotonic()
        with closing(sqlite3.connect(active)) as db:
            query = "SELECT id FROM clean_events WHERE entry=? AND generation<=? ORDER BY generation,rowid"
            plan = [row[-1] for row in db.execute("EXPLAIN QUERY PLAN "+query, ("A000000", 1))]
            digest = hashlib.sha256()
            for ident, in db.execute(query, ("A000000", 1)):
                digest.update(ident.encode())
            indexed = time.monotonic() - start_read
            if not any("clean_event_entry" in step for step in plan) or any("TEMP B-TREE" in step for step in plan):
                raise ValueError(plan)
        print(json.dumps(dict(events=args.events, batch=args.batch, logical_bytes=logical, sqlite_value_limit=65536,
                              active_bytes=active.stat().st_size, history_bytes=(history/"lineage.sqlite").stat().st_size,
                              peak_bytes=peak_bytes, events_per_second=round(args.events/elapsed, 1),
                              indexed_reopen_seconds=round(indexed, 5), plan=plan, selected_digest=digest.hexdigest(),
                              peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss), indent=2))


if __name__ == "__main__":
    main()
