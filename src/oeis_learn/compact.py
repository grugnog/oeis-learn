"""Atomic publication and current membership for one policy epoch."""

from contextlib import contextmanager


# Publication can also be opened independently of the replay ledger.
# Earlier columns are upgraded only by the verified native installer.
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
        # The native Store executes a batch within the publisher's savepoint.
        db.executescript(CURRENT_SCHEMA)
        db.execute("INSERT INTO discovery_epoch VALUES(1,?,?,0)", (snapshot, epoch))
        db.execute("INSERT INTO learning_state(singleton,step) VALUES(1,0)")
    if db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone() != (snapshot, epoch):
        raise ValueError("incompatible publication snapshot or policy epoch")


# Experimental layouts for disposable comparison arms only. No production
# creation, migration or recovery path opts in. The ordinal is independent
# of key order and remains stable if SQLite repacks the table.
BINARY_RECEIPTS = """
CREATE TABLE proposals_seen(
    ordinal INTEGER PRIMARY KEY, id BLOB NOT NULL UNIQUE CHECK(length(id)=32),
    digest BLOB NOT NULL CHECK(length(digest)=32), failed BLOB
) STRICT"""
SHARED_BOUNDARY = """
CREATE TABLE learning_boundary_v1(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    snapshot TEXT NOT NULL, epoch INTEGER NOT NULL
) STRICT"""


def enable_live_trial(db, *, receipts=False, steps=False):
    """Select independent layouts on an empty receipt or step history."""
    with publication_transaction(db):
        if steps:
            if db.execute("""SELECT 1 FROM sqlite_schema WHERE name IN
                            ('learning_coverage','learning_steps','learning_baseline','learning_supports',
                             'learning_boundary_v1')""").fetchone():
                raise ValueError("nonempty step history")
            snapshot, epoch = db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
            db.execute(SHARED_BOUNDARY)
            db.execute("INSERT INTO learning_boundary_v1 VALUES(1,?,?)", (snapshot, epoch))
        if receipts:
            if db.execute("SELECT 1 FROM proposals_seen LIMIT 1").fetchone():
                raise ValueError("nonempty delivery history")
            db.execute("DROP TABLE proposals_seen")
            db.execute(BINARY_RECEIPTS)
        if not receipts and not steps:
            raise ValueError("empty trial layout")
        db.execute("""CREATE TABLE storage_trial(
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL,
            receipts INTEGER NOT NULL, steps INTEGER NOT NULL) STRICT""")
        db.execute("INSERT INTO storage_trial VALUES(1,1,?,?)", (int(receipts), int(steps)))


def proposal_seen(db, identity):
    """Use the declared layout of the verified recovery image."""
    key = bytes.fromhex(identity) if db.storage_layout()[0] else identity
    return db.execute("SELECT 1 FROM proposals_seen WHERE id=?", (key,)).fetchone() is not None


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
