"""Publish a stopped cut directly into a resumable, private work image."""

from contextlib import closing
import hashlib
import json
import os
from functools import partial
from pathlib import Path
import re
import shutil
import tempfile

from . import _native, compact, evidence, evidence_store as store, migration, publication, state
from .evidence_parquet import Groups, stamp
from .evidence_scratch import Files, check_scratch, private_journal, publish
from .evaluation import count_evaluations
from .migration_io import AuditWriter, locked_directory
from .tested import encode


def _selection(history, ordinal, binding=None):
    # These fields are the SQL predicates for review and rewrite quarantine.
    if history is None:
        return None
    original = history.get("original")
    saved = dict(evidence_ordinal=ordinal, version=history.get("version"), trace=history.get("trace"),
                 original=True if original is not None else None)
    # An empty trace alone cannot prove which fitted program was selected.
    # Persist the same premise as retained.with_lineage for donor reads only.
    if binding and original and saved["trace"] == [] and all(
            original[k] == binding[k] for k in ("structure", "assignment")):
        saved["refit"] = False
    return saved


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

    def __init__(self, db, target, progress, owner, *, independent=False):
        self.activation = target.publisher.epoch > 1
        super().__init__(db, append=not self.activation, progress=progress)
        self.publisher = publication.Publisher(db, target.snapshot, epoch=target.publisher.epoch,
                                               count=partial(count_evaluations, db))
        self.totals = migration.AuditTotals()
        self.totals.decisions = _native.MigrationDecisions()
        self.through = self.generation = self.commits = self.receipts = 0
        self.checked_links = 0
        self.verify_through = None
        self.previous = hashlib.sha256(encode(owner)).hexdigest()
        self.counters = bytes.fromhex(owner["initial"])
        self.limits = [0] * len(_native.publication_limits(db))
        self.independent = independent
        if bytes(_native.publication_static(db)).hex() != owner["inherited"]:
            raise ValueError("changed inherited publication or repair queue")

    def selection(self, history, proposal, identity, binding):
        # Multiple recipients of one origin share the first reusable selection.
        first = self.totals.count + 1
        if self.activation:
            old = self.db.execute("""SELECT o.ordinal,lower(hex(o.identity)) FROM proposal_keys k
                JOIN evidence_occurrences o ON o.ordinal=k.owner WHERE k.id=?""", (proposal,)).fetchone()
            if old:
                first, identity = old
        return first, encode(_selection(history, 0, binding)).decode(), identity

    def add_occurrence(self, fields, link, audit):
        index = next(self.index)
        ordinal = self.totals.count+1
        if (index.ordinal != ordinal or index.identity.hex() != fields[0] or index[2:9] != fields[1:8]
                or (link and (index.proposal.hex() != link[1] or link[2] != fields[0]))):
            raise ValueError("out-of-order occurrence")
        # fields[8] is canonical ASCII JSON. Project from its source instead
        # of decoding the entire checked position list for a few SQL fields.
        size = len(fields[8])
        self.progress.debit("audit_rows", size)
        _native.record_occurrence(self.db, index.key, index.decision, index.references,
                                  encode(projection(audit, 0)).decode(), size)

    def publish_group(self, records, proofs, index):
        self.index = iter(index)
        migration._write((row[0] for row in records), self.publisher, self, self.progress, None,
                         totals=self.totals, proofs=proofs)
        if next(self.index, None) is not None:
            raise ValueError("missing occurrence")

    def _seal(self, ordinal, chain, decisions, generation, appending, counters, summary, checkpoint, limits):
        # SQL ranges contain actual typed rows, including the compressed
        # dictionary and block bytes, not just pointers or declared digests.
        bounds = json.loads(limits)
        sql = _native.publication_chunk(self.db, self.limits, bounds)
        cut = encode([self.previous, self.through, ordinal, self.generation, generation,
                      appending, decisions, counters.hex(), summary.hex(), checkpoint.hex(), limits.hex()])
        self.previous = hashlib.sha256(b"migration/cut/v2" + chain + bytes(sql) + cut).hexdigest()
        self.through, self.generation, self.limits, self.counters = ordinal, generation, bounds, counters
        self.commits += 1
        return self.previous

    def commit(self, ordinal, chain):
        self.flush()
        if ordinal != self.totals.count:
            raise ValueError("out-of-order publication")
        fields = (ordinal, chain, self.totals.decisions.hexdigest(), self.publisher.generation,
                  int(self.append), bytes(_native.publication_counters(self.db)), encode(self.totals.report()),
                  bytes(self.totals.decisions.checkpoint()), encode(_native.publication_limits(self.db)))
        self.db.execute("INSERT INTO migration_cut VALUES(?,?,?,?,?,?,?,?,?,?)", (*fields, self._seal(*fields)))

    def check_boundary(self, ordinal, chain, *, restore=False):
        row = self.db.execute("SELECT * FROM migration_cut WHERE ordinal=?", (ordinal,)).fetchone()
        if row is None or row[1] != chain or row[-1] != self._seal(*row[:-1]):
            raise ValueError("changed publication cut or seal")
        if restore:
            # Only after checking the range and chain may a checkpoint
            # continue the legacy digest. The independent copy starts empty.
            report = json.loads(row[6])
            self.totals.count, self.totals.pairs = ordinal, report["compatible_prefix_pairs"]
            self.totals.reasons.clear()
            self.totals.reasons.update(report["reasons"])
            self.totals.statuses.clear()
            self.totals.statuses.update(report["classification"])
            # The skipped SQL ranges, including both sides of every link,
            # were authenticated by _seal above. The independent reader
            # never restores a prefix and checks every individual link.
            self.checked_links = self.totals.statuses["reusable"]
            self.totals.decisions = _native.MigrationDecisions(row[7])
        if (row[2] != self.totals.decisions.hexdigest() or row[6] != encode(self.totals.report())
                or row[7] != bytes(self.totals.decisions.checkpoint())):
            raise ValueError("changed publication decisions")
        self.append = bool(row[4])
        if self.progress.enabled:
            if self.verify_through is None:
                self.verify_through, = self.db.execute("SELECT max(ordinal) FROM migration_cut").fetchone()
            self.progress.update(ordinal, self.verify_through, final=ordinal == self.verify_through)

    def recover(self, records, first):
        """Check a byte-bounded group in ordinal order, independently of the writer."""
        expected, audits = [], []
        for i, (record, _, _) in enumerate(records, first):
            key, data, result, prepared = record
            fields, audit = migration._audit_fields(key, data, result, None)
            small = encode(projection(audit, 0)).decode()
            audits.append(fields)
            selected = None
            if prepared is not None:
                batch, proposal = prepared
                try:
                    revision, rules, fuel, inputs = store._validate(record, self, detached=True)
                    receipt, = inputs
                except ValueError as exc:
                    raise ValueError(f"invalid active publication at occurrence {i}") from exc
                offer = (proposal, batch["evaluation"], encode(batch["proposals"][0]).decode(),
                         encode(_selection(data["history"], 0, data["binding"])).decode())
                binding = (encode(batch["binding"]).decode(), batch["policy"], encode(rules).decode(),
                           revision, fuel)
                selected = offer, binding, receipt
            expected.append((key, (*fields[4:8], small, len(fields[8])), selected))
        verdicts, checked = _native.recover_publication(self.db, first, expected)
        self.receipts += checked
        for fields, verdict in zip(audits, verdicts, strict=True):
            if (verdict is not None) != (fields[4] == "reusable"):
                raise ValueError("changed committed attestation")
            self.checked_links += int(verdict is not None)
            self.totals.add((*fields[:-1], verdict))

    def validate_cut(self, ordinal):
        if (not self.db.compact_publication() or self.through != ordinal or self.generation != self.publisher.generation
                or self.db.execute("SELECT count(*) FROM migration_cut").fetchone() != (self.commits,)
                or self.counters != bytes(_native.publication_counters(self.db))):
            raise ValueError("changed publication cut")
        _native.check_publication_limits(self.db, self.limits)
        # _verify checks audit_events cardinality. recover_publication
        # checks the actual owner, selected evaluation and exact recipient
        # of every reusable event. No live offers or review overlays may
        # exist yet, so each imported proposal also supplies one selection.
        offers = self.totals.statuses["reusable"]
        if self.activation:
            offers, = self.db.execute("""SELECT count(*) FROM audit_events
                                        WHERE owner IS NOT NULL AND owner=ordinal""").fetchone()
        if (self.checked_links != self.totals.statuses["reusable"]
                or self.db.execute("SELECT count(*) FROM proposal_keys").fetchone() != (offers,)
                or self.db.execute("SELECT 1 FROM proposal_keys WHERE owner IS NULL LIMIT 1").fetchone()
                or self.db.execute("SELECT 1 FROM review_selections LIMIT 1").fetchone()):
            raise ValueError("unexpected committed publication rows")
        if self.independent:
            if (self.receipts,) != self.db.execute("SELECT count(*) FROM recipient_verdicts").fetchone():
                raise ValueError("changed recipient suppliers")
            if migration._has(self.db, "verdict_supplements"):
                for verdict, in self.db.execute("SELECT DISTINCT verdict FROM verdict_supplements ORDER BY verdict"):
                    self.publisher.verified_receipt(verdict)
            self.publisher.verify()
        else:
            self.db.verified_membership()


def _initialize(db, pins, layout):
    # Publish the empty cut with its owner. Even a crash before the very
    # first event now has an authenticated schema, counters and repair queue.
    db.execute("PRAGMA synchronous=FULL")
    with compact.publication_transaction(db):
        _native.create_evidence_store(db)
        compact.enable_active(db)
        _native.install_occurrences(db)
        db.execute("""CREATE TABLE migration_cut(
            ordinal INTEGER PRIMARY KEY, chain BLOB NOT NULL, decisions TEXT NOT NULL, generation INTEGER NOT NULL,
            appending INTEGER NOT NULL CHECK(appending IN (0,1)), counters BLOB NOT NULL, summary BLOB NOT NULL,
            checkpoint BLOB NOT NULL, bounds BLOB NOT NULL, seal TEXT NOT NULL) STRICT""")
        db.execute("INSERT INTO evidence_session VALUES(1,?,?,?,0)", (store.DOMAIN, pins, layout))
    return dict(initial=bytes(_native.publication_counters(db)).hex(),
                inherited=bytes(_native.publication_static(db)).hex())


def _owned(root, pins=None):
    files = Files(root, pins)
    for path in root.iterdir():
        if not re.fullmatch(r"owner|ready|\.ready\.tmp|retire|work\.sqlite(?:-journal)?|"
                            r"events-[0-9]{16}\.parquet|\.segment\.tmp", path.name):
            raise ValueError("unexpected private stage contents")
        files.require(path, "ready" if path.name == ".ready.tmp" else None)
    return files


def build(source, target, stage, context, settings, progress, workers, resume, fault, stack):
    root = stage.with_name("." + stage.name + ".preparing")
    from .migration_stage import location

    location(root, source, target.catalog, Path(context["destination"]), creating=not resume)
    pins = encode(dict(source=source.receipt, assets=source.assets, policy=target.configuration,
                       **context, **settings))
    owner = dict(domain="migration/private/v3", pins=hashlib.sha256(pins).hexdigest())
    image = root/"work.sqlite"
    if not resume:
        with tempfile.TemporaryDirectory(dir=stage.parent) as folder:
            fresh = Path(folder)
            files = Files(fresh, owner["pins"], create=True)
            target.db.backup_to(fresh/image.name)
            with (fresh/image.name).open("rb") as out:
                files.claim(out.fileno(), image.name)
            with closing(_native.Store(fresh/image.name)) as private:
                initial = _initialize(private, pins, settings["layout"])
            files.write(fresh/"owner", dict(owner, **initial))
            state.fsync_directory(fresh)
            with locked_directory(stage.parent):
                if root.exists() or root.is_symlink():
                    raise ValueError("private stage already exists")
                fresh.rename(root)
                state.fsync_directory(stage.parent)
    stack.enter_context(locked_directory(root))
    progress.scratch = root
    claims = _owned(root, owner["pins"])
    saved = json.loads((root/"owner").read_bytes())
    if (not image.is_file() or not isinstance(saved, dict) or set(saved) != {*owner, "initial", "inherited"}
            or any(saved[k] != v for k, v in owner.items())):
        raise ValueError("changed private stage pins")
    # Re-derive the empty cut on the fresh catalog, including inherited
    # quarantine and repairs. A changed owner cannot vouch for changed rows.
    # Finalization replaces this disposable target image in full.
    if resume and saved != dict(owner, **_initialize(target.db, pins, settings["layout"])):
        raise ValueError("changed private stage initial cut")
    ready = root/"ready"
    verified = ready.exists()
    if verified:
        progress.begin("checking_verified_publication")
        marker = json.loads(ready.read_bytes())
        payload = marker["payload"]
        if (marker["digest"] != hashlib.sha256(encode(payload)).hexdigest()
                or payload["owner"] != saved):
            raise ValueError("changed publication verification receipt")
        report, history = payload["report"], payload["history"]
        if (report.get("layout") != settings["layout"] or report.get("pins") != owner["pins"]
                or report.get("shard_groups") != settings["shard_groups"]
                or report.get("domain") != store.DOMAIN or report.get("events") != history.get("events")
                or report.get("classification") != history.get("classification")
                or report.get("shards") != len(report["files"])):
            raise ValueError("changed verified publication summary")
    authenticated = {}
    with closing(_native.Store(image)) as db, evidence.binding_cache(), state.verified_files():
        private_journal(db, root)
        db.execute("PRAGMA synchronous=FULL")
        if verified:
            last = db.execute("""SELECT ordinal,lower(hex(chain)),summary,seal FROM migration_cut
                                 ORDER BY ordinal DESC LIMIT 1""").fetchone()
            expected = (report["events"], report["chain"], encode(history), report["publication"])
            if not last:
                empty = migration.AuditTotals().report()
                last = 0, owner["pins"], encode(empty), hashlib.sha256(encode(saved)).hexdigest()
            if last != expected:
                raise ValueError("changed verified publication cut")
        else:
            sink = Publication(db, target, progress, saved)
            report = store._build(db, root, source, target, pins, settings["layout"], settings["rows"],
                                  settings["shard_groups"], fault, resume, progress,
                                  sink=sink, workers=workers or 1)
        names = list(store._paths(report["layout"], report["shards"]))[1:]
        if {path.name for path in root.glob("*.parquet")} != set(names):
            raise ValueError("unexpected private segment outside committed range")
        files = store._inventory(root, names, authenticated=authenticated)
        if verified and files != report["files"]:
            raise ValueError("changed verified publication files")
        report["files"] = files
        total = sum(size for size, _ in files.values())
        if not verified and total != progress.scratch_shards:
            raise ValueError("unreconciled private shard sizes")
        progress.scratch_shards = total
    verified_image_stamp = None
    if not verified:
        from .evidence_snapshots import imported_seal

        history = sink.totals.report()
        progress.begin("verify_publication", events=0, total_events=report["events"],
                       last_committed_ordinal=report["events"])
        # The writer is closed. Reopen its committed bytes independently
        # and reconstruct every receipt from source. Only the final indexed
        # image needs to be copied into target.db and checked again.
        claims.require(image)
        verified_image_stamp = stamp(image.lstat())
        with (closing(_native.Store(image, readonly=True, immutable=True)) as db, evidence.binding_cache(),
              closing(Groups(root, authenticated)) as groups):
            check = Publication(db, target, progress, saved, independent=True)
            originals = store._inputs(source, target)
            total, blocks, chain = store._verify(db, root, report["layout"], pins, report["shard_groups"],
                                                 inputs=originals, target=target, sink=check, pinned=groups)
            check.validate_cut(total)
            if (next(originals, None) is not None or check.previous != sink.previous
                    or (total, blocks, chain.hex()) != (report["events"], report["blocks"], report["chain"])):
                raise ValueError("inconsistent independent publication")
            report.update(publication=check.previous, imported=imported_seal(db))
            payload = dict(owner=saved, image=bytes(_native.maintenance_digest(db)).hex(),
                           report=report, history=history)
        if verified_image_stamp != stamp(image.lstat()):
            raise ValueError("changed verified publication image")
        temp = root/".ready.tmp"
        claims.unlink(temp, ready.name)
        claims.write(temp, dict(payload=payload, digest=hashlib.sha256(encode(payload)).hexdigest()), ready.name)
        claims.require(temp, ready.name)
        publish(temp, ready)
        state.fsync_directory(root)
        fault("verified_publication")
    if names:
        shards = target.root/"shards"
        shards.mkdir()
        progress.shard_bytes = 0
        for name in names:
            progress.check("copy_shard", report["files"][name][0])
            claims.require(root/name)
            with (root/name).open("rb") as src, (shards/name).open("xb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            progress.shard_bytes += report["files"][name][0]
        # The stage manifest authenticates the copied shards before publication.
    return history, report, root, verified_image_stamp


def freeze(root, report):
    """Record the final private identities while the writer still holds its lock."""
    inventory = report["storage"]["inventory"]
    files = _owned(root, inventory["pins"])
    retire = root/"retire"
    files.unlink(retire, retire.name)
    names = {"owner", "ready", "work.sqlite", "work.sqlite-journal", *inventory["files"]}
    publication = {k: v for k, v in inventory.items() if k != "transition"}
    if ({p.name for p in root.iterdir()} != names or (root/"work.sqlite-journal").stat().st_size
            or json.loads((root/"ready").read_bytes())["payload"]["report"] != publication):
        raise ValueError("inconsistent private stage before sealing")
    stamps = {name: files.require(root/name) for name in names}
    files.write(retire, dict(inventory=hashlib.sha256(encode(inventory)).hexdigest(), stamps=stamps))
    state.fsync_directory(root)


def discard(root, report, *, stamps=None, fault=lambda _: None):
    """Retire only exact files recorded before sealing. The caller has the writer lock."""
    try:
        _retire(root, report, stamps, fault)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        error.add_note("Keep the sealed stage and remaining scratch. Inspect the work volume and retry --prepare.")
        raise


def _retire(root, report, sealed, fault):
    from .migration_stage import _read_marker

    stage = Path(report["stage"]["path"])
    if (root != stage.with_name("." + stage.name + ".preparing") or stage.resolve() != stage
            or encode(report) != encode(_read_marker(stage, report["digest"]))):
        raise ValueError("changed sealed stage")
    inventory = report["storage"]["inventory"]
    files = _owned(root, inventory["pins"])
    remaining = {path.name for path in root.iterdir()}
    if remaining:
        retire = root/"retire"
        marker = files.require(retire)
        saved = json.loads(retire.read_bytes())
        stamps = saved["stamps"]
        if (saved["inventory"] != hashlib.sha256(encode(inventory)).hexdigest()
                or stamps.keys() != {"owner", "ready", "work.sqlite", "work.sqlite-journal", *inventory["files"]}
                or not remaining <= {*stamps, "retire"}):
            raise ValueError("changed private retirement record")
        remaining.remove("retire")
        if any(files.require(root/name) != stamps[name] for name in remaining):
            raise ValueError("changed private scratch after sealing")
        _verify_stage(stage, report, sealed)
        for name in sorted(remaining):
            files.unlink(root/name, name, stamp=stamps[name])
            fault("scratch_unlinked")
        state.fsync_directory(root)
        files.unlink(retire, retire.name, stamp=marker)
    root.rmdir()
    fault("scratch_parent_sync")
    state.fsync_directory(root.parent)


def _verify_stage(stage, report, stamps):
    """Use the caller's inspected identities, or authenticate the seal here."""
    from . import matching, migration_stage

    shards = migration_stage._shards(report)
    if stamps is None:
        files, size, _ = migration_stage._manifest(stage, sealed=True, progress=store.Progress(), shards=shards)
        if files != report["stage"]["files"] or size != report["stage"]["bytes"]:
            raise ValueError("damaged sealed stage")
    else:
        actual = {str(path.relative_to(stage)): matching._stamp(path)
                  for path in migration_stage._files(stage, sealed=True, shards=shards)}
        if actual != stamps or actual.keys() != report["stage"]["files"].keys():
            raise ValueError("changed stage after inspection")


def _allocation(root):
    try:
        if root.resolve() != root or not root.is_dir():
            return None if root.exists() or root.is_symlink() else 0
        paths = list(root.iterdir())
        if any(not p.is_file() or p.is_symlink() for p in paths):
            return None
        # Count one allocation per inode, even for unexpected aliases.
        seen = {}
        for path in (root, *paths):
            info = path.lstat()
            seen[info.st_dev, info.st_ino] = info.st_blocks*512
        return sum(seen.values())
    except OSError:
        return None


def cleanup(stage, report, *, stamps=None, fault=lambda _: None):
    """Retry after inspecting the complete sealed stage. Never alter its receipt."""
    root = stage.with_name("." + stage.name + ".preparing")
    try:
        if not root.exists() and not root.is_symlink():
            # Also settle an interrupted fsync after the final rmdir.
            state.fsync_directory(root.parent)
            return dict(state="absent", bytes=0, detail="no private scratch remains")
        if stage.resolve() != stage or root.resolve() != root or not root.is_dir():
            raise ValueError("indirect private scratch")
        with locked_directory(stage, shared=True), locked_directory(root):
            discard(root, report, stamps=stamps, fault=fault)
        return dict(state="retired", bytes=0, detail="removed verified private scratch")
    except (ValueError, TypeError, KeyError, OSError, RecursionError) as error:
        import errno
        reason = ("free space on the work volume" if isinstance(error, OSError) and
                  error.errno in (errno.ENOSPC, errno.EDQUOT) else "inspect private scratch and the sealed stage")
        return dict(state="deferred", bytes=_allocation(root),
                    detail=f"preserve both copies, {reason}, then retry prepare with the same sealed stage")
