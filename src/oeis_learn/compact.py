"""Atomic publication and current membership for one policy epoch."""

from contextlib import contextmanager


# Fixed-input publication uses its own tables in the work ledger. These
# statements must not implicitly commit the caller's transaction (executescript).
CURRENT_SCHEMA = """
CREATE TABLE discovery_epoch(singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    snapshot TEXT NOT NULL, epoch INTEGER NOT NULL, generation INTEGER NOT NULL);
CREATE TABLE fitted_evaluations(id TEXT PRIMARY KEY, revision TEXT NOT NULL, policy TEXT NOT NULL,
    rules TEXT NOT NULL, binding TEXT NOT NULL, target TEXT NOT NULL,
    structure TEXT AS (json_extract(binding,'$.structure')),
    assignment TEXT AS (json_extract(binding,'$.assignment')));
CREATE TABLE fitted_proposals(id TEXT PRIMARY KEY, evaluation TEXT NOT NULL REFERENCES fitted_evaluations,
    data TEXT NOT NULL);
CREATE INDEX proposals_by_evaluation ON fitted_proposals(evaluation);
CREATE TABLE recipient_sources(entry TEXT PRIMARY KEY, prompt TEXT NOT NULL, source TEXT NOT NULL);
CREATE TABLE recipient_verdicts(id TEXT PRIMARY KEY, evaluation TEXT NOT NULL REFERENCES fitted_evaluations,
    entry TEXT NOT NULL REFERENCES recipient_sources, proposal TEXT NOT NULL REFERENCES fitted_proposals,
    result TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(entry,evaluation));
CREATE INDEX verdicts_by_evaluation ON recipient_verdicts(evaluation);
CREATE TABLE verdict_conflicts(verdict TEXT NOT NULL REFERENCES recipient_verdicts,
    digest TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(verdict,digest));
CREATE TABLE membership_events(verdict TEXT NOT NULL REFERENCES recipient_verdicts, kind TEXT NOT NULL,
    proposal TEXT NOT NULL REFERENCES fitted_proposals, generation INTEGER NOT NULL,
    PRIMARY KEY(verdict,kind,proposal));
CREATE INDEX changed_membership ON membership_events(generation);
CREATE VIEW current_support AS
    SELECT v.entry,e.structure,e.assignment,v.id AS verdict
    FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation
    WHERE json_extract(v.result,'$.eligible') AND NOT EXISTS (
        SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal');
CREATE TABLE current_examples(entry TEXT NOT NULL, structure TEXT NOT NULL,
    verdict TEXT NOT NULL UNIQUE REFERENCES recipient_verdicts, PRIMARY KEY(entry,structure));
CREATE TABLE qualification_changes(key TEXT PRIMARY KEY, n INTEGER NOT NULL CHECK(n>=0));
CREATE TABLE learning_entries(entry TEXT PRIMARY KEY,sampled INTEGER DEFAULT 0,used INTEGER DEFAULT 0);
CREATE TABLE discovery_totals(id INTEGER PRIMARY KEY, repeats INTEGER, shapes INTEGER,
                               offers INTEGER, samples INTEGER, uses INTEGER);
INSERT INTO discovery_totals VALUES(1,0,0,0,0,0);
CREATE TABLE origin_summary(proposal TEXT PRIMARY KEY, solver TEXT, entry TEXT, tags TEXT, generation INTEGER);
CREATE TABLE evaluation_sizes(evaluation TEXT PRIMARY KEY, proposals INTEGER, verdicts INTEGER);
CREATE TABLE fitted_shapes(digest BLOB PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE learning_state(singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    step INTEGER NOT NULL, version INTEGER, offered INTEGER NOT NULL DEFAULT 0,
    sampled INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE learning_use(verdict TEXT PRIMARY KEY REFERENCES recipient_verdicts,
    offered_generation INTEGER NOT NULL, sampled INTEGER NOT NULL DEFAULT 0, sampled_generation INTEGER,
    used INTEGER NOT NULL DEFAULT 0, applied_generation INTEGER, step INTEGER, model_version INTEGER,
    first_step INTEGER);
"""


def current_schema(db, snapshot, epoch):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_epoch'").fetchone():
        for statement in CURRENT_SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute("INSERT INTO discovery_epoch VALUES(1,?,?,0)", (snapshot, epoch))
        db.execute("INSERT INTO learning_state(singleton,step) VALUES(1,0)")
    if db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone() != (snapshot, epoch):
        raise ValueError("incompatible publication snapshot or policy epoch")


def refresh_example(db, entry, structure, generation):
    """Pick a stable binding on visible information alone. Keep every other proof."""
    key = entry, structure
    # Verdict and evaluation IDs include hidden source digests. Within a
    # snapshot the visible policy, rule set and frozen binding identify one
    # evaluation, whose first surviving proposal supplies the refit premises.
    winner = db.execute("""SELECT c.verdict FROM current_support c
                         JOIN recipient_verdicts v ON v.id=c.verdict
                         JOIN fitted_evaluations e ON e.id=v.evaluation
                         WHERE c.entry=? AND c.structure=?
                         ORDER BY c.assignment,e.rules,json_extract(e.policy,'$[1]'),e.binding LIMIT 1""", key).fetchone()
    if winner is None:
        db.execute("DELETE FROM current_examples WHERE entry=? AND structure=?", key)
        return None
    return _offer(db, key, winner[0], generation)


def _offer(db, key, verdict, generation):
    entry, _ = key
    db.execute("""INSERT INTO current_examples VALUES(?,?,?)
        ON CONFLICT(entry,structure) DO UPDATE SET verdict=excluded.verdict""", (*key, verdict))
    if db.execute("INSERT OR IGNORE INTO learning_use(verdict,offered_generation) VALUES(?,?)",
                  (verdict, generation)).rowcount:
        db.execute("UPDATE learning_state SET offered=offered+1")
        if db.execute("INSERT OR IGNORE INTO learning_entries(entry) VALUES(?)", (entry,)).rowcount:
            db.execute("UPDATE discovery_totals SET offers=offers+1")
    return verdict


def append_reattestation(db, entry, structure, verdict, proposal, generation):
    """An append-only import has no withdrawals. Preserve every prefix winner."""
    key = entry, structure
    current = db.execute("SELECT verdict FROM current_examples WHERE entry=? AND structure=?", key).fetchone()
    if current:
        # The incumbent already beat all other candidates. Use the exact
        # visible SQL ordering from refresh_example, including JSON types.
        winner, = db.execute("""SELECT v.id FROM recipient_verdicts v
            JOIN fitted_evaluations e ON e.id=v.evaluation WHERE v.id IN (?,?)
            ORDER BY e.assignment,e.rules,json_extract(e.policy,'$[1]'),e.binding LIMIT 1""",
            (current[0], verdict)).fetchone()
        kind = "improvement" if winner == verdict else "alternative"
    else:
        winner = verdict
        active = db.execute("SELECT 1 FROM current_examples WHERE entry=? LIMIT 1", (entry,)).fetchone()
        kind = "alternative" if active else "first_current"
    if winner == verdict:
        _offer(db, key, verdict, generation)
    db.execute("INSERT INTO membership_events VALUES(?,?,?,?)", (verdict, kind, proposal, generation))


def activate(db, entry, structure, verdict, proposal, generation):
    from .attribution import admission_events

    seen = {row[0] for row in db.execute("""SELECT DISTINCT m.kind FROM membership_events m
        JOIN recipient_verdicts v ON v.id=m.verdict WHERE v.entry=?
        AND m.kind IN ('first_historical','first_current')""", (entry,))}
    active = db.execute("SELECT 1 FROM current_examples WHERE entry=? LIMIT 1", (entry,)).fetchone()
    incumbent = db.execute("SELECT verdict FROM current_examples WHERE entry=? AND structure=?",
                           (entry, structure)).fetchone()
    winner = refresh_example(db, entry, structure, generation)
    # Re-attestations are historical even before migration writes the audit.
    # Looking up a representative here can scan the entire growing archive.
    solver, = db.execute("SELECT solver FROM origin_summary WHERE proposal=?", (proposal,)).fetchone()
    historical = solver == "reattest" or "first_historical" in seen
    if not historical and db.execute("SELECT 1 FROM sqlite_schema WHERE name='historical_audits'").fetchone():
        historical = bool(db.execute("SELECT 1 FROM historical_audits WHERE entry=? AND representative LIMIT 1",
                                     (entry,)).fetchone())
    kinds = admission_events(historical=historical, admitted="first_current" in seen,
                             active=bool(active), improved=bool(incumbent) and winner == verdict)
    db.executemany("INSERT INTO membership_events VALUES(?,?,?,?)",
                   ((verdict, kind, proposal, generation) for kind in kinds))


def withdraw(db, verdict, generation):
    row = db.execute("""SELECT v.entry,e.structure,v.proposal,json_extract(v.result,'$.eligible')
        FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation
        WHERE v.id=?""", (verdict,)).fetchone()
    if row is None:
        raise ValueError("unknown verdict for withdrawal")
    entry, structure, proposal, eligible = row
    if not eligible or not db.execute(
            "INSERT OR IGNORE INTO membership_events VALUES(?,'withdrawal',?,?)",
            (verdict, proposal, generation)).rowcount:
        return False
    refresh_example(db, entry, structure, generation)
    return True


@contextmanager
def publication_transaction(db):
    """Join the ledger's commit when nested. Never release a partial batch."""
    db.execute("SAVEPOINT publication")
    try:
        yield
        db.execute("RELEASE publication")
    except BaseException:
        # A full disk may already have rolled back the outer transaction.
        if db.in_transaction:
            db.execute("ROLLBACK TO publication")
            db.execute("RELEASE publication")
        raise
