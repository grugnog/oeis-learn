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
from contextlib import contextmanager

LONG_CUTS = (64, 640, 2048, 40100, 401000)
LIVE_VARIANTS = ("original", "receipts", "steps", "combined", "combined-parallel")


def live_space(state, *, fallback=False, generations=5):
    """Account for the disposable state after the replay process has stopped."""
    import re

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
    learners = {root / (r["learner"] + (".replica" if r.get("learner_replica") else "")) for r in rows}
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
        elif (root / "pages") in path.parents:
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
    if "ranges" in rows[-1]:
        from oeis_learn import checkpoint_pages
        with checkpoint_pages.readable(image, header=rows[-1]["ranges"]) as copy:
            return _live_tables(copy, result)
    return _live_tables(image, result)


def _live_tables(image, result):
    from contextlib import closing
    import sqlite3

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
    """Seek by key on large tables. Only use rank offsets within a bounded small table."""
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

    key_cap = min(1 << 20, (8 << 20) // (max(1, limit)*len(keys)))
    skipped = 0
    interior = "unverified"

    def bounded(key):
        # Rowids and primary keys cannot be NULL. Bound every projected
        # component, including the value used to seek the next stratum.
        return f"CASE WHEN length(CAST({key} AS BLOB))<={key_cap} THEN {key} END"

    projection = ",".join(map(bounded, keys))

    def take(where, params, order, n, offset=0):
        nonlocal skipped
        sql = f"SELECT {projection} FROM {name} {where} {order} LIMIT ? OFFSET ?"
        picked = []
        for row in db.execute(sql, (*params, min(n, limit - len(rows)), offset)):
            if None in row:
                skipped += 1
            else:
                rows[row] = None
                picked.append(row)
        return picked

    if count <= limit:
        take("", (), "", limit)
    else:
        width = max(1, limit // 12)
        # Read from both ends, even when the primary key mixes ASC and DESC.
        if without:
            pk, = db.execute("SELECT name FROM pragma_index_list(?) WHERE origin='pk'", (table,)).fetchone()
            directions = [rev for rev, in db.execute(
                'SELECT "desc" FROM pragma_index_xinfo(?) WHERE key ORDER BY seqno', (pk,))]
            ends = []
            for reverse in (False, True):
                order = ",".join(k + (" DESC" if rev ^ reverse else " ASC")
                                 for k, rev in zip(keys, directions, strict=True))
                ends.append(take("", (), "ORDER BY " + order, width))
            if count <= 4096 and len(rows) < limit:
                # Dedicate the first interior window to the median, even
                # for very small samples or a single dense period.
                for eighth in (4, 2, 6, 1, 3, 5, 7):
                    if take("", (), "ORDER BY " + order, width, count * eighth // 8):
                        interior = "rank windows"
            elif all(ends) and len(rows) < limit:
                # Seek the first varying numeric component under a fixed
                # prefix. Mixed direction keys retain their own index order.
                left, right = (end[0] for end in ends)
                for j, (a, b) in enumerate(zip(left, right)):
                    if a == b:
                        continue
                    if type(a) is type(b) is int:
                        prefix = [f"{key}=?" for key in keys[:j]]
                        predicate = " AND ".join([*prefix, f"{keys[j]}>=?"])
                        for eighth in (4, 2, 6, 1, 3, 5, 7):
                            pivot = min(a,b) + abs(a-b)*eighth//8
                            if take(f"WHERE {predicate}", (*left[:j], pivot),
                                    f"ORDER BY {keys[j]}", width):
                                interior = "numeric key ranges"
                    break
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
                    found = db.execute(f"SELECT {bounded(field)},{projection} FROM {name} WHERE {predicate} "
                                       f"ORDER BY {field} {order} LIMIT 1", params).fetchone()
                    if found is None:
                        break
                    if None in found:
                        skipped += 1
                        if found[0] is None:
                            break
                    else:
                        rows[found[1:]] = None
                    predicate, params = f"{field} {op} ?", (found[0],)
        if not without:
            for i in range(1, 9):
                pivot = low + (high - low) * i // 9
                if take(f"WHERE {fields}>=?", (pivot,), f"ORDER BY {fields}", width):
                    interior = "numeric key ranges"
        # Fill gaps left by overlapping windows, including sparse rowids.
        if len(rows) < limit:
            take("", (), "", limit)
    coverage = dict(indexed_strata=strata, interior="complete" if count == len(rows) else interior,
                    unsampled_rows=count-len(rows), oversized_key_seeks=skipped, max_key_component_bytes=key_cap,
                    limitations=[] if count == len(rows) else
                    ["edge and key-range bias", "unobserved groups and outliers possible"])
    return keys, rows, coverage


def _field_stats(values):
    freq = Counter((type(v), v) for v in values if v is not None)
    sizes = [(len(v if isinstance(v, bytes) else str(v).encode()), n) for (_, v), n in freq.items()]
    return dict(values=freq.total(), unique=len(freq), bytes=sum(size*n for size, n in sizes),
                largest=max((size for size, _ in sizes), default=0), max_fanout=max(freq.values(), default=0))


def _sample_table(db, table, limit):
    name = _identifier(table)
    columns = [col[0] for col in db.execute(f"SELECT * FROM {name} LIMIT 0").description]
    count, = db.execute(f"SELECT count(*) FROM {name}").fetchone()
    keys, selected, coverage = _sample_keys(db, table, columns, count, limit)
    # Avoid materializing an oversized payload in Python. Do not count a
    # truncated value as a duplicate. Report missing coverage explicitly.
    cap = min(1 << 20, (64 << 20) // (max(1, len(selected)) * len(columns)))
    query = []
    for col in map(_identifier, columns):
        large = f"length(CAST({col} AS BLOB))>{cap}"
        query.append(f"CASE WHEN {large} THEN NULL ELSE {col} END, {large}")
    where = " AND ".join(f"{k}=?" for k in keys)
    sql = f"SELECT {','.join(query)} FROM {name} WHERE {where}"
    rows, omitted, invalid, nulls, nested = [], Counter(), Counter(), Counter(), {}
    for key in selected:
        cells = db.execute(sql, key).fetchone()
        rows.append(cells[::2])
        for col, value, large in zip(columns, cells[::2], cells[1::2]):
            if large:
                omitted[col] += 1
            elif value is None:
                nulls[col] += 1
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
                  sampling=dict(basis=basis, **coverage, omitted=dict(omitted), nulls=dict(nulls),
                                invalid_json=dict(invalid), max_cell_bytes=cap),
                  fields={col: _field_stats(r[i] for r in rows) for i, col in enumerate(columns)},
                  nested={col: _field_stats(values) for col, values in nested.items()})
    return result, rows


def checked_layouts(db, probes=2048, *, rowids=None):
    """Estimate reuse via event-weighted seeks. Emit counts only, never index lists."""
    low, = db.execute("SELECT min(rowid) FROM clean_events").fetchone()
    high, = db.execute("SELECT max(rowid) FROM clean_events").fetchone()
    seeks = min(probes, high-low+1) if low is not None else 0
    distinct, entries, generations = set(), set(), set()
    counts, sizes = Counter(), Counter()
    cap = 1 << 20
    previous = None
    basis = "even rowid seeks, sparse gaps can bias coverage"
    if rowids is None:
        rowids = (low + (high-low)*i//max(seeks-1, 1) for i in range(seeks))
    else:
        basis = "every copied occurrence in the private sample"
        seeks = len(rowids)
    for start in rowids:
        if previous is not None and start <= previous:
            continue
        previous, generation, entry, result = db.execute(
            "SELECT rowid,generation,entry,result FROM clean_events WHERE rowid>=? ORDER BY rowid LIMIT 1",
            (start,)).fetchone()
        entries.add(entry)
        generations.add(generation)
        row = db.execute("""SELECT CASE WHEN length(CAST(o.value AS BLOB))<=? THEN o.value END
            FROM clean_results r JOIN clean_objects o ON o.id=r.verdict WHERE r.id=?""", (cap, result)).fetchone()
        if not row or row[0] is None:
            counts["missing_or_oversized"] += 1
            continue
        try:
            positions = json.loads(row[0])["checked_indices"]
            if not isinstance(positions, list) or any(type(s) is not str for s in positions):
                raise ValueError
        except (ValueError, TypeError, KeyError, RecursionError):
            counts["unreadable"] += 1
            continue
        raw = json.dumps(positions, separators=(",", ":")).encode()
        key = hashlib.sha256(raw).digest()
        sizes["all"] += len(raw)
        if key not in distinct:
            distinct.add(key)
            sizes["distinct"] += len(raw)
        try:
            numbers = [int(s) for s in positions]
            if (not numbers or any(str(n) != s for n, s in zip(numbers, positions))
                    or any(a >= b for a, b in zip(numbers, numbers[1:]))):
                raise ValueError
            span = numbers[-1]-numbers[0]+1
            kind = "contiguous" if span == len(positions) else (
                "gapped" if (span+7)//8 < len(raw) else "wide")
        except ValueError:
            kind = "other"
        counts[kind] += 1
        sizes[kind] += len(raw)
    return dict(basis=basis, probes=seeks,
                sampled=sum(counts.values()), entries=len(entries), generations=len(generations),
                max_verdict_bytes=cap, distinct_layouts=len(distinct), events=dict(counts),
                position_json_bytes=dict(sizes))


def stopped_databases(directory, *, layouts=False):
    """Inspect standalone databases in a stopped run. Open no training services."""
    import stat

    def pins():
        result = {}
        names = ("archive.sqlite",) if layouts else ("archive.sqlite", "current.sqlite", "visible-index.sqlite")
        for name in names:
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
        path = directory / name
        result[name] = database_cut(path, layouts=True) if layouts else database_cut(path)
        if pins() != before:
            raise ValueError("stopped database changed during inspection")
    return result


def database_cut(path, *, limit=256, fallback=False, layouts=False):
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
        if layouts:
            return checked_layouts(db)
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
            if pages is None and rows and not result["sampling"]["omitted"]:
                with closing(sqlite3.connect(":memory:")) as rebuilt:
                    rebuilt.execute(f"PRAGMA page_size={out['page_size']}")
                    rebuilt.execute("CREATE TABLE sample(" + ",".join(f"v{i}" for i in range(len(fields))) + ")")
                    rebuilt.executemany("INSERT INTO sample VALUES(" + ",".join("?"*len(fields)) + ")", rows)
                    size = rebuilt.execute("PRAGMA page_count").fetchone()[0] - 1
                    result["rebuilt_bytes"] = size * out["page_size"]
                    result["estimate_basis"] = "sample only, rowid table without indexes"
            out["tables"][name] = result
        return out


def allocation(path, role):
    """Pin allocated and logical bytes on a closed file, excluding no physical pages."""
    stat = path.stat()
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected standalone file")
    with path.open("rb") as f:
        checksum = hashlib.file_digest(f, "sha256").hexdigest()
    after = path.stat()
    if (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns) != (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError("changed file during inventory")
    return dict(role=role, device=stat.st_dev, inode=stat.st_ino, allocated=stat.st_blocks*512,
                length=stat.st_size, sha256=checksum)


def format6_inventory(root):
    """Full private measurement on a stopped copy. Keep the producer lock throughout."""
    from fixtures.storage_oracle import source_graph
    from oeis_learn import migration

    if not (root / "archive.sqlite").is_file() or (root / "recovery").exists():
        raise ValueError("requires an unmixed format-6 publication")
    with migration._read(root) as source:
        graph = source_graph(source)
        # Independently authenticate object values, prompt, membership, frozen code and order.
        if sum(1 for _ in migration._legacy_events(source)) != graph["events"]:
            raise ValueError("event inventory mismatch")
        receipt = source.receipt
        period = source.bundle["random_proposals"]["template_period"]
        templates, = source.db.execute("SELECT count(*) FROM proposal_templates").fetchone()
        if templates != source.bundle["random_proposals"]["template_count"]:
            raise ValueError("templates outside verified period or generation")
        roles = {"archive.sqlite": "archive", "history/lineage.sqlite": "lineage"}
        files, other = [], []
        for name, expected in source.assets.items():
            item = allocation(root / name, roles.get(name, "model" if name.startswith("model-") else "learner"))
            if item["sha256"] != expected:
                raise ValueError("asset changed after authentication")
            (files if name in roles else other).append(item)
        inventory = dict(format=6, producer=receipt["source_revision"], publication=receipt,
                    catalog=receipt["catalog_revision"], templates=templates, period=period,
                    template_digest=source.bundle["random_proposals"]["template_digest"],
                    training_seal=source.summary.get("training_seal"), graph=graph, files=files,
                    continuation=other, source=fingerprint([receipt, source.assets]))
        return dict(inventory, inventory=fingerprint(inventory))


def check_evidence_queries(root, digest):
    """Keep the DuckDB SQLite extension out of the process owning the native connection."""
    from oeis_learn.evidence_store import INDEX, Reader

    with Reader(root, digest) as reader:
        names = reader.report["files"]
        query = dict(database=str(root/INDEX), files=[str(root/name) for name in names if name.endswith(".parquet")])
        expected = list(reader.db.execute("""WITH hits AS (
                SELECT generation,status,entry,evaluation FROM evidence_occurrences WHERE proposal IS NOT NULL
                GROUP BY generation,status,entry,evaluation HAVING count(DISTINCT proposal)>1)
            SELECT generation,status,count(*),sum(matched),sum(prefix),count(proposal),count(DISTINCT evaluation),
                   (SELECT count(*) FROM hits h WHERE h.generation=e.generation AND h.status=e.status)
            FROM evidence_occurrences e GROUP BY 1,2 ORDER BY 1,2"""))
    answer = subprocess.run([sys.executable, "-m", "scripts.evidence_queries"], check=True,
                            text=True, input=json.dumps(query), stdout=subprocess.PIPE)
    observed = json.loads(answer.stdout)
    if observed is None:
        return dict(status="unavailable")
    with Reader(root, digest) as reader:
        if observed != [list(row) for row in expected] or sum(r[2] for r in observed) != reader.report["events"]:
            raise ValueError("analytical totals disagree with ordered evidence")
    return dict(status="matched", occurrences=sum(r[2] for r in observed),
                pending=sum(r[2] for r in observed if r[1] == "pending"), groups=len(observed),
                multi_origin_groups=sum(r[7] for r in observed))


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
    observations, free, boundaries = [], [], []
    stop = Event()

    def observe(phase=None):
        cut = storage_cut({"work": work})
        available = shutil.disk_usage(work).free
        observations.append(cut["allocated"])
        free.append(available)
        if phase:
            boundaries.append(dict(phase=phase, logical=cut["logical"], allocated=cut["allocated"],
                                   free=available, vanished=cut["vanished"]))
        return cut["allocated"]

    def sample():
        while not stop.wait(.01):
            observe()

    observe("before")
    pool = ThreadPoolExecutor(max_workers=1)
    reader = pool.submit(sample)
    try:
        preview = migrate(*args, stage=stage, workers=1)
        stage_bytes = observe("sealed")
        applied = migrate(*args, preview["digest"], stage=stage)
        if applied["reconciled"] != preview["expected"]:
            raise ValueError("restore mismatch")
        installed = observe("verified_install")
        peak = max(observations)
        with Run(source.catalog, args[-1], "cpu", fast_workers=1, solver_workers=1, check_workers=1) as run:
            version = run.writer.version
            run.update_learner(8, 8)
            if run.writer.version != version + 1:
                raise ValueError("next-save control did not train")
            first_save_sample = len(observations)
            observe("trained")
        from oeis_learn.state import RecoveryPoints
        record = RecoveryPoints(args[-1]).record()[0]
        if record["generation"] != 2 or record["summary"]["model_version"] != version + 1:
            raise ValueError("next save did not retain the trained model")
        observe("retired")
    finally:
        stop.set()
        pool.shutdown()
        reader.result()
    volume = forecast["volumes"][str(work.stat().st_dev)]
    return dict(length=length, forecast=forecast, observations=len(observations), stage=stage_bytes,
                installed=installed, peak=peak, next_peak=max(observations), boundaries=boundaries,
                minimum_free=min(free), device_delta=boundaries[0]["free"]-min(free),
                trained_save_extra=max(observations[first_save_sample:])-boundaries[-2]["allocated"],
                upper=volume["conversion_bytes"]["upper"], next_upper=volume["next_save_bytes"]["upper"])


@contextmanager
def private_scratch(output):
    """Keep failed child output before the disposable cut and its private data disappear."""
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        try:
            yield scratch
        except BaseException as exc:
            with (output/"failure.log").open("ab") as out:
                out.write((type(exc).__name__+"\n").encode())
                for log in Path(scratch).rglob("log"):
                    if log.is_file() and not log.is_symlink():
                        with log.open("rb") as src:
                            shutil.copyfileobj(src, out)
                out.flush()
                os.fsync(out.fileno())
            raise


def attempt_state(output, phase, durable, **context):
    """Keep the previous intact marker if writing the next one is interrupted."""
    temp = output / ".attempt.tmp"
    temp.write_text(json.dumps(dict(context, phase=phase, durable_blocks=durable), sort_keys=True))
    temp.replace(output / "attempt.json")


def open_deleted(proc, roots, seen):
    """Account each anonymous temporary file once across names and descriptors."""
    for fd in (proc/"fd").iterdir():
        try:
            target = os.readlink(fd)
            if not target.endswith(" (deleted)") or not any(Path(target).is_relative_to(r) for r in roots):
                continue
            info = fd.stat()
        except FileNotFoundError:
            continue
        if not info.st_nlink and (info.st_dev, info.st_ino) not in seen:
            seen.add((info.st_dev, info.st_ino))
            yield info


def sample_state(state, pid, immutable):
    """Poll the writable state only. Sealed subtrees have no in-place writes."""
    import stat

    allocated = logical = unlinked = 0
    seen = set()
    todo = [state]
    while todo:
        folder = todo.pop()
        try:
            children = list(folder.iterdir())
        except FileNotFoundError:
            continue
        for path in children:
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(info.st_mode):
                if path.parent == state and path.name in {"history", "cold", "prompts"}:
                    stamp = (info.st_dev, info.st_ino, info.st_mtime_ns)
                    if path not in immutable or immutable[path][0] != stamp:
                        from scripts.profile_report import storage_cut
                        immutable[path] = stamp, storage_cut({"sealed": path})
                    _, cut = immutable[path]
                    allocated += cut["allocated"]
                    logical += cut["logical"]
                else:
                    todo.append(path)
            elif stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) not in seen:
                seen.add((info.st_dev, info.st_ino))
                allocated += info.st_blocks * 512
                logical += info.st_size
    proc = Path("/proc") / str(pid)
    written = None
    try:
        unlinked = sum(info.st_blocks * 512 for info in open_deleted(proc, (state,), seen))
        written = int(dict(line.split(": ", 1) for line in (proc/"io").read_text().splitlines())["write_bytes"])
    except (KeyError, OSError):
        pass
    return allocated + unlinked, logical, unlinked, written


def measure(python, directory, mode, *, settings=None, env=None):
    """Use a fresh process per arm. Sample outside its charged CPU clocks."""
    import resource

    def reaped():
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
        return children.ru_utime + children.ru_stime

    samples, immutable = [], {}
    preflight = time.process_time_ns()
    if (directory / "state").is_dir():
        # Never walk a large copied history for the first time in the timed child.
        sample_state(directory / "state", os.getpid(), immutable)
    inventory_cpu = time.process_time_ns() - preflight
    before = reaped()
    sample_cpu = 0
    start = time.monotonic_ns()
    with (directory / "log").open("xb") as log, subprocess.Popen(
            [python, "-m", "fixtures.storage_replay", str(directory), mode, json.dumps(settings or {})], env=env,
            stdout=log, stderr=subprocess.STDOUT) as proc:
        try:
            while True:
                begin = time.process_time_ns()
                allocated, logical, unlinked, written = sample_state(directory/"state", proc.pid, immutable)
                samples.append((time.monotonic_ns()-start, allocated, shutil.disk_usage(directory).free,
                                logical, unlinked, written))
                sample_cpu += time.process_time_ns()-begin
                if proc.poll() is not None:
                    break
                time.sleep(.1)
        except BaseException:
            proc.terminate()
            raise
    if proc.returncode:
        raise ValueError(f"replay child exited {proc.returncode}, see private failure.log")
    independent = reaped() - before
    row = json.loads((directory / "report").read_text())
    cuts = {"live": 5, "variety": 3, "retention": 1}
    if mode in cuts:
        row["space"] = live_space(directory / "state", generations=cuts[mode])
    saves = [ns / 1e9 for ns in row["save_ns"]] if "save_ns" in row else [row["routine"], row["final"]]
    tree = row["process"] + row["children"]
    if "helper_start_ns" in row:
        from scripts.profile_workload import replay_charge
        # These helpers execute the original evaluator only. Any future offload
        # needs a measured shifted delta before it can enter the comparison.
        row["coordination"] = replay_charge(round(row["cpu"] * 1e9),
                                            row["helper_stop_ns"] - row["helper_start_ns"], 0, row["resolved"])
    active = samples
    if "active_interval" in row:
        opening, closing = row["active_interval"]
        active = [s for s in samples if opening <= start+s[0] <= closing]
        row["active_samples"] = len(active)
        row["save_peaks"] = [max((s[1] for s in active if lo <= (start+s[0]-opening)/1e9 <= hi), default=None)
                             for lo, hi in row["routine_windows"]]
    row.update(tree_cpu=tree, independent_cpu=independent, exit_cpu=independent-tree, samples=samples,
               initial_inventory_cpu_ns=inventory_cpu, sampler_cpu_ns=sample_cpu, peak_active_bytes=max((s[1] for s in active), default=None),
               peak_unlinked_bytes=max(s[4] for s in samples), peak_logical_bytes=max(s[3] for s in samples),
               child_write_bytes=max((s[5] for s in samples if s[5] is not None), default=None),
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
                    with private_scratch(output) as temp:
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


def installed_build(accelerator):
    """Observe the installed modules inside the actual training or reader interpreter."""
    import base64
    import csv
    import io
    from contextlib import closing
    from importlib.metadata import distribution, version
    from oeis_learn import _native
    import torch

    def sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    package = Path(_native.__file__).parent
    dist = distribution("oeis-learn")
    record = dist.read_text("RECORD")
    members = {name: h for name, h, _ in csv.reader(io.StringIO(record))}
    modules = {str(p.relative_to(package)): sha(p) for p in package.rglob("*.py")}
    native = sha(Path(_native.__file__))
    present = dict(modules, **{Path(_native.__file__).name: native})
    if (package.resolve() != Path(dist.locate_file("oeis_learn")).resolve()
            or any(name.startswith("oeis_learn/") and name.endswith(".py")
                   and name.split("/", 1)[1] not in present for name in members)):
        raise ValueError("missing or shadowed wheel module")
    for name, checksum in present.items():
        encoded = base64.urlsafe_b64encode(bytes.fromhex(checksum)).rstrip(b"=").decode()
        if members.get("oeis_learn/"+name) != "sha256="+encoded:
            raise ValueError("installed bytes differ from wheel record")
    hardware = {"accelerator": accelerator}
    if accelerator == "hip":
        if not torch.version.hip or not torch.cuda.is_available():
            raise ValueError("HIP requested but unavailable")
        device = torch.cuda.get_device_properties(0)
        hardware.update(hip=torch.version.hip, name=device.name, architecture=getattr(device, "gcnArchName", None),
                        memory=device.total_memory)
    with closing(_native.Store("")) as db:
        options = sorted(r[0] for r in db.execute("PRAGMA compile_options"))
        sqlite = db.execute("SELECT sqlite_version()").fetchone()[0]
    return dict(revision=_native.build_revision(), native=native, record=hashlib.sha256(record.encode()).hexdigest(),
                modules=modules, sqlite=sqlite, options=options, guest=hashlib.sha256(bytes(_native.guest_bytes())).hexdigest(),
                python=sys.version, torch=torch.__version__, z3=version("z3-solver"), hardware=hardware)


def build(python, env, accelerator="cpu"):
    probe = ("import json,sys; from scripts.profile_storage import installed_build; "
             "print(json.dumps(installed_build(sys.argv[1])))")
    return json.loads(subprocess.check_output([python, "-c", probe, accelerator], env=env))


DRIVER_FILES = ("profile_storage", "compare_storage", "profile_workload", "profile_report")
FIXTURES = ("storage_replay", "drivers", "catalog", "admission", "storage_oracle", "storage_trace", "storage_variety")
CACHE_MODE = "cold application process, unmanaged OS page cache"


def environment(directory, env):
    import platform
    scripts = Path(__file__).resolve().parent
    fixtures = scripts.parent / "tests/fixtures"
    files = [root / (name+".py") for root, names in ((scripts, DRIVER_FILES), (fixtures, FIXTURES))
             for name in names]
    # A fresh container gets a new hostname. Pin the host boot, kernel and
    # affinity instead. Without a Linux boot ID refuse cross-container reuse.
    system = platform.uname()._asdict()
    try:
        system["node"] = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        pass
    return dict(machine=fingerprint(system), cpus=sorted(os.sched_getaffinity(0)),
                device=directory.stat().st_dev, cache=CACHE_MODE, thread_settings={k: env[k] for k in THREADS},
                hash_seed=env["PYTHONHASHSEED"], timing=env.get("OEIS_PHASE_TIMING"),
                driver={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


def observed_install(arm, directory, env):
    return dict(environment(directory, env), build=fingerprint(arm))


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


def stopped_manifest(stopped, waves):
    """Bind each physical tree to the common workload. Never infer separation from file names."""
    result = {}
    seen_ids, seen_fits = set(), set()
    for kind in ("control", "held-out"):
        root = stopped / kind
        pin = stopped_pin(root)
        rows = json.loads((root/"fits.json").read_text())
        keys = {(r["run"], r["cursor"]) for r in rows}
        fits = {fingerprint([r["entry"], r["structure"], r["assignment"]]) for r in rows}
        if (len(keys) != len(rows) or len(keys) != waves or not keys
                or keys & seen_ids or fits & seen_fits):
            raise ValueError("need disjoint stopped fits and fresh producing cursors")
        seen_ids.update(keys)
        seen_fits.update(fits)
        converted = stopped / "converted" / kind
        candidate = stopped_pin(converted) if converted.exists() else pin
        if converted.exists() and json.loads((converted/"fits.json").read_text()) != rows:
            raise ValueError("converted fit trace differs")
        result[kind] = dict(source=pin, arms=[pin, candidate], workload=fingerprint(rows))
    return result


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
    import math
    if (not math.isfinite(seconds) or seconds <= 0 or repeat < 1 or pairs not in (12, 24, 48)
            or not 6 <= waves <= 8192):
        raise ValueError("invalid comparison parameters")
    pins = None
    if stopped:
        if output.resolve().is_relative_to(stopped.resolve()):
            raise ValueError("keep observations outside the inputs")
        pins = stopped_manifest(stopped, waves)
    a = build(python, env, accelerator)
    b = build(candidate, env, accelerator) if candidate != python else a
    for field in ("guest", "python", "torch", "z3", "sqlite", "options", "hardware"):
        if a[field] != b[field]:
            raise ValueError(f"unmatched {field}")
    strata = workloads(seconds, waves, stopped=bool(stopped), burst_waves=burst_waves)
    return dict(environment(output.parent, env), version=4, arms=[a, b],
                seconds=seconds, waves=waves, burst_waves=burst_waves, stopped=pins, accelerator=accelerator,
                strata=strata, repeat=repeat, pairs=pairs, seed=8181, order="alternating AB BA", draws=10000,
                workers=[1, 1, 2])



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


def live_trials(output, rounds, repeats, updates, *, ranges=False):
    """Run one arm at a time. Retain diagnostics privately, including failures."""
    if rounds < 1 or updates < 1:
        raise ValueError("need positive rounds and updates")
    variants = ("combined", "split", "split-parallel") if ranges else LIVE_VARIANTS
    output.mkdir(mode=0o700)
    env = live_env()
    reference = None
    with (output / "live.jsonl").open("x") as out:
        for iteration in range(rounds):
            for variant in (variants[::-1] if iteration % 2 else variants):
                settings = dict(variant=variant, repeats=repeats, updates=updates)
                row = {}
                try:
                    with private_scratch(output) as temp:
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


def retention_trials(output, rounds):
    """Alternate the order, on independent copies of one deterministic delivery trace."""
    from scripts.compare_storage import RETENTION, retention_review

    if rounds < 1:
        raise ValueError("need positive rounds")
    output.mkdir(mode=0o700)
    expected = None
    with (output / "retention.jsonl").open("x") as out:
        for iteration in range(rounds):
            cases = {}
            for name in (reversed(RETENTION) if iteration % 2 else RETENTION):
                settings = RETENTION[name]
                with private_scratch(output) as temp:
                    row = measure(sys.executable, Path(temp), "retention", settings=settings, env=live_env())
                cases[name] = dict(row, settings=settings, iteration=iteration)
                print(json.dumps(dict(cases[name], case=name), allow_nan=False), file=out, flush=True)
                os.fsync(out.fileno())
                print(json.dumps(dict(case=name, iteration=iteration, cpu_ns=row["cpu_ns"],
                                      peak_bytes=row["peak_bytes"])), flush=True)
            cut = tuple(cases["control"][k] for k in ("revision", "source", "work"))
            if expected is None:
                expected = cut
            if cut != expected or not retention_review(cases):
                raise ValueError("changed retention workload, receipts, scope or learner")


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
                    with private_scratch(output) as temp:
                        row = measure(sys.executable, Path(temp), "variety", settings=settings, env=env)
                    if results and any(row[k] != results[0][k] for k in
                                       ("behavior", "revision", "device", "submitted", "failures", "steps", "distinct",
                                        "checkpoints", "failed_receipts", "next_update")):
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
    return dict(reads=reads, observed=cut["observed"], extra=extra, start=fingerprint(cut["roots"]), revision=cut["revision"],
                accelerator=cut["accelerator"],
                device=directory.stat().st_dev, clock_resolution=time.get_clock_info("monotonic").resolution,
                throttle_before=before, throttle_after=throttle())


def observe(python, directory, spec, env):
    """Run one fixed cut. A cold point and a cold page require distinct processes."""
    before = throttle()
    row = measure(python, directory, spec["mode"], env=env,
                  settings=dict(audit=True, depth=spec["depth"], duration=spec["duration"],
                                waves=spec.get("waves"), held_out=spec.get("held_out", False),
                                accelerator=spec.get("accelerator", "cpu"), diagnostic=spec.get("diagnostic", False)))
    row.update(throttle_before=before, throttle_after=throttle(), reads={})
    reopened = _reader(python, directory, "restore", env)
    row["in_process_restore"] = row["restore"]
    if "observed" in row:
        row["restored_install"] = reopened["observed"]
    row["restore_ns"] = reopened["restore"]
    row["restored"] = reopened["restored"]
    row["restore"] = reopened["restore"] / 1e9
    row["independent_restore"] = reopened["pid"]
    if spec["reads"]:
        for kind in ("point", "donor"):
            row["reads"][kind] = _reader(python, directory, kind, env)
    return row


def trace_summary(control, row):
    """Trace overhead and exclusive times only. This never issues a qualification verdict."""
    from statistics import median
    from scripts.compare_storage import _valid_flow, _valid_thirds, sustained_error
    from scripts.profile_report import storage_mismatches
    from scripts.profile_workload import LEARNER_DIGESTS

    try:
        for item in (control, row):
            error = sustained_error(item)
            if error or not _valid_flow(item, len(item["demand"])) or not _valid_thirds(item):
                raise ValueError(error or "changed demand or work")
        errors = storage_mismatches(control, row)
        for field in ("revision", "mode", "accelerator", "device", "depth"):
            if row[field] != control[field]:
                errors.append(f"changed {field}")
        if row["mode"] == "paced" or row["delivery_order"] == control["delivery_order"]:
            for field in (*LEARNER_DIGESTS, "delivery_order", "roots"):
                if row[field] != control[field]:
                    errors.append(f"changed {field}")
        if errors:
            raise ValueError(errors[0])
        groups = row["diagnostics"]["groups"]
        first, previous = 0, 0
        for index, g in enumerate(groups):
            end = g["end"]
            if (first != g["first"] or not first < end <= len(row["flow"])
                    or not previous <= g["start_ns"] < g["end_ns"] <= row["wall"]*1e9
                    or g["start_ns"] > round(row["flow"][first][2]*1e9)
                    or g["end_ns"] < round(row["flow"][end-1][3]*1e9)
                    or g["end_ns"]-g["start_ns"] != g["wall_ns"]
                    or g["queue"] != row["queue"][index]
                    or g["checks"] != 16*end or g["supports"] != row["start_counts"]["new_verdicts"]+16*end
                    or any(type(n) is not int or n < 0 for pair in g["phases"].values() for n in pair)
                    or [sum(v[i] for v in g["phases"].values()) for i in (0,1)] != [g["wall_ns"], g["owner_ns"]]):
                raise ValueError(f"unreconciled group {index}")
            first, previous = end, g["end_ns"]
        if (first != len(row["flow"]) or len(groups) != len(row["queue"])
                or groups[-1]["steps"] != row["steps"]):
            raise ValueError("missing group")
    except (TypeError, AttributeError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError("invalid trace") from exc

    def describe(block):
        phases = {k for g in block for k in g["phases"]}
        return dict(wall_ms=median(g["wall_ns"] for g in block)/1e6,
                    owner_ms=median(g["owner_ns"] for g in block)/1e6,
                    phase_ms={k: median(g["phases"].get(k, [0])[0] for g in block)/1e6 for k in sorted(phases)})

    third = max(1,len(groups)//3)
    return dict(diagnostic=True, groups=len(groups), mode=row["mode"], depth=row["depth"],
                wall_ratio=row["wall"]/control["wall"], early=describe(groups[:third]), late=describe(groups[-third:]),
                slowest=max(groups, key=lambda g:g["wall_ns"])["first"],
                saves=row["saves"], restore=row["restore"], replay=row["diagnostics"]["replay_ns"]/1e9)


def diagnose_groups(output, waves, accelerator, *, cases=(("paced", 0), ("burst", 10)), rounds=1):
    """Pair on/off controls on disposable cuts. Alternate order over repeated rounds."""
    if rounds < 1 or waves < 12 or waves > 8192 or waves % 12:
        raise ValueError("select positive rounds and a multiple of twelve offers up to 8192")
    output.mkdir(mode=0o700)
    env = comparison_env()
    env.pop("OEIS_PHASE_TIMING", None)
    arm = build(sys.executable, env, accelerator)
    settings = dict(diagnostic=True, cases=cases, waves=waves, accelerator=accelerator, rounds=rounds,
                    arm=arm, **environment(output, env))
    (output/"design.json").write_text(json.dumps(settings, sort_keys=True))
    rows, summaries = [], []
    with (output/"raw.jsonl").open("x") as out:
        for trial in range(rounds):
            for mode, depth in cases:
                pair = {}
                for trace in ((True, False) if trial%2 else (False, True)):
                    spec = dict(mode=mode, depth=depth, duration=None, reads=False, waves=waves,
                                diagnostic=trace, accelerator=accelerator)
                    child_env = dict(env, OEIS_PHASE_TIMING="summary") if trace else env
                    print(f"Starting {mode} depth {depth}, round {trial+1}/{rounds}, trace {trace}", flush=True)
                    attempt_state(output, "trace", len(rows), mode=mode, depth=depth, trial=trial, trace=trace)
                    with private_scratch(output) as temp:
                        row = observe(sys.executable, Path(temp), spec, child_env)
                    expected = observed_install(arm, output, child_env)
                    if row["observed"] != expected or row["restored_install"] != expected:
                        raise ValueError("diagnostic machine or installed build changed")
                    row.update(trial=trial, trace=trace)
                    print(json.dumps(row, allow_nan=False), file=out, flush=True)
                    os.fsync(out.fileno())
                    rows.append(row)
                    pair[trace] = row
                    attempt_state(output, "trace", len(rows), mode=mode, depth=depth, trial=trial, trace=trace)
                summaries.append(trace_summary(pair[False], pair[True]))
                (output/"summary.json").write_text(json.dumps(summaries, indent=2))
                print(json.dumps(summaries[-1]), flush=True)
    return rows


def throughput_result(row, waves):
    """Identify incomplete demand and empty rate windows before expensive pairing."""
    import math
    from scripts.compare_storage import _metrics, _valid_flow, _valid_thirds, sustained_error
    from scripts.profile_workload import storage_work_errors

    issues = storage_work_errors(row)
    if error := sustained_error(row):
        issues.append(error)
    if not _valid_thirds(row) or not _valid_flow(row, waves):
        issues.append("unreconciled cutoff or insufficient demand")
    rates = _metrics(dict(duration=row["duration"]), [row])
    if not all(map(math.isfinite, rates.values())):
        raise ValueError("invalid preflight rate")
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
    from scripts.compare_storage import design_error, observation_error
    if error := design_error(design, candidate=False):
        raise ValueError(error)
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
            attempt_state(output, "preflight", len(summary), stratum=name, arm=0)
            before = time.monotonic()
            try:
                with private_scratch(output) as temp:
                    row = observe(sys.executable, Path(temp), dict(spec, accelerator=accelerator), env)
                if error := observation_error(row, design, 0):
                    raise ValueError(error)
                if (row["revision"] != design["arms"][0]["revision"] or row["accelerator"] != accelerator
                        or row["device"] != design["device"]):
                    raise ValueError("unmatched device, accelerator or revision")
                result = throughput_result(row, spec["waves"])
                print(json.dumps(dict(row, stratum=name), allow_nan=False), file=out, flush=True)
                os.fsync(out.fileno())
            except BaseException as exc:
                print(json.dumps(dict(stratum=name, excluded=type(exc).__name__)), file=out, flush=True)
                os.fsync(out.fileno())
                raise
            summary.append(result)
            attempt_state(output, "preflight", len(summary), stratum=name, arm=0)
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


def probe_rates(output, seconds, waves, accelerator, burst_waves, *, paired, previous=None):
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
    if previous:
        # Reject a changed input before paying for six new controls.
        reusable_prefix(previous, plan, None)
    estimates = {}
    probe = throughput(output / "preflight", plan, env, estimates)
    if any(r["issues"] for r in probe):
        report = dict(diagnostic=True, rates_stable=False, reason="incomplete preflight", preflight=probe)
    else:
        print("Preflight complete. Checking paired reference trials.", flush=True)
        collect_matrix(output, plan, (sys.executable, sys.executable), env, None, None, estimates, previous)
        report = assess_rates(output, plan)
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report), flush=True)
    return report


def matrix(output, candidate, seconds, repeat, pairs, calibration, *, waves=64, stopped=None, accelerator="cpu",
           burst_waves=None, previous=None):
    from scripts.compare_storage import assess_matrix, design_error
    env = comparison_env()
    interpreters = (sys.executable, candidate or sys.executable)
    design = freeze(output, *interpreters, seconds, repeat, pairs, env=env, waves=waves, stopped=stopped,
                    accelerator=accelerator, burst_waves=burst_waves)
    if error := design_error(design, candidate=bool(calibration)):
        raise ValueError(error)
    if calibration:
        if design != json.loads((calibration / "design.json").read_text()):
            raise ValueError("changed frozen settings or machines")
        verdict = assess_matrix(calibration, design, calibration=True)
        if not verdict["pass"]:
            raise ValueError("unresolved calibration, keep the reference and investigate")
    output.mkdir(mode=0o700)
    (output / "design.json").write_text(json.dumps(design, sort_keys=True))
    collect_matrix(output, design, interpreters, env, calibration, stopped, previous=previous)
    return assess_matrix(output, design, calibration=not bool(calibration))


def reusable_prefix(previous, design, calibration):
    """Retry a failed pair from its first position. Never trim a completed slow pair."""
    if previous is None:
        return 0, None
    if json.loads((previous/"design.json").read_text()) != design:
        raise ValueError("changed settings or inputs since interrupted attempt")
    path = previous/"raw.jsonl"
    complete = partial = size = 0
    digest = hashlib.sha256()
    prefix_digest = digest.hexdigest()
    interrupted = False
    with path.open("rb") as source:
        for name, spec in design["strata"].items():
            length = 1 if spec.get("duration") else design["repeat"]
            for pair in range(design["pairs"] if calibration else 6):
                for i in range(2*length):
                    line = source.readline()
                    digest.update(line)
                    if not line.endswith(b"\n"):
                        interrupted = True
                        break
                    row = json.loads(line)
                    position, block = divmod(i, length)
                    arm = position ^ (pair%2)
                    build = design["arms"][arm if calibration else 0]
                    if ((row["stratum"], row["pair"], row["position"], row["arm"], row["block"]) !=
                            (name, pair, position, arm, block) or row["design"] != fingerprint(design)
                            or row["build"] != fingerprint(build) or row["calibration"] != (not calibration)):
                        raise ValueError("changed conditions or out-of-order retry")
                    if "excluded" in row:
                        interrupted = True
                        break
                    if row["revision"] != build["revision"]:
                        raise ValueError("changed installed revision")
                    partial += 1
                if interrupted:
                    if source.read(1):
                        raise ValueError("cannot drop a later observation")
                    return complete, dict(source_raw=digest.hexdigest(), interrupted_pair=pair, stratum=name,
                                          rerun_positions=[0, 1], discarded_incomplete_blocks=partial,
                                          prefix_bytes=size, prefix_digest=prefix_digest)
                complete += partial
                partial = 0
                size, prefix_digest = source.tell(), digest.hexdigest()
    raise ValueError("completed observations cannot be retried")


def collect_matrix(output, design, interpreters, env, calibration, stopped, estimates=None, previous=None):
    pairs, repeat, accelerator = design["pairs"], design["repeat"], design["accelerator"]
    prefix, retry = reusable_prefix(previous, design, calibration)
    if retry:
        (output/"retry.json").write_text(json.dumps(retry, sort_keys=True))
    with (output / "raw.jsonl").open("x") as out, private_scratch(output) as cuts:
        if prefix:
            digest = hashlib.sha256()
            with (previous/"raw.jsonl").open("rb") as original:
                for _ in range(prefix):
                    line = original.readline()
                    digest.update(line)
                    out.write(line.decode())
            if digest.hexdigest() != retry["prefix_digest"]:
                raise ValueError("changed prior observations during copy")
            out.flush()
            os.fsync(out.fileno())
        skip = durable = prefix
        phase = "comparison" if calibration else "calibration"
        resumed = Counter()
        if estimates is not None:
            remainder = skip
            for name in estimates:
                resumed[name] = min(12, remainder)
                remainder -= resumed[name]
            seconds = sum((12-resumed[k])*v[0] for k,v in estimates.items())
            print(f"Starting {72-skip} reference trials (~{seconds/60:.1f} min).", flush=True)
        for stratum, spec in design["strata"].items():
            for pair in range(pairs if calibration else 6):
                if skip:
                    skip -= 2 * (1 if spec.get("duration") else repeat)
                    continue
                for position in range(2):
                    arm = position ^ (pair % 2)
                    index = arm if calibration else 0
                    for block in range(1 if spec.get("duration") else repeat):
                        before = time.monotonic()
                        tag = dict(pair=pair, position=position, arm=arm, block=block,
                                   stratum=stratum, design=fingerprint(design),
                                   build=fingerprint(design["arms"][index]), calibration=not bool(calibration))
                        attempt_state(output, phase, durable, **tag)
                        try:
                            if "extra" in spec:
                                cut = Path(cuts) / f"{index}-{spec['extra']}"
                                if not cut.exists():
                                    cut.mkdir()
                                    reader_cut(interpreters[index], cut, spec["extra"], env, accelerator)
                                row = reader_observation(interpreters[index], cut, spec["extra"], env)
                            else:
                                with private_scratch(output) as directory:
                                    if spec["depth"] == "stopped":
                                        kind = "held-out" if calibration else "control"
                                        frozen = design["stopped"][kind]
                                        source = stopped / kind
                                        if stopped_pin(source) != frozen["source"]:
                                            raise ValueError("changed stopped source")
                                        if index and frozen["arms"][index] != frozen["source"]:
                                            source = stopped / "converted" / kind
                                        copy_stopped(source, Path(directory), frozen["arms"][index])
                                    row = observe(interpreters[index], Path(directory),
                                                  dict(spec, held_out=bool(calibration), accelerator=accelerator), env)
                            if row["revision"] != design["arms"][index]["revision"]:
                                raise ValueError("running a different wheel")
                        except BaseException as exc:
                            print(json.dumps(dict(tag, excluded=type(exc).__name__)), file=out, flush=True)
                            os.fsync(out.fileno())
                            raise
                        print(json.dumps(dict(row, **tag), allow_nan=False), file=out, flush=True)
                        os.fsync(out.fileno())
                        durable += 1
                        attempt_state(output, phase, durable, **tag)
                        progress = f"{stratum} pair {pair+1} position {position+1} block {block+1}"
                        if estimates is not None:
                            # Include setup, drain, independent restore and teardown. The first
                            # observation in each case is its unpaired preflight.
                            estimates[stratum].append(time.monotonic()-before)
                            left = sum((13-len(times)-resumed[k])*sum(times)/len(times) for k,times in estimates.items())
                            progress += f" ({durable}/72, ~{left/60:.1f} min left)"
                        print(progress, file=sys.stderr, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("burst", "paced"), default="paced")
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--growth-cut", type=Path, help="metadata and work counters for a retired save")
    operation.add_argument("--growth-from", type=Path, help="compare retired cuts with a stopped estimate")
    operation.add_argument("--database", action="store_true", help="inspect a stopped SQLite copy")
    operation.add_argument("--format6-inventory", action="store_true",
                           help="authenticate a stopped fixture and enumerate reachable source dependencies")
    operation.add_argument("--migration-forecast", action="store_true",
                           help="forecast a direct migration from a private observations and volumes JSON file")
    operation.add_argument("--long-positions", type=int, nargs="+", choices=LONG_CUTS,
                           help="compare both installed layouts on fresh synthetic 5,000-position cuts")
    operation.add_argument("--installed-pilot", action="store_true",
                           help="install, restore and check both evidence layouts on small CPU fixtures")
    operation.add_argument("--evidence-pilot", action="store_true",
                           help="paired CPU diagnostics on disposable synthetic format-6 inputs")
    operation.add_argument("--evidence-stage", nargs=3, metavar=("SOURCE", "CATALOG", "LAYOUT"),
                           help="prepare a disposable, sealed evidence copy")
    operation.add_argument("--evidence-queries", metavar="DIGEST", help="check aggregates on an isolated copy")
    parser.add_argument("--resume-evidence", action="store_true")
    parser.add_argument("--evidence-rows", type=int, help="maximum rows in a byte-bounded block")
    parser.add_argument("--shard-groups", type=int, help="groups per durable commit in both evidence layouts")
    parser.add_argument("--evidence-forecast", type=Path, help="optional planning inputs for progress messages")
    operation.add_argument("--checked-layouts", action="store_true",
                           help="sample checked position reuse on a stopped format-6 archive")
    operation.add_argument("--stopped-databases", action="store_true",
                           help="read-only inventory of standalone databases in a stopped state directory")
    operation.add_argument("--matrix", action="store_true", help="record all strata on two installed builds")
    operation.add_argument("--trace-groups", action="store_true", help="paired disposable training diagnostic")
    operation.add_argument("--throughput", action="store_true", help="check timed demand in six reference cases")
    operation.add_argument("--rate-calibration", action="store_true", help="preflight then pair six A/A rate cases")
    operation.add_argument("--live-trial", action="store_true", help="diagnose live layouts across five saves")
    operation.add_argument("--range-trial", action="store_true", help="compare standalone and replicated images")
    operation.add_argument("--retention-trial", action="store_true", help="compare failure receipts and samples")
    operation.add_argument("--variety-trial", action="store_true", help="compare independent-draw diagnostics")
    parser.add_argument("--draw-count", type=int, default=32)
    parser.add_argument("--history-keys", type=int, default=1024)
    parser.add_argument("--copies", type=int, choices=range(1, 5), default=2, help="live trial cursors per fit")
    parser.add_argument("--updates", type=int, default=4, help="extra optimizer updates per live trial save")
    parser.add_argument("--repeat", type=int, help="independent blocks per arm (pilot 1, matrix 17)")
    parser.add_argument("--pairs", type=int, choices=(12, 24, 48), default=48)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--accelerator", choices=("cpu", "hip"), default="cpu")
    parser.add_argument("--waves", type=int, help="predeclared fits in each sustained trial")
    parser.add_argument("--burst-waves", type=int, help="separate length for the synthetic burst trace")
    parser.add_argument("--stopped", type=Path, help="private control/ and held-out/ inputs for the matrix")
    parser.add_argument("--candidate-python")
    parser.add_argument("--continue-from", type=Path, help="private interrupted matrix or rate directory")
    parser.add_argument("--calibration", type=Path, help="matching completed calibration required before A/B")
    args = parser.parse_args()
    if (args.resume_evidence or args.evidence_forecast) and not args.evidence_stage:
        parser.error("evidence resume and progress options require --evidence-stage")
    if ((args.evidence_rows is not None or args.shard_groups is not None)
            and not (args.evidence_stage or args.evidence_pilot or args.installed_pilot)):
        parser.error("evidence sizes require --evidence-stage, --evidence-pilot or --installed-pilot")
    if args.continue_from and not (args.matrix or args.rate_calibration):
        parser.error("only paired campaigns support --continue-from")
    if args.waves is None:
        args.waves = 240 if args.trace_groups else 64
    if not args.matrix and (args.candidate_python or args.calibration or args.stopped):
        parser.error("candidate, calibration and stopped inputs require --matrix")
    if args.trace_groups and args.burst_waves is not None:
        parser.error("use --waves for both trace cases")
    if not (args.matrix or args.throughput or args.rate_calibration or args.trace_groups) and (
            args.accelerator != "cpu" or args.burst_waves is not None):
        parser.error("--accelerator hip and --burst-waves need --matrix, --throughput or --rate-calibration")
    if (args.throughput or args.rate_calibration) and args.repeat is not None:
        parser.error("rate trials have a fixed number of repetitions")
    if args.repeat is None:
        args.repeat = 17 if args.matrix else 6 if args.evidence_pilot else 2 if args.installed_pilot else 1
    if args.growth_cut:
        from scripts.profile_capture import storage_snapshot
        metadata = json.loads(args.growth_cut.read_text())
        print(json.dumps(storage_snapshot({"state": args.output}, **metadata), sort_keys=True))
    elif args.growth_from:
        from scripts.profile_report import stopped_growth
        estimate = json.loads(args.output.read_text())
        estimate["training"] = stopped_growth(estimate, json.loads(args.growth_from.read_text()))
        print(json.dumps(estimate, sort_keys=True))
    elif args.migration_forecast:
        from scripts.profile_report import migration_forecast
        print(json.dumps(migration_forecast(**json.loads(args.output.read_text())), sort_keys=True))
    elif args.long_positions:
        from scripts.storage_peak import run_cases
        if len(set(args.long_positions)) != len(args.long_positions) or args.repeat != 1:
            parser.error("one observation per long-position cut and private directory")
        run_cases(args.output, [f"long-{n}" for n in args.long_positions])
    elif args.evidence_pilot or args.installed_pilot:
        from scripts.evidence_pilot import run
        print(json.dumps(run(args.output, pairs=args.repeat, installed=args.installed_pilot,
                             rows=128 if args.evidence_rows is None else args.evidence_rows,
                             shard_groups=2 if args.shard_groups is None else args.shard_groups)))
    elif args.evidence_queries:
        print(json.dumps(check_evidence_queries(args.output, args.evidence_queries), sort_keys=True))
    elif args.evidence_stage:
        from oeis_learn import evidence_store
        from oeis_learn.migration_io import Progress
        from scripts.profile_report import migration_forecast
        source, catalog, layout = args.evidence_stage
        progress = Progress(enabled=True)
        if args.evidence_forecast:
            progress.forecast = migration_forecast(**json.loads(args.evidence_forecast.read_text()))
        report = evidence_store.prepare(source, catalog, args.output, layout=layout,
                                        rows=128 if args.evidence_rows is None else args.evidence_rows,
                                        shard_groups=(evidence_store.SHARD_GROUPS if args.shard_groups is None
                                                      else args.shard_groups),
                                        progress=progress, resume=args.resume_evidence)
        # No migration approval or installed-size claim can be generated by an evidence-only experiment.
        files = [allocation(args.output / name, "part") for name in (*report["files"], evidence_store.SEAL)]
        with evidence_store.Reader(args.output, report["digest"]) as reader:
            total, stored, peak = reader.db.execute("""SELECT sum(records*payload_bytes),sum(records*stored_bytes),
                    max(payload_bytes) FROM evidence_blocks""").fetchone()
        print(json.dumps(dict(scope="publication inputs only", layout=layout, digest=report["digest"],
                              events=report["events"], classification=report["classification"],
                              blocks=report["blocks"], shards=report["shards"],
                              mean_point_block_bytes=total // report["events"] if total else None,
                              mean_point_stored_bytes=stored // report["events"] if stored else None,
                              largest_block_bytes=peak,
                              allocated=sum(f["allocated"] for f in files), files=files), sort_keys=True))
    elif args.format6_inventory:
        print(json.dumps(format6_inventory(args.output), sort_keys=True))
    elif args.stopped_databases or args.checked_layouts:
        print(json.dumps(stopped_databases(args.output, layouts=args.checked_layouts), sort_keys=True))
    elif args.database:
        print(json.dumps(database_cut(args.output), sort_keys=True))
    elif args.trace_groups:
        diagnose_groups(args.output.resolve(), args.waves, args.accelerator, rounds=args.repeat)
    elif args.live_trial or args.range_trial:
        live_trials(args.output.resolve(), args.repeat, args.copies, args.updates, ranges=args.range_trial)
    elif args.retention_trial:
        retention_trials(args.output.resolve(), args.repeat)
    elif args.variety_trial:
        variety_trials(args.output.resolve(), args.repeat, args.draw_count, args.history_keys)
    elif args.throughput or args.rate_calibration:
        probe_rates(args.output.resolve(), args.seconds, args.waves, args.accelerator, args.burst_waves,
                    paired=args.rate_calibration, previous=args.continue_from)
    elif args.matrix:
        print(json.dumps(matrix(args.output.resolve(), args.candidate_python, args.seconds, args.repeat,
                                args.pairs, args.calibration, waves=args.waves, stopped=args.stopped,
                                accelerator=args.accelerator, burst_waves=args.burst_waves,
                                previous=args.continue_from), sort_keys=True))
    else:
        pilot(args.output.resolve(), args.mode, args.repeat)
