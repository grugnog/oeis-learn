"""Verified representatives and generation-scoped archive reads."""

import fcntl
import hashlib
import json
import os
import re
import sqlite3
import struct
import sys
import tempfile
import time
from collections import Counter, deque, namedtuple
from contextlib import closing, contextmanager, ExitStack, nullcontext
from itertools import count
from pathlib import Path

import torch

from . import _native, compact, qualification, training_snapshot
from .archive_reader import ARCHIVE_FORMAT, FORMAT, check_format, check_stopped_format, latest, open_reader, publication, read_assets
from .attribution import historical, reference, validate
from .learning import compact_model, compact_weights_digest
from .rewrite_metrics import RewriteMetrics
from .timing import CoordinatorTiming, RecoveryTimer
from .workers import RecoveryInterrupted, replay_evidence, WITNESS_POLICY

FORENSIC_FORMAT = 5
MAGIC = b"OEISLEARN\0"
SCHEMA = """
CREATE TABLE IF NOT EXISTS info(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS generations(id INTEGER PRIMARY KEY,format INTEGER NOT NULL,bundle TEXT,digest TEXT,counts TEXT NOT NULL,summary TEXT);
CREATE TABLE IF NOT EXISTS guests(id TEXT PRIMARY KEY,bytes BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY,guest TEXT NOT NULL REFERENCES guests(id),payload TEXT NOT NULL);
"""
DISCOVERIES_SCHEMA = """
CREATE TABLE IF NOT EXISTS discoveries(
 revision TEXT NOT NULL,entry TEXT NOT NULL,structure TEXT NOT NULL,
 generation INTEGER NOT NULL REFERENCES generations(id),wasm BLOB NOT NULL,literals TEXT NOT NULL,
 rule TEXT NOT NULL REFERENCES rules(id),checked TEXT NOT NULL,kind TEXT NOT NULL,
 reserved INTEGER NOT NULL,prompt TEXT NOT NULL,target TEXT NOT NULL,
 PRIMARY KEY(revision,entry,structure));
CREATE INDEX IF NOT EXISTS discovery_generation ON discoveries(generation);
"""


# Added transactionally after validating an older archive. A missing row in an
# upgraded archive is damaged evidence, not a request for another migration.
SEAL_SCHEMA = """CREATE TABLE evidence_seals (
    revision TEXT NOT NULL, entry TEXT NOT NULL, structure TEXT NOT NULL, digest TEXT NOT NULL,
    PRIMARY KEY(revision,entry,structure),
    FOREIGN KEY(revision,entry,structure) REFERENCES discoveries(revision,entry,structure)
        ON DELETE CASCADE)"""
# Membership survives deletion of a discovery and its cascading evidence seal.
MEMBERS_SCHEMA = """CREATE TABLE discovery_members (
    generation INTEGER NOT NULL REFERENCES generations(id) ON DELETE CASCADE,
    entry TEXT NOT NULL, structure TEXT NOT NULL, PRIMARY KEY(generation,entry,structure),
    UNIQUE(entry,structure))"""


TAG_SCHEMA = """CREATE TABLE IF NOT EXISTS solution_tags (
    revision TEXT NOT NULL, entry TEXT NOT NULL, structure TEXT NOT NULL,
    first_solution INTEGER NOT NULL CHECK(first_solution IN (0,1)), record TEXT NOT NULL,
    PRIMARY KEY(revision,entry,structure),
    FOREIGN KEY(revision,entry,structure) REFERENCES discoveries(revision,entry,structure)
        ON DELETE CASCADE)"""


def membership_digest(previous, generation, keys):
    digest = hashlib.sha256(f"{previous}/{generation}\n".encode())
    for entry, structure in keys:
        digest.update(json.dumps((entry, structure), separators=(",", ":")).encode())
        digest.update(b"\n")
    return digest.hexdigest()


DiscoveryRow = namedtuple("DiscoveryRow", "revision entry structure generation wasm literals rule checked kind reserved prompt target")


def evidence_digest(row, *, wasm_digest=None):
    fields = row._replace(wasm=wasm_digest or hashlib.sha256(row.wasm).hexdigest())
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


class ArchivedEvidence:
    def __init__(self, db, reader):
        self.db = db
        self.reader = reader
        self.archive_version = db.execute("PRAGMA user_version").fetchone()[0]
        self.has_digests = bool(db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='evidence_seals'"
        ).fetchone())
        self.needs_replay = self.archive_version == 1 and not self.has_digests
        self.has_qualifications = bool(db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='qualification_audits' AND type IN ('table','view')"
        ).fetchone())
        if self.archive_version >= 5 and not self.has_qualifications:
            raise ValueError("missing archived qualification table")
        self.rules = {}
        self.guests = {}
        self.history = compact.locate_history(db) if self.archive_version == compact.VERSION else None

    def rows(self, generation, entry=None):
        for row, seal, _, _ in self.records(generation, entry):
            yield row, seal

    def records(self, generation, entry=None, *, timing=None, structure=None, after=0):
        join = "LEFT JOIN evidence_seals s USING(revision,entry,structure)" if self.has_digests else ""
        seal = "s.digest" if self.has_digests else "NULL"
        where, args = ("", (generation,)) if entry is None else ("AND d.entry=?", (generation, entry))
        if after:
            where += " AND d.generation>?"
            args += (after,)
        if structure is not None:
            where += " AND d.revision=? AND d.structure=?"
            args += (self.reader.revision, structure)
        ordinal = "d.rowid"
        if self.archive_version == compact.VERSION:
            join += " LEFT JOIN discovery_members m USING(generation,entry,structure)"
            ordinal = "m.rowid"
        order = "d.generation," + ordinal if entry is None else "d.structure"
        tags = "NULL, NULL"
        if self.archive_version >= 4:
            join += " LEFT JOIN solution_tags t USING(revision,entry,structure)"
            tags = "t.first_solution, t.record"
        query = f"SELECT d.*, {seal}, {tags} FROM discoveries d {join} WHERE d.generation<=? {where} ORDER BY {order}"
        if timing is not None and timing.enabled:
            timing.archive_plan = list(self.db.execute("EXPLAIN QUERY PLAN " + query, args))
        for record in self.db.execute(query, args):
            yield DiscoveryRow(*record[:-3]), *record[-3:]

    def validate_members(self, generation, *, verify_qualifications=True):
        previous = ""
        for gen, expected in self.db.execute("SELECT id,membership FROM generations WHERE id<=? ORDER BY id", (generation,)):
            keys = self.db.execute("SELECT entry,structure FROM discovery_members WHERE generation=? ORDER BY entry,structure", (gen,))
            previous = membership_digest(previous, gen, keys)
            if previous != expected:
                raise ValueError(f"discovery membership digest mismatch at generation {gen}")
        if self.has_qualifications and verify_qualifications:
            qualification.check_manifests(self.db, generation)
        return previous

    def assets(self, key):
        if key not in self.rules:
            self.rules[key] = read_assets(self.db, key, self.guests)
        return self.rules[key]

    def check(self, row, seal, *, execute, recovery=None, sample=None):
        if not self.needs_replay and seal is None:
            raise ValueError("missing archived evidence digest")
        rules, guest = self.assets(row.rule)
        started = time.monotonic_ns() if sample else 0
        indices, prompt, target = json.loads(row.checked), json.loads(row.prompt), json.loads(row.target)
        if sample:
            started = sample.elapsed_sample("archive_parse_ns", started)
        modern = row.kind in qualification.BANDS
        receipt = None
        if modern:
            if self.archive_version == compact.VERSION:
                audit = self.db.execute("""SELECT a.* FROM discovery_members m CROSS JOIN qualification_audits a
                    ON a.id=m.audit_id WHERE m.entry=? AND m.structure=?""", (row.entry,row.structure)).fetchone()
            else:
                audit = self.db.execute("""SELECT * FROM qualification_audits
                    WHERE entry=? AND structure=? AND representative=1""", (row.entry, row.structure)).fetchone()
            if audit is None:
                raise ValueError("missing qualification representative")
            audit = qualification.AuditRow(*audit)
            receipt = qualification.read_record(audit, row.revision)
            q = receipt["qualification"]
            if (q["band"] != row.kind or q["checked_indices"] != indices or q["held_out"] != row.reserved
                    or (receipt["prompt"], receipt["target"], receipt["literals"]) != (prompt, target, json.loads(row.literals))
                    or (audit.rule, audit.wasm, audit.generation) != (row.rule, row.wasm, row.generation)):
                raise ValueError("archived discovery differs from qualification evidence")
        else:
            args = (row.entry, row.revision, prompt, indices, row.reserved, row.kind)
            if recovery is None:
                self.reader.validate_evidence(*args)
            else:
                recovery.read("validate_evidence", *args)
        if sample:
            sample.elapsed_sample("archive_catalog_validation_ns", started)
        if not self.needs_replay:
            started = time.monotonic_ns() if sample else 0
            if evidence_digest(row) != seal:
                raise ValueError("archived evidence digest mismatch")
            if sample:
                sample.elapsed_sample("archive_digest_ns", started)
        verdict = None
        if execute or self.needs_replay:
            evidence = dict(revision=row.revision, wasm=row.wasm, literals=json.loads(row.literals),
                            rules=rules, guest=guest, historical=(row.structure, target) if self.needs_replay else None)
            if modern:
                evidence.update(qualification=receipt["qualification"], prompt=receipt["prompt"])
            if recovery is None:
                verdict = replay_evidence(self.reader, row.entry, **evidence)
            else:
                verdict = recovery.call("recover_evidence", row.entry, evidence=evidence)
            if not verdict.get("replay_changed") and (verdict["checked_indices"] != indices or verdict["kind"] != row.kind):
                raise ValueError("incompatible archived check")
        if verdict is not None and modern:
            verdict.update(replay_identity(audit, receipt))
        return prompt, target, verdict

    def replay_audit(self, audit, revision):
        payload = qualification.read_record(audit, revision)
        rules, guest = self.assets(audit.rule)
        result = replay_evidence(self.reader, audit.entry, revision, audit.wasm, payload["literals"],
                                 rules, guest, None, qualification=payload["qualification"], prompt=payload["prompt"])
        return dict(result, **replay_identity(audit, payload))


def replay_identity(audit, payload):
    # Bind attempts to the same frozen inputs even when the first source read failed.
    context = qualification.encode([payload["qualification"]["revision"], audit.entry, audit.structure,
                                    payload["assignment"], payload["prompt"], audit.rule,
                                    hashlib.sha256(audit.wasm).hexdigest(), payload["literals"],
                                    payload["qualification"]["policy"]])
    return dict(audit_id=audit.id, audit_context=hashlib.sha256(context.encode()).hexdigest(),
                attempt=payload.get("attempt"))


def active_audit_filter(inventory):
    if not inventory or not inventory.get("active_audits"):
        return "1", ()
    return """(json_extract(payload,'$.rebuild_input') IS NULL OR id IN
               (SELECT json_extract(data,'$.active_audit') FROM rebuild_inputs
                WHERE generation=? AND id=representative))""", (inventory["generation"],)


def rebuild_inventory_digest(db, generation, *, progress=None):
    seal = hashlib.sha256()
    inputs = db.execute("SELECT id,entry,decision,representative,data FROM rebuild_inputs WHERE generation=? ORDER BY id",
                        (generation,))
    for processed, row in enumerate(inputs, 1):
        if progress and processed % 4096 == 0:
            progress(processed)
        seal.update(qualification.encode(row).encode())
        seal.update(b"\n")
    for row in db.execute("SELECT receipt,report FROM rebuild_receipts WHERE generation=?", (generation,)):
        seal.update(qualification.encode(row).encode())
    return seal.hexdigest()


@contextmanager
def source_snapshot(state):
    """Keep closed archives byte-for-byte intact and read live commits through SQLite."""
    import shutil
    import tempfile

    with ExitStack() as scope:
        lock_path = state / "writer.lock"
        locked = False
        if lock_path.exists():
            lock = scope.enter_context(lock_path.open("rb"))
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                locked = True
            except BlockingIOError:
                pass
        if locked:
            wal = state / "archive.sqlite-wal"
            if not wal.exists() or not wal.stat().st_size:
                yield scope.enter_context(closing(open_reader(state, immutable=True)))
                return
            # A stopped writer may have left committed frames. Rebuild the shared
            # memory index on a private copy, even when the source is read-only.
            scratch = Path(scope.enter_context(tempfile.TemporaryDirectory()))
            shutil.copyfile(state / "archive.sqlite", scratch / "archive.sqlite")
            shutil.copyfile(wal, scratch / wal.name)
            yield scope.enter_context(closing(sqlite3.connect(scratch / "archive.sqlite")))
        else:
            yield scope.enter_context(closing(open_reader(state)))


def validate_model_publication(db, model):
    receipt = model["publication"]
    expected, status, _ = publication(db, receipt["generation"])
    if receipt != expected:
        raise ValueError("compact model differs from its completed publication")
    if status.get("compact_weights_sha256") != compact_weights_digest(model):
        raise ValueError("compact weights lack a matching publication digest")
    return expected


def saved_status(state, entry=None):
    if not (Path(state) / "archive.sqlite").exists():
        return {"save_generation": None}
    with closing(open_reader(state)) as db:
        db.execute("BEGIN")
        if not db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchone():
            return {"save_generation": None}
        row = latest(db)
        if row is None:
            return {"save_generation": None}
        generation, encoded = row
        summary = json.loads(encoded)
        summary["checkpoint_digest"], = db.execute("SELECT digest FROM generations WHERE id=?", (generation,)).fetchone()
        summary.setdefault("independent_draw_rate", 1.0)
        if "verified_structures" not in summary:
            summary["verified_structures"], = db.execute(
                "SELECT count(*) FROM discoveries WHERE generation<=?", (generation,)
            ).fetchone()
        if entry is not None:
            tagged = db.execute("PRAGMA user_version").fetchone()[0] >= 4
            columns = "t.first_solution,t.record" if tagged else "NULL,NULL"
            join = "LEFT JOIN solution_tags t USING(revision,entry,structure)" if tagged else ""
            modern = db.execute("PRAGMA user_version").fetchone()[0] == compact.VERSION
            if modern:
                join += " LEFT JOIN discovery_members m USING(generation,entry,structure)"
            ordinal = "m.rowid" if modern else "d.rowid"
            rows = db.execute(f"""SELECT d.structure,d.kind,{columns} FROM discoveries d {join}
                WHERE d.revision=(SELECT value FROM info WHERE key='revision') AND d.entry=? AND d.generation<=?
                ORDER BY d.generation,{ordinal}""", (entry, generation))
            records = []
            for structure, kind, first, encoded_tags in rows:
                if tagged and encoded_tags is None:
                    raise ValueError("missing saved solution tags")
                record = json.loads(encoded_tags) if encoded_tags else historical()
                records.append(dict(structure=structure, kind=kind, **record))
                if first is not None and bool(first) != (len(records) == 1):
                    raise ValueError("inconsistent first solution marker")
            audits = []
            historical_rows = []
            current = "qualified_entries_by_band" in summary
            if current:
                historical_rows = [r for r in records if r["kind"] in ("short", "full")]
                records = []
            if db.execute("PRAGMA user_version").fetchone()[0] >= 5:
                revision, = db.execute("SELECT value FROM info WHERE key='revision'").fetchone()
                winners = {}
                _, params = active_audit_filter(summary.get("rebuild_inventory"))
                active_ids = None if not params else {r[0] for r in db.execute(
                    "SELECT json_extract(data,'$.active_audit') FROM rebuild_inputs WHERE generation=? AND entry=? AND id=representative",
                    (*params,entry))}
                for audit in qualification.rows(db, generation, entry):
                    p = qualification.read_record(audit, revision)
                    q = p["qualification"]
                    reported = qualification.report(p, entry, audit.structure, False)
                    if modern and reported.get("rewrite"):
                        history = compact.locate_history(db, state)
                        if compact.history_available(reported["rewrite"], history):
                            try:
                                reported["rewrite"] = compact.expand(reported["rewrite"], history)
                            except compact.HistoryUnavailable:
                                pass  # The selected program and its audit remain locally replayable.
                    reported.update(replay_identity(audit, p))
                    audits.append(reported)
                    if not current or not q["eligible"] or (active_ids is not None and p.get("rebuild_input") and audit.id not in active_ids):
                        continue
                    if summary["qualification_policy"] == qualification.POLICY and not qualification.active_eligible(q):
                        continue
                    rank = qualification.preference(p, audit.id)
                    prior = winners.get(audit.structure)
                    if qualification.preferred(rank, prior[0] if prior else None):
                        winners[audit.structure] = (rank, reported, p.get("origin") or historical())
                for _, reported, tags in winners.values():
                    reported["representative"] = True
                    records.append(dict(structure=reported["structure"], kind=reported["qualification"]["band"], **tags))
            inputs = {}
            if summary.get("rebuild_inventory"):
                number = summary["rebuild_inventory"]["generation"]
                inputs["rebuild_inputs"] = [dict(input=key,disposition=decision,representative=link,**json.loads(data))
                    for key,decision,link,data in db.execute("""SELECT id,decision,representative,data FROM rebuild_inputs
                    WHERE generation=? AND entry=? ORDER BY id""",(number,entry))]
            return dict(save_generation=generation, entry=entry, first_solution=next(iter(records), None),
                        alternatives=records[1:], qualifications=audits, historical=historical_rows, **inputs)
        return summary


def replay(catalog, state, entry, *, generation=None):
    from .rebuild import RebuildReader
    from .workers import RecoveryInterrupted, RecoveryWorker

    with RecoveryWorker(str(catalog), lambda: False) as worker, closing(open_reader(state)) as db:
        reader = RebuildReader(_native.CatalogReader(str(catalog)), worker)
        db.execute("BEGIN")
        if generation is None:
            head = latest(db)
            if not head:
                raise ValueError("no saved generation")
            generation = head[0]
        else:
            publication(db, generation)
        evidence = ArchivedEvidence(db, reader)
        expected = None
        if evidence.archive_version >= 3:
            evidence.validate_members(generation)
            expected = dict(db.execute("SELECT structure,generation FROM discovery_members WHERE entry=? AND generation<=?",
                                       (entry, generation)))
        results = []
        mirrored = set()
        for row, seal in evidence.rows(generation, entry):
            mirrored.add((row.structure, row.generation))
            try:
                if expected is not None and expected.pop(row.structure, None) != row.generation:
                    raise ValueError("unexpected archived discovery membership")
                _, _, result = evidence.check(row, seal, execute=True)
            except (TypeError, ValueError, OverflowError) as exc:
                result = dict(outcome="worker_interrupted" if isinstance(exc, RecoveryInterrupted) else "unavailable",
                              detail=str(exc), kind=row.kind, checked_indices=[])
                if row.kind in qualification.BANDS:
                    saved = db.execute("""SELECT * FROM qualification_audits WHERE entry=? AND structure=?
                                          AND representative=1 AND generation=?""",
                                       (row.entry, row.structure, row.generation)).fetchone()
                    if saved:
                        audit = qualification.AuditRow(*saved)
                        payload = json.loads(audit.payload)
                        result.update(recorded=payload["qualification"], **replay_identity(audit, payload))
            results.append(dict(structure=row.structure, **result))
        for structure, missing_generation in (expected or {}).items():
            mirrored.add((structure, missing_generation))
            results.append(dict(structure=structure, outcome="unavailable", detail="missing archived discovery",
                                kind=None, checked_indices=[]))
        if evidence.has_qualifications:
            for audit in qualification.rows(db, generation, entry):
                if audit.representative and (audit.structure, audit.generation) in mirrored:
                    # A valid mirror already replayed this audit. A missing or damaged
                    # mirror already reported an integrity failure for its membership.
                    continue
                try:
                    result = evidence.replay_audit(audit, reader.revision)
                except (TypeError, ValueError, OverflowError) as exc:
                    result = dict(outcome="unavailable", detail=str(exc), audit_id=audit.id)
                    if isinstance(exc, RecoveryInterrupted):
                        result.update(outcome="worker_interrupted", recorded=json.loads(audit.payload)["qualification"])
                results.append(dict(structure=audit.structure, **result))
        if not results:
            raise ValueError("no saved discovery for " + entry)
        return results


def fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def timed_summary(counts, elapsed):
    return dict(
        counts,
        elapsed_seconds=elapsed,
        new_full_solves_per_hour=counts["solved_full"] * 3600 / elapsed
        if elapsed
        else 0.0,
    )


class UnsupportedBundle(ValueError):
    """Newer formats must be opened by a compatible reader."""


class CorruptBundle(ValueError):
    """The bytes contradict a supported, complete generation's durable digest."""


class PayloadReader:
    """Seek relative to the end of the format header for PyTorch's zip reader."""

    def __init__(self, stream):
        self.stream = stream
        self.offset = stream.tell()

    def tell(self):
        return self.stream.tell() - self.offset

    def seek(self, pos, whence=os.SEEK_SET):
        self.stream.seek(pos + self.offset if whence == os.SEEK_SET else pos, whence)
        return self.tell()

    def read(self, n=-1):
        return self.stream.read(n)

    def readinto(self, b):
        return self.stream.readinto(b)


def header(stream):
    if stream.read(len(MAGIC)) != MAGIC:
        raise CorruptBundle("damaged supported bundle header")
    version = stream.read(4)
    if len(version) != 4:
        raise CorruptBundle("truncated bundle header")
    version = struct.unpack(">I", version)[0]
    if version != FORMAT:
        raise UnsupportedBundle(f"unsupported bundle format {version}")


def load_checkpoint(path, digest, *, timing=None, include_training=False):
    span = timing.span if timing else nullcontext
    # The source can be overwritten in place even through the same descriptor.
    # Hash each block as it enters a private snapshot. Decode only that snapshot.
    with tempfile.SpooledTemporaryFile(max_size=8 << 20, prefix="oeis-checkpoint-") as snapshot:
        with span("bundle_checks"), path.open("rb") as stream:
            checksum = hashlib.sha256()
            while block := stream.read(1 << 20):
                checksum.update(block)
                snapshot.write(block)
            spilled = snapshot.tell() > 8 << 20
            snapshot.seek(0)  # Flush the final buffered block before sampling disk usage.
            if spilled:
                from .rebuild_inventory import active_monitor
                monitor = active_monitor.get()
                if monitor:
                    monitor.sample()
            header(snapshot)
            if checksum.hexdigest() != digest:
                raise CorruptBundle(f"bundle digest mismatch for {path.name}")
        with span("bundle_load"):
            with span("deserialize_bundle"):
                bundle = torch.load(PayloadReader(snapshot), map_location="cpu", weights_only=True)
            with span("unpack_parents"):
                training_snapshot.unpack_search(bundle)
            if not include_training and isinstance(bundle, dict):
                # Offline conversions must never transplant a prior training view.
                bundle.pop("training_snapshot", None)
            return bundle


def report_recovery(events, total):
    started = time.monotonic()
    for n, event in enumerate(events, 1):
        if n % 250_000 == 0:
            elapsed = time.monotonic() - started
            remaining = elapsed * max(0, total - n) / n
            print(f"Verifying archive {n:,}/{total:,} events. Estimated {remaining/60:.1f} min "
                  "left in this scan.", file=sys.stderr, flush=True)
        yield event


class Archive:
    def __init__(self, state, revision, *, request_stateful=None, timing=None, forensic=False, inspect_only=False):
        self.inspect_only = inspect_only
        self.timing = timing or CoordinatorTiming()
        self.root = Path(state)
        check_stopped_format(self.root / "archive.sqlite")
        if not inspect_only:
            self.root.mkdir(parents=True, exist_ok=True)
        self.lock = (self.root / "writer.lock").open("rb" if inspect_only else "a+b")
        self.db = None
        self.revision = revision
        self.request_stateful = request_stateful
        self.staging = self.lineage = None
        self.reset_activation()
        try:
            try:
                mode = fcntl.LOCK_SH if inspect_only else fcntl.LOCK_EX
                fcntl.flock(self.lock, mode | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("another writer owns this state directory") from exc
            path = self.root / "archive.sqlite"
            has_bundles = any(self.root.glob("generation-*.pt*"))
            if has_bundles and (not path.exists() or path.stat().st_size == 0):
                raise ValueError("missing or empty archive alongside existing generation bundles")
            if inspect_only:
                wal = self.root / "archive.sqlite-wal"
                self.db = open_reader(self.root, immutable=not wal.exists() or not wal.stat().st_size)
            else:
                self.db = sqlite3.connect(path)
            tables = self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            if not tables and not self.db.execute("PRAGMA user_version").fetchone()[0]:
                if has_bundles:
                    raise ValueError("uninitialized archive alongside existing generation bundles")
                self.db.execute("PRAGMA journal_mode=WAL")
                # Publish schema and initial pointer together for concurrent readers.
                self.db.executescript("BEGIN IMMEDIATE;" + SCHEMA + (DISCOVERIES_SCHEMA if forensic else compact.SCHEMA))
                if forensic:
                    self.db.execute(SEAL_SCHEMA)
                    self.db.execute(TAG_SCHEMA)
                    qualification.create(self.db)
                else:
                    self.db.execute(qualification.SCHEMA[-1])
                    self.db.execute("INSERT INTO info VALUES('lineage_directory',?)",
                                    (str(compact.history_directory(self.root)),))
                self.create_membership()
                if not forensic:
                    self.db.execute("ALTER TABLE discovery_members ADD COLUMN audit_id TEXT")
                    self.db.execute("CREATE UNIQUE INDEX current_member_audit ON discovery_members(audit_id)")
                    self.db.execute("CREATE INDEX discovery_member_order ON discovery_members(generation)")
                self.db.executemany(
                    "INSERT INTO info VALUES (?,?)",
                    [("revision", revision), ("head", "0")],
                )
                self.db.execute(f"PRAGMA user_version={FORENSIC_FORMAT if forensic else ARCHIVE_FORMAT}")
                self.db.commit()
            # Private, file-backed SQLite storage disappears on close or process exit.
            self.staging = sqlite3.connect("")
            self.staging.execute("PRAGMA cache_size=-1024")
            self.staging.execute("CREATE TABLE templates(period,digest,PRIMARY KEY(period,digest)) WITHOUT ROWID")
            self.staging.execute("""CREATE TABLE audits(id TEXT PRIMARY KEY, generation INTEGER,
                entry TEXT, structure TEXT, rule TEXT, wasm BLOB, payload TEXT, representative INTEGER)""")
            check_format(self.db)
            self.compact = self.db.execute("PRAGMA user_version").fetchone()[0] == compact.VERSION
            self.direct = self.compact and os.environ.get("OEIS_EXHAUSTIVE_RECOVERY") != "1"
            if self.compact:
                self.lineage = compact.Lineage(compact.history_directory(self.root), live=True)
            info = dict(self.db.execute("SELECT key,value FROM info"))
            if info.get("revision") != revision:
                raise ValueError("catalog revision mismatch")
            # Older writers pointed at the pending row before writing its summary.
            # New writers advance the pointer only with the complete publication.
            row = self.db.execute("SELECT id,summary IS NULL FROM generations ORDER BY id DESC LIMIT 1").fetchone()
            head, pending = row or (0, 0)
            if info.get("head") not in (str(head), str(head - pending)):
                raise ValueError("incompatible archive generation pointer")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA foreign_keys=ON")
        except BaseException:
            self.close()
            raise

    def reset_activation(self):
        # A rejected attempt can have populated every pool and staged novelty keys.
        if self.staging is not None:
            self.staging.rollback()
        self.training_view = None
        self.sealed_prefix = "{}"
        self.recovery_path = "direct" if getattr(self, "direct", False) else "exhaustive"
        self.reset_pool()
        self.generation = 0
        self.membership = ""
        self.audit_membership = ""
        self.admission_order = ""
        self.expected_summary = None

    def reset_pool(self):
        self.examples = {}
        self.entry_ids = []
        self.training_rows = {}
        self.stateful_candidates = {}
        self.stateful_examples = {}
        self.origin_records = {}
        self.pending = {}
        self.pending_rules = {}
        self.pending_guests = {}
        self.current_guest = None
        self.bands = Counter()
        self.qualified_bands = Counter()
        self.initial_bands = {}
        self.full_matches = set()
        self.possible_extensions = set()
        self.stop_reasons = Counter()
        self.pending_rewrites = RewriteMetrics()
        self.saved_rewrites = None
        self.historical_entries = set()
        self.historical_keys = set()
        self.representatives = {}
        self.full = self.short = self.reserved = 0
        self.verified_structures = 0

    def create_membership(self):
        self.db.execute(MEMBERS_SCHEMA)
        self.db.execute("ALTER TABLE generations ADD COLUMN membership TEXT")

    def read_bundle(self, row):
        gen, filename, digest, counts, summary = row
        if filename != f"generation-{gen:08d}.pt":
            raise ValueError("incompatible checkpoint path")
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"incompatible bundle digest at generation {gen}")
        try:
            bundle = load_checkpoint(self.root / filename, digest, timing=self.timing,
                                     include_training=self.direct and training_snapshot.enabled())
        except (torch.OutOfMemoryError, torch.AcceleratorError):
            raise
        except (FileNotFoundError, RuntimeError) as exc:
            raise CorruptBundle(f"cannot load {filename}: {exc}") from exc
        if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
            raise UnsupportedBundle("unsupported checkpoint contents")
        if bundle.get("generation") != gen or bundle.get("revision") != self.revision:
            raise ValueError("incompatible bundle generation or catalog")
        counts, summary = json.loads(counts), json.loads(summary)
        if self.compact and (bundle.get("archive_format") != compact.VERSION or bundle.get("clean_source") != summary.get("clean_source")):
            raise ValueError("incompatible compact checkpoint provenance")
        if (
            any(summary.get(k) != v for k, v in counts.items())
            or timed_summary(counts, summary["elapsed_seconds"]) != summary
        ):
            raise ValueError("incompatible saved summary")
        if (
            gen != summary["save_generation"]
            or bundle["learner"]["version"] != summary["model_version"]
            or sum(bundle["best_visible"].values()) != summary["visible_terms_matched"]
        ):
            raise ValueError("incompatible learner or search counts")
        if "qualified_entries_by_band" in summary:
            receipt = self.db.execute("SELECT digest FROM qualification_manifests WHERE generation=?", (gen,)).fetchone()
            if receipt != (bundle.get("qualification_membership"),):
                raise ValueError("incompatible bundle qualification membership")
        # A pre-qualification archive has no audit table, even when restored
        # using a newer checkpoint envelope during migration.
        if self.compact or "qualified_entries_by_band" in summary:
            self.admission_order = qualification.admission_order(self.db, gen, bundle)
        self.expected_summary = summary
        if "training_snapshot" in bundle:
            self.training_view = bundle.pop("training_snapshot"), digest
        self.saved_rewrites = summary.get("rewrite_metrics")
        if not self.direct:
            self.check_archive_counts(gen, summary)
        if self.compact or "membership_digest" in bundle:
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version >= 3 and bundle["membership_digest"] != self.db.execute(
                "SELECT membership FROM generations WHERE id=?", (gen,)
            ).fetchone()[0]:
                raise ValueError("incompatible bundle discovery membership")
        rebuilt = bundle.get("rebuild_inventory")
        if rebuilt and (rebuilt != summary.get("rebuild_inventory") or
                        rebuilt["digest"] != rebuild_inventory_digest(self.db, rebuilt["generation"])):
            raise ValueError("incompatible rebuilt input inventory")
        return gen, bundle, summary

    def check_archive_counts(self, gen, summary):
        if "qualified_entries_by_band" in summary:
            # Eligible representatives of an entry always cover the same successful source window.
            if self.compact:
                rows = self.db.execute("""SELECT e.entry,min(r.held_out),max(r.held_out) FROM clean_events e
                    JOIN clean_results r ON r.id=e.result WHERE e.representative=1 AND e.generation<=? GROUP BY e.entry""",(gen,)).fetchall()
                band_counts = dict(self.db.execute("""SELECT r.band,count(DISTINCT e.entry) FROM clean_events e
                    JOIN clean_results r ON r.id=e.result WHERE e.representative=1 AND e.generation<=? GROUP BY r.band""",(gen,)))
            else:
                eligible_source = (" AND json_extract(payload,'$.qualification.source_id') LIKE 'sha256:%'"
                                   if summary.get("qualification_policy") == qualification.POLICY else "")
                active_sql, params = active_audit_filter(summary.get("rebuild_inventory"))
                selection = ("representative=1" if not params else
                             f"json_extract(payload,'$.qualification.eligible')=1 AND {active_sql}")
                rows = self.db.execute(f"""SELECT entry,min(json_extract(payload,'$.qualification.held_out')),
                        max(json_extract(payload,'$.qualification.held_out'))
                        FROM qualification_audits WHERE generation<=? AND {selection} {eligible_source} GROUP BY entry""",
                        (gen,*params)).fetchall()
                band_counts = dict(self.db.execute(f"""SELECT json_extract(payload,'$.qualification.band'),count(DISTINCT entry)
                    FROM qualification_audits WHERE generation<=? AND {selection} {eligible_source}
                    GROUP BY json_extract(payload,'$.qualification.band')""", (gen,*params)))
            if any(n != m or not 0 < n <= 10001 for _, n, m in rows):
                raise ValueError("incompatible reserved evidence")
            if {b: band_counts.get(b, 0) for b in qualification.BANDS} != summary["qualified_entries_by_band"]:
                raise ValueError("incompatible archived qualification bands")
            full = sum(band_counts.get(band, 0) for band in qualification.BANDS[1:])
            ledger = "clean_events" if self.compact else "qualification_audits"
            if self.db.execute(f"SELECT count(*) FROM {ledger} WHERE generation<=?", (gen,)).fetchone()[0] != sum(summary["qualification_stop_reasons"].values()):
                raise ValueError("incompatible archived qualification count")
        else:
            rows = self.db.execute("""SELECT entry,min(reserved),max(reserved) FROM discoveries
                WHERE generation<=? GROUP BY entry""", (gen,)).fetchall()
            if any(n != m or not 0 < n <= 80 for _, n, m in rows):
                raise ValueError("incompatible reserved evidence")
            full = sum(n == 80 for _, n, _ in rows)
        if (len(rows), full, len(rows) - full, sum(n for _, n, _ in rows)) != (
            summary["sequences_solved"],
            summary["solved_full"],
            summary["solved_short"],
            summary["reserved_terms_verified"],
        ):
            raise ValueError("incompatible archive counts")

    def check_membership_joins(self, latest_complete):
        if self.compact:
            present, = self.db.execute("SELECT count(*) FROM clean_events WHERE generation<=? AND representative=1",
                                       (latest_complete,)).fetchone()
            expected, = self.db.execute("SELECT count(*) FROM discovery_members WHERE generation<=?",(latest_complete,)).fetchone()
            mismatch = self.db.execute("""SELECT m.entry FROM discovery_members m LEFT JOIN clean_events e ON e.id=m.audit_id
                LEFT JOIN clean_results r ON r.id=e.result LEFT JOIN clean_programs p ON p.id=r.program
                LEFT JOIN clean_objects s ON s.id=p.structure WHERE m.generation<=? AND
                (e.id IS NULL OR e.representative!=1 OR e.generation!=m.generation OR e.entry!=m.entry OR s.value IS NOT m.structure) LIMIT 1""",
                (latest_complete,)).fetchone()
            if mismatch or present!=expected:
                raise ValueError("incompatible compact discovery membership")
        else:
            # Supply the complete discovery key so SQLite can probe the unique index
            # even when a generation contains many alternative structures.
            missing = self.db.execute("""SELECT m.entry,m.structure FROM discovery_members m
                LEFT JOIN discoveries d ON d.revision=? AND d.entry=m.entry AND d.structure=m.structure
                AND d.generation=m.generation WHERE m.generation<=? AND d.entry IS NULL LIMIT 1""",
                (self.revision, latest_complete)).fetchone()
            unexpected = self.db.execute("""SELECT d.entry,d.structure FROM discoveries d
                LEFT JOIN discovery_members m USING(generation,entry,structure)
                WHERE d.generation<=? AND (d.revision!=? OR m.entry IS NULL) LIMIT 1""",
                (latest_complete, self.revision)).fetchone()
            if mismatch := missing or unexpected:
                raise ValueError(f"incompatible discovery membership for {mismatch[0]}: {mismatch[1]}")

    def candidates(self):
        """Pin the same read snapshot through verification and the eventual cleanup."""
        self.db.execute("BEGIN")
        count, first, head, incomplete, last_incomplete = self.db.execute("""
            SELECT count(*), min(id), max(id), count(*) FILTER (WHERE summary IS NULL),
                   max(id) FILTER (WHERE summary IS NULL) FROM generations
        """).fetchone()
        if ((count and (first != 1 or count != head))
                or incomplete > 1 or (incomplete and last_incomplete != head)):
            raise ValueError("incompatible checkpoint publication history")
        rows = self.db.execute("""SELECT id,bundle,digest,counts,summary FROM generations
            WHERE summary IS NOT NULL ORDER BY id DESC LIMIT 2""").fetchall()
        if incomplete:
            print(f"generation {head} lacks a complete summary, ignoring unpublished work", file=sys.stderr)
        return rows or [None]

    def select(self, row):
        if row is None:
            return 0, None, None
        evidence = ArchivedEvidence(self.db, None)
        if evidence.archive_version >= 3:
            latest_complete = row[0]
            with self.timing.span("membership_checks"):
                evidence.validate_members(latest_complete)
            if not self.direct:
                with self.timing.span("membership_joins"):
                    self.check_membership_joins(latest_complete)
        with self.timing.span("read_bundle"):
            return self.read_bundle(row)

    def activate(self, gen, reader, recovery):
        """Build the candidate training pool without changing published state."""
        evidence = ArchivedEvidence(self.db, reader)
        if not evidence.has_digests and not evidence.needs_replay:
            raise ValueError("missing archived evidence digest table")
        legacy_seals = []
        archive_seconds = {}
        if self.compact:
            with self.timing.span("activate_compact"):
                archive_seconds = self.activate_compact(evidence, gen, recovery)
        else:
            legacy_seals = self.load_examples(evidence, evidence.records(gen, timing=self.timing), recovery)
        if evidence.has_qualifications and not self.compact:
            status = self.db.execute("SELECT summary FROM generations WHERE id=?", (gen,)).fetchone()
            _, params = active_audit_filter(json.loads(status[0]).get("rebuild_inventory") if status else None)
            active_ids = None if not params else {r[0] for r in self.db.execute(
                "SELECT json_extract(data,'$.active_audit') FROM rebuild_inputs WHERE generation=? AND id=representative", params)}
            for audit in qualification.rows(self.db, gen):
                evidence.assets(audit.rule)
                p = qualification.read_record(audit, self.revision)
                q = p["qualification"]
                self.observe_match(audit.entry, q)
                self.bands[q["band"] or "below-20"] += 1
                self.stop_reasons[q["stop_reason"]] += 1
                if qualification.active_eligible(q) and (active_ids is None or not p.get("rebuild_input") or audit.id in active_ids):
                    self.select_representative(audit.entry, audit.structure, p, audit.id)
        recovery.check_stop()
        self.generation = gen
        return archive_seconds, (evidence, legacy_seals)

    def preserve_rejected(self, reason):
        """Only on fallback, keep a consistent forensic copy before deleting any rows."""
        with tempfile.TemporaryDirectory(prefix=".recovery-", dir=self.root) as scratch:
            directory = Path(scratch)
            with closing(sqlite3.connect(directory / "archive.sqlite")) as db:
                self.db.backup(db)
                db.execute("PRAGMA journal_mode=DELETE")
            for path in self.root.glob("generation-*.pt"):
                os.link(path, directory / path.name)
            with (directory / "reason.txt").open("x") as out:
                print(reason, file=out)
                out.flush()
                os.fsync(out.fileno())
            fsync_directory(directory)
            directory = directory.rename(self.root / directory.name.replace(".recovery-", "rejected-"))
        fsync_directory(self.root)
        print(f"preserved rejected publication at {directory}", file=sys.stderr)

    def finish_activation(self, evidence, legacy_seals, rejected):
        """Migrate or prune only after learner, search, archive and novelty agree."""
        if self.inspect_only:
            self.db.rollback()
            return
        gen = self.generation
        abandoned = []
        for path in self.root.iterdir():
            m = re.fullmatch(r"generation-(\d+)\.pt(\.pending)?", path.name)
            if m and (int(m[1]) > gen or m[2]):
                with path.open("rb") as stream:
                    try:
                        header(stream)
                    except CorruptBundle:
                        pass  # A partially written unpublished bundle.
                abandoned.append(path)
        if rejected:
            self.preserve_rejected(rejected)
        with self.db:
            if evidence.needs_replay:
                self.db.execute(SEAL_SCHEMA)
                self.db.executemany("INSERT INTO evidence_seals VALUES (?,?,?,?)", legacy_seals)
            if evidence.archive_version < 3:
                self.create_membership()
                self.db.execute("""INSERT INTO discovery_members SELECT generation,entry,structure
                                   FROM discoveries WHERE generation<=?""", (gen,))
                previous = ""
                for n in range(1, gen + 1):
                    keys = self.db.execute("SELECT entry,structure FROM discovery_members WHERE generation=? ORDER BY entry,structure", (n,))
                    previous = membership_digest(previous, n, keys)
                    self.db.execute("UPDATE generations SET membership=? WHERE id=?", (previous, n))
            if evidence.archive_version < 4:
                self.db.execute(TAG_SCHEMA)
                self.db.execute("""INSERT OR IGNORE INTO solution_tags SELECT revision,entry,structure,
                    row_number() OVER (PARTITION BY revision,entry ORDER BY generation,rowid)=1, ?
                    FROM discoveries WHERE generation<=?""", (json.dumps(historical()), gen))
            if evidence.archive_version < 5:
                qualification.create(self.db)
                self.db.execute(f"PRAGMA user_version={FORENSIC_FORMAT}")
            self.db.execute("""CREATE TABLE IF NOT EXISTS proposal_templates(period TEXT,digest TEXT,
                generation INTEGER REFERENCES generations(id) ON DELETE CASCADE,
                PRIMARY KEY(period,digest)) WITHOUT ROWID""")
            if not self.compact:
                self.db.execute("DELETE FROM discoveries WHERE generation>?", (gen,))
            else:
                self.db.execute("DELETE FROM solution_tags WHERE (entry,structure) IN (SELECT entry,structure FROM discovery_members WHERE generation>?)", (gen,))
                self.db.execute("DELETE FROM evidence_seals WHERE (entry,structure) IN (SELECT entry,structure FROM discovery_members WHERE generation>?)", (gen,))
            removed = self.db.execute("DELETE FROM generations WHERE id>?", (gen,)).rowcount
            if self.compact and rejected:
                # A damaged member may already be absent. Do not let detached
                # tags, seals or cached result columns poison a later readmission.
                for table in ("solution_tags", "evidence_seals"):
                    self.db.execute(f"""DELETE FROM {table} WHERE NOT EXISTS (
                        SELECT 1 FROM discovery_members m WHERE m.entry={table}.entry
                        AND m.structure={table}.structure)""")
                self.db.execute("""DELETE FROM clean_results WHERE NOT EXISTS (
                    SELECT 1 FROM clean_events e WHERE e.result=clean_results.id)""")
                self.db.execute("DELETE FROM clean_programs WHERE id NOT IN (SELECT program FROM clean_results)")
            self.db.execute("UPDATE info SET value=? WHERE key='head'", (str(gen),))
            if removed:
                used_rules = ("SELECT rule FROM clean_programs" if self.compact else
                              "SELECT rule FROM discoveries UNION SELECT rule FROM qualification_audits")
                self.db.execute("DELETE FROM rules WHERE id NOT IN (" + used_rules + ")")
                self.db.execute(
                    "DELETE FROM guests WHERE id NOT IN (SELECT guest FROM rules)"
                )
        for path in abandoned:
            path.unlink()
        if abandoned:
            fsync_directory(self.root)
        if gen:
            receipt = self.db.execute("SELECT digest FROM qualification_manifests WHERE generation<=? ORDER BY generation DESC LIMIT 1", (gen,)).fetchone()
            self.audit_membership = receipt[0] if receipt else ""
            self.membership, = self.db.execute("SELECT membership FROM generations WHERE id=?", (gen,)).fetchone()

    def activate_compact(self, evidence, generation, recovery):
        timer = RecoveryTimer(("membership", "sqlite_read", "assets", "json_decode", "digests",
                               "metadata_checks", "index_validation", "training_pool"))
        if self.direct:
            self.recovery_path = "direct"
            if self.training_view is not None:
                saved, digest = self.training_view
                self.training_view = None
                try:
                    training_snapshot.restore(self, generation, saved, digest, recovery)
                except RecoveryInterrupted:
                    raise
                except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
                    # Never mix a partly restored view with a fresh activation.
                    print(f"generation {generation} training snapshot unavailable: {exc}. "
                          "Verifying the archive directly.", file=sys.stderr, flush=True)
                    self.reset_pool()
                    timer.finish("discarded_snapshot")
                else:
                    self.recovery_path = "snapshot"
                    self.recovery_index_checks = dict(walked=0, reused=sum(self.stop_reasons.values()))
                    timer.finish("training_snapshot")
                    return timer.seconds()
            return self.activate_direct(evidence, generation, recovery, timer)
        # Check first provenance in membership order. Only small keys enter this scan.
        seen_entries = set()
        for entry, first in self.db.execute("""SELECT m.entry,t.first_solution FROM discovery_members m
                INDEXED BY discovery_member_order LEFT JOIN solution_tags t
                ON (t.revision,t.entry,t.structure)=(?,m.entry,m.structure)
                WHERE m.generation<=? ORDER BY m.generation,m.rowid""", (self.revision,generation)):
            if first != int(entry not in seen_entries):
                raise ValueError("inconsistent first solution marker or missing saved solution tags")
            seen_entries.add(entry)
        timer.finish("membership")
        # Independent reference path: expand every event and check every index.
        walked = 0
        query = """SELECT a.*,s.digest,t.record,r.entry,r.band,r.held_out,r.stop_reason FROM clean_events e
            INDEXED BY clean_event_order CROSS JOIN qualification_audits a ON a.id=e.id
            JOIN clean_results r ON r.id=e.result LEFT JOIN discovery_members m ON m.audit_id=e.id
            LEFT JOIN evidence_seals s ON (s.revision,s.entry,s.structure)=(?,m.entry,m.structure)
            LEFT JOIN solution_tags t ON (t.revision,t.entry,t.structure)=(?,m.entry,m.structure)
            WHERE e.generation<=? ORDER BY e.generation,e.rowid"""
        args = self.revision, self.revision, generation
        if self.timing.enabled:
            self.timing.archive_plan = list(self.db.execute("EXPLAIN QUERY PLAN " + query, args))
        for i, record in enumerate(self.db.execute(query, args)):
            timer.finish("sqlite_read")
            if i % 256 == 0:
                recovery.check_stop()
            audit = qualification.AuditRow(*record[:8])
            evidence.assets(audit.rule)
            timer.finish("assets")
            p = qualification.read_record(audit, self.revision, timer=timer)
            walked += 1
            q = p["qualification"]
            if record[-4:] != (audit.entry, q["band"], q["held_out"], q["stop_reason"]):
                raise ValueError("incompatible indexed qualification")
            timer.finish("metadata_checks")
            if audit.representative:
                if record[8] != evidence_digest(compact.discovery(self.revision, audit, p)):
                    raise ValueError("missing or changed archived evidence digest")
                timer.finish("digests")
                tags = json.loads(record[9])
                timer.finish("json_decode")
                validate(tags)
                if self.timing.enabled:
                    self.timing.counters["archive_activated_rows"] += 1
                timer.finish("metadata_checks")
            self.activate_event(audit.id, audit.entry, audit.structure, p)
            timer.finish("training_pool")
        timer.finish("sqlite_read")
        if self.expected_summary and dict(self.stop_reasons) != self.expected_summary["qualification_stop_reasons"]:
            raise ValueError("incompatible archived qualification count")
        self.recovery_index_checks = dict(walked=walked, reused=0)
        return timer.seconds()

    def activate_event(self, identity, entry, structure, payload):
        q = payload["qualification"]
        self.bands[q["band"] or "below-20"] += 1
        self.stop_reasons[q["stop_reason"]] += 1
        self.observe_match(entry, q)
        if qualification.active_eligible(q):
            self.select_representative(entry, structure, payload, identity)

    def activate_direct(self, evidence, generation, recovery, timer):
        # First credit follows membership order. Training preference and draws
        # follow admission order, including later non-representative bindings.
        with self.timing.span("membership_joins"):
            members = 0
            seen = set()
            for entry, first, record in self.db.execute("""SELECT m.entry,t.first_solution,t.record
                    FROM discovery_members m INDEXED BY discovery_member_order LEFT JOIN solution_tags t
                    ON (t.revision,t.entry,t.structure)=(?,m.entry,m.structure)
                    WHERE m.generation<=? ORDER BY m.generation,m.rowid""", (self.revision, generation)):
                if first != int(entry not in seen):
                    raise ValueError("inconsistent first solution marker or missing saved solution tags")
                validate(json.loads(record))
                seen.add(entry)
                members += 1
        timer.finish("membership")
        reader = compact.DirectReader(self.db, self.revision, timer)
        held = {}
        bands = Counter()
        representatives = 0
        events = reader.events(generation, evidence, recovery, self.timing)
        if os.environ.get("OEIS_RECOVERY_PROGRESS") == "1" and self.expected_summary:
            total = sum(self.expected_summary["qualification_stop_reasons"].values())
            events = report_recovery(events, total)
        for identity, entry, structure, representative, payload in events:
            if representative:
                representatives += 1
                q = payload["qualification"]
                if entry not in held:
                    bands[q["band"]] += 1
                    held[entry] = q["held_out"]
                elif held[entry] != q["held_out"]:
                    raise ValueError("incompatible reserved evidence")
            self.activate_event(identity, entry, structure, payload)
        if representatives != members:
            raise ValueError("incompatible compact discovery membership")
        summary = self.expected_summary
        if summary is not None:
            if dict(self.stop_reasons) != summary["qualification_stop_reasons"]:
                raise ValueError("incompatible archived qualification count")
            if {b: bands[b] for b in qualification.BANDS} != summary["qualified_entries_by_band"]:
                raise ValueError("incompatible archived qualification bands")
            full = sum(bands[b] for b in qualification.BANDS[1:])
            if (len(held), full, len(held) - full, sum(held.values())) != (
                    summary["sequences_solved"], summary["solved_full"],
                    summary["solved_short"], summary["reserved_terms_verified"]):
                raise ValueError("incompatible archive counts")
        if self.timing.enabled:
            self.timing.counters["archive_activated_rows"] += representatives
        self.recovery_index_checks = dict(walked=reader.walked, reused=reader.reused)
        return timer.seconds()

    def load_examples(self, evidence, records, recovery):
        legacy_seals = []
        seen_entries = set()
        for ordinal in count():
            sample = self.timing if self.timing.enabled and ordinal % 256 == 0 else None
            started = time.monotonic_ns() if sample else 0
            record = next(records, None)
            if record is None:
                break
            row, seal, first, encoded = record
            if sample:
                started = sample.elapsed_sample("archive_read_ns", started)
                sample.counters["archive_sample_rows"] += 1
            try:
                prompt, target, verdict = evidence.check(row, seal, execute=False, recovery=recovery, sample=sample)
            except RecoveryInterrupted:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"incompatible archived discovery {row.entry}: {exc}") from exc
            if evidence.needs_replay:
                if verdict["outcome"] != "pass":
                    raise ValueError(f"incompatible historical discovery: {row.entry} {verdict['outcome']}")
                legacy_seals.append((row.revision, row.entry, row.structure, evidence_digest(row)))
            if evidence.archive_version >= 4:
                if encoded is None:
                    raise ValueError("missing saved solution tags")
                if bool(first) != (row.entry not in seen_entries):
                    raise ValueError("inconsistent first solution marker")
                # Every row is validated; only a selected donor needs a decoded record in memory.
                validate(json.loads(encoded))
                self.origin_records[row.entry, row.structure] = encoded
            if sample:
                started = sample.elapsed_sample("archive_check_including_parse_ns", started)
            seen_entries.add(row.entry)
            if row.kind not in qualification.BANDS:
                self.historical_entries.add(row.entry)
                self.historical_keys.add((row.entry, row.structure))
            if sample:
                sample.elapsed_sample("archive_insert_ns", started)
                sample.counters["archive_sample_payload_bytes"] += sum(
                    len(value.encode()) if isinstance(value, str) else len(value)
                    for value in (*row, seal, encoded) if isinstance(value, (str, bytes)))
        if self.timing.enabled:
            self.timing.counters["archive_activated_rows"] += ordinal
        return legacy_seals

    def add_example(self, entry, structure, prompt, target, n, band):
        self.verified_structures += 1
        if entry not in self.examples:
            self.reserved += n
            self.full += int(band in qualification.BANDS[1:])
            self.short += int(band == qualification.BANDS[0])
            self.qualified_bands[band] += 1
            self.initial_bands[entry] = band
            self.examples[entry] = {}
            self.entry_ids.append(entry)
            self.training_rows[entry] = []
        rows = self.training_rows[entry]
        # The terms and token IDs are immutable scalars. Full GC can skip these
        # tuples once they survive collection, including the outer example tuple.
        prompt = tuple(map(tuple, prompt))
        if rows and prompt == rows[0][0]:
            prompt = rows[0][0]
        example = (prompt, tuple(target), n)
        self.examples[entry][structure] = example
        rows.append(example)
        if "(loop " in structure:
            self.stateful_candidates.setdefault(entry, deque()).append(structure)

    def donor_parent(self, entry, structure):
        encoded = self.origin_records.get((entry, structure))
        tags = json.loads(encoded) if encoded is not None else {}
        if "reference" not in tags:
            # Historical rows retain the frozen literal table even when their author is unknown.
            literals, = self.db.execute("SELECT literals FROM discoveries WHERE revision=? AND entry=? AND structure=?",
                                        (self.revision, entry, structure)).fetchone()
            tags = dict(historical(), reference=reference(entry, structure, json.loads(literals)))
            self.origin_records[entry, structure] = json.dumps(tags)
        return {"origin": tags, "reference": tags["reference"]}

    def sample_examples(self, rng, limit):
        for entry in rng.sample(self.entry_ids, min(limit, len(self.entry_ids))):
            rows = self.training_rows[entry]
            if len(rows) > 1:
                waiting = self.stateful_candidates.get(entry)
                if waiting and self.request_stateful is not None and self.request_stateful(entry, waiting[0]):
                    waiting.popleft()
                    if not waiting:
                        del self.stateful_candidates[entry]
                live = self.stateful_examples.get(entry)
                if live and rng.getrandbits(2) == 0:
                    rows = live
            yield entry, rng.choice(rows)

    def loop_audit(self, entry, structure, *, index_check=None):
        identity = self.representatives[entry, structure][-1]
        audit = self.staged_audit(identity)
        if audit is None:
            row = self.db.execute("SELECT * FROM qualification_audits WHERE id=? AND generation<=?",
                                  (identity, self.generation)).fetchone()
            if row is None:
                raise ValueError(f"missing stateful audit {identity}")
            audit = qualification.AuditRow(*row)
        if (audit.entry, audit.structure) != (entry, structure):
            raise ValueError("incompatible stateful winner")
        return audit, qualification.read_record(audit, self.revision, index_check=index_check)

    def capture_loops(self, probes):
        # Only loop winners need a receipt. Failed probes must stay consumed.
        slots = {}
        for entry, examples in self.examples.items():
            for structure, example in examples.items():
                if "(loop " in structure and (entry, structure) in self.representatives:
                    slots[entry, structure] = example
        if not slots:
            return None
        order = {(entry, id(row)): index for entry, pool in self.stateful_examples.items()
                 for index, row in enumerate(pool)}
        waiting = {(entry, src): n for entry, q in self.stateful_candidates.items()
                   for n, src in enumerate(q)}
        records = []
        index_check = qualification.index_validator()
        for (entry, structure), example in slots.items():
            audit, data = self.loop_audit(entry, structure, index_check=index_check)
            signature = compact.loop_signature(audit, data)
            pending = audit.id in probes
            records.append([entry, structure, audit.id, signature, order.get((entry, id(example))),
                            waiting.get((entry, structure)), pending])
        return dict(policy=WITNESS_POLICY, records=records)

    def restore_loops(self, saved):
        if not saved or saved["policy"] != WITNESS_POLICY:
            return []
        pools, queues, pending = {}, {}, []
        index_check = qualification.index_validator()
        for entry, src, identity, signature, live, waiting, probe in saved["records"]:
            if self.representatives.get((entry, src), (None,))[-1] != identity:
                raise ValueError("incompatible loop witness winner")
            row, data = self.loop_audit(entry, src, index_check=index_check)
            if (compact.loop_signature(row, data) != signature
                    or sum((live is not None, waiting is not None, probe)) > 1):
                raise ValueError("incompatible loop witness binding")
            if live is not None:
                pools.setdefault(entry, []).append((live, self.examples[entry][src]))
            if waiting is not None:
                queues.setdefault(entry, []).append((waiting, src))
            if probe:
                pending.append((entry, src))
        self.stateful_examples = {e: [v for _, v in sorted(rows)] for e, rows in pools.items()}
        self.stateful_candidates = {e: deque(v for _, v in sorted(rows)) for e, rows in queues.items()}
        return pending

    def stateful_input(self, entry, structure):
        audit, payload = self.loop_audit(entry, structure)
        identity = audit.id
        wasm, rule = audit.wasm, audit.rule
        if payload.get("loop_witness_policy") == WITNESS_POLICY and "loop_witness" in payload:
            return dict(witness=payload["loop_witness"], audit_id=identity)
        if rule in self.pending_rules:
            guest_id, encoded = self.pending_rules[rule]
            rules, guest = json.loads(encoded), self.pending_guests[guest_id]
        else:
            rules, guest = ArchivedEvidence(self.db, None).assets(rule)
        return dict(structure=structure, wasm=wasm, literals=payload["literals"], guest=guest, rules=rules,
                    audit_id=identity, assignment=payload["assignment"], indices=[x for x, _ in payload["prompt"]])

    def observe_match(self, entry, q):
        if qualification.full_match(q):
            self.full_matches.add(entry)
            if "possible_extension" in q:
                self.possible_extensions.add(entry)

    def select_representative(self, entry, structure, data, identity):
        key = (entry, structure)
        q = data["qualification"]
        rank = qualification.preference(data, identity)
        previous = self.representatives.get(key)
        if not qualification.preferred(rank, previous):
            return
        self.representatives[key] = rank
        origin = data.get("origin") or historical()
        if "reference" not in origin:
            origin = dict(origin, reference=reference(entry, structure, data["assignment"]))
        self.origin_records[key] = json.dumps(origin, sort_keys=True)
        if previous is None:
            self.add_example(entry, structure, data["prompt"], data["target"], q["held_out"], q["band"])
        else:
            example = self.examples[entry][structure]
            rows = self.training_rows[entry]
            prompt = tuple(map(tuple, data["prompt"]))
            if prompt == rows[0][0]:
                prompt = rows[0][0]
            fresh = (prompt, tuple(data["target"]), q["held_out"])
            rows[next(i for i, row in enumerate(rows) if row is example)] = fresh
            self.examples[entry][structure] = fresh
            witnesses = self.stateful_examples.get(entry)
            if witnesses is not None:
                witnesses[:] = [row for row in witnesses if row is not example]
            if "(loop " in structure:
                waiting = self.stateful_candidates.setdefault(entry, deque())
                if structure not in waiting:
                    waiting.append(structure)

    def record_stateful(self, entry, structure, audit_id):
        if self.representatives[entry, structure][-1] == audit_id:
            self.stateful_examples.setdefault(entry, []).append(self.examples[entry][structure])

    def stats(self):
        return dict(sequences_solved=len(self.entry_ids), verified_structures=self.verified_structures,
                    reserved_terms_verified=self.reserved, solved_full=self.full, solved_short=self.short,
                    qualification_policy=qualification.POLICY, historical_structures=len(self.historical_keys),
                    qualified_entries_by_band={b: self.qualified_bands[b] for b in qualification.BANDS},
                    full_matches=len(self.full_matches), possible_extensions=len(self.possible_extensions),
                    qualification_bands=dict(self.bands), qualification_stop_reasons=dict(self.stop_reasons))

    def staged_audit(self, identity):
        row = self.staging.execute("SELECT * FROM audits WHERE id=?", (identity,)).fetchone()
        return qualification.AuditRow(*row) if row else None

    def record_audit(self, d, *, representative=False):
        entry, structure = d["entry"], d["structure"]
        if d["revision"] != self.revision:
            raise ValueError("discovery catalog revision mismatch")
        q, exe = d["qualification"], d["executable"]
        qualification.validate(q, entry, self.revision, d["prompt"])
        if not q["eligible"] and representative:
            raise ValueError("ineligible qualification representative")
        if d.get("guest") is None:
            if self.current_guest is None:
                guest = bytes(_native.guest_bytes())
                self.current_guest = (hashlib.sha256(guest).hexdigest(), guest)
            guest_id, guest = self.current_guest
        else:
            guest = bytes(d["guest"])
            guest_id = hashlib.sha256(guest).hexdigest()
        rules = json.dumps(exe["rules"], sort_keys=True)
        rule = hashlib.sha256((guest_id + rules).encode()).hexdigest()
        wasm = bytes(exe["wasm"])
        payload = {k: d[k] for k in ("assignment", "target", "prompt", "qualification")}
        for k in ("threshold_observations", "origin", "attempt", "rewrite", "rebuild_input", "loop_witness", "loop_witness_policy"):
            if k in d:
                payload[k] = d[k]
        if self.compact:
            payload["storage_format"] = compact.VERSION
            rewrite = payload.get("rewrite")
            if rewrite and "history_ref" not in rewrite and "archived_audit" not in rewrite:
                payload["rewrite"] = self.lineage.store(rewrite)
        payload["literals"] = exe["literals"]
        encoded = qualification.encode(payload)
        key = qualification.identifier(entry, structure, rule, wasm, encoded)
        old = self.staged_audit(key)
        if old:
            if representative:
                self.staging.execute("UPDATE audits SET representative=1 WHERE id=?", (key,))
            return key
        ledger = "clean_events" if self.compact else "qualification_audits"
        stored = self.db.execute(f"SELECT representative FROM {ledger} WHERE id=?", (key,)).fetchone()
        if stored:
            if not representative or stored[0]:
                return key
            # An earlier explicit audit-only import may gain a representative later.
            # Preserve its historical generation and record the new selection separately.
            payload["previous_audit"] = key
            encoded = qualification.encode(payload)
            key = qualification.identifier(entry, structure, rule, wasm, encoded)
        self.pending_guests[guest_id] = guest
        self.pending_rules[rule] = (guest_id, rules)
        self.staging.execute("INSERT INTO audits VALUES (?,?,?,?,?,?,?,?)",
                             (key, None, entry, structure, rule, wasm, encoded, int(representative)))
        self.observe_match(entry, q)
        self.bands[q["band"] or "below-20"] += 1
        self.stop_reasons[q["stop_reason"]] += 1
        if d.get("rewrite"):
            self.pending_rewrites.observe(d["rewrite"])
        return key

    def accept(self, d):
        if d["revision"] != self.revision:
            raise ValueError("discovery catalog revision mismatch")
        q = d["qualification"]
        entry, structure = d["entry"], d["structure"]
        examples = self.examples.get(entry, {})
        accepted = bool(q["eligible"] and structure not in examples)
        tags = dict(d.get("origin") or historical())
        tags.setdefault("reference", reference(entry, structure, d["assignment"]))
        d = dict(d, origin=tags, first_solution=not examples and entry not in self.historical_entries)
        probe = ("SELECT 1 FROM discovery_members WHERE entry=? AND structure=?" if self.compact else
                 "SELECT 1 FROM qualification_audits WHERE entry=? AND structure=? AND representative=1")
        mirror = accepted and not self.db.execute(probe,(entry,structure)).fetchone()
        if mirror and d["first_solution"]:
            table = "discovery_members" if self.compact else "discoveries"
            if self.db.execute(f"SELECT 1 FROM {table} WHERE entry=? LIMIT 1", (entry,)).fetchone():
                d["first_solution"] = False
        key = self.record_audit(d, representative=mirror)
        if q["eligible"]:
            self.select_representative(entry, structure, d, key)
        if mirror:
            self.pending[entry, structure] = key, d["first_solution"]
        return accepted

    def insert_pending(self, generation):
        self.db.executemany("INSERT OR IGNORE INTO proposal_templates VALUES(?,?,?)",
                            self.staging.execute("SELECT period,digest,? FROM templates", (generation,)))
        self.db.executemany("INSERT OR IGNORE INTO guests VALUES (?,?)", self.pending_guests.items())
        self.db.executemany("INSERT OR IGNORE INTO rules VALUES (?,?,?)",
                            ((k, *v) for k, v in self.pending_rules.items()))
        rows = self.staging.execute("SELECT id,?,entry,structure,rule,wasm,payload,representative FROM audits ORDER BY rowid",
                                    (generation,))
        if self.compact:
            for row in rows:
                compact.put(self.db, qualification.AuditRow(*row))
        else:
            self.db.executemany("INSERT INTO qualification_audits VALUES (?,?,?,?,?,?,?,?)", rows)
        for key, (identity, first) in self.pending.items():
            if key in self.historical_keys:
                continue
            audit = self.staged_audit(identity)
            d = json.loads(audit.payload)
            q = d["qualification"]
            if self.compact:
                row = compact.discovery(self.revision, audit._replace(generation=generation), d)
            else:
                row = DiscoveryRow(self.revision, *key, generation, audit.wasm, json.dumps(d["literals"]),
                                   audit.rule, json.dumps(q["checked_indices"]), q["band"], q["held_out"],
                                   json.dumps(d["prompt"]), json.dumps(d["target"]))
                self.db.execute("INSERT INTO discoveries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", row)
            self.db.execute("INSERT INTO solution_tags VALUES (?,?,?,?,?)",
                            (self.revision, *key, first, json.dumps(d["origin"])))
            if self.compact:
                self.db.execute("INSERT INTO discovery_members VALUES (?,?,?,?)", (generation,*key,identity))
            else:
                self.db.execute("INSERT INTO discovery_members VALUES (?,?,?)", (generation,*key))
            self.db.execute("INSERT INTO evidence_seals VALUES (?,?,?,?)",
                            (self.revision, *key, evidence_digest(row)))

    def clear_pending(self):
        self.pending.clear()
        with self.staging:
            self.staging.execute("DELETE FROM audits")
            self.staging.execute("DELETE FROM templates")
        self.pending_rules.clear()
        self.pending_guests.clear()

    def write_bundle(self, n, bundle):
        path = self.root / f"generation-{n:08d}.pt"
        staging = path.with_suffix(".pt.pending")
        with staging.open("xb") as stream:
            with self.timing.span("bundle_serialize"):
                stream.write(MAGIC + struct.pack(">I", FORMAT))
                with self.timing.span("pack_parents"):
                    packed = training_snapshot.pack_search(bundle)
                if self.timing.enabled:
                    rows = packed.get("training_snapshot", {}).get("rows", ())
                    parents = packed.get("pending_search", {}).get("parent_blocks", ())
                    self.timing.counters["training_row_block_bytes"] += sum(map(len, rows))
                    self.timing.counters["parent_block_bytes"] += sum(map(len, parents))
                with self.timing.span("serialize_bundle"):
                    torch.save(packed, stream)
            with self.timing.span("bundle_fsync"):
                stream.flush()
                os.fsync(stream.fileno())
            if self.timing.enabled:
                self.timing.counters["bundle_written_bytes"] += stream.tell()
        staging.replace(path)
        with self.timing.span("bundle_directory_fsync"):
            fsync_directory(self.root)
        with self.timing.span("bundle_hash"), path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        return path.name, digest

    def next_audit_digest(self, n):
        pairs = self.staging.execute("SELECT id,representative FROM audits ORDER BY id")
        return qualification.membership_digest(self.audit_membership, n, pairs)

    def commit_generation(self, n, filename, digest, membership, audit_membership):
        with self.db:
            self.db.execute(
                "INSERT INTO generations(id,format,bundle,digest,counts,membership) VALUES (?,?,?,?,?,?)",
                # Counts include commit time and are serialized only at publication.
                (n, FORMAT, filename, digest, "{}", membership),
            )
            self.insert_pending(n)
            self.db.execute("INSERT INTO qualification_manifests VALUES (?,?)", (n, audit_membership))

    def complete_generation(self, n, summary):
        with self.db:
            # Publish the final clock sample and summary together, after the durable commit.
            counts = {k: v for k, v in summary.items() if k not in ("elapsed_seconds", "new_full_solves_per_hour")}
            self.db.execute("UPDATE generations SET counts=?,summary=? WHERE id=?",
                            (json.dumps(counts), json.dumps(summary), n))
            self.db.execute("UPDATE info SET value=? WHERE key='head'", (str(n),))

    def publish(self, bundle, progress, elapsed):
        n = self.generation + 1
        members = sorted(k for k in self.pending if k not in self.historical_keys)
        next_membership = membership_digest(self.membership, n, members)
        audit_membership = self.next_audit_digest(n)
        order = qualification.extend_order(self.admission_order, self.staging.execute(
            "SELECT ?,id,representative FROM audits ORDER BY rowid", (n,)))
        bundle["admission_order"] = order
        if self.compact:
            bundle["archive_format"] = compact.VERSION
        bundle.update(generation=n, revision=self.revision, format=FORMAT, membership_digest=next_membership,
                      qualification_membership=audit_membership)
        if self.lineage is not None:
            with self.timing.span("lineage_flush"):
                self.lineage.flush()
        if self.compact and self.direct and training_snapshot.enabled():
            with self.timing.span("capture_training_snapshot"):
                bundle["training_snapshot"] = training_snapshot.capture(self, n)
        with self.timing.span("bundle_write"):
            filename, digest = self.write_bundle(n, bundle)
        counts = {**progress, **self.stats()}
        counts["save_generation"] = n
        counts.pop("pending_rewrite_metrics", None)
        counts["rewrite_metrics"] = self.pending_rewrites.snapshot(n)
        del counts["elapsed_seconds"], counts["new_full_solves_per_hour"]
        try:
            with self.timing.span("compact_weights"):
                counts["compact_weights_sha256"] = compact_weights_digest(bundle["learner"])
        except (OSError, ValueError, RuntimeError, MemoryError) as exc:
            print(f"optional weight digest failed at generation {n}: {exc}", file=sys.stderr, flush=True)
        with self.timing.span("commit_generation"):
            self.commit_generation(n, filename, digest, next_membership, audit_membership)
        # Fingerprint committed rows before advancing the complete generation pointer.
        if "training_snapshot" in bundle:
            with self.timing.span("seal_training_snapshot"):
                counts["training_seal"], self.sealed_prefix = training_snapshot.receipt(self, digest, extending=True)
        with self.timing.span("publication"):
            end = elapsed()
            if "discovery_clock" in counts:
                pause = end - progress["elapsed_seconds"]
                counts["discovery_clock"]["active_seconds"] += pause
                counts["discovery_clock"]["save_stalls"] += pause
            self.complete_generation(n, timed_summary(counts, end))
        self.clear_pending()
        self.saved_rewrites = counts["rewrite_metrics"]
        self.pending_rewrites = RewriteMetrics()
        self.generation = n
        self.membership = next_membership
        self.audit_membership = audit_membership
        self.admission_order = order
        if "compact_weights_sha256" in counts:
            self.try_export(bundle["learner"], n, digest, counts)
        if n > 2 and self.can_rotate(n - 2):
            (self.root / f"generation-{n - 2:08d}.pt").unlink(missing_ok=True)
            fsync_directory(self.root)

    def can_rotate(self, generation):
        """An export error must never cost the last copy of a published model."""
        from .learning import model_compatibility
        path = self.root / f"model-{generation:08d}.pt"
        try:
            if path.is_symlink():
                raise ValueError("model points outside its publication")
            model = torch.load(path, weights_only=True, map_location="cpu")
            if model["format"] != 1 or model["compatibility"] != model_compatibility():
                raise ValueError("incompatible scoring model")
            if validate_model_publication(self.db, model)["generation"] != generation:
                raise ValueError("model belongs to another generation")
        except Exception as exc:
            print(f"keeping full generation {generation} until model is verified: {exc}",
                  file=sys.stderr, flush=True)
            return False
        return True

    def try_export(self, learner, n, digest, counts):
        """Only a completed generation can have a scoring companion."""
        try:
            with self.timing.span("export_model"):
                self.export_model(compact_model(learner, dict(
                    run_id=counts["run_id"], catalog_revision=self.revision, generation=n,
                    checkpoint_digest=digest, model_version=counts["model_version"],
                    source_revision=counts.get("source_revision"),
                )))
        except (OSError, ValueError, RuntimeError, MemoryError) as exc:
            print(f"optional model export failed at generation {n}: {exc}", file=sys.stderr, flush=True)

    def export_model(self, model):
        path = self.root / f"model-{model['publication']['generation']:08d}.pt"
        staging = path.with_suffix(".pt.pending")
        try:
            with staging.open("wb") as stream:
                with self.timing.span("export_serialize"):
                    torch.save(model, stream)
                with self.timing.span("export_fsync"):
                    stream.flush()
                    os.fsync(stream.fileno())
                if self.timing.enabled:
                    self.timing.counters["export_written_bytes"] += stream.tell()
            staging.replace(path)
            fsync_directory(self.root)
        finally:
            staging.unlink(missing_ok=True)

    def close(self):
        if self.lineage is not None:
            self.lineage.close()
        if self.staging is not None:
            self.staging.close()
        if self.db is not None:
            self.db.close()
        self.lock.close()


def safe_membership(attempts, withheld):
    """One eligible representative per group for both draws and donors on a copy."""
    winners = {}
    for row in attempts:
        if row["id"] in withheld or not row["eligible"]:
            continue
        key = row["entry"], row["structure"]
        data = dict(row, target=json.loads(_native.tokens(row["structure"])),
                    qualification={"matched": row["matched"]})
        rank = qualification.preference(data, row["id"])
        if qualification.preferred(rank, winners.get(key)):
            winners[key] = rank
    return [rank[-1] for rank in winners.values()]
