"""Inspect a stopped save or compare existing growth snapshots without starting training."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys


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


def stopped_databases(directory):
    """Inspect standalone databases in a stopped run. Open no training services."""
    import stat

    def pins():
        result = {}
        names = ("current.sqlite", "requests.sqlite", "cache.sqlite", "executions.sqlite")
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
        result[name] = database_cut(path)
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
        by_table = None
        if pages is not None:
            by_table = Counter()
            for name, size in pages.items():
                by_table[owners.get(name, name)] += size
        out.update(pages=pages, table_bytes=by_table, tables={}, index_owners=owners,
                   unassigned=residual, sqlite=sqlite3.sqlite_version,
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="stopped directory, database file or estimate JSON")
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--growth-cut", type=Path, help="work counters for a stopped save")
    operation.add_argument("--growth-from", type=Path, help="intervals to compare with a stopped estimate")
    operation.add_argument("--database", action="store_true", help="inspect an individual standalone SQLite file")
    operation.add_argument("--stopped-databases", action="store_true", help="inspect stopped working databases")
    args = parser.parse_args()
    if args.growth_cut:
        from scripts.profile_capture import storage_snapshot
        metadata = json.loads(args.growth_cut.read_text())
        print(json.dumps(storage_snapshot({"state": args.output}, **metadata), sort_keys=True))
    elif args.growth_from:
        from scripts.profile_report import stopped_growth
        estimate = json.loads(args.output.read_text())
        estimate["training"] = stopped_growth(estimate, json.loads(args.growth_from.read_text()))
        print(json.dumps(estimate, sort_keys=True))
    elif args.stopped_databases:
        print(json.dumps(stopped_databases(args.output), sort_keys=True))
    else:
        print(json.dumps(database_cut(args.output), sort_keys=True))


if __name__ == "__main__":
    main()
