"""Verified representatives and generation-scoped archive reads."""

import fcntl
import hashlib
import json
import os
import pickle
import re
import sqlite3
import struct
import sys
import tempfile
import time
from collections import Counter, namedtuple
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

import torch

from . import _native, checkpoint_pages, compact, qualification, training_snapshot
from .archive_reader import ARCHIVE_FORMAT, FORMAT, check_format, check_stopped_format, latest, open_reader, publication, read_assets
from .attribution import historical, reference, validate
from .learning import compact_model, compact_weights_digest
from .rewrite_metrics import RewriteMetrics
from .timing import CoordinatorTiming, RecoveryTimer
from .workers import RecoveryInterrupted, WITNESS_POLICY

MAGIC = b"OEISLEARN\0"
SCHEMA = """
CREATE TABLE IF NOT EXISTS info(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS generations(id INTEGER PRIMARY KEY,format INTEGER NOT NULL,bundle TEXT,digest TEXT,counts TEXT NOT NULL,summary TEXT,membership TEXT);
CREATE TABLE IF NOT EXISTS guests(id TEXT PRIMARY KEY,bytes BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY,guest TEXT NOT NULL REFERENCES guests(id),payload TEXT NOT NULL);
"""
MEMBERS_SCHEMA = """
CREATE TABLE qualification_manifests(
    generation INTEGER PRIMARY KEY REFERENCES generations(id) ON DELETE CASCADE, digest TEXT NOT NULL);
CREATE TABLE discovery_members(
    generation INTEGER NOT NULL REFERENCES generations(id) ON DELETE CASCADE,
    entry TEXT NOT NULL, structure TEXT NOT NULL, audit_id TEXT NOT NULL,
    PRIMARY KEY(generation,entry,structure), UNIQUE(entry,structure));
CREATE UNIQUE INDEX current_member_audit ON discovery_members(audit_id);
CREATE INDEX discovery_member_order ON discovery_members(generation);
"""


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
    def __init__(self, db):
        self.db = db
        self.rules = {}
        self.guests = {}
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='evidence_seals'").fetchone():
            raise ValueError("missing archived evidence digest table")

    def validate_members(self, generation):
        previous = ""
        for gen, expected in self.db.execute("SELECT id,membership FROM generations WHERE id<=? ORDER BY id", (generation,)):
            keys = self.db.execute("SELECT entry,structure FROM discovery_members WHERE generation=? ORDER BY entry,structure", (gen,))
            previous = membership_digest(previous, gen, keys)
            if previous != expected:
                raise ValueError(f"discovery membership digest mismatch at generation {gen}")
        qualification.check_manifests(self.db, generation)

    def assets(self, key):
        if key not in self.rules:
            self.rules[key] = read_assets(self.db, key, self.guests)
        return self.rules[key]

    def replay_audit(self, worker, audit, revision, payload):
        rules, guest = self.assets(audit.rule)
        return worker.call("replay_audit", audit.entry, evidence=dict(
            revision=revision, wasm=audit.wasm, literals=payload["literals"], rules=rules, guest=guest,
            qualification=payload["qualification"], prompt=payload["prompt"]))


def replay_identity(audit, payload):
    # Bind attempts to the same frozen inputs even when the first source read failed.
    context = qualification.encode([payload["qualification"]["revision"], audit.entry, audit.structure,
                                    payload["assignment"], payload["prompt"], audit.rule,
                                    hashlib.sha256(audit.wasm).hexdigest(), payload["literals"],
                                    payload["qualification"]["policy"]])
    return dict(audit_id=audit.id, audit_context=hashlib.sha256(context.encode()).hexdigest(),
                attempt=payload.get("attempt"))


def validate_model_publication(db, model):
    receipt = model["publication"]
    expected, status, _ = publication(db, receipt["generation"])
    check_model_receipt(model, expected, status.get("compact_weights_sha256"))
    return expected


def check_model_receipt(model, expected, weight_digest):
    if model.get("publication") != expected:
        raise ValueError("compact model differs from its completed publication")
    if weight_digest != compact_weights_digest(model):
        raise ValueError("compact weights lack a matching publication digest")


def reconcile_draws(draws, available):
    """Pending draws express intent only. No entries or RNG draws have been consumed."""
    from . import TRAINING_BATCH_SIZES, TRAINING_DRAW_SIZE

    if type(draws) is int:
        draws = [draws] if draws else []
    if (not isinstance(draws, list) or len(draws) >= max(TRAINING_BATCH_SIZES) // TRAINING_DRAW_SIZE
            or any(type(size) is not int or not 1 <= size <= TRAINING_DRAW_SIZE for size in draws)):
        raise ValueError("invalid pending training draws")
    return [min(available, size) for size in draws] if available else []


def saved_status(state, entry=None, *, immutable=False):
    if (Path(state) / "recovery").is_dir():
        points = RecoveryPoints(state)
        if points._records():
            record, reasons = points.record()
            from .archive_reader import immutable_image
            with checkpoint_pages.readable(points.root / record["work"]) as path, closing(immutable_image(path)) as db:
                summary = points.reconcile_clock(record, json.loads(
                    db.execute("SELECT summary FROM training_status").fetchone()[0]))
                summary.update(checkpoint_digest=record["work"], recovery_warnings=reasons)
                if entry:
                    from .publication import Publisher
                    snapshot, epoch = db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
                    publisher = Publisher(db, snapshot, epoch)
                    if publisher.verify() != record["inputs"]["roots"]:
                        raise ValueError("wrong publication roots")
                    qualifications, audits, active = [], [], []
                    for identity, membership in _entry_receipts(db, entry):
                        proof = publisher.verdict(identity)
                        candidate = dict(structure=proof["binding"]["structure"], audit_id=identity,
                                         assignment=proof["binding"]["assignment"],
                                         origin=proof["supporting_proposal"]["origin"],
                                         qualification=proof["check"], membership=membership,
                                         representative=membership == "active")
                        qualifications.append(candidate)
                        if membership in ("active", "support"):
                            audits.append(proof["check"])
                        if membership == "active":
                            active.append(candidate)
                    summary.update(entry=entry, first_solution=next(iter(active), None), alternatives=active[1:],
                                   qualifications=qualifications, audits=audits)
                return summary
    if not (Path(state) / "archive.sqlite").exists():
        return {"save_generation": None}
    with closing(open_reader(state, immutable=immutable)) as db:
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
        if entry is None:
            return summary
        revision = summary["catalog_revision"]
        with compact.history_reader(state) as history:
            audits, winners = [], {}
            for audit in qualification.rows(db, generation, entry):
                payload = qualification.read_record(audit, revision)
                reported = qualification.report(payload, entry, audit.structure, False)
                if "rewrite" in reported:
                    try:
                        reported["rewrite"] = compact.expand(reported["rewrite"], history)
                    except compact.HistoryUnavailable:
                        pass  # The verdict is still available without the original comparison.
                reported.update(replay_identity(audit, payload))
                audits.append(reported)
                if qualification.active_eligible(payload["qualification"]):
                    rank = qualification.preference(payload, audit.id)
                    prior = winners.get(audit.structure)
                    if qualification.preferred(rank, prior[0] if prior else None):
                        winners[audit.structure] = rank, reported, payload.get("origin") or historical()
        records = []
        for _, reported, tags in winners.values():
            reported["representative"] = True
            records.append(dict(structure=reported["structure"], kind=reported["qualification"]["band"], **tags))
        return dict(save_generation=generation, entry=entry, first_solution=next(iter(records), None),
                    alternatives=records[1:], qualifications=audits)


def _entry_receipts(db, entry):
    return db.execute("""SELECT v.id, CASE
            WHEN EXISTS(SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
                THEN 'withdrawn'
            WHEN NOT json_extract(v.result,'$.eligible') THEN 'failed'
            WHEN EXISTS(SELECT 1 FROM current_examples e WHERE e.verdict=v.id) THEN 'active'
            ELSE 'support' END
        FROM recipient_verdicts v WHERE v.entry=? ORDER BY v.rowid""", (entry,))


def _rebuild_selection(proof):
    """Redo binding, lowering and rule selection before admitting any saved WASM."""
    from . import rewrite

    for proposal in proof["proposals"]:
        source, assignment = proposal["structure"], proposal["assignment"]
        package = json.loads(_native.frozen_package(source, assignment))
        history = proposal["rewrite"]
        # Binding limits are part of the signed input. Preserve them across
        # changes to defaults, while deriving the instructions independently.
        package["rules"] = history["preconditions"]["rules"]
        selected, trace, _, _ = rewrite.select_bound(
            proposal["prompt"], source, assignment, package, _native.guest_bytes(), rules=proof["rules"][1])
        if (trace["original"] != history["original"] or trace["version"] != history["version"]
                or trace["trace"] != history["trace"] or selected != proof["binding"]
                or history["selected"] != selected):
            raise ValueError("saved selection differs from rebuilt original")
        proposal["rewrite"]["selected"] = selected


def _replay_check(verifier, group, entry, check):
    probes = [(entry, s["ordinal"]) for s in check.get("sparse", ())]
    escalating = json.loads(group.policy)[1] == "prefix-fuel/v1"
    cursor = verifier.start(group, escalating=escalating, exclusive=True,
                            allowance=check.get("allowance", 0), probes=probes)
    while True:
        delta = cursor.advance(256)
        if entry in delta["checks"]:
            return delta["checks"][entry]
        if not delta["pending"] or not (delta["positions"] or delta["new_calls"]):
            raise ValueError("recipient replay made no progress")


def replay_current(catalog, state, entry, generation):
    """Re-execute the saved selection from its original inputs, with a private empty cache."""
    from . import evaluation, matching

    points = RecoveryPoints(state)
    directory = Path(state) / "prompts"
    rows = []
    with points.publication(generation) as (record, publisher):
        inputs = record["inputs"]["configuration"]
        if inputs["guest"] != evaluation.address(_native.guest_bytes()):
            raise ValueError("use the original guest to replay this generation")
        snapshot = matching.read_projection(directory, expected=inputs["snapshot"])
        with matching.open_ranges(directory, inputs["visible"]) as mapping, tempfile.TemporaryDirectory() as scratch:
            for identity, membership in _entry_receipts(publisher.db, entry):
                index = _native.CatalogIndex(mapping, inputs["visible"]["digest"])
                proof = publisher.verdict(identity, surviving_only=membership in ("active", "support"))
                _rebuild_selection(proof)
                check = proof["check"]
                row = dict(audit_id=identity, generation=record["generation"], recorded=check, membership=membership,
                           structure=proof["binding"]["structure"], assignment=proof["binding"]["assignment"],
                           ordinals=proof["ordinals"])
                payload = dict(identity=proof["evaluation"], proposals=proof["proposals"], policy=proof["policy"])
                group = matching.reopen_group(index, snapshot, payload)
                if group.binding != proof["binding"] or list(map(list, index.prompt(entry))) != proof["prompt"]:
                    raise ValueError("wrong frozen selection or visible prompt")
                if proof["conflicts"]:
                    rows.append(dict(row, outcome="conflict"))
                    continue
                # Authenticate the visible match again before entering the
                # verifier. Recheck the entire original from ordinal zero.
                allowance = check.get("allowance", 0)
                group.work.allowance(allowance)
                while entry not in (group.recipients or ()):
                    visible = group.advance(256)
                    if visible["complete"] or not visible["new_calls"]:
                        break
                if entry not in group.recipients:
                    rows.append(dict(row, outcome="different", detail="visible membership changed"))
                    continue
                group.recipients = (entry,)
                with closing(evaluation.TestedStore(Path(scratch) / identity)) as empty:
                    verifier = qualification.OriginalVerifier(catalog, snapshot, empty)
                    actual = _replay_check(verifier, group, entry, check)
                    extra = [_replay_check(verifier, group, entry, report) for report in proof["supplements"]]
                row.update(executed=actual["executed"], outcome="pass" if actual == check else "different")
                if actual != check:
                    row["actual"] = actual
                if proof["supplements"]:
                    row["supplements"] = proof["supplements"]
                    if extra != proof["supplements"]:
                        row.update(outcome="different", actual_supplements=extra)
                rows.append(row)
    if not rows:
        raise ValueError("no saved discovery for " + entry)
    return rows


def replay(catalog, state, entry, *, generation=None):
    if (Path(state) / "recovery").is_dir():
        return replay_current(catalog, state, entry, generation)

    from .workers import RecoveryWorker

    with RecoveryWorker(str(catalog), lambda: False) as worker, closing(open_reader(state)) as db:
        revision = _native.CatalogReader(str(catalog)).revision
        db.execute("BEGIN")
        if generation is None:
            head = latest(db)
            if not head:
                raise ValueError("no saved generation")
            generation = head[0]
        else:
            publication(db, generation)
        evidence = ArchivedEvidence(db)
        evidence.validate_members(generation)
        expected = {key: (structure, number, seal) for key, structure, number, seal in db.execute(
            """SELECT m.audit_id,m.structure,m.generation,s.digest FROM discovery_members m
               LEFT JOIN evidence_seals s ON s.entry=m.entry AND s.structure=m.structure AND s.revision=?
               WHERE m.entry=? AND m.generation<=?""", (revision, entry, generation))}
        results = []
        for audit in qualification.rows(db, generation, entry):
            identity = dict(audit_id=audit.id)
            member = expected.pop(audit.id, None)
            try:
                payload = qualification.read_record(audit, revision)
                identity = replay_identity(audit, payload)
                if audit.representative:
                    row = compact.discovery(revision, audit, payload)
                    if member != (audit.structure, audit.generation, evidence_digest(row)):
                        raise ValueError("missing or changed archived evidence digest or membership")
                elif member is not None:
                    raise ValueError("unexpected archived evidence membership")
                result = evidence.replay_audit(worker, audit, revision, payload)
            except RecoveryInterrupted as exc:
                result = dict(outcome="worker_interrupted", detail=str(exc), recorded=payload["qualification"])
            except (TypeError, KeyError, ValueError, OverflowError) as exc:
                result = dict(outcome="unavailable", detail=str(exc), kind=None, checked_indices=[])
            results.append(dict(structure=audit.structure, **identity, **result))
        for structure, _, _ in expected.values():
            results.append(dict(structure=structure, outcome="unavailable", detail="missing archived discovery",
                                kind=None, checked_indices=[]))
        if not results:
            raise ValueError("no saved discovery for " + entry)
        return results


def fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def ensure_durable_directory(path):
    """Persist parent entries top down, including a retry of an interrupted mkdir."""
    missing = [path]
    while not missing[-1].parent.exists():
        missing.append(missing[-1].parent)
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        fsync_directory(directory.parent)


def timed_summary(counts, elapsed):
    summary = dict(counts, elapsed_seconds=elapsed)
    if "current_discovery" in summary:
        # Withdrawals change active membership. Only fresh first events from
        # this epoch contribute to discovery rates, even in an offline save.
        fresh = summary["current_discovery"].get("full_by_source", {})
        total = sum(fresh.values())
        seconds = summary.get("discovery_clock", {}).get("active_seconds", 0.)
        if "proposal_sources" in counts:
            summary["proposal_sources"] = {
                key: dict(row, first_full_solves=fresh.get(key, 0))
                for key, row in counts["proposal_sources"].items()}
        summary["fresh_full_solves"] = total
    else:
        total, seconds = counts["solved_full"], elapsed
    summary["new_full_solves_per_hour"] = total * 3600 / seconds if seconds else 0.
    return summary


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


def load_checkpoint(path, digest, *, timing=None):
    span = timing.span if timing else nullcontext
    # The source can be overwritten in place even through the same descriptor.
    # Hash each block as it enters a private snapshot. Decode only that snapshot.
    with tempfile.SpooledTemporaryFile(max_size=8 << 20, prefix="oeis-checkpoint-") as snapshot:
        with span("bundle_checks"), path.open("rb") as stream:
            checksum = hashlib.sha256()
            while block := stream.read(1 << 20):
                checksum.update(block)
                snapshot.write(block)
            snapshot.seek(0)
            header(snapshot)
            if checksum.hexdigest() != digest:
                raise CorruptBundle(f"bundle digest mismatch for {path.name}")
            if timing and timing.enabled:
                timing.counters["recovery_bundle_bytes"] += stream.tell()
        with span("bundle_load"):
            with span("deserialize_bundle"):
                # Visible parents are decoded one block at a time during recovery.
                return torch.load(PayloadReader(snapshot), map_location="cpu", weights_only=True)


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
    def __init__(self, state, revision, *, request_stateful=None, timing=None):
        self.timing = timing or CoordinatorTiming()
        self.root = Path(state)
        check_stopped_format(self.root / "archive.sqlite")
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = (self.root / "writer.lock").open("a+b")
        self.db = None
        self.revision = revision
        self.request_stateful = request_stateful
        self.staging = self.lineage = None
        self.reset_activation()
        try:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("another writer owns this state directory") from exc
            path = self.root / "archive.sqlite"
            has_bundles = any(self.root.glob("generation-*.pt*"))
            if has_bundles and (not path.exists() or path.stat().st_size == 0):
                raise ValueError("missing or empty archive alongside existing generation bundles")
            self.db = sqlite3.connect(path)
            tables = self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            if not tables and not self.db.execute("PRAGMA user_version").fetchone()[0]:
                if has_bundles:
                    raise ValueError("uninitialized archive alongside existing generation bundles")
                self.db.execute("PRAGMA journal_mode=WAL")
                # Publish schema and initial pointer together for concurrent readers.
                self.db.executescript("BEGIN IMMEDIATE;" + SCHEMA + compact.SCHEMA + MEMBERS_SCHEMA)
                self.db.executemany(
                    "INSERT INTO info VALUES (?,?)",
                    [("revision", revision), ("head", "0")],
                )
                self.db.execute(f"PRAGMA user_version={ARCHIVE_FORMAT}")
                self.db.commit()
            # Private, file-backed SQLite storage disappears on close or process exit.
            self.staging = sqlite3.connect("")
            self.staging.execute("PRAGMA cache_size=-1024")
            self.staging.execute("CREATE TABLE templates(period,digest,PRIMARY KEY(period,digest)) WITHOUT ROWID")
            self.staging.execute("""CREATE TABLE audits(id TEXT PRIMARY KEY, generation INTEGER,
                entry TEXT, structure TEXT, rule TEXT, wasm BLOB, payload TEXT, representative INTEGER)""")
            check_format(self.db)
            self.lineage = compact.Lineage(compact.history_directory(self.root))
            info = dict(self.db.execute("SELECT key,value FROM info"))
            if info.get("revision") != revision:
                raise ValueError("catalog revision mismatch")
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
        self.recovery_path = "direct"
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
        self.loop_pools = {}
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
        self.representatives = {}
        self.full = self.short = self.reserved = 0
        self.verified_structures = 0

    def read_bundle(self, row):
        gen, filename, digest, counts, summary = row
        if filename != f"generation-{gen:08d}.pt":
            raise ValueError("incompatible checkpoint path")
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"incompatible bundle digest at generation {gen}")
        try:
            bundle = load_checkpoint(self.root / filename, digest, timing=self.timing)
        except (torch.OutOfMemoryError, torch.AcceleratorError):
            raise
        except (FileNotFoundError, RuntimeError) as exc:
            raise CorruptBundle(f"cannot load {filename}: {exc}") from exc
        if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
            raise UnsupportedBundle("unsupported checkpoint contents")
        if bundle.get("generation") != gen or bundle.get("revision") != self.revision:
            raise ValueError("incompatible bundle generation or catalog")
        counts, summary = json.loads(counts), json.loads(summary)
        if (bundle.get("archive_format") != ARCHIVE_FORMAT or summary.get("qualification_policy") != qualification.POLICY
                or bundle.get("withdrawal") or bundle.get("rebuild_inventory") or summary.get("rebuild_inventory")):
            raise UnsupportedBundle("unsupported archive policy. Use Git revision 535462c4 for the original reader")
        if bundle.get("clean_source") != summary.get("clean_source") or bundle.get("rebuild_source") != summary.get("rebuild_source"):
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
        receipt = self.db.execute("SELECT digest FROM qualification_manifests WHERE generation=?", (gen,)).fetchone()
        if receipt != (bundle.get("qualification_membership"),):
            raise ValueError("incompatible bundle qualification membership")
        self.admission_order = qualification.admission_order(self.db, gen, bundle)
        membership, = self.db.execute("SELECT membership FROM generations WHERE id=?", (gen,)).fetchone()
        if bundle["membership_digest"] != membership:
            raise ValueError("incompatible bundle discovery membership")
        self.expected_summary = summary
        if "training_snapshot" in bundle:
            self.training_view = bundle.pop("training_snapshot"), digest
        self.saved_rewrites = summary.get("rewrite_metrics")
        return gen, bundle, summary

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
        # A torn final publication can lack its summary even if the pointer
        # advanced. Only that last row may be incomplete. Never load it.
        pointer = self.db.execute("SELECT value FROM info WHERE key='head'").fetchone()
        if not pointer or pointer[0] not in {str(count), str(count - incomplete)}:
            raise ValueError("incompatible archive generation pointer")
        rows = self.db.execute("""SELECT id,bundle,digest,counts,summary FROM generations
            WHERE summary IS NOT NULL ORDER BY id DESC LIMIT 2""").fetchall()
        if incomplete:
            print(f"generation {head} lacks a complete summary, ignoring unpublished work", file=sys.stderr)
        return rows or [None]

    def select(self, row):
        if row is None:
            return 0, None, None
        with self.timing.span("membership_checks"):
            ArchivedEvidence(self.db).validate_members(row[0])
        with self.timing.span("read_bundle"):
            return self.read_bundle(row)

    def activate(self, gen, recovery):
        """Build the candidate training pool without changing published state."""
        with self.timing.span("activate_compact"):
            seconds = self.activate_compact(gen, recovery)
        recovery.check_stop()
        self.generation = gen
        return seconds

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

    def finish_activation(self, rejected):
        """Prune only after learner, search, archive and novelty agree."""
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
            self.db.execute("""CREATE TABLE IF NOT EXISTS proposal_templates(period TEXT,digest TEXT,
                generation INTEGER REFERENCES generations(id) ON DELETE CASCADE,
                PRIMARY KEY(period,digest)) WITHOUT ROWID""")
            for table in ("solution_tags", "evidence_seals"):
                self.db.execute(f"""DELETE FROM {table} WHERE (entry,structure) IN
                    (SELECT entry,structure FROM discovery_members WHERE generation>?)""", (gen,))
            removed = self.db.execute("DELETE FROM generations WHERE id>?", (gen,)).rowcount
            if rejected:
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
                self.db.execute("DELETE FROM rules WHERE id NOT IN (SELECT rule FROM clean_programs)")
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

    def activate_compact(self, generation, recovery):
        timer = RecoveryTimer(("membership", "sqlite_read", "assets", "json_decode", "digests",
                               "metadata_checks", "index_validation", "training_pool"))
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
        return self.activate_direct(ArchivedEvidence(self.db), generation, recovery, timer)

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
            if entry not in self.loop_pools:
                self.loop_pools[entry] = _native.LoopPool()
            self.loop_pools[entry].add(structure, len(rows) - 1)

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
        yield from training_snapshot.sample_examples(self, rng, limit)

    def _loop_row(self, entry, structure):
        rank = self.representatives.get((entry, structure))
        if rank is None:
            return None
        identity = rank[-1]
        audit = self.staged_audit(identity)
        if audit is None:
            row = self.db.execute("SELECT * FROM qualification_audits WHERE id=? AND generation<=?",
                                  (identity, self.generation)).fetchone()
            if row is None:
                raise ValueError(f"missing stateful audit {identity}")
            audit = qualification.AuditRow(*row)
        if (audit.entry, audit.structure) != (entry, structure):
            raise ValueError("incompatible stateful winner")
        return audit

    def loop_audit(self, entry, structure, *, index_check=None):
        audit = self._loop_row(entry, structure)
        if audit is None:
            raise ValueError("missing stateful winner")
        return audit, qualification.read_record(audit, self.revision, index_check=index_check)

    def _measure_loops(self, records, prefix=""):
        # UTF-8 fields per record, including repeated IDs. The enclosing
        # pickle can share strings and also stores the queue positions.
        self.timing.counters[prefix + "loop_records"] += len(records)
        self.timing.counters[prefix + "loop_text_bytes"] += sum(
            len(entry.encode()) + len(source.encode()) + len(identity) + len(signature)
            for entry, source, identity, signature, _, _, _ in records
        )

    def capture_loops(self, probes):
        # Only loop winners need a receipt. Failed probes must stay consumed.
        index_check = qualification.index_validator()

        def validate(audit):
            data = qualification.read_record(audit, self.revision, index_check=index_check)
            return compact.loop_signature(audit, data)

        # Entries may acquire their first loop long after their first example.
        # Re-read even unchanged winners to detect missing or damaged evidence.
        records = []
        for entry in self.entry_ids:
            pool = self.loop_pools.get(entry)
            if pool is not None:
                records.extend(pool.capture(entry, self._loop_row, validate, probes))
        if self.timing.enabled:
            self._measure_loops(records)
        return dict(policy=WITNESS_POLICY, records=records) if records else None

    def restore_loops(self, saved):
        if not saved or saved["policy"] != WITNESS_POLICY:
            if self.timing.enabled and not saved:
                self._measure_loops((), "recovery_")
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
            # A fresh activation always walks the full validation path.
            self.loop_pools[entry].remember(src, row, signature)
            if live is not None:
                pools.setdefault(entry, []).append((live, src))
            if waiting is not None:
                queues.setdefault(entry, []).append((waiting, src))
            if probe:
                pending.append((entry, src))
        for entry, pool in self.loop_pools.items():
            pool.restore([v for _, v in sorted(pools.get(entry, ()))],
                         [v for _, v in sorted(queues.get(entry, ()))])
        if self.timing.enabled:
            self._measure_loops(saved["records"], "recovery_")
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
            rules, guest = ArchivedEvidence(self.db).assets(rule)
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
            if "(loop " in structure:
                self.loop_pools[entry].replace(structure)

    def record_stateful(self, entry, structure, audit_id):
        if self.representatives[entry, structure][-1] == audit_id:
            self.loop_pools[entry].record(structure)

    def stats(self):
        return dict(sequences_solved=len(self.entry_ids), verified_structures=self.verified_structures,
                    reserved_terms_verified=self.reserved, solved_full=self.full, solved_short=self.short,
                    qualification_policy=qualification.POLICY,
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
        payload["storage_format"] = ARCHIVE_FORMAT
        rewrite = payload.get("rewrite")
        if rewrite and "history_ref" not in rewrite:
            payload["rewrite"] = self.lineage.store(rewrite)
        payload["literals"] = exe["literals"]
        encoded = qualification.encode(payload)
        key = qualification.identifier(entry, structure, rule, wasm, encoded)
        old = self.staged_audit(key)
        if old:
            if representative:
                self.staging.execute("UPDATE audits SET representative=1 WHERE id=?", (key,))
            return key
        stored = self.db.execute("SELECT representative FROM clean_events WHERE id=?", (key,)).fetchone()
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
        first = not examples
        d = dict(d, origin=tags)
        key = self.record_audit(d, representative=accepted)
        if q["eligible"]:
            self.select_representative(entry, structure, d, key)
        if accepted:
            self.pending[entry, structure] = key, first
        return accepted

    def insert_pending(self, generation):
        self.db.executemany("INSERT OR IGNORE INTO proposal_templates VALUES(?,?,?)",
                            self.staging.execute("SELECT period,digest,? FROM templates", (generation,)))
        self.db.executemany("INSERT OR IGNORE INTO guests VALUES (?,?)", self.pending_guests.items())
        self.db.executemany("INSERT OR IGNORE INTO rules VALUES (?,?,?)",
                            ((k, *v) for k, v in self.pending_rules.items()))
        rows = self.staging.execute("SELECT id,?,entry,structure,rule,wasm,payload,representative FROM audits ORDER BY rowid",
                                    (generation,))
        for row in rows:
            compact.put(self.db, qualification.AuditRow(*row))
        for key, (identity, first) in self.pending.items():
            audit = self.staged_audit(identity)
            d = json.loads(audit.payload)
            row = compact.discovery(self.revision, audit._replace(generation=generation), d)
            self.db.execute("INSERT INTO solution_tags VALUES (?,?,?,?,?)",
                            (self.revision, *key, first, json.dumps(d["origin"])))
            self.db.execute("INSERT INTO discovery_members VALUES (?,?,?,?)", (generation, *key, identity))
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
                if self.timing.enabled:
                    rows = bundle.get("training_snapshot", {}).get("rows", ())
                    parents = bundle.get("pending_search", {}).get("parent_blocks", ())
                    self.timing.counters["training_row_block_bytes"] += sum(map(len, rows))
                    self.timing.counters["parent_block_bytes"] += sum(map(len, parents))
                with self.timing.span("serialize_bundle"):
                    torch.save(bundle, stream)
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
        members = sorted(self.pending)
        next_membership = membership_digest(self.membership, n, members)
        audit_membership = self.next_audit_digest(n)
        order = qualification.extend_order(self.admission_order, self.staging.execute(
            "SELECT ?,id,representative FROM audits ORDER BY rowid", (n,)))
        bundle["admission_order"] = order
        bundle["archive_format"] = ARCHIVE_FORMAT
        bundle.update(generation=n, revision=self.revision, format=FORMAT, membership_digest=next_membership,
                      qualification_membership=audit_membership)
        with self.timing.span("lineage_flush"):
            self.lineage.flush()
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
        with self.timing.span("rotate"):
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


class RecoveryPoints:
    """Publish the application bundle and the single writer's database together.

    Only a durable, digest-addressed commit makes a generation selectable.
    Unacknowledged lease state in the saved database is recovered on open.
    """

    _damaged = (OSError, ValueError, RuntimeError, KeyError, IndexError, AttributeError,
                TypeError, OverflowError, EOFError, sqlite3.DatabaseError, pickle.UnpicklingError)

    def __init__(self, root, *, timing=None):
        self.root = Path(root) / "recovery"
        self.timing = timing or CoordinatorTiming()
        # A rejected head still reserves its number, but cannot be the parent.
        self.head = None

    @staticmethod
    def digest(path):
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def _records(self):
        if self.root.is_symlink():
            raise ValueError("indirect recovery directory")
        return sorted((p for p in self.root.glob("*.commit") if
                       re.fullmatch(r"[0-9]{16}-[0-9a-f]{64}\.commit", p.name)), reverse=True)

    def _install(self, path):
        with self.timing.span("bundle_fsync"), path.open("rb") as stream:
            os.fsync(stream.fileno())
        with self.timing.span("bundle_hash"):
            key = self.digest(path)
            dest = self.root / key
            if dest.is_symlink() or dest.exists() and self.digest(dest) != key:
                raise ValueError("conflicting checkpoint object")
            if not dest.exists():
                os.replace(path, dest)
        return key

    def save(self, db, manifest, bundle, *, summary=None, reuse_learner=False):
        if db.in_transaction:
            raise RuntimeError("cannot checkpoint a partially published slice")
        ensure_durable_directory(self.root)
        records = self._records()
        n = int(records[0].name[:16]) + 1 if records else 1
        parent = [self.head["generation"], self.head["work"]] if self.head else None
        record = dict(format=1, generation=n, parent=parent, inputs=manifest)
        if summary is not None:
            record["summary"] = json.loads(json.dumps(summary, allow_nan=False))
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            staging = Path(tmp)
            with self.timing.span("sqlite_backup"), closing(sqlite3.connect(staging / "work")) as backup:
                db.backup(backup)
                backup.execute("PRAGMA journal_mode=DELETE")
            record["work"] = self._install(staging / "work")
            # Old archives with an embedded summary need a one-time rewrite.
            if reuse_learner and self.head and "summary" in self.head:
                key = self.head["learner"]
                if (self.root / key).is_symlink() or self.digest(self.root / key) != key:
                    raise ValueError("changed recovery learner")
                record["learner"] = key
            else:
                path = staging / "learner"
                with self.timing.span("serialize_bundle"):
                    torch.save(bundle, path)
                if self.timing.enabled:
                    self.timing.counters["bundle_written_bytes"] += path.stat().st_size
                record["learner"] = self._install(path)
            if summary is not None and (model := bundle["bundle"].get("learner")) is not None:
                with self.timing.span("compact_weights"):
                    if self.head and self.head["learner"] == record["learner"] and "compact_weights_sha256" in self.head:
                        record["compact_weights_sha256"] = self.head["compact_weights_sha256"]
                    else:
                        record["compact_weights_sha256"] = compact_weights_digest(model)
            with self.timing.span("rotate"):
                retire = self._compact(record, staging)
            # Sample after both large images are installed. The commit carries
            # the final interval without rewriting either image.
            if getattr(self, "clock_at_commit", None):
                record["discovery_clock"] = self.clock_at_commit()
            with self.timing.span("commit_generation"):
                marker = staging / "commit"
                with marker.open("xb") as f:
                    f.write(json.dumps(record, allow_nan=False, sort_keys=True).encode())
                    f.flush()
                    os.fsync(f.fileno())
                fsync_directory(self.root)
                os.replace(marker, self.root / f"{n:016}-{self.digest(marker)}.commit")
                fsync_directory(self.root)
            self.head = record
            # A failed commit must leave both complete predecessors intact.
            if retire:
                try:
                    for path in retire:
                        path.unlink()
                    fsync_directory(self.root)
                except OSError as exc:
                    print(f"Checkpoint cleanup interrupted ({exc})", file=sys.stderr)
        return record

    def _compact(self, record, staging):
        """Prepare replacements, retaining two verified standalone pairs."""
        retire = []
        if not self.head or not self.head.get("parent"):
            return retire
        try:
            generation, work = self.head["parent"]
            prior, _ = self.record(generation, require_learner=False)
            if prior["work"] != work:
                raise ValueError("changed checkpoint ancestry")
            # Validate the new learner before allowing an older one to retire.
            # A repeated review can reference the already verified segment.
            if self.head["learner"] != record["learner"]:
                self._load_learner(record)
            if work not in (self.head["work"], record["work"]):
                path = self.root / work
                if checkpoint_pages.archive(path, retire=False):
                    retire.append(path)
            key = prior["learner"]
            if (key not in (self.head["learner"], record["learner"])
                    and "compact_weights_sha256" in prior and (self.root / key).is_file()):
                # Only remove the full bundle when the fallback is still usable.
                previous, _ = self.record(self.head["generation"])
                if previous != self.head:
                    raise ValueError("changed fallback checkpoint")
                self._export_model(prior, staging)
                retire.append(self.root / key)
        except self._damaged as exc:
            print(f"Kept historical checkpoint assets ({exc})", file=sys.stderr)
        return retire

    def _export_model(self, row, staging):
        """The publication pins the exact tensor digest before any rotation."""
        path = self._compact_path(row)
        if not path.exists():
            model = self._load_learner(row)["bundle"]["learner"]
            pending = staging / "scoring"
            with self.timing.span("export_model"):
                compact = compact_model(model, dict(model_version=model["version"]))
                with pending.open("xb") as stream:
                    torch.save(compact, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                    if self.timing.enabled:
                        self.timing.counters["export_written_bytes"] += stream.tell()
                os.replace(pending, path)
        fsync_directory(self.root)
        self._read_compact(row, path)

    def _compact_path(self, row):
        version = row["summary"]["model_version"]
        digest = row["compact_weights_sha256"]
        if type(version) is not int or version < 0 or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("invalid compact score address")
        return self.root / f"model-{version}-{digest}.pt"

    @staticmethod
    def _read_compact(row, path):
        from .learning import model_compatibility

        if path.is_symlink():
            raise ValueError("indirect scoring model")
        model = torch.load(path, map_location="cpu", weights_only=True)
        if model["format"] != 1 or model["compatibility"] != model_compatibility():
            raise ValueError("incompatible scoring model")
        check_model_receipt(model, dict(model_version=row["summary"]["model_version"]),
                            row["compact_weights_sha256"])
        return model

    def _load_learner(self, row, *, restoring=False):
        path = self.root / row["learner"]
        with self.timing.span("bundle_checks") if restoring else nullcontext():
            if path.is_symlink() or self.digest(path) != row["learner"]:
                raise ValueError("corrupt learner segment")
            if restoring and self.timing.enabled:
                self.timing.counters["recovery_bundle_bytes"] += path.stat().st_size
        with self.timing.span("deserialize_bundle") if restoring else nullcontext():
            # A status read can check the archive without copying every tensor.
            saved = torch.load(path, map_location="cpu", weights_only=True, mmap=not restoring)
        if not isinstance(saved, dict):
            raise ValueError("invalid recovery bundle")
        if "summary" in row:
            if "summary" in saved or not isinstance(saved.get("bundle"), dict):
                raise ValueError("inconsistent learner publication")
            saved["summary"] = dict(row["summary"])
        if "summary" in saved:
            summary, bundle = saved["summary"], saved["bundle"]
            if (summary["save_generation"] != row["generation"]
                    or "compact_weights_sha256" in row and "learner" not in bundle
                    or "learner" in bundle and bundle["learner"]["version"] != summary["model_version"]):
                raise ValueError("incompatible learner publication")
            if "catalog_order_cursor" in bundle:
                cursor, passes, ordinal, *rest = bundle["catalog_order_cursor"]
                if (not re.fullmatch(r"(?:A[0-9]{6}|!invalid/-?[0-9]+)?", cursor)
                        or len(rest) > 1 or min(passes, ordinal) < 0):
                    raise ValueError("invalid catalog cursor")
        return saved

    def _check_training(self, db, row, saved, projection=None):
        from contextlib import ExitStack
        from . import matching

        bundle, summary = saved["bundle"], saved["summary"]
        persisted = json.loads(db.execute("SELECT summary FROM training_status").fetchone()[0])
        if json.loads(json.dumps(summary)) != persisted:
            raise ValueError("inconsistent recovery summaries")
        search = bundle.get("pending_search", {})
        fits = search.get("ready_fits", [])
        if fits == []:
            return
        # Check the same queue before status, profiling, offline review or
        # training can select a generation. Training already maps the index.
        with ExitStack() as stack:
            if projection is None:
                config = row["inputs"]["configuration"]
                prompts = self.root.parent / "prompts"
                snapshot = matching.read_projection(prompts, expected=config["snapshot"])
                handle = stack.enter_context(matching.open_ranges(prompts, config["visible"]))
                index = _native.CatalogIndex(handle, config["visible"]["digest"])
            else:
                index, snapshot = projection
            seen = {job["cursor"] for _, job in search["jobs"]}
            matching.validate_ready_fits(db, index, snapshot, fits, summary["run_id"],
                                         bundle["catalog_order_cursor"][2], seen, summary["model_version"],
                                         (bundle.get("allocation") or {}).get("identity"),
                                         retry_seed=bundle.get("retry_seed"))

    def _select(self, generation=None, *, require_learner=True, before=None, restoring=False):
        reasons = []
        markers = self._records()
        numbers = Counter(p.name[:16] for p in markers)
        for path in markers:
            if before is not None and int(path.name[:16]) >= before:
                continue
            if generation is not None and generation != int(path.name[:16]):
                continue
            try:
                if numbers[path.name[:16]] > 1:
                    raise ValueError("ambiguous recovery generation")
                if path.is_symlink() or self.digest(path) != path.stem[17:]:
                    raise ValueError("commit digest")
                row = json.loads(path.read_bytes())
                if row["format"] != 1 or row["generation"] != int(path.stem[:16]):
                    raise ValueError("invalid recovery point")
                if not isinstance(row["inputs"]["configuration"], dict) or not isinstance(row["inputs"]["roots"], dict):
                    raise ValueError("missing recovery configuration or membership roots")
                for name in ("work", "learner"):
                    if not re.fullmatch("[0-9a-f]{64}", row[name]):
                        raise ValueError(f"invalid {name} address")
                image = self.root / row["work"]
                if image.is_symlink():
                    raise ValueError("indirect work segment")
                if not image.exists():
                    checkpoint_pages.materialize(image)
                elif self.digest(image) != row["work"]:
                    raise ValueError("corrupt work segment")
                saved = self._load_learner(row, restoring=restoring) if require_learner else None
                if require_learner and "summary" in row and not restoring:
                    from .archive_reader import immutable_image
                    with checkpoint_pages.readable(image) as path_to_db, closing(immutable_image(path_to_db)) as db:
                        self._check_training(db, row, saved)
            except self._damaged as exc:
                reasons.append((path.name, str(exc)))
                continue
            return row, saved, reasons
        raise ValueError(f"no valid recovery point: {reasons}")

    def record(self, generation=None, *, require_learner=True, before=None):
        row, _, reasons = self._select(generation, require_learner=require_learner, before=before)
        return row, reasons

    def scoring_path(self, row):
        path = self.root / row["learner"]
        if not path.exists() and "compact_weights_sha256" in row:
            return self._compact_path(row)
        return path

    def scoring_model(self, record):
        """Load only the committed model at the requested generation, on CPU."""
        from .learning import Learner

        path = self.scoring_path(record)
        if not path.is_file():
            return None, None, None
        if path.name == record["learner"]:
            saved = self._load_learner(record)
            model = saved.get("bundle", {}).get("learner")
            if model is None:
                return None, None, None
            summary = saved["summary"]
            compact = compact_model(model, dict(model_version=model["version"]))
            digest = compact_weights_digest(compact)
            if digest != record.get("compact_weights_sha256", digest):
                raise ValueError("incompatible scoring weights")
        else:
            try:
                compact = self._read_compact(record, path)
            except self._damaged as exc:
                raise ValueError("corrupt historical scoring model") from exc
            summary, digest = record["summary"], record["compact_weights_sha256"]
        with torch.random.fork_rng(devices=[]):
            learner = Learner("cpu")
            learner.load_compact(compact)
        return learner, digest, summary

    @contextmanager
    def publication(self, generation=None):
        """Open a specific immutable generation, independent of live work."""
        from .publication import Publisher

        record, _ = self.record(generation, require_learner=generation is None)
        from .archive_reader import immutable_image
        with checkpoint_pages.readable(self.root / record["work"]) as path, closing(immutable_image(path)) as db:
            snapshot, epoch = db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
            owner = Publisher(db, snapshot, epoch)
            if (record["inputs"]["configuration"]["snapshot"] != snapshot
                    or owner.verify() != record["inputs"]["roots"]):
                raise ValueError("wrong publication roots")
            yield record, owner

    @staticmethod
    def reconcile_clock(record, summary):
        if "discovery_clock" in record:
            summary["discovery_clock"] = record["discovery_clock"]
            if "current_discovery" in summary:
                summary.update(timed_summary(summary, summary["elapsed_seconds"]))
        return summary

    def restore(self, db, expected, *, before=None, projection=None):
        from .archive_reader import immutable_image
        from .publication import Publisher

        rejected = []
        while True:
            try:
                row, saved, reasons = self._select(before=before, restoring=True)
            except ValueError as exc:
                if rejected:
                    raise ValueError(f"no complete recovery pair ({rejected})") from exc
                raise
            rejected.extend(reasons)
            if row["inputs"]["configuration"] != expected:
                raise ValueError("checkpoint configuration or catalog changed")
            try:
                with checkpoint_pages.readable(self.root / row["work"]) as path, closing(immutable_image(path)) as backup:
                    snapshot, epoch = backup.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
                    owner = Publisher(backup, snapshot, epoch)
                    if snapshot != expected["snapshot"] or owner.verify() != row["inputs"]["roots"]:
                        raise ValueError("changed membership at recovery")
                    if isinstance(saved, dict) and "summary" in saved:
                        self._check_training(backup, row, saved, projection)
                        self.reconcile_clock(row, saved["summary"])
                    backup.backup(db)
                self.head = row
                return row, saved, rejected
            except (ValueError, RuntimeError, KeyError, IndexError, AttributeError, TypeError,
                    EOFError, sqlite3.DatabaseError, pickle.UnpicklingError) as error:
                rejected.append((row["generation"], str(error)))
                before = row["generation"]


def restore_allocation(bundle, summary, seed_state, policy=None, archive_transfer=None):
    """Recover the exact proposal streams before opening any fit queues.

    First activation of a historical publication uses a deterministic seed
    derived from its saved search RNG without advancing that RNG.
    """
    from .allocation import Allocation, PolicyChange

    snapshot = (bundle or {}).get("allocation")
    if snapshot is None:
        allocation = Allocation(hashlib.sha256(repr(seed_state).encode()).hexdigest(), policy)
    else:
        allocation = Allocation.restore(snapshot, policy)
        if (summary.get("allocation") != allocation.report()
                or summary.get("discovery_policy") != allocation.identity):
            raise ValueError("incompatible proposal policy receipt")
    if summary and "archive_transfer" in summary:
        saved = summary["archive_transfer"]
        if archive_transfer is not None and saved != archive_transfer:
            raise PolicyChange("use migrate --preview to change the saved archive transfer policy")
        archive_transfer = saved
    return allocation, bool(archive_transfer)
