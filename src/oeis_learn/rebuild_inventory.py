"""Summarize a rebuild while keeping archive-sized indexes on disk."""

import hashlib
import json
from collections import Counter

from . import qualification
from .tested import encode


INLINE_INPUT_LIMIT = 1024
INPUT_STORAGE = "rebuild_inputs/v2"
WATCHED_ENTRIES = ("A055642", "A004925")


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def inventory(db, receipt, *, details=False, watched_entries=WATCHED_ENTRIES):
    # Detailed report-only callers explicitly request the individual records.
    # Small destinations retain the original inline CLI/API response as well.
    total, = db.execute("SELECT count(*) FROM inputs").fetchone()
    rows = [] if details or total <= INLINE_INPUT_LIMIT else None
    journal_digest = hashlib.sha256()
    counts, bands, stops = Counter(), Counter(), Counter()
    representatives = 0
    by_entry = {}
    db.execute("CREATE TEMP TABLE templates(entry,structure,PRIMARY KEY(entry,structure)) WITHOUT ROWID")
    db.execute("CREATE TEMP TABLE packages(entry,rule,digest,PRIMARY KEY(entry,rule,digest)) WITHOUT ROWID")
    try:
        for identity, aid, generation, decision, data, link in db.execute("SELECT * FROM inputs ORDER BY id"):
            journal_digest.update(encode([identity, decision, link, data]))
            record = json.loads(data)
            counts[decision] += 1
            entry = None
            if aid in watched_entries:
                if aid not in by_entry:
                    by_entry[aid] = dict(original_rows=0, eligible_representatives=0,
                                         dispositions=Counter(), bands=Counter(), stop_reasons=Counter())
                entry = by_entry[aid]
                entry["original_rows"] += 1
                entry["dispositions"][decision] += 1
            d = record.get("evidence")
            if d is not None:
                q = d["qualification"]
                db.execute("INSERT OR IGNORE INTO templates VALUES(?,?)", (aid, d["structure"]))
                db.execute("INSERT OR IGNORE INTO packages VALUES(?,?,?)", (aid, record["rule"], digest(d["executable"])))
                band = q["band"] or "below-20"
                bands[band] += 1
                stops[q["stop_reason"]] += 1
                representatives += identity == link
                if entry is not None:
                    entry["bands"][band] += 1
                    entry["stop_reasons"][q["stop_reason"]] += 1
                    entry["eligible_representatives"] += identity == link
            if rows is None:
                continue
            row = dict(input=identity, entry=aid, generation=generation, disposition=decision, representative=link)
            if d is None:
                row["detail"] = record["detail"]
            else:
                row.update(rewrite=d["rewrite"]["disposition"], stop_reason=q["stop_reason"], matched=q["matched"])
                if decision == "unresolved":
                    row["detail"] = q.get("detail") or q["stop_reason"]
                if details:
                    row.update(rewrite_evidence=d["rewrite"], archived_rule=record["rule"])
                    if "recorded" in record:
                        row.update({k: record[k] for k in ("recorded", "audit_id", "audit_context")})
            rows.append(row)
        for aid, entry in by_entry.items():
            for field in ("dispositions", "bands", "stop_reasons"):
                entry[field] = dict(entry[field])
            entry["canonical_templates"], = db.execute("SELECT count(*) FROM templates WHERE entry=?", (aid,)).fetchone()
            entry["distinct_fitted_programs"], = db.execute("SELECT count(*) FROM packages WHERE entry=?", (aid,)).fetchone()
        templates, = db.execute("SELECT count(*) FROM templates").fetchone()
        packages, = db.execute("SELECT count(*) FROM packages").fetchone()
    finally:
        db.execute("DROP TABLE templates")
        db.execute("DROP TABLE packages")
    for retry in db.execute("SELECT id,data FROM retries ORDER BY id,rowid"):
        journal_digest.update(encode(retry))
    retries, = db.execute("SELECT count(*) FROM comparison_retries").fetchone()
    solved, = db.execute("SELECT count(DISTINCT entry) FROM inputs WHERE id=representative").fetchone()
    report = dict(sequences_solved=solved, donors=solved, journal_digest=journal_digest.hexdigest(), comparison_retries=retries, receipt=receipt,
                  original_rows=total, canonical_templates=templates, distinct_fitted_programs=packages,
                  eligible_representatives=representatives, dispositions=dict(counts), bands=dict(bands),
                  stop_reasons=dict(stops), by_entry=by_entry)
    if rows is not None:
        report["inputs"] = rows
    if not details:
        report["input_storage"] = INPUT_STORAGE
    return report


def publish_inputs(db, journal, generation, record_audit):
    db.execute("CREATE INDEX IF NOT EXISTS rebuild_by_entry ON rebuild_inputs(generation,entry,id)")
    journal.execute("""CREATE INDEX IF NOT EXISTS inputs_publication_order
                       ON inputs(entry,(id=representative) DESC,id)""")
    journal.commit()
    for identity, aid, source_generation, decision, data, link in journal.execute("""SELECT * FROM inputs
             ORDER BY entry,(id=representative) DESC,id"""):
        record = json.loads(data)
        record["source_generation"] = source_generation
        history = [json.loads(r[0]) for r in journal.execute(
            "SELECT data FROM retries WHERE id=? ORDER BY rowid", (identity,))]
        if history:
            record["prior_attempts"] = history
        if "evidence" in record:
            field, key = record_audit(record["rule"], record["evidence"], identity == link)
            record[field] = key
        db.execute("INSERT OR REPLACE INTO rebuild_inputs VALUES(?,?,?,?,?,?)",
                   (generation, identity, aid, decision, link, qualification.encode(record)))


def publish_receipt(db, generation, receipt, report):
    summary = {k: v for k, v in report.items() if k != "inputs"}
    db.execute("INSERT OR REPLACE INTO rebuild_receipts VALUES(?,?,?)",
               (generation, qualification.encode(receipt), qualification.encode(summary)))


def conversion_chain(publication, previous):
    """Follow immutable publication identities even across renamed mounts."""
    seen, path = set(), []
    while publication:
        identity = tuple(publication[k] for k in ("run_id", "generation", "checkpoint_digest"))
        if identity in seen:
            raise ValueError("cycle in conversion history")
        path.append(publication)
        seen.add(identity)
        publication = previous(publication)
    yield from reversed(path)


def resolve_history(rewrite, roots):
    """Resolve only the referenced origin. Never match a later visit by entry."""
    import sqlite3
    from . import compact

    seen = set()
    while rewrite and "history_ref" in rewrite:
        key = rewrite["history_ref"]
        if key in seen:
            raise ValueError(f"cycle in rewrite history {key}")
        seen.add(key)
        problems = []
        for root in dict.fromkeys(roots):
            try:
                record = compact.expand(rewrite, [root], timeout=0.25)
                if any(k in rewrite and rewrite[k] != record.get(k) for k in ("version", "disposition")):
                    raise ValueError("inconsistent comparison metadata")
            except compact.HistoryUnavailable:
                continue
            except sqlite3.OperationalError as exc:
                cause = "busy" if getattr(exc, "sqlite_errorcode", None) in (
                    sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) else "unreadable"
                problems.append(f"{cause} {root}: {exc}")
            except (ValueError, sqlite3.DatabaseError, TypeError, KeyError) as exc:
                problems.append(f"corrupt {root}: {exc}")
            else:
                rewrite = record
                break
        else:
            raise ValueError(f"rewrite history {key}: " + (" / ".join(problems) or "missing key"))
    return rewrite
