"""Small mutable review schedules backed by a separate occurrence fixture."""

import json

from oeis_learn import historical_audit


def add_audit(db, identity, entry, data, *, generation=1, representative=1, reason="cap", count=None):
    db.execute("""CREATE TABLE IF NOT EXISTS test_occurrences(
                   id TEXT PRIMARY KEY, data TEXT NOT NULL)""")
    db.execute("INSERT INTO test_occurrences VALUES(?,?)", (identity, json.dumps(dict(data, revoked=False))))
    ordinal, = db.execute("SELECT rowid FROM test_occurrences WHERE id=?", (identity,)).fetchone()
    index = historical_audit.projection(dict(data, revoked=False, coverage=dict(count=count)), ordinal)
    db.execute("INSERT INTO historical_audits VALUES(?,?,?,?,'pending',?,0,10001,?,NULL)",
               (identity, generation, entry, representative, reason, json.dumps(index)))


class Occurrences:
    def __init__(self, db):
        self.db = db

    def audit(self, ordinal):
        identity, data = self.db.execute("SELECT id,data FROM test_occurrences WHERE rowid=?", (ordinal,)).fetchone()
        raw, = self.db.execute("SELECT data FROM historical_audits WHERE id=?", (identity,)).fetchone()
        return (identity,), json.loads(data), dict(coverage=json.loads(raw)["coverage"])


def use_fixture_occurrences(monkeypatch):
    # These service tests change historical work between successive leases.
    # Real activations always use the installed Parquet reader and binary keys.
    installed = historical_audit.for_review

    def lookup(db, reader, source):
        if reader is not None or not db.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='test_occurrences'").fetchone():
            return installed(db, reader, source)
        row = db.execute("SELECT data,verdict,reason FROM historical_audits WHERE id=?", (source,)).fetchone()
        if row and row[2] != "revoked_proof":
            return historical_audit.read(db, row[0], identity=source, reader=Occurrences(db)), row[1]

    monkeypatch.setattr(historical_audit, "for_review", lookup)
