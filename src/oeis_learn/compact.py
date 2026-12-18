"""Selected programs and qualification evidence in archive format 6."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing, nullcontext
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
    root = Path(state).resolve()
    if directory := os.environ.get("OEIS_HISTORY_DIR"):
        return Path(directory)
    if (root / "launch.json").is_file() or (root / "history/lineage.sqlite").is_file():
        return root / "history"
    return root.with_name(root.name + ".history")


class Lineage:
    """Append immutable comparison evidence outside the active state before publication."""

    def __init__(self, directory, *, live=False):
        self.directory = Path(directory)
        self.live = live
        self.pending_bytes = 0
        self.db = None
        self.source = None

    def store(self, record, source_audit=None):
        if self.db is None:
            if not self.directory.exists():
                from .state import fsync_directory
                self.directory.mkdir(parents=True, exist_ok=True)
                fsync_directory(self.directory.parent)
            self.db = sqlite3.connect(self.directory / "lineage.sqlite", timeout=30)
            self.db.execute("PRAGMA synchronous=FULL")
            if self.live:
                # Spilling dirty pages in rollback mode can lock out readers until
                # the next hourly save. Limit this writer's transaction instead.
                self.db.execute("PRAGMA cache_spill=OFF")
            self.db.execute("CREATE TABLE IF NOT EXISTS rewrites(id TEXT PRIMARY KEY, data BLOB NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS archive_refs(id TEXT PRIMARY KEY, audit TEXT NOT NULL)")
        raw = qualification.encode(record).encode()
        key = hashlib.sha256(raw).hexdigest()
        if source_audit:
            inserted = self.db.execute("INSERT OR IGNORE INTO archive_refs VALUES(?,?)", (key, source_audit))
            if not inserted.rowcount:
                previous, = self.db.execute("SELECT audit FROM archive_refs WHERE id=?", (key,)).fetchone()
                if previous != source_audit:
                    if self.source is None:
                        path = self.directory / "qualified" / "archive.sqlite"
                        self.source = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
                    if archived_rewrite(self.source, previous) != record:
                        raise ValueError("archived comparison digest collision")
        else:
            inserted = self.db.execute("INSERT OR IGNORE INTO rewrites VALUES(?,?)", (key, raw))
            if not inserted.rowcount:
                existing, = self.db.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
                if existing != raw:
                    raise ValueError("rewrite history digest collision")
        if self.live and inserted.rowcount:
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
        if self.source is not None:
            self.source.close()
        if self.db is not None:
            self.db.close()


def locate_history(db, state=None):
    info = dict(db.execute("SELECT key,value FROM info"))
    root = Path(state) if state is not None else Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
    embedded = (root,) if (root / "snapshot.json").is_file() else ()
    return (*embedded, history_directory(root), Path(info.get("lineage_directory") or history_directory(root)),
            Path(os.environ.get("OEIS_CONVERSION_HISTORY") or info.get("conversion_history") or history_directory(root)))


def history_file(directories):
    for directory in dict.fromkeys(directories):
        candidate = directory / "lineage.sqlite"
        if candidate.is_file():
            yield candidate


class HistoryUnavailable(ValueError):
    pass


def history_available(rewrite, directories):
    return "history_ref" in rewrite and any(history_file(directories))


def archived_rewrite(db, identity):
    record = db.execute("SELECT * FROM qualification_audits WHERE id=?", (identity,)).fetchone()
    if record is None:
        raise ValueError(f"missing archived comparison audit {identity}")
    revision, = db.execute("SELECT value FROM info WHERE key='revision'").fetchone()
    return qualification.read_record(qualification.AuditRow(*record), revision)["rewrite"]


def require_checkpointed(path):
    for suffix in ("-wal", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError(f"stop cleanly and checkpoint {path} before maintenance")


def history_readers(stack, directories, *, timeout=0.25, stopped=False):
    handles = {}
    for path in history_file(directories):
        for file in (path, path.parent / "qualified" / "archive.sqlite"):
            if file.is_file() and file not in handles:
                uri = file.resolve().as_uri() + "?mode=ro"
                if stopped:
                    require_checkpointed(file)
                    uri += "&immutable=1"
                handles[file] = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=timeout)))
    return handles


def expand(rewrite, directories, *, timeout=5, readers=None):
    if not rewrite or "history_ref" not in rewrite:
        return rewrite
    key = rewrite["history_ref"]
    # An offline scan can retain verified read-only handles for millions of lookups.
    def connection(path):
        if readers is not None:
            return nullcontext(readers[path])
        return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=timeout))

    paths = (history_file(directories) if readers is None else
             (root / "lineage.sqlite" for root in directories if root / "lineage.sqlite" in readers))
    for path in paths:
        with connection(path) as db:
            row = db.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
            if row:
                if hashlib.sha256(row[0]).hexdigest() != key:
                    raise ValueError(f"changed rewrite history {key}")
                return json.loads(row[0])
            ref = db.execute("SELECT audit FROM archive_refs WHERE id=?", (key,)).fetchone()
        if ref:
            snapshot = path.parent / "qualified" / "archive.sqlite"
            available = snapshot in readers if readers is not None else snapshot.is_file()
            if not available:
                continue
            with connection(snapshot) as archive:
                original = archived_rewrite(archive, ref[0])
                if hashlib.sha256(qualification.encode(original).encode()).hexdigest() == key:
                    return original
            raise ValueError(f"changed archived comparison {key}")
    raise HistoryUnavailable(f"rewrite history unavailable for {key}")


def loop_signature(audit, payload):
    return hashlib.sha256(qualification.encode([audit.entry, audit.structure, audit.rule,
        payload["assignment"], payload["prompt"], payload["qualification"]["policy"]]).encode()).hexdigest()


def put_selected(db, lineage, record, identity, generation, prior):
    """Intern one current event. Retired attempts travel with its cold original."""
    d = record["evidence"]
    q = d["qualification"]
    qualification.validate(q, d["entry"], d["revision"], d["prompt"])
    if qualification.unresolved(q) or qualification.active_eligible(q) != q["eligible"]:
        raise ValueError(f"unsettled qualification {identity}")
    rewrite = d["rewrite"]
    # The ledger's incoming audit is historical. Store it alongside the
    # retired attempts in the cold object, never in the active verdict.
    if "incoming_audit" in record:
        rewrite = dict(rewrite, incoming_audit=record["incoming_audit"])
    if prior:
        rewrite = dict(rewrite, prior_attempts=prior)
    reference = lineage.store(rewrite)
    payload = dict(storage_format=VERSION, rewrite=reference, rebuild_input=identity,
                   dependency=record.get("dependency"),
                   source_generation=generation, source_ordinal=record.get("source_ordinal"),
                   literals=d["executable"]["literals"],
                   **{k: d[k] for k in ("assignment", "target", "prompt", "qualification",
                                        "threshold_observations", "origin")})
    if "loop_witness" in d:
        payload.update(loop_witness=d["loop_witness"], loop_witness_policy=d["loop_witness_policy"])
    raw = qualification.encode(payload)
    wasm = bytes(d["executable"]["wasm"])
    key = qualification.identifier(d["entry"], d["structure"], record["rule"], wasm, raw)
    put(db, qualification.AuditRow(key, 1, d["entry"], d["structure"], record["rule"], wasm, raw, 0))
    return key
