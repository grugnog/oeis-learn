"""Selected programs and qualification evidence in archive format 6."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from . import qualification
from .archive_reader import ARCHIVE_FORMAT as VERSION

FIELDS = ("assignment", "literals", "target", "prompt", "qualification")

# Keep large JSON arrays and Wasm out of SQLite's B-tree keys. The fingerprint
# narrows the probe. Full equality decides whether a previously stored value fits.
SCHEMA = """
CREATE TABLE clean_objects(id INTEGER PRIMARY KEY, fingerprint BLOB NOT NULL, value NOT NULL);
CREATE INDEX clean_object_lookup ON clean_objects(fingerprint);
CREATE TABLE clean_programs(id INTEGER PRIMARY KEY, structure INTEGER NOT NULL REFERENCES clean_objects,
    rule TEXT NOT NULL REFERENCES rules(id), wasm INTEGER NOT NULL REFERENCES clean_objects,
    assignment INTEGER NOT NULL REFERENCES clean_objects, literals INTEGER NOT NULL REFERENCES clean_objects,
    target INTEGER NOT NULL REFERENCES clean_objects, UNIQUE(structure,rule,wasm,assignment,literals,target));
CREATE TABLE clean_results(id INTEGER PRIMARY KEY, entry TEXT NOT NULL, program INTEGER NOT NULL REFERENCES clean_programs,
    prompt INTEGER NOT NULL REFERENCES clean_objects, verdict INTEGER NOT NULL REFERENCES clean_objects,
    held_out INTEGER NOT NULL, band TEXT, stop_reason TEXT NOT NULL, UNIQUE(entry,program,prompt,verdict));
CREATE TABLE clean_events(id TEXT PRIMARY KEY, generation INTEGER NOT NULL REFERENCES generations(id) ON DELETE CASCADE,
    entry TEXT NOT NULL, result INTEGER NOT NULL REFERENCES clean_results, extra TEXT NOT NULL,
    representative INTEGER NOT NULL CHECK(representative IN (0,1)));
CREATE INDEX clean_event_generation ON clean_events(generation,id,representative);
CREATE INDEX clean_event_order ON clean_events(generation);
CREATE INDEX clean_event_entry ON clean_events(entry,generation);
CREATE INDEX clean_event_result ON clean_events(result);
CREATE VIEW qualification_audits AS
SELECT a.id,a.generation,a.entry,s.value AS structure,p.rule,w.value AS wasm,
    json_set(a.extra,'$.assignment',json(b.value),'$.literals',json(l.value),
             '$.target',json(t.value),'$.prompt',json(v.value),'$.qualification',json(q.value)) AS payload,
    a.representative
FROM clean_events a JOIN clean_results r ON r.id=a.result JOIN clean_programs p ON p.id=r.program
JOIN clean_objects s ON s.id=p.structure JOIN clean_objects w ON w.id=p.wasm
JOIN clean_objects b ON b.id=p.assignment JOIN clean_objects l ON l.id=p.literals
JOIN clean_objects t ON t.id=p.target JOIN clean_objects v ON v.id=r.prompt JOIN clean_objects q ON q.id=r.verdict;
CREATE VIEW discoveries AS
SELECT (SELECT value FROM info WHERE key='revision') AS revision,a.entry,s.value AS structure,a.generation,
       w.value AS wasm,l.value AS literals,p.rule,json_extract(q.value,'$.checked_indices') AS checked,
       json_extract(q.value,'$.band') AS kind,json_extract(q.value,'$.held_out') AS reserved,
       v.value AS prompt,t.value AS target
FROM clean_events a JOIN clean_results r ON r.id=a.result JOIN clean_programs p ON p.id=r.program
JOIN clean_objects s ON s.id=p.structure JOIN clean_objects w ON w.id=p.wasm JOIN clean_objects l ON l.id=p.literals
JOIN clean_objects v ON v.id=r.prompt JOIN clean_objects t ON t.id=p.target JOIN clean_objects q ON q.id=r.verdict
WHERE a.representative=1;
CREATE TABLE evidence_seals(revision TEXT,entry TEXT,structure TEXT,digest TEXT NOT NULL,
    PRIMARY KEY(revision,entry,structure));
CREATE TABLE solution_tags(revision TEXT,entry TEXT,structure TEXT,first_solution INTEGER NOT NULL,
    record TEXT NOT NULL,PRIMARY KEY(revision,entry,structure));
"""


def missing_links(db, generation, entry=None, after=0):
    """An inner join must never make a damaged event disappear from a scan."""
    scope = " AND e.entry=?" if entry is not None else ""
    args = (after, generation) if entry is None else (after, generation, entry)
    return db.execute("""SELECT e.entry,e.id,e.result FROM clean_events e
        LEFT JOIN clean_results r ON r.id=e.result AND r.entry=e.entry
        LEFT JOIN clean_programs p ON p.id=r.program
        LEFT JOIN clean_objects s ON s.id=p.structure
        LEFT JOIN clean_objects w ON w.id=p.wasm
        LEFT JOIN clean_objects a ON a.id=p.assignment
        LEFT JOIN clean_objects l ON l.id=p.literals
        LEFT JOIN clean_objects t ON t.id=p.target
        LEFT JOIN clean_objects v ON v.id=r.prompt
        LEFT JOIN clean_objects q ON q.id=r.verdict
        WHERE e.generation>? AND e.generation<=?""" + scope + """
        AND (s.id IS NULL OR w.id IS NULL OR a.id IS NULL OR l.id IS NULL
             OR t.id IS NULL OR v.id IS NULL OR q.id IS NULL)""", args)


def require_links(db, generation, entry=None, after=0):
    missing = missing_links(db, generation, entry, after).fetchmany(10)
    if missing:
        raise ValueError(f"missing compact result, program or object for events {missing}")


def fingerprint(value):
    return hashlib.blake2b(value if isinstance(value, bytes) else value.encode(), digest_size=16).digest()


def intern(db, value):
    key = fingerprint(value)
    row = db.execute("SELECT id FROM clean_objects WHERE fingerprint=? AND value=?", (key, value)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO clean_objects(fingerprint,value) VALUES(?,?)", (key, value)).lastrowid


def put(db, row):
    """Insert one event pointing to an interned bound program and a distinct verdict."""
    payload = json.loads(row.payload)
    q = payload["qualification"]
    assignment, literals, target, prompt, verdict = [
        intern(db, qualification.encode(payload.pop(k))) for k in FIELDS
    ]
    program = (intern(db, row.structure), row.rule, intern(db, row.wasm), assignment, literals, target)
    found = db.execute("""SELECT id FROM clean_programs
        WHERE (structure,rule,wasm,assignment,literals,target)=(?,?,?,?,?,?)""", program).fetchone()
    if found:
        program_id, = found
    else:
        program_id = db.execute("INSERT INTO clean_programs VALUES(NULL,?,?,?,?,?,?)", program).lastrowid
    result = row.entry, program_id, prompt, verdict
    found = db.execute("SELECT id FROM clean_results WHERE (entry,program,prompt,verdict)=(?,?,?,?)", result).fetchone()
    if found:
        result_id, = found
    else:
        result_id = db.execute("INSERT INTO clean_results VALUES(NULL,?,?,?,?,?,?,?)",
                               (*result, q["held_out"], q["band"], q["stop_reason"])).lastrowid
    db.execute("INSERT INTO clean_events VALUES(?,?,?,?,?,?)",
               (row.id, row.generation, row.entry, result_id, qualification.encode(payload), row.representative))


def discovery(revision, audit, payload):
    from .state import DiscoveryRow

    q = payload["qualification"]
    return DiscoveryRow(revision, audit.entry, audit.structure, audit.generation, audit.wasm,
                        qualification.encode(payload["literals"]), audit.rule, qualification.encode(q["checked_indices"]),
                        q["band"], q["held_out"], qualification.encode(payload["prompt"]), qualification.encode(payload["target"]))


# Read the actual IDs in event order. LEFT JOIN keeps a broken reference visible.
DIRECT_EVENTS = """SELECT e.id,e.generation,e.entry,e.representative,e.extra,p.rule,
    p.structure,p.wasm,p.assignment,p.literals,p.target,r.prompt,r.verdict,
    r.entry,r.band,r.held_out,r.stop_reason,m.generation,m.entry,m.structure,s.digest
    FROM clean_events e INDEXED BY clean_event_order
    LEFT JOIN clean_results r ON r.id=e.result LEFT JOIN clean_programs p ON p.id=r.program
    LEFT JOIN discovery_members m ON e.representative=1 AND m.audit_id=e.id AND m.generation<=?
    LEFT JOIN evidence_seals s ON (s.revision,s.entry,s.structure)=(?,m.entry,m.structure)
    WHERE e.generation<=? ORDER BY e.generation,e.rowid"""


class DirectReader:
    """Short-lived cache of canonical values from one SQLite read transaction."""

    MAX_VERDICTS = 65_536

    def __init__(self, db, revision, timer):
        self.db = db
        self.revision = revision
        self.timer = timer
        self.raw = {}
        self.decoded = {}
        self.wasm_digests = {}
        self.checked_indices = {}
        self.size = 0
        self.validated = {}
        self.walked = self.reused = 0

    def prefetch(self, rows):
        # Bound retained payload, even for workloads with no sharing. At most
        # 7 * 128 parameters fit within SQLite's original 999-variable limit.
        # Integer verdict/prompt pairs can survive payload eviction in this
        # snapshot. Bound them separately and repeat the walk after eviction.
        if len(self.validated) >= self.MAX_VERDICTS:
            self.validated.clear()
        if self.size > 16 << 20 or len(self.raw) > 8192:
            self.raw.clear()
            self.decoded.clear()
            self.wasm_digests.clear()
            self.checked_indices.clear()
            self.size = 0
        missing = {key for row in rows for key in row[6:13] if key not in self.raw}
        if not missing:
            return
        query = "SELECT id,value FROM clean_objects WHERE id IN (" + ",".join("?" * len(missing)) + ")"
        for key, raw in self.db.execute(query, tuple(missing)):
            if type(raw) not in (str, bytes):
                raise ValueError("invalid compact object")
            self.raw[key] = raw
            self.size += len(raw)
        if not missing.issubset(self.raw):
            raise ValueError("missing compact program, result or object")

    def value(self, key):
        if key not in self.decoded:
            raw = self.raw[key]
            value = json.loads(raw)
            if qualification.encode(value) != raw:
                raise ValueError("noncanonical archived qualification object")
            self.decoded[key] = value
        return self.decoded[key]

    def read(self, row):
        identity, generation, entry, representative, extra, rule, structure_id, wasm_id = row[:8]
        structure, wasm = self.raw[structure_id], self.raw[wasm_id]
        if not isinstance(structure, str) or not isinstance(wasm, bytes):
            raise ValueError("invalid compact executable")
        fields = row[8:13]
        verdict = fields[-1]
        payload = json.loads(extra)
        if payload.get("storage_format") != VERSION or any(name in payload for name in FIELDS):
            raise ValueError("invalid compact qualification fields")
        # Keep the historical sorted JSON digest. Splice in the authenticated
        # canonical fields instead of expanding json_set and re-encoding arrays.
        parts = {k: qualification.encode(v) for k, v in payload.items()}
        for name, key in zip(FIELDS, fields):
            parts[name] = self.raw[key]
            payload[name] = self.value(key)
        self.timer.finish("json_decode")
        encoded = "{" + ",".join(json.encoder.encode_basestring_ascii(k) + ":" + parts[k]
                                 for k in sorted(parts)) + "}"
        if wasm_id not in self.wasm_digests:
            self.wasm_digests[wasm_id] = hashlib.sha256(wasm).hexdigest()
        wasm_digest = self.wasm_digests[wasm_id]
        if qualification.identifier_from_digest(entry, structure, rule, wasm_digest, encoded) != identity:
            raise ValueError("archived qualification digest mismatch")
        self.timer.finish("digests")
        q = payload["qualification"]
        # Semantic validation also binds the prompt. A different prompt must
        # still match the indices and the visible failure value of this verdict.
        prompt_id = fields[-2]
        previous = self.validated.get(verdict)
        if previous != prompt_id:
            qualification.validate(q, entry, self.revision, payload["prompt"], timer=self.timer,
                                   indices_validated=previous is not None)
            self.validated[verdict] = prompt_id
            self.walked += previous is None
        self.reused += previous is not None
        if entry != q["entry"] or row[13:17] != (entry, q["band"], q["held_out"], q["stop_reason"]):
            raise ValueError("incompatible indexed qualification")
        if representative:
            if not q["eligible"] or row[17:20] != (generation, entry, structure):
                raise ValueError("incompatible compact discovery membership")
            if verdict not in self.checked_indices:
                self.checked_indices[verdict] = qualification.encode(q["checked_indices"])
            from .state import DiscoveryRow, evidence_digest
            discovery_row = DiscoveryRow(self.revision, entry, structure, generation, wasm,
                                         parts["literals"], rule, self.checked_indices[verdict],
                                         q["band"], q["held_out"], parts["prompt"], parts["target"])
            if row[20] != evidence_digest(discovery_row, wasm_digest=wasm_digest):
                raise ValueError("missing or changed archived evidence digest")
            self.timer.finish("digests")
        return structure, payload

    def events(self, generation, evidence, recovery, timing):
        args = generation, self.revision, generation
        if timing.enabled:
            timing.archive_plan = list(self.db.execute("EXPLAIN QUERY PLAN " + DIRECT_EVENTS, args))
        cursor = self.db.execute(DIRECT_EVENTS, args)
        while batch := cursor.fetchmany(128):
            recovery.check_stop()
            self.prefetch(batch)
            self.timer.finish("sqlite_read")
            for row in batch:
                evidence.assets(row[5])
                self.timer.finish("assets")
                structure, payload = self.read(row)
                self.timer.finish("metadata_checks")
                yield row[0], row[2], structure, row[3], payload
                self.timer.finish("training_pool")
        self.timer.finish("sqlite_read")


def history_directory(state):
    return Path(state).resolve() / "history"


class Lineage:
    """Append immutable comparison evidence outside the active state before publication."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.pending_bytes = 0
        self.db = None

    def store(self, record):
        if self.db is None:
            if not self.directory.exists():
                from .state import fsync_directory
                self.directory.mkdir(parents=True, exist_ok=True)
                fsync_directory(self.directory.parent)
            self.db = sqlite3.connect(self.directory / "lineage.sqlite", timeout=30)
            self.db.execute("PRAGMA synchronous=FULL")
            # Keep readers unblocked until this small transaction commits.
            self.db.execute("PRAGMA cache_spill=OFF")
            self.db.execute("CREATE TABLE IF NOT EXISTS rewrites(id TEXT PRIMARY KEY, data BLOB NOT NULL)")
        raw = qualification.encode(record).encode()
        key = hashlib.sha256(raw).hexdigest()
        inserted = self.db.execute("INSERT OR IGNORE INTO rewrites VALUES(?,?)", (key, raw))
        if not inserted.rowcount:
            existing, = self.db.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
            if existing != raw:
                raise ValueError("rewrite history digest collision")
        if inserted.rowcount:
            # Allow for index pages as well as the encoded program. These immutable
            # objects only become visible to consumers through a published audit.
            self.pending_bytes += len(raw) + 4096
            if self.pending_bytes >= 8 << 20:
                self.db.commit()
                self.pending_bytes = 0
        return dict(history_ref=key, disposition=record["disposition"], version=record.get("version"))

    def flush(self):
        if self.db is not None:
            self.db.commit()
            self.pending_bytes = 0
            fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def close(self):
        if self.db is not None:
            self.db.close()


class HistoryUnavailable(ValueError):
    pass


def history_reader(state):
    path = history_directory(state) / "lineage.sqlite"
    if not path.is_file():
        return nullcontext(None)
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5))


def expand(rewrite, history):
    """Follow only content-addressed references from this archive's history."""
    seen = set()
    while rewrite and "history_ref" in rewrite:
        key = rewrite["history_ref"]
        if key in seen:
            raise ValueError(f"cycle in rewrite history {key}")
        seen.add(key)
        row = history.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone() if history else None
        if row is None:
            raise HistoryUnavailable(f"rewrite history {key}: missing key")
        if hashlib.sha256(row[0]).hexdigest() != key:
            raise ValueError(f"changed rewrite history {key}")
        record = json.loads(row[0])
        if any(k in rewrite and rewrite[k] != record.get(k) for k in ("version", "disposition")):
            raise ValueError("inconsistent comparison metadata")
        rewrite = record
    return rewrite


def loop_signature(audit, payload):
    return hashlib.sha256(qualification.encode([audit.entry, audit.structure, audit.rule,
        payload["assignment"], payload["prompt"], payload["qualification"]["policy"]]).encode()).hexdigest()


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
    db.execute("""INSERT INTO current_examples VALUES(?,?,?)
        ON CONFLICT(entry,structure) DO UPDATE SET verdict=excluded.verdict""", (*key, *winner))
    if db.execute("INSERT OR IGNORE INTO learning_use(verdict,offered_generation) VALUES(?,?)",
                  (*winner, generation)).rowcount:
        db.execute("UPDATE learning_state SET offered=offered+1")
        if db.execute("INSERT OR IGNORE INTO learning_entries(entry) VALUES(?)", (entry,)).rowcount:
            db.execute("UPDATE discovery_totals SET offers=offers+1")
    return winner[0]


def activate(db, entry, structure, verdict, proposal, generation):
    from .attribution import admission_events

    seen = {row[0] for row in db.execute("""SELECT DISTINCT m.kind FROM membership_events m
        JOIN recipient_verdicts v ON v.id=m.verdict WHERE v.entry=?
        AND m.kind IN ('first_historical','first_current')""", (entry,))}
    active = db.execute("SELECT 1 FROM current_examples WHERE entry=? LIMIT 1", (entry,)).fetchone()
    incumbent = db.execute("SELECT verdict FROM current_examples WHERE entry=? AND structure=?",
                           (entry, structure)).fetchone()
    winner = refresh_example(db, entry, structure, generation)
    historical = "first_historical" in seen
    if not historical and db.execute("SELECT 1 FROM sqlite_schema WHERE name='historical_audits'").fetchone():
        historical = bool(db.execute("SELECT 1 FROM historical_audits WHERE entry=? AND representative LIMIT 1",
                                     (entry,)).fetchone())
    # Migration publishes a re-attestation before inserting its history row.
    solver, = db.execute("SELECT solver FROM origin_summary WHERE proposal=?", (proposal,)).fetchone()
    kinds = admission_events(historical=historical or solver == "reattest", admitted="first_current" in seen,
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
