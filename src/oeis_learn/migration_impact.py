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


from .format6 import ordered_winners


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


def _suppliers(db):
    """One effective origin per selected donor, independent of the new epoch's IDs."""
    from . import evidence
    from .migration import _has, _source_rows

    links = _has(db, "attested_links")
    revoked = _has(db, "revoked_proposals")
    for entry, shape, assignment, identity, proposal, evaluation in _source_rows(db, """
            SELECT c.rowid,c.entry,c.structure,e.assignment,v.id,v.proposal,v.evaluation
            FROM current_examples c JOIN recipient_verdicts v ON v.id=c.verdict
            JOIN fitted_evaluations e ON e.id=v.evaluation
            WHERE c.rowid>=? ORDER BY c.rowid LIMIT ?"""):
        # A surviving sibling can supply an unchanged winner. Follow the
        # same fallback order as Publisher.verdict without opening its WASM.
        if revoked and db.execute("SELECT 1 FROM revoked_proposals WHERE proposal=?", (proposal,)).fetchone():
            linked = db.proposal_link(bound=True)
            row = db.execute(f"""SELECT p.id FROM fitted_proposals p
                WHERE p.evaluation=+:evaluation AND {linked} AND NOT EXISTS(
                    SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)
                ORDER BY p.rowid LIMIT 1""", dict(evaluation=evaluation, verdict=identity)).fetchone()
            proposal = row[0] if row else None
        if proposal is None:
            supplier = None
        else:
            row = db.execute("SELECT solver FROM origin_summary WHERE proposal=?", (proposal,)).fetchone()
            if row and row[0] != "reattest":
                supplier = evidence.receipt_key("audit-proposal/v1", identity.encode(), proposal.encode())
            elif links:
                link = db.execute("SELECT audit FROM attested_links WHERE verdict=? AND proposal=?",
                                  (identity, proposal)).fetchone()
                supplier = link[0] if link else None
            else:
                supplier = None
        yield entry, shape, json.loads(assignment), supplier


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
            ordered = ordered_winners(snapshot)
            if ordered:
                for entry, shape, rank, *_ in unpack(snapshot["rows"]):
                    assignment = json.loads(rank[2])
                    add("prior", "winner", entry, shape, encode(assignment).decode())
                    add("prior", "supplier", entry, shape, encode([assignment, rank[3]]).decode())
            # The first discovery proves membership, not the final supplier.
            for entry, shape in source.db.execute("""
                    SELECT entry,structure FROM discovery_members WHERE generation<=?""",
                    (source.receipt["generation"],)):
                add("prior", "training", entry, shape)
                add("prior", "donor", entry)
                if not ordered:
                    add("prior", "supplier", entry, shape, encode([None, None]).decode())
        else:
            for entry, shape, assignment, supplier in _suppliers(source.db):
                add("prior", "supplier", entry, shape, encode([assignment, supplier]).decode())
        for entry, shape, assignment, supplier in _suppliers(db):
            add("current", "supplier", entry, shape, encode([assignment, supplier]).decode())
        previous = _current(source.db) if source.publisher else _legacy(source)
        for column, members in (("prior", previous), ("current", _current(db))):
            for n, (entry, structure, assignment, held, selected) in enumerate(members, 1):
                assignment = encode(json.loads(assignment)).decode()
                add(column, "support", entry, structure, assignment, held)
                if selected:
                    add(column, "training", entry, structure)
                    add(column, "donor", entry)
                    if source.publisher or ordered:
                        add(column, "winner", entry, structure, assignment)
                progress.update(n, None, unit="bindings")
        # Missing evidence on one side cannot prove a change on the other.
        temp.execute("""DELETE FROM m AS x WHERE kind='supplier' AND json_type(assignment,'$[1]')!='null'
                       AND EXISTS (SELECT 1 FROM m u WHERE u.kind=x.kind AND u.entry=x.entry
                         AND u.structure=x.structure AND json_type(u.assignment,'$[1]')='null'
                         AND (u.prior=x.current OR u.current=x.prior))""")
        yield from temp.execute("SELECT * FROM m ORDER BY kind,entry,structure,assignment")


def compare(rows, stream):
    counts = {k: Counter() for k in ("training", "donor", "support", "winner", "credit", "supplier")}
    examples = []
    digest = sha256()
    for kind, entry, shape, assignment, old, new in rows:
        change = "retained" if old and new else "newly_eligible" if new else "withheld"
        supplier = None
        if kind == "supplier":
            assignment, supplier = json.loads(assignment)
            if supplier is None:
                change = "unknown"
        counts[kind][change] += 1
        if kind == "support":
            counts["credit"]["changed" if old and new and old != new else change] += 1
        if old == new and change != "unknown":
            continue
        item = dict(kind=kind, entry=entry, structure=shape,
                    assignment=assignment if kind == "supplier" else json.loads(assignment) if assignment else None,
                    status="changed_credit" if change == "retained" else change, before=old, after=new)
        if kind == "supplier":
            item["supplier"] = supplier
        raw = encode(item) + b"\n"
        digest.update(raw)
        stream.write(raw)
        if len(raw) < 2048:
            if len(examples) < 8:
                examples.append(item)
            elif kind == "supplier" and not any(x["kind"] == kind and x["status"] == change for x in examples):
                replace = next((i for i, x in enumerate(examples) if x["kind"] != kind), None)
                if replace is not None:
                    examples[replace] = item
    return dict(membership=counts, examples=examples, export=EXPORT, sha256=digest.hexdigest(),
                credit_basis="maximum eligible held-out terms per binding before weighting",
                donor_basis="eligible source entries",
                supplier_basis="selected donor audit per entry and structure, unknown if unavailable")


def reconcile(source, target, history, progress):
    from .migration import _has
    progress.begin("membership_impact")
    db = target.db
    with (target.root/EXPORT).open("xb") as file, gzip.GzipFile(
            filename="", mode="wb", compresslevel=1, fileobj=file, mtime=0) as out:
        result = compare(_rows(source, db, progress), out)
    if not source.publisher and not ordered_winners(source.bundle.get("training_snapshot")):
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
