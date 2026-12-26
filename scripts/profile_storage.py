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
from collections import Counter

LIVE_VARIANTS = ("original", "receipts", "steps", "combined", "combined-parallel")


def live_space(state, *, fallback=False, generations=5):
    """Account for the disposable state after the replay process has stopped."""
    from contextlib import closing
    import re
    import sqlite3

    root = state / "recovery"
    if state.is_symlink() or root.is_symlink():
        raise ValueError("indirect trial state")
    markers = sorted(root.glob("*.commit"))
    if len(markers) != generations or any(p.is_symlink() for p in markers):
        raise ValueError(f"expected {generations} direct checkpoint markers")
    rows = [json.loads(p.read_bytes()) for p in markers]
    if ([r["generation"] for r in rows] != list(range(1, generations+1))
            or any(not re.fullmatch("[0-9a-f]{64}", r[k]) for r in rows for k in ("work", "learner"))):
        raise ValueError("unexpected trial image inventory")
    images = {root / r["work"] for r in rows}
    learners = {root / r["learner"] for r in rows}
    allocated, seen = Counter(), set()
    for path in sorted(state.rglob("*")):
        if path.is_symlink():
            raise ValueError("indirect trial asset")
        if not path.is_file():
            continue
        info = path.stat()
        key = info.st_dev, info.st_ino
        if key in seen:
            continue
        seen.add(key)
        if path in images:
            role = "images"
        elif path in learners:
            role = "learners"
        elif path.parent == root / "pages":
            role = "manifests" if path.suffix == ".json" else "ranges"
        elif path.parent == root:
            role = "models" if path.match("model-*.pt") else "markers" if path in markers else "other"
        elif path.name.startswith("current.sqlite"):
            role = "live" if path.name == "current.sqlite" else "journal"
        elif path.name.startswith("cache.sqlite"):
            role = "cache"
        else:
            role = "other"
        allocated[role] += info.st_blocks * 512

    # This is a breakdown of the latest image, already counted in images.
    # Never open a second SQLite implementation in the learner process.
    result = dict(allocated=dict(allocated), tables=None)
    if fallback:
        return result
    image = root / rows[-1]["work"]
    uri = image.absolute().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        try:
            owners = dict(db.execute("SELECT name,tbl_name FROM sqlite_schema WHERE type='index'"))
            sizes = dict(db.execute("SELECT name,sum(pgsize) FROM dbstat GROUP BY name"))
        except sqlite3.DatabaseError as exc:
            if "no such table: dbstat" in str(exc) or "unsafe use of json_extract" in str(exc):
                return result
            raise
    tables = {}
    for name, size in sizes.items():
        entry = tables.setdefault(owners.get(name, name), dict(table=0, indexes=0))
        entry["indexes" if name in owners else "table"] += size
    result.update(tables=tables, unassigned=image.stat().st_size - sum(sizes.values()))
    return result


def _identifier(name):
    return '"' + name.replace('"', '""') + '"'


def _sample_keys(db, table, columns, count, limit):
    """Bounded B-tree seeks. Return distinct keys, never large OFFSETs or a random sort."""
    name = _identifier(table)
    indexed = set()
    for index, in db.execute("SELECT name FROM pragma_index_list(?) WHERE NOT partial", (table,)):
        indexed.add(db.execute("SELECT name FROM pragma_index_info(?) WHERE seqno=0",
                               (index,)).fetchone()[0])
    without, = db.execute("SELECT wr FROM pragma_table_list WHERE schema='main' AND name=?",
                          (table,)).fetchone()
    if without:
        keys = [_identifier(c) for c, in db.execute(
            "SELECT name FROM pragma_table_info(?) WHERE pk>0 ORDER BY pk", (table,))]
    else:
        shadowed = {c.lower() for c in columns}
        keys = [next((k for k in ("rowid", "_rowid_", "oid") if k not in shadowed), None)]
        if not keys[0]:
            raise ValueError("no addressable rowid for sampling")
    fields = ",".join(keys)
    rows = {}
    strata = sorted(indexed & {"entry", "generation", "period"})

    def take(where, params, order, n):
        sql = f"SELECT {fields} FROM {name} {where} {order} LIMIT ?"
        for row in db.execute(sql, (*params, min(n, limit - len(rows)))):
            rows[row] = None

    if count <= limit:
        take("", (), "", limit)
    else:
        width = max(1, limit // 12)
        # Read from both ends, even when the primary key mixes ASC and DESC.
        if without:
            pk, = db.execute("SELECT name FROM pragma_index_list(?) WHERE origin='pk'", (table,)).fetchone()
            directions = [rev for rev, in db.execute(
                'SELECT "desc" FROM pragma_index_xinfo(?) WHERE key ORDER BY seqno', (pk,))]
            for reverse in (False, True):
                order = ",".join(k + (" DESC" if rev ^ reverse else " ASC")
                                 for k, rev in zip(keys, directions, strict=True))
                take("", (), "ORDER BY " + order, width)
        else:
            low, = db.execute(f"SELECT {fields} FROM {name} ORDER BY {fields} LIMIT 1").fetchone()
            high, = db.execute(f"SELECT {fields} FROM {name} ORDER BY {fields} DESC LIMIT 1").fetchone()
            take("", (), f"ORDER BY {fields}", width)
            take("", (), f"ORDER BY {fields} DESC", width)
        # Jump over entire dense groups. Never scan an unindexed column
        # simply to discover more strata. Keep labels and keys private.
        for col in strata:
            field = _identifier(col)
            for op, order in ((">", "ASC"), ("<", "DESC")):
                predicate, params = f"{field} IS NOT NULL", ()
                for _ in range(min(16, max(1, limit // (6*len(strata))))):
                    if len(rows) >= limit:
                        break
                    found = db.execute(f"SELECT {field},{fields} FROM {name} WHERE {predicate} "
                                       f"ORDER BY {field} {order} LIMIT 1", params).fetchone()
                    if found is None:
                        break
                    rows[found[1:]] = None
                    predicate, params = f"{field} {op} ?", (found[0],)
        if not without:
            for i in range(1, 9):
                pivot = low + (high - low) * i // 9
                take(f"WHERE {fields}>=?", (pivot,), f"ORDER BY {fields}", width)
        # Fill gaps left by overlapping windows, including sparse rowids.
        if len(rows) < limit:
            for row in db.execute(f"SELECT {fields} FROM {name} LIMIT ?", (limit,)):
                rows[row] = None
                if len(rows) == limit:
                    break
    return keys, rows, strata


def _field_stats(values):
    freq = Counter((type(v), v) for v in values if v is not None)
    sizes = [(len(v if isinstance(v, bytes) else str(v).encode()), n) for (_, v), n in freq.items()]
    return dict(values=freq.total(), unique=len(freq), bytes=sum(size*n for size, n in sizes),
                largest=max((size for size, _ in sizes), default=0), max_fanout=max(freq.values(), default=0))


def _sample_table(db, table, limit):
    name = _identifier(table)
    columns = [col[0] for col in db.execute(f"SELECT * FROM {name} LIMIT 0").description]
    count, = db.execute(f"SELECT count(*) FROM {name}").fetchone()
    keys, selected, strata = _sample_keys(db, table, columns, count, limit)
    # Avoid materializing an oversized payload in Python. Do not count a
    # truncated value as a duplicate. Report missing coverage explicitly.
    cap = min(1 << 20, (64 << 20) // (max(1, len(selected)) * len(columns)))
    query = []
    for col in map(_identifier, columns):
        large = f"length(CAST({col} AS BLOB))>{cap}"
        query.append(f"CASE WHEN {large} THEN NULL ELSE {col} END, {large}")
    where = " AND ".join(f"{k}=?" for k in keys)
    sql = f"SELECT {','.join(query)} FROM {name} WHERE {where}"
    rows, omitted, invalid, nested = [], Counter(), Counter(), {}
    for key in selected:
        cells = db.execute(sql, key).fetchone()
        rows.append(cells[::2])
        for col, value, large in zip(columns, cells[::2], cells[1::2]):
            if large:
                omitted[col] += 1
            if col not in ("extra", "data") or not isinstance(value, (str, bytes)):
                continue
            try:
                payload = json.loads(value)
                if isinstance(payload, dict):
                    for field in ("origin", "attempt", "rewrite", "history", "binding", "prompt",
                                  "qualification", "assignment", "coverage", "checkpoint", "target"):
                        if field in payload:
                            encoded = json.dumps(payload[field], sort_keys=True, separators=(",", ":")).encode()
                            nested.setdefault(f"{col}.{field}", []).append(encoded)
            except (ValueError, RecursionError):
                invalid[col] += 1
    basis = "all rows" if len(rows) == count else "stratified sample"
    result = dict(rows=count, sampled=len(rows),
                  sampling=dict(basis=basis, indexed_strata=strata, omitted=dict(omitted),
                                invalid_json=dict(invalid), max_cell_bytes=cap),
                  fields={col: _field_stats(r[i] for r in rows) for i, col in enumerate(columns)},
                  nested={col: _field_stats(values) for col, values in nested.items()})
    return result, rows


def stopped_databases(directory):
    """Inspect standalone databases in a stopped run. Open no training services."""
    import stat

    def pins():
        result = {}
        for name in ("archive.sqlite", "current.sqlite", "visible-index.sqlite"):
            path = directory / name
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(info.st_mode) or not info.st_size
                    or any(p.is_symlink() or (p.exists() and p.stat().st_size)
                           for p in (directory / (name + suffix) for suffix in ("-wal", "-journal")))):
                raise ValueError(f"need a standalone stopped database for {name}, leave sidecars intact")
            result[name] = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
        return result

    before = pins()
    if not before:
        raise ValueError("no supported stopped databases in this directory")
    result = {}
    for name in before:
        print(f"Inspecting {name} read-only", file=sys.stderr, flush=True)
        result[name] = database_cut(directory / name)
        if pins() != before:
            raise ValueError("stopped database changed during inspection")
    return result


def database_cut(path, *, limit=256, fallback=False):
    """Inspect a stopped standalone image in an independent Python process."""
    from contextlib import closing
    import sqlite3

    path = Path(path).absolute()
    if type(limit) is not int or limit <= 0 or path.is_symlink() or any(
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
        owners = dict(db.execute("SELECT name,tbl_name FROM sqlite_schema WHERE type='index'"))
        residual = None if pages is None else out["page_count"] * out["page_size"] - sum(pages.values())
        out.update(pages=pages, tables={}, index_owners=owners, unassigned=residual, sqlite=sqlite3.sqlite_version,
                   compile_options=[row[0] for row in db.execute("PRAGMA compile_options")])
        for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            result, rows = _sample_table(db, name, limit)
            fields = result["fields"]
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


def measure(python, directory, mode, *, settings=None, env=None):
    """Use a fresh process per arm. Sample outside its charged CPU clocks."""
    import resource

    def reaped():
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
        return children.ru_utime + children.ru_stime

    samples = []
    before = reaped()
    start = time.monotonic_ns()
    with (directory / "log").open("xb") as log, subprocess.Popen(
            [python, "-m", "fixtures.storage_replay", str(directory), mode, json.dumps(settings or {})], env=env,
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
    independent = reaped() - before
    row = json.loads((directory / "report").read_text())
    if mode in ("live", "variety"):
        row["space"] = live_space(directory / "state", generations=5 if mode == "live" else 3)
    saves = [ns / 1e9 for ns in row["save_ns"]] if "save_ns" in row else [row["routine"], row["final"]]
    tree = row["process"] + row["children"]
    if "helper_start_ns" in row:
        from scripts.profile_workload import coordination
        # Include the full worker delta as an upper bound on work shifted from
        # the coordinator. Keep the unmodified process clock as a separate guard.
        clocks = dict(process_cpu_ns=round(row["cpu"] * 1e9),
                      shifted_cpu_ns=row["helper_stop_ns"] - row["helper_start_ns"])
        row["coordination"] = coordination(dict(coordination=clocks,
                                                verification=dict(counters=dict(new_verdicts=row["resolved"]))))
    row.update(tree_cpu=tree, independent_cpu=independent, exit_cpu=independent-tree, samples=samples,
               peak_bytes=max(s[1] for s in samples), minimum_free=min(s[2] for s in samples),
               device=directory.stat().st_dev, saves=saves)
    return row


def pilot(output, mode, repeat=1):
    if repeat <= 0:
        raise ValueError("need positive repetitions")
    output.mkdir(mode=0o700)
    driver = Path(__file__).resolve().parents[1] / "tests/fixtures/storage_replay.py"
    started = time.monotonic()
    total = 12 * repeat
    with (output / "raw.jsonl").open("x") as out:
        for pair in range(6):
            for position in range(2):
                arm = position ^ (pair % 2)
                for block in range(repeat):
                    with tempfile.TemporaryDirectory(dir=output) as temp:
                        row = measure(sys.executable, Path(temp), mode)
                    row.update(pair=pair, block=block, repeat=repeat, arm=arm, position=position, calibration=True,
                               driver=hashlib.sha256(driver.read_bytes()).hexdigest())
                    print(json.dumps(row), file=out, flush=True)
                    os.fsync(out.fileno())
                    completed = (2*pair + position)*repeat + block + 1
                    remaining = (time.monotonic() - started) * (total - completed) / completed
                    print(f"Completed replay {completed}/{total} in {row['wall']:.2f}s (~{remaining:.0f}s left)",
                          file=sys.stderr, flush=True)


def fingerprint(obj):
    data = json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def build(python, env, accelerator="cpu"):
    """Fingerprint the installed package, including the native build and guest."""
    probe = """
from contextlib import closing
import hashlib, json, pathlib, sys, torch
from importlib.metadata import distribution, version
from oeis_learn import _native
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
package = pathlib.Path(_native.__file__).parent
hardware = {"accelerator": sys.argv[1]}
if sys.argv[1] == "hip":
    if not torch.version.hip or not torch.cuda.is_available():
        raise SystemExit("HIP requested but unavailable")
    device = torch.cuda.get_device_properties(0)
    hardware.update(hip=torch.version.hip, name=device.name, architecture=getattr(device, "gcnArchName", None),
                    memory=device.total_memory)
with closing(_native.Store("")) as db:
    options = sorted(r[0] for r in db.execute("PRAGMA compile_options"))
    sqlite = db.execute("SELECT sqlite_version()").fetchone()[0]
print(json.dumps(dict(revision=_native.build_revision(), native=sha(pathlib.Path(_native.__file__)),
    record=hashlib.sha256(distribution("oeis-learn").read_text("RECORD").encode()).hexdigest(),
    modules={p.name: sha(p) for p in package.glob("*.py")}, sqlite=sqlite, options=options,
    guest=hashlib.sha256(bytes(_native.guest_bytes())).hexdigest(), python=sys.version,
    torch=torch.__version__, z3=version("z3-solver"), hardware=hardware)))
"""
    return json.loads(subprocess.check_output([python, "-c", probe, accelerator], env=env))


def stopped_pin(directory):
    """Hash content and relative names. Never follow a link into a live run."""
    files = []
    for name in ("catalog", "state", "fits.json"):
        path = directory / name
        if path.is_symlink() or (not path.is_file() if name == "fits.json" else not path.is_dir()):
            raise ValueError("need stopped catalog/, state/ and fits.json")
        for item in sorted(path.rglob("*")) if path.is_dir() else (path,):
            if item.is_symlink() or not (item.is_dir() or item.is_file()):
                raise ValueError("linked or special file in stopped cut")
            if item.is_file():
                with item.open("rb") as raw:
                    files.append((str(item.relative_to(directory)), hashlib.file_digest(raw, "sha256").hexdigest()))
    return fingerprint(files)


def copy_stopped(origin, directory, pin):
    if directory.resolve().is_relative_to(origin.resolve()):
        raise ValueError("need scratch outside the stopped input")
    for name in ("catalog", "state"):
        shutil.copytree(origin / name, directory / name, symlinks=True)
    shutil.copyfile(origin / "fits.json", directory / "fits.json", follow_symlinks=False)
    if stopped_pin(directory) != pin:
        raise ValueError("stopped cut changed after freeze")


def workloads(seconds, waves, *, stopped, burst_waves=None):
    """Every case required by the frozen design, regenerated by the reducer."""
    if burst_waves is not None and (stopped or type(burst_waves) is not int or not 6 <= burst_waves <= 8192):
        raise ValueError("separate burst lengths require synthetic inputs and 6–8192 waves")
    strata = {}
    for mode in ("paced", "burst"):
        for depth in ([0, 1, 10, "stopped"] if stopped else [0, 1, 10]):
            for window in ("work", "time"):
                key = f"{mode}/{depth}/{window}"
                strata[key] = dict(mode=mode, depth=depth, duration=seconds if window == "time" else None,
                                   waves=(burst_waves or waves) if mode == "burst" else waves, reads=False)
    strata.update({f"read/{extra}": dict(extra=extra) for extra in (1, 100, 10000)})
    return strata


def freeze(output, python, candidate, seconds, repeat, pairs, *, env, waves=64, stopped=None, accelerator="cpu",
           burst_waves=None):
    """Lock both arms before any candidate timing. Host fingerprints stay private."""
    import platform
    import math
    if (not math.isfinite(seconds) or seconds <= 0 or repeat < 1 or pairs not in (12, 24, 48)
            or not 6 <= waves <= 8192):
        raise ValueError("invalid comparison parameters")
    pins = None
    if stopped:
        if output.resolve().is_relative_to(stopped.resolve()):
            raise ValueError("keep observations outside the inputs")
        pins = {kind: stopped_pin(stopped / kind) for kind in ("control", "held-out")}
        if len(set(pins.values())) != 2:
            raise ValueError("need disjoint control and held-out inputs")
    a = build(python, env, accelerator)
    b = build(candidate, env, accelerator) if candidate != python else a
    for field in ("guest", "python", "torch", "z3", "sqlite", "options", "hardware"):
        if a[field] != b[field]:
            raise ValueError(f"unmatched {field}")
    tests = Path(__file__).resolve().parents[1] / "tests"
    scripts = [Path(__file__), Path(__file__).with_name("compare_storage.py"),
               Path(__file__).with_name("profile_workload.py"), Path(__file__).with_name("profile_report.py"),
               *[tests / "fixtures" / (name+".py") for name in
                 ("storage_replay", "drivers", "catalog", "admission", "storage_oracle")]]
    strata = workloads(seconds, waves, stopped=bool(stopped), burst_waves=burst_waves)
    return dict(version=3, arms=[a, b], machine=fingerprint(platform.uname()._asdict()),
                seconds=seconds, waves=waves, burst_waves=burst_waves, stopped=pins, accelerator=accelerator,
                cpus=sorted(os.sched_getaffinity(0)), device=output.parent.stat().st_dev,
                cache="cold application process, unmanaged OS page cache", strata=strata,
                repeat=repeat, pairs=pairs, seed=8181, order="alternating AB BA", draws=10000,
                workers=[1, 1, 2], driver={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in scripts},
                thread_settings={k: env[k] for k in THREADS})


THREADS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "RAYON_NUM_THREADS")


def live_env():
    tests = Path(__file__).resolve().parents[1] / "tests"
    return dict(os.environ, **dict.fromkeys(THREADS, "1"), PYTHONHASHSEED="0", OEIS_PHASE_TIMING="summary",
                PYTHONPATH=os.pathsep.join(filter(None, (str(tests), os.environ.get("PYTHONPATH")))))


def summarize_live(reference, row):
    """Compare only identical logical runs. No diagnostic arm can pass a gate."""
    if row["training"] != reference["training"]:
        raise ValueError("unmatched live work, history, model or RNG")
    if any(len(r["save_ns"]) != 5 or min(r["save_ns"]) <= 0 for r in (reference, row)):
        raise ValueError("expected five complete saves")
    return dict(steps_hour=row["training"]["steps"] * 3600 / row["wall"],
                checks_hour=row["training"]["fresh"] * 3600 / row["wall"],
                save_seconds=sum(row["save_ns"]) / 1e9,
                **{k: row[k] for k in ("wall", "cpu", "restore", "peak_bytes", "image_bytes", "recovery_bytes")})


def live_trials(output, rounds, repeats, updates):
    """Run one arm at a time. Retain diagnostics privately, including failures."""
    if rounds < 1 or updates < 1:
        raise ValueError("need positive rounds and updates")
    variants = LIVE_VARIANTS
    output.mkdir(mode=0o700)
    env = live_env()
    reference = None
    with (output / "live.jsonl").open("x") as out:
        for iteration in range(rounds):
            for variant in (variants[::-1] if iteration % 2 else variants):
                settings = dict(variant=variant, repeats=repeats, updates=updates)
                row = {}
                try:
                    with tempfile.TemporaryDirectory(dir=output) as temp:
                        row = measure(sys.executable, Path(temp), "live", settings=settings, env=env)
                    if reference is None:
                        reference = row
                    result = summarize_live(reference, row)
                except BaseException as exc:
                    print(json.dumps(dict(row, settings=settings, iteration=iteration, excluded=str(exc))),
                          file=out, flush=True)
                    raise
                print(json.dumps(dict(row, settings=settings, iteration=iteration), allow_nan=False),
                      file=out, flush=True)
                os.fsync(out.fileno())
                print(json.dumps(dict(variant=variant, iteration=iteration, diagnostic=result)), flush=True)


def variety_trials(output, rounds, count, history):
    """Isolated diagnostics. All arms must reproduce the same workload and learner."""
    if rounds < 1 or count < 2 or history < 0:
        raise ValueError("need positive rounds, at least two draws and a nonnegative history")
    env = live_env()
    output.mkdir(mode=0o700)
    variants = ("exact", "compact", "estimated")
    results = []
    with (output / "variety.jsonl").open("x") as out:
        for iteration in range(rounds):
            for variant in (variants[::-1] if iteration % 2 else variants):
                settings = dict(variant=variant, count=count, history=history)
                row = {}
                try:
                    with tempfile.TemporaryDirectory(dir=output) as temp:
                        row = measure(sys.executable, Path(temp), "variety", settings=settings, env=env)
                    if results and any(row[k] != results[0][k] for k in
                                       ("behavior", "revision", "device", "submitted", "failures", "steps", "distinct")):
                        raise ValueError("changed draw, retry, delivery or learner in observer trial")
                except BaseException as exc:
                    print(json.dumps(dict(row, iteration=iteration, settings=settings, excluded=str(exc))),
                          file=out, flush=True)
                    raise
                print(json.dumps(dict(row, iteration=iteration, settings=settings), allow_nan=False),
                      file=out, flush=True)
                os.fsync(out.fileno())
                print(json.dumps({k: row[k] for k in ("variant", "submitted", "failures", "distinct",
                                                       "retained_keys", "observer_bytes", "training_ns", "probe_ns",
                                                       "promotion_ns", "checkpoint_ns", "restore_ns")}), flush=True)
                results.append(row)
    return results


def throttle():
    try:
        return {k: int(v) for k, v in (r.split() for r in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())}
    except (OSError, ValueError):
        return None


def reader_cut(python, directory, extra, env, accelerator="cpu"):
    """Prepare one immutable logical cut per fan-out and build."""
    with (directory / "log").open("xb") as log:
        subprocess.run([python, "-m", "fixtures.storage_replay", str(directory), "grow",
                        json.dumps(dict(extra=extra, accelerator=accelerator))], check=True, env=env, stdout=log, stderr=log)


def _reader(python, directory, operation, env):
    params = json.dumps(dict(operation=operation, repeats=0 if operation == "restore" else 8))
    with (directory / "log").open("ab") as log:
        subprocess.run([python, "-m", "fixtures.storage_replay", str(directory), "read", params],
                       check=True, env=env, stdout=log, stderr=log)
    return json.loads((directory / "read.json").read_text())


def reader_observation(python, directory, extra, env):
    before = throttle()
    cut = json.loads((directory / "report").read_text())
    if cut["fanout"] != 64 + extra:
        raise ValueError("wrong number of unrelated donors")
    reads = {kind: _reader(python, directory, kind, env) for kind in ("point", "donor")}
    return dict(reads=reads, extra=extra, start=fingerprint(cut["roots"]), revision=cut["revision"],
                accelerator=cut["accelerator"],
                device=directory.stat().st_dev, clock_resolution=time.get_clock_info("monotonic").resolution,
                throttle_before=before, throttle_after=throttle())


def observe(python, directory, spec, env):
    """Run one fixed cut. A cold point and a cold page require distinct processes."""
    before = throttle()
    row = measure(python, directory, spec["mode"], env=env,
                  settings=dict(audit=True, depth=spec["depth"], duration=spec["duration"],
                                waves=spec.get("waves"), held_out=spec.get("held_out", False),
                                accelerator=spec.get("accelerator", "cpu")))
    row.update(throttle_before=before, throttle_after=throttle(), reads={})
    reopened = _reader(python, directory, "restore", env)
    row["in_process_restore"] = row["restore"]
    row["restore"] = reopened["restore"] / 1e9
    row["independent_restore"] = reopened["pid"]
    if spec["reads"]:
        for kind in ("point", "donor"):
            row["reads"][kind] = _reader(python, directory, kind, env)
    return row


def throughput_result(row, waves):
    """Identify incomplete demand and empty rate windows before expensive pairing."""
    from scripts.compare_storage import _metrics, _valid_flow, _valid_thirds
    from scripts.profile_workload import storage_work_errors

    issues = storage_work_errors(row)
    if not _valid_thirds(row) or not _valid_flow(row, waves):
        issues.append("unreconciled cutoff or insufficient demand")
    rates = _metrics(dict(duration=row["duration"]), [row])
    if not all(rates.values()) or any(not p["checks"] or not p["steps"] for p in row["thirds"]):
        issues.append("empty reference window")
    if "routine_windows" in row:
        # Only the overlap delays work in a timed window. Keep full save durations for the drain.
        rates["routine_in_window"] = sum(max(0., min(end, row["duration"])-start)
                                         for start, end in row["routine_windows"])
    return dict(rates, diagnostic=True, issues=issues, mode=row["mode"], depth=row["depth"],
                accelerator=row["accelerator"], wall=row["wall"], seconds=row["duration"],
                remaining_at_cutoff=waves-row["cutoff"]["completed"], last_completion=row["flow"][-1][-1],
                first_update=row["first_update"], save_samples=len(row["saves"])-1,
                routine_seconds=sum(row["saves"][:-1]), restore_seconds=row["restore"])


def throughput(output, design, env, estimates=None):
    """Six unpaired reference observations for locking the next calibration design."""
    accelerator = design["accelerator"]
    output.mkdir(mode=0o700)
    cases = {name: spec for name, spec in design["strata"].items() if spec.get("duration")}
    plan = dict(design, strata=cases, purpose="duration diagnostic", pairs=0)
    (output / "design.json").write_text(json.dumps(plan, sort_keys=True))
    started = time.monotonic()
    summary = []
    with (output / "raw.jsonl").open("x") as out:
        for name, spec in cases.items():
            print(f"Starting {name}", file=sys.stderr, flush=True)
            before = time.monotonic()
            try:
                with tempfile.TemporaryDirectory(dir=output) as temp:
                    row = observe(sys.executable, Path(temp), dict(spec, accelerator=accelerator), env)
                if (row["revision"] != design["arms"][0]["revision"] or row["accelerator"] != accelerator
                        or row["device"] != design["device"]):
                    raise ValueError("unmatched device, accelerator or revision")
                print(json.dumps(dict(row, stratum=name), allow_nan=False), file=out, flush=True)
                os.fsync(out.fileno())
                result = throughput_result(row, spec["waves"])
            except BaseException as exc:
                print(json.dumps(dict(stratum=name, excluded=str(exc))), file=out, flush=True)
                raise
            summary.append(result)
            if estimates is not None:
                estimates[name] = [time.monotonic()-before]
            (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
            print(json.dumps(result), flush=True)
            remaining = (time.monotonic()-started) * (len(cases)-len(summary)) / len(summary)
            print(f"Completed {len(summary)}/{len(cases)} (~{remaining:.0f}s left)", file=sys.stderr, flush=True)
    return summary


def comparison_env():
    return dict(os.environ, **dict.fromkeys(THREADS, "1"), PYTHONHASHSEED="0",
                PYTHONPATH=str(Path(__file__).resolve().parents[1] / "tests"))


def probe_rates(output, seconds, waves, accelerator, burst_waves, *, paired):
    """Keep the duration check separate from the six balanced A/A pairs."""
    from scripts.compare_storage import assess_rates
    env = comparison_env()
    design = freeze(output, sys.executable, sys.executable, seconds, 1, 12, env=env, waves=waves,
                    burst_waves=burst_waves, accelerator=accelerator)
    if not paired:
        return throughput(output, design, env)
    output.mkdir(mode=0o700)
    cases = {name: spec for name, spec in design["strata"].items() if spec.get("duration")}
    plan = dict(design, strata=cases, purpose="reference rates", pairs=6)
    (output / "design.json").write_text(json.dumps(plan, sort_keys=True))
    estimates = {}
    probe = throughput(output / "preflight", plan, env, estimates)
    if any(r["issues"] for r in probe):
        report = dict(diagnostic=True, rates_stable=False, reason="incomplete preflight", preflight=probe)
    else:
        estimate = sum(values[0] for values in estimates.values())*12
        print(f"Preflight complete. Starting 72 reference trials (~{estimate/60:.1f} min).", flush=True)
        collect_matrix(output, plan, (sys.executable, sys.executable), env, None, None, estimates)
        report = assess_rates(output, plan)
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report), flush=True)
    return report


def matrix(output, candidate, seconds, repeat, pairs, calibration, *, waves=64, stopped=None, accelerator="cpu",
           burst_waves=None):
    from scripts.compare_storage import assess_matrix
    env = comparison_env()
    interpreters = (sys.executable, candidate or sys.executable)
    design = freeze(output, *interpreters, seconds, repeat, pairs, env=env, waves=waves, stopped=stopped,
                    accelerator=accelerator, burst_waves=burst_waves)
    if calibration:
        if design != json.loads((calibration / "design.json").read_text()):
            raise ValueError("changed frozen settings or machines")
        verdict = assess_matrix(calibration, design, calibration=True)
        if not verdict["pass"]:
            raise ValueError("unresolved calibration, keep the reference and investigate")
    output.mkdir(mode=0o700)
    (output / "design.json").write_text(json.dumps(design, sort_keys=True))
    collect_matrix(output, design, interpreters, env, calibration, stopped)
    return assess_matrix(output, design, calibration=not bool(calibration))


def collect_matrix(output, design, interpreters, env, calibration, stopped, estimates=None):
    pairs, repeat, accelerator = design["pairs"], design["repeat"], design["accelerator"]
    with (output / "raw.jsonl").open("x") as out, tempfile.TemporaryDirectory(dir=output) as cuts:
        for stratum, spec in design["strata"].items():
            for pair in range(pairs if calibration else 6):
                for position in range(2):
                    arm = position ^ (pair % 2)
                    index = arm if calibration else 0
                    for block in range(1 if spec.get("duration") else repeat):
                        before = time.monotonic()
                        tag = dict(pair=pair, position=position, arm=arm, block=block,
                                   stratum=stratum, design=fingerprint(design),
                                   build=fingerprint(design["arms"][index]), calibration=not bool(calibration))
                        try:
                            if "extra" in spec:
                                cut = Path(cuts) / f"{index}-{spec['extra']}"
                                if not cut.exists():
                                    cut.mkdir()
                                    reader_cut(interpreters[index], cut, spec["extra"], env, accelerator)
                                row = reader_observation(interpreters[index], cut, spec["extra"], env)
                            else:
                                with tempfile.TemporaryDirectory(dir=output) as directory:
                                    if spec["depth"] == "stopped":
                                        kind = "held-out" if calibration else "control"
                                        copy_stopped(stopped / kind, Path(directory), design["stopped"][kind])
                                    row = observe(interpreters[index], Path(directory),
                                                  dict(spec, held_out=bool(calibration), accelerator=accelerator), env)
                            if row["revision"] != design["arms"][index]["revision"]:
                                raise ValueError("running a different wheel")
                        except BaseException as exc:
                            print(json.dumps(dict(tag, excluded=str(exc))), file=out, flush=True)
                            raise
                        print(json.dumps(dict(row, **tag), allow_nan=False), file=out, flush=True)
                        os.fsync(out.fileno())
                        progress = f"{stratum} pair {pair+1} position {position+1} block {block+1}"
                        if estimates is not None:
                            # Include setup, drain, independent restore and teardown. The first
                            # observation in each case is its unpaired preflight.
                            estimates[stratum].append(time.monotonic()-before)
                            left = sum((13-len(times))*sum(times)/len(times) for times in estimates.values())
                            completed = sum(len(times)-1 for times in estimates.values())
                            progress += f" ({completed}/72, ~{left/60:.1f} min left)"
                        print(progress, file=sys.stderr, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("burst", "paced"), default="paced")
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--database", action="store_true", help="inspect a stopped SQLite copy")
    operation.add_argument("--stopped-databases", action="store_true",
                           help="read-only inventory of standalone databases in a stopped state directory")
    operation.add_argument("--matrix", action="store_true", help="record all strata on two installed builds")
    operation.add_argument("--throughput", action="store_true", help="check timed demand in six reference cases")
    operation.add_argument("--rate-calibration", action="store_true", help="preflight then pair six A/A rate cases")
    operation.add_argument("--live-trial", action="store_true", help="diagnose live layouts across five saves")
    operation.add_argument("--variety-trial", action="store_true", help="compare independent-draw diagnostics")
    parser.add_argument("--draw-count", type=int, default=32)
    parser.add_argument("--history-keys", type=int, default=1024)
    parser.add_argument("--copies", type=int, choices=range(1, 5), default=2, help="live trial cursors per fit")
    parser.add_argument("--updates", type=int, default=4, help="extra optimizer updates per live trial save")
    parser.add_argument("--repeat", type=int, help="independent blocks per arm (pilot 1, matrix 17)")
    parser.add_argument("--pairs", type=int, choices=(12, 24, 48), default=48)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--accelerator", choices=("cpu", "hip"), default="cpu")
    parser.add_argument("--waves", type=int, default=64, help="predeclared fits in each sustained trial")
    parser.add_argument("--burst-waves", type=int, help="separate length for the synthetic burst trace")
    parser.add_argument("--stopped", type=Path, help="private control/ and held-out/ inputs for the matrix")
    parser.add_argument("--candidate-python")
    parser.add_argument("--calibration", type=Path, help="matching completed calibration required before A/B")
    args = parser.parse_args()
    if not args.matrix and (args.candidate_python or args.calibration or args.stopped):
        parser.error("candidate, calibration and stopped inputs require --matrix")
    if not (args.matrix or args.throughput or args.rate_calibration) and (
            args.accelerator != "cpu" or args.burst_waves is not None):
        parser.error("--accelerator hip and --burst-waves need --matrix, --throughput or --rate-calibration")
    if (args.throughput or args.rate_calibration) and args.repeat is not None:
        parser.error("rate trials have a fixed number of repetitions")
    if args.repeat is None:
        args.repeat = 17 if args.matrix else 1
    if args.stopped_databases:
        print(json.dumps(stopped_databases(args.output), sort_keys=True))
    elif args.database:
        print(json.dumps(database_cut(args.output), sort_keys=True))
    elif args.live_trial:
        live_trials(args.output.resolve(), args.repeat, args.copies, args.updates)
    elif args.variety_trial:
        variety_trials(args.output.resolve(), args.repeat, args.draw_count, args.history_keys)
    elif args.throughput or args.rate_calibration:
        probe_rates(args.output.resolve(), args.seconds, args.waves, args.accelerator, args.burst_waves,
                    paired=args.rate_calibration)
    elif args.matrix:
        print(json.dumps(matrix(args.output.resolve(), args.candidate_python, args.seconds, args.repeat,
                                args.pairs, args.calibration, waves=args.waves, stopped=args.stopped,
                                accelerator=args.accelerator, burst_waves=args.burst_waves), sort_keys=True))
    else:
        pilot(args.output.resolve(), args.mode, args.repeat)
