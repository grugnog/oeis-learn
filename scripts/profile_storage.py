"""Isolated storage probes. Only write observations into a new private directory."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def database_cut(path, *, limit=256, fallback=False):
    """Inspect a disposable, stopped copy in an independent Python process."""
    from collections import Counter
    from contextlib import closing
    import sqlite3

    path = Path(path).absolute()
    if limit <= 0 or path.is_symlink() or any(
            side.exists() and side.stat().st_size for side in
            (path.with_name(path.name + suffix) for suffix in ("-wal", "-journal"))):
        raise ValueError("need a standalone stopped copy and a positive sample size")
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        out = {k: db.execute(f"PRAGMA {k}").fetchone()[0]
               for k in ("page_count", "page_size", "freelist_count")}
        pages = None
        if not fallback:
            try:
                pages = dict(db.execute("SELECT name,sum(pgsize) FROM dbstat GROUP BY name"))
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc):
                    raise
        out.update(pages=pages, tables={}, sqlite=sqlite3.sqlite_version,
                   compile_options=[row[0] for row in db.execute("PRAGMA compile_options")])
        for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            table = '"' + name.replace('"', '""') + '"'
            sample = db.execute(f"SELECT * FROM {table} LIMIT ?", (limit,))
            rows = sample.fetchall()
            fields = {}
            for i, (column, *_) in enumerate(sample.description):
                freq = Counter((type(r[i]), r[i]) for r in rows if r[i] is not None)
                sizes = [len(v if isinstance(v, bytes) else str(v).encode()) * n
                         for (_, v), n in freq.items()]
                fields[column] = dict(values=freq.total(), unique=len(freq), bytes=sum(sizes),
                                      largest=max((s // n for s, n in zip(sizes, freq.values())), default=0),
                                      max_fanout=max(freq.values(), default=0))
            result = dict(rows=db.execute(f"SELECT count(*) FROM {table}").fetchone()[0],
                          sampled=len(rows), fields=fields)
            if pages is None and rows:
                with closing(sqlite3.connect(":memory:")) as rebuilt:
                    rebuilt.execute(f"PRAGMA page_size={out['page_size']}")
                    rebuilt.execute("CREATE TABLE sample(" + ",".join(f"v{i}" for i in range(len(fields))) + ")")
                    rebuilt.executemany("INSERT INTO sample VALUES(" + ",".join("?"*len(fields)) + ")", rows)
                    size = rebuilt.execute("PRAGMA page_count").fetchone()[0] - 1
                    result["rebuilt_bytes"] = size * out["page_size"]
                    result["estimate_basis"] = "sample only, rowid table without indexes"
            out["tables"][name] = result
        return out


def capacity_control(directory, length):
    """Validate both forecast windows against a real staged round trip."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from fixtures.catalog import fixture_catalog
    from fixtures.format6 import stopped
    from oeis_learn.migration import migrate
    from oeis_learn.run import Run
    from scripts.profile_report import storage_cut

    source = stopped(fixture_catalog(directory), directory, length=length)
    work = directory / "volume"
    work.mkdir()
    args = source.state, source.catalog, work / "new"
    stage = work / "preview"
    forecast = migrate(*args, stage=stage, estimate=True)
    observations = []
    stop = Event()

    def sample():
        while not stop.wait(.01):
            observations.append(storage_cut({"work": work})["allocated"])

    pool = ThreadPoolExecutor(max_workers=1)
    reader = pool.submit(sample)
    try:
        preview = migrate(*args, stage=stage, workers=1)
        stage_bytes = storage_cut({"work": work})["allocated"]
        observations.append(stage_bytes)
        applied = migrate(*args, preview["digest"], stage=stage)
        if applied["reconciled"] != preview["expected"]:
            raise ValueError("restore mismatch")
        installed = storage_cut({"work": work})["allocated"]
        observations.append(installed)
        peak = max(observations)
        with Run(source.catalog, args[-1], "cpu", fast_workers=1, solver_workers=1, check_workers=1):
            pass  # normal final publication without training
        observations.append(storage_cut({"work": work})["allocated"])
    finally:
        stop.set()
        pool.shutdown()
        reader.result()
    volume = forecast["volumes"][str(work.stat().st_dev)]
    return dict(length=length, forecast=forecast, observations=len(observations), stage=stage_bytes,
                installed=installed, peak=peak, next_peak=max(observations),
                upper=volume["conversion_bytes"]["upper"], next_upper=volume["next_save_bytes"]["upper"])


def measure(python, directory, mode):
    """Use a fresh process per arm. Sample outside its charged CPU clocks."""
    samples = []
    start = time.monotonic_ns()
    with (directory / "log").open("xb") as log, subprocess.Popen(
            [python, "-m", "fixtures.storage_replay", str(directory), mode],
            stdout=log, stderr=subprocess.STDOUT) as proc:
        try:
            while True:
                allocated, seen = 0, set()
                for path in directory.rglob("*"):
                    try:
                        stat = path.lstat()
                    except FileNotFoundError:
                        continue
                    key = stat.st_dev, stat.st_ino
                    if key not in seen:
                        allocated += stat.st_blocks * 512
                        seen.add(key)
                samples.append((time.monotonic_ns()-start, allocated, shutil.disk_usage(directory).free))
                if proc.poll() is not None:
                    break
                time.sleep(.1)
        except BaseException:
            proc.terminate()
            raise
    if proc.returncode:
        raise ValueError((directory / "log").read_text()[-2000:])
    row = json.loads((directory / "report").read_text())
    row.update(tree_cpu=row["process"] + row["children"], samples=samples,
               peak_bytes=max(s[1] for s in samples), minimum_free=min(s[2] for s in samples),
               device=directory.stat().st_dev, saves=[row["routine"], row["final"]])
    return row


def pilot(output, mode, repeat=1):
    if repeat <= 0:
        raise ValueError("need positive repetitions")
    output.mkdir(mode=0o700)
    driver = Path(__file__).resolve().parents[1] / "tests/fixtures/storage_replay.py"
    with (output / "raw.jsonl").open("x") as out:
        for pair in range(6):
            for position in range(2):
                arm = position ^ (pair % 2)
                for block in range(repeat):
                    with tempfile.TemporaryDirectory(dir=output) as temp:
                        row = measure(sys.executable, Path(temp), mode)
                    row.update(pair=pair, block=block, arm=arm, position=position, calibration=True,
                               driver=hashlib.sha256(driver.read_bytes()).hexdigest())
                    print(json.dumps(row), file=out, flush=True)
                    os.fsync(out.fileno())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("burst", "paced"), default="paced")
    parser.add_argument("--database", action="store_true", help="inspect a stopped SQLite copy")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.database:
        print(json.dumps(database_cut(args.output), sort_keys=True))
    else:
        pilot(args.output.resolve(), args.mode, args.repeat)
