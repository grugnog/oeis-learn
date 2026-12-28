"""Publish a stopped cut directly into a resumable, private work image."""

from contextlib import closing
import hashlib
import json
from functools import partial
from pathlib import Path
import re
import shutil
import tempfile

from . import _native, compact, evidence, evidence_store as store, migration, migration_capacity, publication, state
from .evaluation import count_evaluations
from .migration_io import AuditWriter, locked_directory, write_marker
from .tested import encode


def _selection(history, ordinal):
    # These fields are the SQL predicates for review and rewrite quarantine.
    if history is None:
        return None
    return dict(evidence_ordinal=ordinal, version=history.get("version"), trace=history.get("trace"),
                original=True if history.get("original") is not None else None)


def projection(data, ordinal):
    result = dict(evidence_ordinal=ordinal, revoked=data["revoked"],
                  history=_selection(data.get("history"), ordinal),
                  coverage=dict(count=(data["coverage"] or {}).get("count")))
    if "original_ref" in data:
        # Review and quarantine resolve the original selection through
        # this link even when the recipient itself is still supported.
        result["original_ref"] = data["original_ref"]
    return result


class Publication(AuditWriter):
    """Keep review positions and publication links in the evidence transaction."""

    def __init__(self, db, target, progress):
        self.activation = target.publisher.epoch > 1
        super().__init__(db, append=not self.activation, progress=progress)
        self.publisher = publication.Publisher(db, target.snapshot, epoch=target.publisher.epoch,
                                               count=partial(count_evaluations, db))
        self.totals = migration.AuditTotals()
        self.through = self.generation = self.commits = 0
        self.verify_through = None
        self.previous = ""

    def start(self):
        compact.enable_active(self.db)
        _native.install_occurrences(self.db)
        self.db.execute("""CREATE TABLE migration_cut(
            ordinal INTEGER PRIMARY KEY, chain BLOB, decisions TEXT, generation INTEGER,
            appending INTEGER CHECK(appending IN (0,1)), counters BLOB, seal TEXT) STRICT""")

    def selection(self, history, proposal, identity):
        # Multiple recipients of one origin share the first reusable selection.
        first = self.totals.count + 1
        if self.activation:
            old = self.db.execute("""SELECT o.ordinal,lower(hex(o.identity)) FROM proposal_keys k
                JOIN evidence_occurrences o ON o.ordinal=k.owner WHERE k.id=?""", (proposal,)).fetchone()
            if old:
                first, identity = old
        return first, encode(_selection(history, 0)).decode(), identity

    def add_occurrence(self, fields, link, audit):
        index = next(self.index)
        ordinal = self.totals.count+1
        if (index[0] != ordinal or index[1].hex() != fields[0] or index[2:9] != fields[1:8]
                or (link and (index[13].hex() != link[1] or link[2] != fields[0]))):
            raise ValueError("out-of-order occurrence")
        # fields[8] is canonical ASCII JSON. Project from its source instead
        # of decoding the entire checked position list for a few SQL fields.
        size = len(fields[8])
        self.progress.check("audit_rows", migration_capacity.write_budget(size))
        _native.record_occurrence(self.db, index[:5], index[5:11], index[11:],
                                  encode(projection(audit, 0)).decode(), size)

    def publish_group(self, records, proofs, index):
        self.index = iter(index)
        migration._write((row[0] for row in records), self.publisher, self, self.progress, None,
                         totals=self.totals, proofs=proofs)
        if next(self.index, None) is not None:
            raise ValueError("missing occurrence")

    def _counters(self):
        return encode(dict(self.db.execute("SELECT key,n FROM evaluation_counts ORDER BY key")))

    def _seal(self, ordinal, chain, generation, appending, counters):
        sql = _native.publication_chunk(self.db, self.through, ordinal, self.generation, generation)
        cut = encode([self.previous, self.through, ordinal, self.generation, generation,
                      self.totals.report(), appending, json.loads(counters)])
        self.previous = hashlib.sha256(b"migration/cut/v1" + chain + bytes(sql) + cut).hexdigest()
        self.through, self.generation = ordinal, generation
        self.commits += 1
        return self.previous

    def commit(self, ordinal, chain):
        self.flush()
        if ordinal != self.totals.count:
            raise ValueError("out-of-order publication")
        generation, appending, counters = self.publisher.generation, int(self.append), self._counters()
        seal = self._seal(ordinal, chain, generation, appending, counters)
        self.db.execute("INSERT INTO migration_cut VALUES(?,?,?,?,?,?,?)",
                        (ordinal, chain, self.totals.decisions.hexdigest(), generation, appending, counters, seal))

    def check_boundary(self, ordinal, chain):
        row = self.db.execute("""SELECT chain,decisions,generation,appending,counters,seal
                               FROM migration_cut WHERE ordinal=?""", (ordinal,)).fetchone()
        if row is None or row[:2] != (chain, self.totals.decisions.hexdigest()):
            raise ValueError("changed publication cut")
        if row[5] != self._seal(ordinal, chain, *row[2:5]):
            raise ValueError("changed publication seal")
        self.append = bool(row[3])
        # Both restart and independent verification can take hours. Only
        # report a whole checked commit, never the unverified read position.
        if self.progress.enabled:
            if self.verify_through is None:
                self.verify_through, = self.db.execute("SELECT max(ordinal) FROM migration_cut").fetchone()
            self.progress.update(ordinal, self.verify_through, final=ordinal == self.verify_through)

    def recover(self, record, ordinal):
        """Check the prefix against the decoded evidence, without repeating qualification."""
        key, data, result, prepared = record
        saved = self.db.execute("SELECT * FROM historical_audits WHERE ordinal=?", (ordinal,)).fetchone()
        if not saved:
            raise ValueError("missing committed publication")
        fields, audit = migration._audit_fields(key, data, result, saved[9])
        small = encode(projection(audit, ordinal)).decode()
        if saved != (*fields[:8], small, fields[9], ordinal, len(fields[8]), ordinal):
            raise ValueError("changed committed audit")
        if prepared is not None:
            batch, proposal = prepared
            try:
                _, offers, _ = self.db.publication_tables()
                link = self.db.execute(f"""SELECT a.verdict,p.id,p.evaluation,p.data,
                    (SELECT history FROM selection_history WHERE proposal=?) FROM attested_links a
                    JOIN {offers} p ON p.id=a.proposal
                    WHERE a.proposal=?1 AND a.audit=?2 AND a.verdict=?3""",
                    (proposal, key[0], saved[9])).fetchone()
                receipt, _ = self.publisher.verified_receipt(saved[9])
            except ValueError as exc:
                raise ValueError(f"invalid active publication at occurrence {ordinal}") from exc
            first = ordinal
            if self.activation:
                first, = self.db.execute("""SELECT min(ordinal) FROM audit_events
                    WHERE owner=(SELECT owner FROM proposal_keys WHERE id=?)""", (proposal,)).fetchone()
            if link != (saved[9], proposal, batch["evaluation"], encode(batch["proposals"][0]).decode(),
                        encode(_selection(data["history"], first)).decode()):
                raise ValueError("changed committed attestation")
            if (receipt["entry"] != key[2] or receipt["evaluation"] != batch["evaluation"]
                    or encode(receipt["binding"]) != encode(batch["binding"])):
                raise ValueError("changed committed recipient")
        self.totals.add(fields)

    def validate_cut(self, ordinal):
        if (not self.db.compact_publication() or self.through != ordinal or self.generation != self.publisher.generation
                or self.db.execute("SELECT count(*) FROM migration_cut").fetchone() != (self.commits,)
                or ordinal and self.db.execute("SELECT counters FROM migration_cut WHERE ordinal=?",
                                               (ordinal,)).fetchone() != (self._counters(),)):
            raise ValueError("changed publication cut")
        links = offers = self.totals.statuses["reusable"]
        if self.activation:
            offers, = self.db.execute("""SELECT count(DISTINCT owner) FROM audit_events
                                        WHERE owner IS NOT NULL""").fetchone()
        for table, expected in (("historical_audits", ordinal), ("attested_links", links),
                                ("fitted_proposals", offers), ("selection_history", offers)):
            if self.db.execute(f"SELECT count(*) FROM {table}").fetchone() != (expected,):
                raise ValueError("unexpected committed publication rows")
        self.publisher.verify()


def _owned(root):
    for path in root.iterdir():
        if (not re.fullmatch(r"owner|work\.sqlite(?:-wal|-shm|-journal)?|events-[0-9]{16}\.parquet|\.segment\.tmp",
                             path.name)
                or path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError("unexpected private stage contents")


def build(source, target, stage, context, settings, progress, workers, resume, fault, stack):
    root = stage.with_name("." + stage.name + ".preparing")
    from .migration_stage import location

    location(root, source, target.catalog, Path(context["destination"]), creating=not resume)
    pins = encode(dict(source=source.receipt, assets=source.assets, policy=target.configuration,
                       **context, **settings))
    owner = dict(domain="migration/private/v2", pins=hashlib.sha256(pins).hexdigest())
    image = root/"work.sqlite"
    if not resume:
        with tempfile.TemporaryDirectory(dir=stage.parent) as folder:
            fresh = Path(folder)
            target.db.backup_to(fresh/image.name)
            write_marker(fresh/"owner", owner)
            state.fsync_directory(fresh)
            with locked_directory(stage.parent):
                if root.exists() or root.is_symlink():
                    raise ValueError("private stage already exists")
                fresh.rename(root)
                state.fsync_directory(stage.parent)
    stack.enter_context(locked_directory(root))
    progress.scratch = root
    _owned(root)
    if not image.is_file() or (root/"owner").read_bytes() != encode(owner):
        raise ValueError("changed private stage pins")
    with closing(_native.Store(image)) as db, evidence.binding_cache():
        db.execute("PRAGMA synchronous=FULL")
        sink = Publication(db, target, progress)
        initialized = migration._has(db, "evidence_session")
        report = store._build(db, root, source, target, pins, settings["layout"], settings["rows"],
                              settings["shard_groups"], fault, initialized, progress,
                              sink=sink, workers=workers or 1)
        names = list(store._paths(report["layout"], report["shards"]))[1:]
        if {path.name for path in root.glob("*.parquet")} != set(names):
            raise ValueError("unexpected private segment outside committed range")
        report["files"] = store._inventory(root, names)
        progress.check("finalize_evidence", migration_capacity.image_size(db))
        target.db.restore_from(db)
    # Re-open the independent copy under the target's normal publisher.
    # Verify cold records against the source and hot decisions before sealing.
    progress.begin("verify_publication", events=0, total_events=report["events"], last_committed_ordinal=report["events"])
    check = Publication(target.db, target, progress)
    originals = store._inputs(source, target)
    # Use a fresh, bounded cache for this independent pass. No validation
    # result from preparation may carry over to the copied publication.
    with evidence.binding_cache():
        total, blocks, chain = store._verify(target.db, root, report["layout"], pins, report["shard_groups"],
                                             inputs=originals, target=target, sink=check)
    check.validate_cut(total)
    if (next(originals, None) is not None or check.previous != sink.previous
            or (total, blocks, chain.hex()) != (report["events"], report["blocks"], report["chain"])):
        raise ValueError("inconsistent independent publication")
    report["publication"] = check.previous
    with compact.publication_transaction(target.db):
        target.db.execute("DROP TABLE migration_cut")
        target.db.execute("CREATE TABLE evidence_inventory(id INTEGER PRIMARY KEY CHECK(id=1), data BLOB)")
        target.db.execute("INSERT INTO evidence_inventory VALUES(1,?)", (encode(report),))
    if names:
        shards = target.root/"shards"
        shards.mkdir()
        for name in names:
            progress.check("copy_shard", report["files"][name][0])
            shutil.copyfile(root/name, shards/name)
        if store._inventory(shards, names) != report["files"]:
            raise ValueError("changed staged shards")
    return sink.totals.report(), report, root


def discard(root):
    _owned(root)
    for path in root.iterdir():
        path.unlink()
    root.rmdir()
    state.fsync_directory(root.parent)
