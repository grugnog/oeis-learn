"""Prepare the small G52 source subset outside training, before scoring."""
from contextlib import closing
from decimal import Decimal
import hashlib
import json
import sqlite3

from oeis_learn import _native
from oeis_learn.listing import index_hash
from . import study
from .workstation_retention import prompt_digest


def difference_column(values):
    """Last difference column for a constant through quartic tail, if present."""
    column = []
    for _ in range(5):
        if len(values) < 4:
            break
        column.append(values[-1])
        if len(set(values)) == 1:
            return column
        values = [b - a for a, b in zip(values, values[1:])]
    return []


def recover_bfile(record, source):
    """Recover exact plain-text files only. A projection or a good fit is insufficient.

    Some truncated projections compress to a small difference column. Try
    decoding that tail, but release bytes only on the archived file SHA-256.
    No writer output or target program participates in this step.
    """
    n = record["matched_target"]
    indices = list(record.get("long_indices") or record["indices"])
    values = list(record.get("long_values") or record["values"])
    if not 0 < n <= 10001 or n != record["available_terms"] or len(indices) != len(values):
        return None
    if len(indices) < n:
        if not indices or any(len(v) > 256 for v in values):
            return None
        start = record["offset"]
        schedule = [str(start+i) for i in range(n)]
        if indices != schedule[:len(indices)]:
            return None
        indices = schedule
        column = difference_column(list(map(int, values[-12:])))
        if not column:
            return None
        while len(values) < n:
            for i in reversed(range(len(column)-1)):
                column[i] += column[i+1]
            values.append(str(column[0]))
    if len(indices) != n or index_hash(indices) != record["matched_index_hash"]:
        return None
    body = "\n".join(f"{i} {v}" for i, v in zip(indices, values, strict=True)).encode()
    for trailing in range(9):
        raw = body + b"\n"*trailing
        if "sha256:" + hashlib.sha256(raw).hexdigest() == source:
            return raw
    return None


def recover_catalog(root, destination, revision, selected):
    """Expose only byte-authenticated originals to the normal CatalogReader."""
    (destination / "snapshot.json").write_text(json.dumps(dict(commit=revision, scope="study subset")))
    recovered = set()
    with closing(sqlite3.connect(destination / "inventory.sqlite")) as db, db:
        db.executescript("""
            CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
            CREATE TABLE processed(aid TEXT PRIMARY KEY,signature,result);
        """)
        for row in study.records(root / "03-catalog-001.zip"):
            record = row["data"]
            aid = record["entry"]
            if aid not in selected:
                continue
            source = selected[aid]["qualification"]["source_id"]
            raw = recover_bfile(record, source)
            if raw is None:
                continue
            oid = hashlib.sha256(raw).hexdigest()
            (destination / oid).write_bytes(raw)
            meta = dict(offset=record["offset"], keywords=record["keywords"])
            # Omit a projection receipt to force validation of the whole
            # original, including agreement with every supplied prefix pair.
            details = dict(aid=aid, status="PROCESSED", indices=record["indices"], values=record["values"],
                           available_terms=record["available_terms"], bfile=dict(oid=oid, storage="git"),
                           raw_path=oid, reasons=[])
            db.execute("INSERT INTO entries VALUES(?,NULL,?,'[]',NULL)", (aid, json.dumps(meta)))
            db.execute("INSERT INTO processed VALUES(?,NULL,?)", (aid, json.dumps(details)))
            recovered.add(aid)
    return sorted(selected.keys() - recovered)


def sample(root, revision, destination=None):
    """One shortest sampled representative per ID, ties by audit ID."""
    _, history = study.history(root)
    selected, trained = {}, []
    for row in study.records(root / "02-rewrites-001.zip"):
        a = row["data"]
        if not a["representative"]:
            continue
        aid = a["entry"]
        if not a["audit_hash_matches"] or not a["qualification"]["eligible"]:
            raise ValueError("unverified training representative")
        trained.append((a["generation"], aid))
        if aid not in selected or (a["target_length"], a["audit_id"]) < (
                selected[aid]["target_length"], selected[aid]["audit_id"]):
            selected[aid] = a
    missing = recover_catalog(root, destination, revision, selected) if destination else []
    rows = []
    for aid in sorted(selected.keys() - set(missing)):
        a = selected[aid]
        prompt = dict(entry=aid, revision=revision, terms=a["prompt"])
        if len(json.loads(_native.tokens(a["structure"]))) != a["target_length"]:
            raise ValueError("target length changed")
        # Conservative visible-only grouping. No suffix or measured scores.
        column = difference_column([int(Decimal(v)) for _, v in a["prompt"][-12:]])
        family = f"degree-{len(column)-1}" if column else "other"
        rows.append(dict(entry=aid, family=family, budgets=[16, 32], audit_id=a["audit_id"],
                         prompt_digest=prompt_digest(prompt), structure=a["structure"],
                         original_structure=history[a["history_ref"]]["original"]["structure"],
                         source_id=a["qualification"]["source_id"]))
    return rows, trained, missing


def observed_membership(root, rows):
    """Cross-check custom exposure declarations against all exported positives."""
    wanted = {row["entry"] for row in rows}
    for row in rows:
        wanted.update(row.get("history", {}).get("members", []))
    first = {}
    for part in json.loads((root / "00-summary.json").read_bytes())["files"]:
        if not part["file"].startswith("04-programs-"):
            continue
        for row in study.records(root / part["file"]):
            a = row["data"]
            if a["entry"] in wanted and a["representative"] and a["qualified"]:
                aid = a["entry"]
                first[aid] = min(first.get(aid, a["generation"]), a["generation"])
    return [(g, aid) for aid, g in first.items()]
