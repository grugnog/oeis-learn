"""Reconcile logical eligibility independently of identity changes between epochs."""

from collections import Counter
from contextlib import closing
import gzip
from hashlib import sha256
import json
import sqlite3
import tempfile

from .tested import encode

EXPORT = "membership-changes.jsonl.gz"


def _current(db):
    from .migration import _source_rows
    for entry, structure, assignment, held, selected in _source_rows(db, """
            SELECT v.rowid,v.entry,e.structure,e.assignment,json_extract(v.result,'$.held_out'),
                   c.verdict IS NOT NULL
            FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation
            LEFT JOIN current_examples c ON c.verdict=v.id
            WHERE v.rowid>=? AND json_extract(v.result,'$.eligible') AND NOT EXISTS(
                SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
            ORDER BY v.rowid LIMIT ?"""):
        yield entry, structure, assignment, held, bool(selected)


def _legacy(source):
    # A result can have millions of occurrences. Visit eligible results once,
    # retaining only the small signed credit input and the binding, never
    # decoding the qualification positions. Exclude unreferenced products.
    yield from source.db.execute("""
        SELECT r.entry,s.value,a.value,r.held_out,0
        FROM clean_results r JOIN clean_programs p ON p.id=r.program
        JOIN clean_objects s ON s.id=p.structure JOIN clean_objects a ON a.id=p.assignment
        WHERE r.held_out>0 AND r.band IS NOT NULL AND r.stop_reason IN ('source_end','cap')
          AND EXISTS(SELECT 1 FROM clean_events e WHERE e.result=r.id AND e.generation<=?)
    """, (source.receipt["generation"],))


def _rows(source, db, progress):
    from .training_snapshot import unpack
    # Use one scratch B-tree, including the supplier and credit basis.
    # All comparison keys are canonical values, independent of SQL row ids.
    with tempfile.TemporaryDirectory(dir=progress.root) as folder, closing(
            sqlite3.connect(folder+"/members.sqlite")) as temp:
        temp.execute("PRAGMA journal_mode=OFF")  # Disposable. Only the sealed export survives.
        temp.execute("PRAGMA temp_store=FILE")
        temp.execute("""CREATE TABLE m(kind TEXT,entry TEXT,structure TEXT,assignment TEXT,
            prior INTEGER DEFAULT 0,current INTEGER DEFAULT 0,PRIMARY KEY(kind,entry,structure,assignment))
            WITHOUT ROWID""")
        def add(column, kind, entry, shape="", assignment="", value=1):
            progress.debit("membership_diff", len(shape)+len(assignment)+len(entry)+64)
            temp.execute(f"""INSERT INTO m(kind,entry,structure,assignment,{column}) VALUES(?,?,?,?,?)
                ON CONFLICT DO UPDATE SET {column}=max({column},excluded.{column})""",
                         (kind, entry, shape, assignment, value))

        snapshot = source.bundle.get("training_snapshot")
        if not source.publisher:
            if snapshot:
                for entry, shape, rank, *_ in unpack(snapshot["rows"]):
                    add("prior", "winner", entry, shape, encode(json.loads(rank[2])).decode())
            for entry, shape in source.db.execute(
                    "SELECT entry,structure FROM discovery_members WHERE generation<=?", (source.receipt["generation"],)):
                add("prior", "training", entry, shape)
                add("prior", "donor", entry)
        previous = _current(source.db) if source.publisher else _legacy(source)
        for column, members in (("prior", previous), ("current", _current(db))):
            for n, (entry, structure, assignment, held, selected) in enumerate(members, 1):
                assignment = encode(json.loads(assignment)).decode()
                add(column, "support", entry, structure, assignment, held)
                if selected:
                    add(column, "training", entry, structure)
                    add(column, "donor", entry)
                    if source.publisher or snapshot:
                        add(column, "winner", entry, structure, assignment)
                progress.update(n, None, unit="bindings")
        yield from temp.execute("SELECT * FROM m ORDER BY kind,entry,structure,assignment")


def compare(rows, stream):
    counts = {k: Counter() for k in ("training", "donor", "support", "winner", "credit")}
    examples = []
    digest = sha256()
    for kind, entry, shape, assignment, old, new in rows:
        change = "retained" if old and new else "newly_eligible" if new else "withheld"
        counts[kind][change] += 1
        if kind == "support":
            counts["credit"]["changed" if old and new and old != new else change] += 1
        if old == new:
            continue
        item = dict(kind=kind, entry=entry, structure=shape, assignment=json.loads(assignment) if assignment else None,
                    status="changed_credit" if change == "retained" else change, before=old, after=new)
        raw = encode(item) + b"\n"
        digest.update(raw)
        stream.write(raw)
        if len(examples) < 8 and len(raw) < 2048:
            examples.append(item)
    return dict(membership=counts, examples=examples, export=EXPORT, sha256=digest.hexdigest(),
                credit_basis="eligible held-out terms before weighting", donor_basis="eligible source entries")


def reconcile(source, target, history, progress):
    from .migration import _has
    progress.begin("membership_impact")
    db = target.db
    with (target.root/EXPORT).open("xb") as file, gzip.GzipFile(
            filename="", mode="wb", compresslevel=1, fileobj=file, mtime=0) as out:
        result = compare(_rows(source, db, progress), out)
    if not source.publisher and not source.bundle.get("training_snapshot"):
        result["membership"]["winner"] = {"unavailable": "source has no winner snapshot"}
    queued = 0
    if _has(db, "review_items"):
        queued, = db.execute("""SELECT count(*) FROM review_items
            WHERE id='original-rechecks' AND state IN ('queued','sent')""").fetchone()
    repairs, = db.execute("SELECT count(*) FROM original_rechecks WHERE NOT completed").fetchone()
    withdrawn, = db.execute("SELECT count(*) FROM membership_events WHERE kind='withdrawal'").fetchone()
    result.update(decisions=history["classification"], reasons=history["reasons"], withdrawals=withdrawn,
                  unavailable_originals=history["missing_originals"], mandatory_repairs=repairs,
                  queued_repairs=queued, optional_reviews_queued=0,
                  action="Resolve mandatory repairs, then review withheld and extended memberships before training."
                  if repairs else "Inspect changed memberships and consider optional review for pending extensions.")
    return result
