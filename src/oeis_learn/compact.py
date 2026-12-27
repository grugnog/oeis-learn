"""Atomic publication and current membership for one policy epoch."""

from contextlib import contextmanager
from functools import lru_cache
import re
import zlib

from . import _native
from .tested import encode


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


def enable_active(db):
    """Only a new private evidence store can opt in, before it publishes a row."""
    with publication_transaction(db):
        if (not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='evidence_objects'").fetchone()
                or db.execute("SELECT 1 FROM fitted_evaluations LIMIT 1").fetchone()):
            raise ValueError("expected an empty active publication and an evidence dictionary")
        db.execute("""CREATE TABLE active_publication(
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL) STRICT""")
        db.execute("INSERT INTO active_publication VALUES(1,1)")


def pack_object(value):
    # Cache only the pure codec, never a database id. A rollback or a
    # different store still checks every referenced object byte for byte.
    return _small(value) if 256 <= len(value) <= 16384 else _pack(value)


def _pack(value):
    if len(value) >= 256:
        packed = zlib.compress(value, 1)
        if len(packed) < len(value):
            return b"z" + packed
    return b"r" + value


_small = lru_cache(maxsize=64)(_pack)


def project_binding(db, binding):
    executable = binding["executable"]
    module, = _native.intern_evidence(db, [("wasm", pack_object(bytes(executable["wasm"])))])
    return encode(dict(binding, executable=dict(executable, wasm=module))).decode()


def project_offer(db, proposal, binding):
    # These three unescaped control bytes cannot occur in JSON. Replacing
    # exact tokens also handles different or absent original/proposed forms.
    raw = encode(proposal)
    if len(raw) > _native.EVIDENCE_BYTES or len(binding) > _native.EVIDENCE_BYTES:
        raise ValueError("active publication exceeds evidence budget")
    raw = raw.replace(binding, b"\x00").replace(proposal["id"].encode(), b"\x01")
    ref = proposal.get("rng_ref")
    if isinstance(ref, str) and re.fullmatch("[a-f0-9]{64}", ref):
        raw = raw.replace(ref.encode(), b"\x02")
    body, = _native.intern_evidence(db, [("offer", pack_object(raw))])
    history = proposal["rewrite"]
    rewrite = dict(version=history["version"], trace=history.get("trace"),
                   original=True if history["original"] is not None else None)
    return encode(dict(solver=proposal["solver"], rng_ref=ref, body=body, rewrite=rewrite)).decode()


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
# Codec 0 is a fit, 1 is a byte-checked failure and 2 is a settled
# no-assignment delivery. A payload never chooses its own codec.
TERMINAL_RECEIPTS = """
CREATE TABLE proposals_seen(
    ordinal INTEGER PRIMARY KEY, id BLOB NOT NULL UNIQUE CHECK(length(id)=32),
    digest BLOB NOT NULL CHECK(length(digest)=32), failed BLOB,
    codec INTEGER NOT NULL, encoded_bytes INTEGER NOT NULL CHECK(encoded_bytes>0),
    outcome TEXT, run TEXT, cursor INTEGER, generation INTEGER NOT NULL CHECK(generation>=0),
    CHECK ((codec=0 AND failed IS NULL AND outcome IS NULL AND run IS NULL AND cursor IS NULL)
        OR (codec=1 AND failed IS NOT NULL AND length(failed)=encoded_bytes
            AND outcome IS NULL AND run IS NULL AND cursor IS NULL)
        OR (codec=2 AND failed IS NULL AND outcome IS NOT NULL
            AND run IS NOT NULL AND length(run)>0 AND cursor IS NOT NULL AND cursor>=0))
) STRICT"""
SHARED_BOUNDARY = """
CREATE TABLE learning_boundary_v1(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    snapshot TEXT NOT NULL, epoch INTEGER NOT NULL
) STRICT"""


def enable_live_trial(db, *, receipts=False, steps=False, terminal=False):
    """Select independent layouts on an empty receipt or step history."""
    if terminal and not receipts:
        raise ValueError("terminal delivery requires binary receipts")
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
            db.execute(TERMINAL_RECEIPTS if terminal else BINARY_RECEIPTS)
        if not receipts and not steps:
            raise ValueError("empty trial layout")
        db.execute("""CREATE TABLE storage_trial(
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL,
            receipts INTEGER NOT NULL, steps INTEGER NOT NULL) STRICT""")
        db.execute("INSERT INTO storage_trial VALUES(1,?,?,?)", (2 if terminal else 1, int(receipts), int(steps)))
        if terminal:
            db.execute("ALTER TABLE storage_trial ADD COLUMN receipt_root BLOB CHECK(length(receipt_root)=32)")
            db.execute("UPDATE storage_trial SET receipt_root=zeroblob(32)")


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
