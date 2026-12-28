"""Import a stopped discovery publication without running a search or a check."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import ExitStack, closing, contextmanager, nullcontext
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain
from pathlib import Path

import torch

from . import (
    _native, archive_reader, attribution, checkpoint_pages, compact, evidence, format6, learning,
    matching, migration_capacity, migration_stage, novelty, publication, qualification, rewrite_failures, state,
)
from .evaluation import CurrentArchive
from .migration_checks import ordered
from .migration_io import AuditWriter, Progress, locked_directory, write_marker
from .tested import encode
from .timing import CoordinatorTiming


@dataclass
class Source:
    root: Path
    db: sqlite3.Connection | _native.Store
    receipt: dict
    bundle: dict
    summary: dict
    assets: dict
    history: sqlite3.Connection | _native.Store | None = None
    publisher: publication.Publisher | None = None
    visible: object | None = None
    previous: object | None = None
    previous_root: Path | None = None
    evidence: object | None = None
    reporting: dict | None = None
    converted: dict | None = None
    loop_probes: dict | None = None
    stamps: dict | None = None
    configuration: dict | None = None
    lock: object | None = None
    restored_head: dict | None = None
    template_proof: tuple | None = None
    template_census: tuple | None = None

    @property
    def staged_source(self):
        return not self.publisher or self.evidence is not None or bool(self.receipt.get("initial_current"))


def _asset(source, relative, progress=None):
    path = source.root / relative
    if (path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1
            or not path.is_relative_to(source.root)):
        raise ValueError(f"redirected source asset {relative}")
    stamp = matching._stamp(path)
    if progress and progress.enabled:
        total = path.stat().st_size
        progress.begin("authenticate_archive", total_bytes=total)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(1 << 20):
                digest.update(chunk)
                progress.update(stream.tell(), total, unit="bytes")
            progress.update(stream.tell(), total, unit="bytes", final=True)
        source.assets[str(relative)] = digest.hexdigest()
        progress.begin("validate_membership")
    else:
        source.assets[str(relative)] = state.RecoveryPoints.digest(path)
    if stamp != matching._stamp(path):
        raise ValueError("stopped source changed while hashing")
    if source.stamps is None:
        source.stamps = {}
    # A reused file identity must still refer to its original content pin.
    source.stamps[str(relative)] = (stamp, source.assets[str(relative)])
    return path


def _format6(root, stack, progress=None, *, approved=None):
    db = stack.enter_context(closing(archive_reader.immutable_image(root / "archive.sqlite")))
    receipt, summary, filename = format6.publication(db)
    generation = receipt["generation"]
    count, maximum = db.execute("SELECT count(*),max(id) FROM generations").fetchone()
    if count != maximum or count != generation or filename != f"generation-{generation:08d}.pt":
        raise ValueError("incomplete format-6 save, restore it with its producing revision first")
    if progress and progress.guard:
        progress.guard.protect(python_temp=(root / filename).stat().st_size)
        progress.guard.check("source_load", {"python_temp": (root / filename).stat().st_size})
    bundle = format6.load_checkpoint(root / filename, receipt["checkpoint_digest"])
    source = Source(root, db, dict(receipt, archive_format=6, epoch=0), bundle, summary, {})
    _asset(source, "archive.sqlite", progress)
    _asset(source, "writer.lock")
    _asset(source, filename)
    membership, = db.execute("SELECT membership FROM generations WHERE id=?", (generation,)).fetchone()
    if (bundle.get("format") != format6.FORMAT or bundle.get("archive_format") != 6
            or bundle.get("generation") != generation or bundle.get("revision") != receipt["catalog_revision"]
            or bundle.get("withdrawal") or bundle.get("rebuild_inventory") or summary.get("rebuild_inventory")
            or summary["qualification_policy"] != format6.POLICY
            or sum(bundle["best_visible"].values()) != summary["visible_terms_matched"]
            or any(bundle.get(key) != summary.get(key) for key in ("clean_source", "rebuild_source"))):
        raise ValueError("incompatible format-6 checkpoint or summary")
    # Apply never takes logical assertions from an arbitrary checkpoint.
    # The operator-approved digest binds the old bytes, the build, and the
    # results of the full native checks. A different byte voids this proof.
    if approved is not None:
        if (approved["source"]["archive_format"] != 6
                or approved["rollback"]["state"] != str(root)
                or approved["source"]["generation"] != generation
                or any(approved["rollback"]["assets"].get(k) != v for k, v in source.assets.items())):
            raise ValueError("stale approved source or checkpoint digest")
        if progress:
            progress.begin("authenticated_approved_cut")
    else:
        format6.validate_members(db, generation)
        manifest = db.execute("SELECT digest FROM qualification_manifests WHERE generation=?", (generation,)).fetchone()
        if membership != bundle["membership_digest"] or manifest != (bundle["qualification_membership"],):
            raise ValueError("incompatible saved discovery or qualification membership")
        if not summary.get("training_seal"):
            raise ValueError("missing format-6 training seal")
        if progress:
            progress.begin("validate_training")
        # Hand over the immutable archive while retaining the stopped writer lock.
        db.close()
        archive_reader.standalone(root/"archive.sqlite")
        rows, order = _native.legacy_seals(root/"archive.sqlite", generation, manifests=True)
        if order != bundle.get("admission_order"):
            raise ValueError("changed qualification admission order")
        seal = hashlib.sha256(f'{format6.TRAINING_VERSION}/{receipt["checkpoint_digest"]}/{rows}'.encode())
        if seal.hexdigest() != summary["training_seal"]:
            raise ValueError("changed training seal")
        source.db = db = stack.enter_context(closing(archive_reader.immutable_image(root/"archive.sqlite")))
        fields = format6.validate_counters(db, summary, bundle.get("training_snapshot"))
        if fields is not None:
            source.receipt["verified_fields"] = fields
    if approved is not None and "verified_fields" in approved["source"]:
        source.receipt["verified_fields"] = approved["source"]["verified_fields"]
    _scoring_assets(source, progress)
    lineage = Path("history/lineage.sqlite")
    source.stamps[str(lineage)] = None
    if (root / lineage).exists():
        source.history = stack.enter_context(closing(archive_reader.immutable_image(_asset(source, lineage))))
    if progress:
        progress.begin("validate_loop_winners")
    source.loop_probes = format6.loop_inventory(db, bundle)
    return source


def _scoring_assets(source, progress):
    """Keep a compact model per generation, or its authenticated bundle when export failed."""
    db, root, head = source.db, source.root, source.receipt["generation"]
    scoring = {}
    previous = -1
    for n in range(1, head+1):
        # A bounded rehearsal cut has only one learner. Empty earlier slots
        # represent movement of the admission clock, not published checkpoints.
        if (source.summary.get("source_revision") == "diagnostic"
                and db.execute("SELECT bundle,digest,summary,counts FROM generations WHERE id=?", (n,)).fetchone()
                == (None, None, None, None)):
            scoring[str(n)] = None
            continue
        receipt, status, filename = format6.publication(db, n)
        if (filename != f"generation-{n:08d}.pt" or receipt["run_id"] != source.receipt["run_id"]
                or receipt["model_version"] < previous or status["qualification_policy"] != format6.POLICY):
            raise ValueError(f"inconsistent format-6 publication {n}")
        previous = receipt["model_version"]
        model = f"model-{n:08d}.pt"
        source.stamps.setdefault(model, None)
        if (root/model).exists() or (root/model).is_symlink():
            archived = torch.load(_asset(source, model), weights_only=True, map_location="cpu")
            state.check_model_receipt(archived, receipt, status.get("compact_weights_sha256"))
            scoring[str(n)] = model
        elif n == head:
            scoring[str(n)] = filename
        elif (root/filename).exists() or (root/filename).is_symlink():
            _asset(source, filename)
            if source.assets[filename] != receipt["checkpoint_digest"]:
                raise ValueError(f"older scoring bundle digest mismatch at generation {n}")
            scoring[str(n)] = filename
        else:
            scoring[str(n)] = None
            source.stamps.setdefault(filename, None)
        if progress:
            progress.update(n, head, unit="generations")
    source.receipt["scoring"] = scoring


def _current(root, stack, progress=None):
    points = state.RecoveryPoints(root)
    # An activation cannot use an older fallback. Authenticate the head
    # marker and budget any range expansion before opening even a reader.
    markers = points._records()
    if not markers:
        raise ValueError("no valid recovery point")
    stack.enter_context(checkpoint_pages.pin(points.root))
    head = points._marker(markers[0])
    if (points._watermark() or 0) > head["generation"]:
        raise ValueError("advanced recovery watermark has no matching latest generation")
    if progress and progress.guard:
        image = points.work_path(head)
        plain = "ranges" not in head and image.is_file()
        size = checkpoint_pages.image_size(image, header=head.get("ranges"))
        # SQLite owns the temporary restore database. Compressed ranges
        # also materialize a Python temporary image for the duration of restore.
        progress.guard.protect(temp=size, python_temp=0 if plain else size)
        progress.guard.check("current_restore", dict(temp=2*size, python_temp=0 if plain else size))
    db = stack.enter_context(closing(_native.Store("")))
    config = head["inputs"]["configuration"]
    try:
        recovered, saved, rejected = points.restore(db, config, generation=head["generation"])
    except state.NoValidRecoveryPoint as error:
        # Never try an older publication during activation. Its recovery size
        # and inputs have not passed this head's preflight.
        raise ValueError(f"recover the damaged current save before activating a new epoch ({error})") from error
    row = head
    if rejected or recovered != row:
        raise ValueError("recover the damaged current save before activating a new epoch")
    epoch, = db.execute("SELECT epoch FROM discovery_epoch").fetchone()
    publisher = publication.Publisher(db, config["snapshot"], epoch=epoch)
    # restore() verifies the closed image and roots before copying it into
    # this private connection. Reuse that proof only for this stopped read.
    summary = saved["summary"]
    receipt = dict(generation=row["generation"], checkpoint_digest=row["learner"], epoch=epoch,
                   archive_format="current", snapshot=config["snapshot"],
                   **{k: summary.get(k) for k in ("catalog_revision", "run_id", "model_version", "source_revision")})
    source = Source(root, db, receipt, saved["bundle"], summary, {}, publisher=publisher, evidence=points.evidence, configuration=config)
    source.restored_head = row
    source.template_proof = points._template_proof
    # A fresh current run has no imported history. Never treat a damaged
    # installation or an expanded comparison copy as such an origin.
    if (points.evidence is None and epoch == 1 and not _has(db, "historical_audits")
            and not any(os.path.lexists(root/name) for name in ("migration.json", "installation.json", "history"))):
        receipt["initial_current"] = True
    if points.evidence is not None:
        stack.enter_context(points.evidence)
        for path, *_ in points.evidence.groups.files.values():
            _asset(source, path.relative_to(root))
    directory = root / "prompts"
    if (directory / "projection.json").exists():
        manifest = matching.read_projection(directory, expected=config["snapshot"])
        ranges = config["visible"]
        if ranges["projection"] != manifest["visible"]:
            raise ValueError("wrong predecessor projection")
        if (directory / ranges["digest"]).is_file():
            path = stack.enter_context(matching.open_ranges(directory, ranges))
            source.visible = _native.CatalogIndex(path, ranges["digest"])
    for name in (points.learner_path(row).name, points._records()[0].name):
        _asset(source, Path("recovery") / name)
    for path in points.work_paths(row):
        _asset(source, path.relative_to(root))
    source.stamps["requests.sqlite"] = None
    if (root / "requests.sqlite").exists():
        with closing(archive_reader.immutable_image(_asset(source, "requests.sqlite"))) as inbox:
            # The command inbox is durable independently of the publisher.
            # Compare against the *saved* job states, never a live report.
            jobs = dict(db.execute("SELECT id,state FROM review_jobs")) if _has(db, "review_jobs") else {}
            automatic = inbox.execute("SELECT requested FROM requests WHERE id=?",
                                      ("follow-" + config["snapshot"],)).fetchone()
            if automatic == ("canceled",) and "maintenance" in summary:
                summary["maintenance"] = dict(summary["maintenance"], mode="off")
            waiting = 0
            for job, mode in inbox.execute("SELECT id,requested FROM requests WHERE requested!='canceled'"):
                if jobs.get(job) == "complete" or job == "original-rechecks":
                    continue
                if (job == "follow-" + config["snapshot"] and mode == "running"
                        and summary.get("maintenance", {}).get("mode") == "follow"):
                    # The saved operator setting subscribes to the activated epoch.
                    continue
                waiting += 1
            receipt["outstanding_requests"] = waiting
    return source


def _installed_assets(source, *, verify):
    """Acquire portable dependencies from a single pinned reader graph."""
    from .recovery_inventory import Purpose, walk
    points = state.RecoveryPoints(source.root)
    cut = walk(points, Purpose.INSTALL if verify else Purpose.COST, epoch=source.receipt["epoch"],
               restored_head=source.restored_head)
    if source.receipt.get("initial_current"):
        source.stamps["migration.json"] = None
    elif cut.approval is None and "migration.json" not in {p.name for p in cut.paths}:
        raise ValueError("missing predecessor migration receipt")
    for path in sorted(cut.paths):
        relative = path.relative_to(source.root)
        if str(relative) not in source.assets:
            _asset(source, relative)
        if path in cut.expected and source.assets[str(relative)] != cut.expected[path]:
            raise ValueError("changed retained predecessor asset")


@contextmanager
def _read(root, progress=None, *, template_count=None, approved=None):
    current = (root / "recovery").is_dir()
    if current and (root / "archive.sqlite").exists():
        raise ValueError("mixed archive formats in stopped source")
    with archive_reader.stopped(root, current=current) as lock, ExitStack() as stack:
        if current:
            # Mailbox writers take the compatible shared directory lock even
            # when this stopped epoch does not yet have a requests database.
            stack.enter_context(locked_directory(root))
            stack.enter_context(state.verified_files())
        source = _current(root, stack, progress) if current else _format6(root, stack, progress, approved=approved)
        source.lock = lock
        _unchanged(source)
        if progress:
            progress.begin("validate_references")
        # A direct apply authenticates the very bytes checked by the sealed
        # preview. Installed epochs have their own evolving recovery graph.
        if (approved is None or current) and source.db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("broken archived reference")
        saved = source.bundle["learner"]
        digest = learning.compact_weights_digest(saved)
        if (saved["version"] != source.summary["model_version"]
                or source.summary.get("compact_weights_sha256", digest) != digest):
            raise ValueError("incompatible model receipt")
        source.receipt["compact_weights_sha256"] = digest
        with torch.random.fork_rng(devices=[]):
            learning.Learner(torch.device("cpu")).restore(saved, trained=bool(source.summary["model_version"]
                                                                             and source.summary["sequences_solved"]))
        saved = source.bundle["random_proposals"]
        observer = novelty.Novelty.restore(saved, source.summary.get("random_proposals"))
        if observer.variety is None:
            if progress:
                progress.begin("validate_templates")
            seed = _native.TemplateVariety(observer.period) if template_count else None
            generation = source.receipt["generation"]
            census = None
            if source.publisher:
                if seed is not None or novelty.verified_membership(
                    source.template_proof, source.db, generation, observer.saved_membership
                ) is None:
                    _, census = novelty.verify_migration_templates(saved, source.db, generation, seed=seed)
                source.template_proof = None
            elif approved is None or seed is not None:
                # Hand over the pinned image without opening two SQLite
                # implementations on the same file or repeating its hash.
                path = root/"archive.sqlite"
                source.db.close()
                archive_reader.standalone(path)
                _unchanged(source)
                with closing(_native.Store(path, readonly=True, immutable=True)) as db:
                    _, census = novelty.verify_migration_templates(saved, db, generation, seed=seed)
                _unchanged(source)
                source.db = stack.enter_context(closing(archive_reader.immutable_image(path)))
            if census is not None:
                source.template_census = (source.db, generation, novelty.template_cut(source.db), census)
            if seed is not None:
                observer.variety = seed
                source.converted = observer.snapshot()
                if (source.converted["counts"] != saved["counts"]
                        or source.converted["history"] != saved["history"]):
                    raise ValueError("template conversion changed the retained draw sample")
        if observer.variety is not None:
            source.reporting = dict(
                version=1, requested=template_count, source=saved.get("template_method", "exact"),
                target=novelty.ESTIMATOR, period=observer.period,
                baseline_count=saved.get("template_count"), baseline_digest=saved.get("template_digest"),
                source_state=novelty.reporting_digest(saved),
                target_state=novelty.reporting_digest(source.converted or saved),
                validation=novelty.estimate_metadata(observer.period)["validation"],
                limit="No membership lookup for subsequent draws. Roll back with the original save and build.")

        _unchanged(source)
        yield source


def _legacy_events(source, *, pages=None, batch_size=128):
    for event, _ in _legacy_records(source, pages, batch_size):
        yield event


def _legacy_records(source, pages, batch_size, *, members=0):
    generation, revision = source.receipt["generation"], source.receipt["catalog_revision"]
    reader = format6.DirectReader(source.db, revision)
    # Identical fitted programs recur across recipients. Only a successful
    # reconstruction of these exact inputs can be reused within this pass.
    validate = lru_cache(maxsize=128)(_native.validate_frozen)
    if pages is None:
        rows = source.db.execute(format6.DIRECT_EVENTS, (generation, revision, generation))
    while True:
        if pages is None:
            batch, objects = rows.fetchmany(batch_size), None
        else:
            batch, objects = pages.advance(batch_size, 16 << 20)
        if not batch:
            break
        reader.prefetch(batch, resolved=objects)
        for row in batch:
            identity, gen, entry, representative, _, rule, _, wasm_id = row[:8]
            structure, payload = reader.read(row)
            members += representative
            wasm, assignment = reader.raw[wasm_id], payload["assignment"]
            # The exported JSON array needs at least a digit and a
            # delimiter per byte, even if the whole module is zero.
            if len(wasm) > _native.EVIDENCE_BYTES // 2:
                raise ValueError("archived executable exceeds evidence budget")
            rules, guest, guest_id = reader.assets(rule)
            literals = payload["literals"]
            if (type(assignment) is not list or type(literals) is not list
                    or not all(type(x) is str for x in chain(assignment, literals))):
                raise ValueError("invalid archived assignment or literals")
            # Oversized programs still validate, without pinning their bytes
            # for the lifetime of the source cursor.
            if len(wasm) + len(structure) + sum(map(len, chain(assignment, literals))) <= 64 << 10:
                validate(structure, tuple(assignment), wasm, tuple(literals))
            else:
                _native.validate_frozen(structure, assignment, wasm, literals)
            if json.loads(_native.tokens(structure)) != payload["target"]:
                raise ValueError("incompatible archived target")
            binding = dict(structure=structure, assignment=assignment, executable=dict(
                wasm=list(wasm), rules=rules, literals=payload["literals"]))
            try:
                history = format6.expand(payload.get("rewrite"), source.history)
            except format6.HistoryUnavailable:
                history = None
            data = dict(binding=binding, history=history, prompt=payload["prompt"],
                        qualification=payload["qualification"], rule=rule,
                        attempt=payload.get("attempt"), origin=payload.get("origin"),
                        guest_sha256=guest_id)
            if "model_version" in payload:
                data["model_version"] = payload["model_version"]
            yield ((identity, gen, entry, representative), data, guest, False), row[4]
    if pages is not None and pages.finish()[1] != members:
        raise ValueError("inconsistent native representative count")
    if (members != source.summary["verified_structures"]
            or (members,) != source.db.execute("SELECT count(*) FROM discovery_members").fetchone()):
        raise ValueError("unreconciled archived representatives")


def _has(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() is not None


# Store the immutable fitted original once, on the proposal's first audit.
# Verification, qualification and revocation always belong to the recipient.
_ORIGINAL = ("attempt", "binding", "history", "origin", "model_version", "rule",
             "guest_sha256", "decision", "comparisons")


def audit_data(db, raw, *, reader=None, identity=None, occurrence=None):
    data = json.loads(raw)
    if "evidence_ordinal" in data:
        if reader is None:
            raise ValueError("missing installed evidence reader")
        ordinal = data["evidence_ordinal"]
        if occurrence is not None:
            position, record = occurrence
        else:
            position, record = ordinal, reader.audit(ordinal)
        if position != ordinal or record is None or record[0][0] != identity:
            raise ValueError("wrong installed audit identity")
        _, original, result = record[:3]
        from .migration_evidence import projection

        restored = dict(original, checkpoint=result.get("checkpoint"), coverage=result["coverage"])
        owner = restored.get("comparison_owner", identity)
        indexed = restored if identity == owner else dict(restored, history=None, original_ref=owner)
        if data != projection(indexed, ordinal):
            raise ValueError("changed installed audit projection")
        if identity != owner and occurrence is None:
            # Point review needs the owner's comparisons. An ordered activation
            # already emits them with the owner, once per origin.
            saved = db.execute("SELECT ordinal FROM evidence_occurrences WHERE identity=unhex(?)",
                               (owner,)).fetchone()
            if not saved:
                raise ValueError("missing historical original")
            original = reader.audit(saved[0])
            if original[0][0] != owner or original[1].get("comparison_owner") != owner:
                raise ValueError("invalid historical original")
            restored.update({key: original[1][key] for key in _ORIGINAL if key in original[1]})
        return restored
    if owner := data.pop("original_ref", None):
        row = db.execute("SELECT data FROM historical_audits WHERE id=?", (owner,)).fetchone()
        if not row:
            raise ValueError("missing historical original")
        original = json.loads(row[0])
        if original.get("comparison_owner") != owner or original.get("original_ref"):
            raise ValueError("invalid historical original")
        data.update({key: original[key] for key in _ORIGINAL if key in original})
    return data


_READ_PAGE = 128


def _source_pages(db, query, args=()):
    """Page a frozen rowid table. The native cursor spools a full result at execute()."""
    lower = -(1 << 63)
    while lower < 1 << 63:
        rows = db.execute(query, (*args, lower, _READ_PAGE)).fetchall()
        if not rows:
            return
        yield [row[1:] for row in rows]
        if len(rows) < _READ_PAGE:
            return
        lower = rows[-1][0] + 1


def _source_rows(db, query, args=()):
    for page in _source_pages(db, query, args):
        yield from page


def _active_events(source):
    """Retain each predecessor event, including all origins of the same proof."""
    db = source.db
    guest = bytes(_native.guest_bytes())
    guest_id = hashlib.sha256(guest).hexdigest()

    def historical_check(verdict, record):
        # Optional predictions belong to a separate receipt. The immutable
        # verdict must retain its original bytes and evidence identity.
        check = dict(record["check"])
        prediction = qualification.read_extension(db, verdict)
        if prediction is not None:
            check["possible_extension"] = prediction
        return check

    previous = _has(db, "historical_audits")
    if previous:
        last = None
        reader = getattr(source, "evidence", None)
        records = enumerate(reader.envelopes(), 1) if reader is not None else None
        for row in _source_rows(db, """SELECT rowid,id,generation,entry,representative,data,verdict
                FROM historical_audits WHERE rowid>=? ORDER BY rowid LIMIT ?"""):
            occurrence = None
            if records is not None:
                position, envelope = next(records, (None, None))
                if envelope is None:
                    raise ValueError("missing installed occurrence")
                audit, original_guest, _ = envelope
                occurrence = position, audit
            data = audit_data(db, row[4], reader=reader, identity=row[0], occurrence=occurrence)
            prior = row[5]
            if prior:
                if prior != last:
                    record, _ = source.publisher.verified_receipt(prior)
                    revoked = not db.execute("SELECT 1 FROM current_support WHERE verdict=?", (prior,)).fetchone()
                    check = historical_check(prior, record)
                    last = prior
                if record["entry"] != row[2] or record["binding"] != data["binding"]:
                    raise ValueError("incompatible historical attestation")
                data.update(qualification=check, prompt=record["prompt"],
                            revoked=revoked or data.get("revoked", False))
            if records is None:
                original_guest = guest if data["guest_sha256"] == guest_id else b""
            yield row[:4], data, original_guest, data.get("revoked", False)
        if records is not None and next(records, None) is not None:
            raise ValueError("missing historical audit")
    _, offers, _ = db.publication_tables()
    live = publication.live_origins(db)
    dependencies = _has(db, "selection_history")
    decisions = _has(db, "rewrite_decisions")
    paired = _has(db, "comparison_links")
    for identity, offered, representative, withdrawal in _source_rows(db, f"""
            SELECT v.rowid,v.id,(SELECT min(generation) FROM membership_events
                                 WHERE verdict=v.id AND kind!='withdrawal'),
                   EXISTS(SELECT 1 FROM current_examples c WHERE c.verdict=v.id),
                   (SELECT min(m.generation) FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
            FROM recipient_verdicts v WHERE v.rowid>=? AND EXISTS (
                SELECT 1 FROM {live} l WHERE l.evaluation=v.evaluation)
            ORDER BY v.rowid LIMIT ?"""):
        record, _ = source.publisher.verified_receipt(identity)
        check = historical_check(identity, record)
        # An evaluation can have many recipients. Preserve full paired
        # decisions once per proposal and link the other recipient audits.
        first, = db.execute("SELECT id FROM recipient_verdicts WHERE evaluation=? ORDER BY rowid LIMIT 1",
                            (record["evaluation"],)).fetchone()
        revoked = withdrawal is not None
        # Page identifiers only. Expanding all offers or comparisons for a
        # shared evaluation can exceed the size of the whole working set.
        for proposal_id, generation in _source_rows(db, f"""SELECT l.rowid,l.id,a.generation FROM {live} l
                CROSS JOIN origin_summary a ON a.proposal=l.id WHERE l.evaluation=? AND l.rowid>=?
                ORDER BY l.rowid LIMIT ?""", (record["evaluation"],)):
            raw, = db.execute(f"SELECT data FROM {offers} WHERE id=+?", (proposal_id,)).fetchone()
            proposal = json.loads(raw)
            comparisons = (list(source.publisher.owner_comparisons(proposal_id))
                           if paired and identity == first else [])
            key = evidence.receipt_key("audit-proposal/v1", identity.encode(), proposal["id"].encode())
            owner = evidence.receipt_key("audit-proposal/v1", first.encode(), proposal["id"].encode())
            history = proposal["rewrite"]
            if dependencies:
                saved = db.execute("SELECT history FROM selection_history WHERE proposal=?",
                                   (proposal["id"],)).fetchone()
                if saved:
                    from .retained import selection_history

                    history = selection_history(saved[0], proposal["id"], getattr(source, "evidence", None))
            data = dict(binding=record["binding"], prompt=record["prompt"], history=history,
                        origin=proposal["origin"], model_version=proposal["model_version"],
                        qualification=check, rule=record["rules"],
                        guest_sha256=proposal["rewrite"]["guest_sha256"], attempt=proposal,
                        predecessor=identity, comparison_owner=owner,
                        comparisons=comparisons, revoked=revoked,
                        chronology=dict(derived=True, proposal=generation, recipient_membership=offered,
                                        withdrawal=withdrawal, decision=None, recipient=identity,
                                        offer=proposal_id, cursor=proposal["cursor"]))
            if decisions:
                choice = db.execute("SELECT disposition,scopes FROM rewrite_decisions WHERE proposal=?",
                                    (proposal["id"],)).fetchone()
                if choice:
                    data["decision"] = dict(disposition=choice[0], scopes=json.loads(choice[1]))
            # Zero is only the non-null storage sentinel for an unknown date.
            # Origin generation and membership are independent clocks.
            yield (key, generation or 0, record["entry"], representative), data, guest, revoked


def provenance(data, index, recipient, fallback=0):
    attempt = data.get("attempt") or {}
    if not isinstance(attempt, dict):
        attempt = {}
    origin = data.get("origin") or attempt.get("origin") or attribution.historical()
    version = data.get("model_version", attempt.get("model_version"))
    if version is None:
        # Admission needs a numeric ceiling. The origin preserves the fact
        # that the proposing model was not recorded in the signed archive.
        origin = dict(origin, model_version_unknown=True)
        version = fallback
    elif type(version) is not int or version < 0:
        raise ValueError("invalid archived proposal version")
    attempted = _native.attempted_entry(origin, attempt, recipient)
    if attempted != recipient:
        try:
            available = index.prompt(attempted)
        except (ValueError, KeyError):
            available = None
        if not available:
            # The recipient's projection still permits qualification. Retain
            # the missing comparison dependency so a rewrite cannot pass.
            return dict(origin, attempted_entry=attempted), version, recipient
    return origin, version, attempted


def create_history(db, *, defer=False, indexed=False):
    # An embedded evidence ordinal also stabilizes the review cursor across VACUUM.
    ordinal = ", ordinal INTEGER PRIMARY KEY, logical_bytes INTEGER NOT NULL" if indexed else ""
    db.execute(f"""CREATE TABLE historical_audits(
        id TEXT {"NOT NULL UNIQUE" if indexed else "PRIMARY KEY"}, generation INTEGER, entry TEXT, representative INTEGER,
        status TEXT, reason TEXT, prefix INTEGER, matched INTEGER, data TEXT, verdict TEXT{ordinal})""")
    db.execute("""CREATE TABLE attested_links(
        verdict TEXT REFERENCES recipient_verdicts, proposal TEXT REFERENCES fitted_proposals,
        audit TEXT UNIQUE REFERENCES historical_audits(id), PRIMARY KEY(verdict,proposal)) WITHOUT ROWID""")
    if not defer:
        _history_indexes(db)


def _history_indexes(db):
    db.execute("CREATE INDEX historical_reps ON historical_audits(entry) WHERE representative")
    db.execute("CREATE INDEX audit_verdict ON historical_audits(verdict)")
    db.execute("CREATE INDEX audit_queue ON historical_audits(status,entry)")


def _task(event, target, current_guest):
    key, data, guest, revoked = event
    data["revoked"] = bool(revoked or rewrite_failures.blocked(target.db, data.get("history")))
    return key, data, None if guest == current_guest else guest


def _tasks(source, target):
    guest_bytes = bytes(_native.guest_bytes())
    events = _active_events if source.publisher else _legacy_events
    for event in events(source):
        yield _task(event, target, guest_bytes)


def _rebuild(source, target, reader, *, workers=None, progress=None):
    progress = progress or Progress()
    total = None
    if not source.publisher:
        total, = source.db.execute("SELECT count(*) FROM clean_events WHERE generation<=?",
                                   (source.receipt["generation"],)).fetchone()
    # Skip process startup on tiny fixtures. Epoch reactivation may read
    # superseded lineage, so keep that separate path in the coordinator.
    workers = 1 if source.publisher else workers or (2 if total >= 4096 else 1)
    progress.begin("rebuild", total_events=total, workers=workers)
    db = target.db
    with compact.publication_transaction(db), evidence.binding_cache():
        create_history(db, defer=True)
        writer = AuditWriter(db, append=not source.publisher, progress=progress)
        records = ordered(_tasks(source, target), source, target, reader, workers, progress)
        with closing(records):
            history = _write(records, target.publisher, writer, progress, total)
        writer.flush()
        if total is not None and total != history["events"]:
            raise ValueError("unreconciled format-6 event count")
        _index_history(db, progress)
        return history


def _index_history(db, progress):
    from .review import index_history

    for_sort = migration_capacity.image_size(db)
    if progress.guard:
        progress.guard.protect(**{progress.role: for_sort}, temp=for_sort)
    progress.check("audit_indexes", 2*for_sort, sort=2*for_sort, indivisible=for_sort)
    progress.begin("audit_indexes")
    if not _has(db, "proposal_keys"):
        _history_indexes(db)
    for_sort = migration_capacity.image_size(db)
    progress.check("audit_order", 2*for_sort, sort=2*for_sort, indivisible=for_sort)
    progress.begin("audit_order")
    index_history(db)


class AuditTotals:
    def __init__(self):
        self.reasons, self.statuses = Counter(), Counter()
        self.decisions = hashlib.sha256()
        self.pairs = self.count = 0

    def add(self, fields):
        self.decisions.update(encode(fields))
        self.statuses[fields[4]] += 1
        self.reasons[fields[5]] += 1
        self.pairs += fields[6]
        self.count += 1

    def report(self):
        reasons, statuses = self.reasons, self.statuses
        return dict(events=self.count, classification=dict(statuses), reasons=dict(reasons),
                    digest=self.decisions.hexdigest(), compatible_prefix_pairs=self.pairs,
                    missing_originals=reasons["missing_history"], changed_splits=reasons["changed_split"],
                    extensions=reasons["extension"] + reasons["legacy_cap"],
                    quarantined=statuses["quarantined"])


def _audit_fields(key, data, result, verdict):
    data = dict(data, checkpoint=result.get("checkpoint"), coverage=result["coverage"])
    owner = data.get("comparison_owner", key[0])
    if owner != key[0]:
        data["original_ref"] = owner
        for field in _ORIGINAL:
            data.pop(field, None)
    fields = (*key, result["status"], result["reason"], result["prefix"], data["qualification"]["matched"],
              encode(data).decode(), verdict)
    return fields, data


def _write(records, publisher, writer, progress, total, *, totals=None, proofs=None):
    integrated = totals is not None
    totals = totals or AuditTotals()
    for record in records:
        key, data, result, prepared = record
        start = time.monotonic() if progress.enabled else None
        progress.active_ordinal = totals.count + 1
        identity, _, entry, _ = key
        status = result["status"]
        verdict = link = None
        if (prepared is not None) != (status == "reusable"):
            raise ValueError("missing or unexpected prepared attestation")
        if prepared is not None:
            batch, proposal = prepared
            if (data["revoked"] or rewrite_failures.blocked(writer.db, data.get("history"))
                    or batch["binding"] != data["binding"] or list(batch["checks"]) != [entry]
                    or len(batch["proposals"]) != 1 or batch["proposals"][0]["id"] != proposal
                    or batch["proposals"][0]["rng_ref"] != data.get("comparison_owner", identity)
                    or batch["proposals"][0]["solver"] != "reattest"):
                raise ValueError("incompatible prepared attestation")
            selection = writer.selection(data["history"], proposal, identity, data["binding"]) if integrated else None
            history = encode(selection if integrated else data["history"])
            size = getattr(record, "publication_bytes", None)
            progress.debit("selection", len(history) + (size if size is not None else len(encode(batch))))
            if not integrated:
                publication._insert(writer.db, "selection_history",
                                    dict(proposal=proposal, history=history.decode()))
            verdict = writer.publish(publisher, batch, entry, proof=proofs[identity] if integrated else None,
                                     occurrence=selection)
            link = verdict, proposal, identity
        fields, audit = _audit_fields(key, data, result, verdict)
        if integrated:
            writer.add_occurrence(fields, link, audit)
        else:
            writer.add(fields, link)
        totals.add(fields)
        progress.active_ordinal = None
        if start is not None:
            progress.nested["publication"] += time.monotonic() - start
        if not integrated:
            progress.update(totals.count, total, last_committed_ordinal=0, reusable=totals.statuses["reusable"],
                            pending=totals.statuses["pending"], prefix_pairs=totals.pairs)
    if not integrated:
        progress.update(totals.count, total, final=True, reusable=totals.statuses["reusable"],
                        pending=totals.statuses["pending"], prefix_pairs=totals.pairs)
    return totals.report()


def _same_prompt(index, entry, old):
    try:
        prompt = index.prompt(entry)
    except (KeyError, ValueError):
        return False
    return prompt and list(map(tuple, prompt)) == list(map(tuple, old))

def _pending_intents(source, target, search, cursor_state):
    """Reconcile only visible inputs. This also runs on a detached preflight queue."""
    inferred = 0
    blockers = Counter()

    def refresh(prompt, label):
        if not _same_prompt(target.index, prompt["entry"], prompt["terms"]):
            blockers[label] += 1
        else:
            prompt["revision"] = target.snapshot["revision"]

    blockers.update(migration_capacity.blockers(source))
    jobs = []
    fits = search.setdefault("ready_fits", [])
    previous = len(fits)
    seen = {fit.get("cursor") for fit in fits if isinstance(fit, dict)}
    for stage, job in search["jobs"]:
        prompt, cursor, subset = job["prompt"], job["cursor"], job["subset"]
        position = job.get("retry_position")
        if (type(cursor) is not int or cursor in seen or not 0 < cursor <= cursor_state[2]
                or not isinstance(subset, list) or not subset
                or any(type(i) is not int or not 0 <= i < len(prompt["terms"]) for i in subset)
                or sorted(set(subset)) != subset or type(job.get("fast_only", False)) is not bool
                or type(job.get("reserved", False)) is not bool or job.get("reserved") and stage != "cross_admit"
                or type(job.get("compare_rewrites", False)) is not bool
                or position is not None and (type(position) is not int or not 0 <= position < len(prompt["terms"])
                    or job.get("origin", {}).get("operation") != "stateful_mutation")):
            raise ValueError("incompatible pending job")
        seen.add(cursor)
        job.setdefault("origin", attribution.historical(job.get("proposal_source")))
        attribution.validate(job["origin"])
        refresh(job["prompt"], "pending_prompt_changed")
        if "model_version" not in job:
            # Legacy workers did not emit the proposing version. Preserve the
            # compatibility ceiling, and explicitly report this missing fact.
            inferred += 1
            job["model_version"] = source.summary["model_version"]
            job["origin"] = dict(job["origin"], model_version_unknown=True)
        if type(job["model_version"]) is not int or not 0 <= job["model_version"] <= source.summary["model_version"]:
            raise ValueError("incompatible pending model version")
        if stage in ("fast", "solver"):
            jobs.append((stage, job))
        elif stage in ("visible", "admit", "cross_admit"):
            fit = job["fit"]
            if (fit["outcome"] != "fitted" or not isinstance(fit["ground"], str)
                    or _native.tokens(fit["structure"]) != _native.tokens(job["structure"])):
                raise ValueError("incompatible pending fit")
            _native.validate_assignment(fit["structure"], fit["assignment"], fit["ground"],
                                        json.dumps(job["executable"]) if stage != "visible" else None)
            # Cross-admit contains the recipient's visible positions. The
            # producer did not serialize the source fit's subset on that job.
            origin = dict(job["origin"], converted=dict(
                stage=stage, subset=subset, retry_position=position, retry=job.get("fit_retry"),
                fast_only=job.get("fast_only", False), reserved=job.get("reserved", False),
                source_subset_known=stage != "cross_admit"))
            proposal = dict(run=source.receipt["run_id"], cursor=cursor, entry=prompt["entry"],
                            origin=origin, model_version=job["model_version"], solver=stage,
                            policy="converted-fit/v1", rng_ref=f'{source.receipt["run_id"]}/{job["cursor"]}',
                            structure=fit["structure"], assignment=fit["assignment"])
            if "executable" in job:
                proposal["executable"] = job["executable"]
            matching._validate_converted_fit(proposal, target.index)
            fits.append(proposal)
    search["jobs"] = jobs
    for job in search.get("transfer_ready", []):
        refresh(job["prompt"], "pending_transfer_changed")
    for pages in cursor_state[3:]:
        for page in pages:
            for prompt, _ in page:
                refresh(prompt, "buffered_prompt_changed")
    if source.publisher and source.receipt["snapshot"] != target.snapshot["snapshot"] and previous:
        blockers["drain_ready_fits"] = previous
    return blockers, inferred, previous


def _pending_census(source, catalog):
    from copy import deepcopy
    from types import SimpleNamespace

    reader = _native.CatalogReader(str(catalog))
    class Visible:
        def prompt(self, entry):
            return json.loads(reader.prompt(entry))["terms"]

    target = SimpleNamespace(index=Visible(), snapshot=dict(revision=reader.revision))
    frozen = source.bundle["pending_search"]
    search = deepcopy({key: frozen.get(key, []) for key in ("jobs", "ready_fits", "transfer_ready")})
    cursor = deepcopy(source.bundle["catalog_order_cursor"])
    blockers, inferred, prior = _pending_intents(source, target, search, cursor)
    return dict(unknown_versions=inferred, prior_ready=prior, converted=len(search["ready_fits"])-prior,
                pending_fits=len(search["jobs"]), buffered_pages=sum(len(pages) for pages in cursor[3:]),
                blockers=dict(blockers))


def _pending(source, target):
    """Retain jobs that still reference the same visible input and solver."""
    bundle = source.bundle
    search = bundle["pending_search"]
    for field in ("coverage", "ordinary_since_optional", "probed_layouts"):
        search.pop(field, None)
    draws = search.get("pending_training_examples", 0)
    # An intent has no selected examples and has consumed no RNG. Reconcile it
    # to the same eligible population the first target restore will observe.
    available, = target.db.execute("SELECT count(DISTINCT entry) FROM current_examples").fetchone() if draws else (0,)
    carried = state.reconcile_draws(draws, available)
    search["pending_training_examples"] = carried if len(carried) > 1 else sum(carried)
    blockers, inferred, previous = _pending_intents(source, target, search, bundle["catalog_order_cursor"])
    jobs, fits = search["jobs"], search["ready_fits"]
    # No revision label can prove identical signed inputs for a saved parent.
    # Current epochs have an immutable projection. The legacy archive can
    # prove entries with sealed prompts, including when only the suffix changed.
    changed = not source.publisher or source.receipt["catalog_revision"] != target.snapshot["revision"]
    changed |= bool(source.publisher and source.receipt["snapshot"] != target.snapshot["snapshot"])
    # Retain visible correction candidates only under a proven unchanged split.
    # Parent snapshots without a prompt cannot establish that proof themselves.
    dropped = 0
    old_best = len(bundle.get("best_visible", {}))
    inline = source.publisher is None and "parent_format" not in search
    if changed or inline:
        from . import retained

        parents, timing = {}, CoordinatorTiming(False)
        @lru_cache(maxsize=512)
        def predecessor(entry):
            # Near misses have no verdict. An arbitrary historical prompt
            # can refer to an older split than the saved parent score.
            try:
                if source.publisher:
                    return source.visible.prompt(entry) if source.visible is not None else None
                row = source.db.execute("""SELECT p.value FROM clean_events e
                    JOIN clean_results r ON r.id=e.result JOIN clean_objects p ON p.id=r.prompt
                    WHERE e.entry=? AND e.generation<=? ORDER BY e.generation,e.rowid LIMIT 1""",
                    (entry, source.receipt["generation"])).fetchone()
                if row and source.previous is not None:
                    terms = json.loads(source.previous.prompt(entry))["terms"]
                    if list(map(tuple, json.loads(row[0]))) == list(map(tuple, terms)):
                        return terms
            except (KeyError, ValueError, OSError):
                pass
            return None

        if inline and "parent_blocks" in search:
            raise ValueError("missing visible parent format")
        groups = [format6.inline_batch(search)] if inline else retained.batches(search, timing)
        for group in groups:
            for entry, values in group.items():
                if changed:
                    prompt = predecessor(entry)
                    if not prompt or not _same_prompt(target.index, entry, prompt):
                        dropped += 1
                        continue
                else:
                    prompt = target.index.prompt(entry)
                parents[entry] = retained.Parents.from_checkpoint(len(prompt), *values)
        for key in ("parents", "tied_parents"):
            search.pop(key, None)
        search.update(retained.capture(parents, timing))
        if changed:
            @lru_cache(maxsize=None)
            def compatible(key):
                return key in parents or bool((old := predecessor(key)) and _same_prompt(target.index, key, old))
            bundle["best_visible"] = {k: n for k, n in bundle.get("best_visible", {}).items() if compatible(k)}
            for field in ("milestones", "decoded_history"):
                search[field] = {k: v for k, v in search.get(field, {}).items() if compatible(k)}
    return dict(jobs=len(jobs), converted=len(fits)-previous, ready_fits=len(fits), blockers=dict(blockers),
                loop_probes=getattr(source, "loop_probes", None),
                carried_draws=carried, legacy_version_unknown=inferred,
                discarded_draws=(draws if type(draws) is int else sum(draws))-sum(carried),
                dropped_parents=dropped, dropped_best=old_best-len(bundle.get("best_visible", {})),
                transfers=len(search.get("transfer_ready", [])))


def _counts(db):
    entries, programs = db.execute("SELECT count(DISTINCT entry),count(*) FROM current_examples").fetchone()
    bindings, = db.execute("SELECT count(*) FROM current_support").fetchone()
    return dict(entries=entries, programs=programs, bindings=bindings)


def _continuation(bundle):
    """Bind optimizer state, continuation seeds and the exact pending order."""
    def encode_tensor(tensor):
        if isinstance(tensor, torch.Tensor):
            digest = hashlib.sha256()
            learning.update_tensor_digest(digest, tensor)
            return [str(tensor.dtype), list(tensor.shape), digest.hexdigest()]
        if isinstance(tensor, bytes):
            return {"bytes": hashlib.sha256(tensor).hexdigest()}
        raise TypeError("unrecognized learner continuation")

    data = [bundle["learner"]["optimizer"], bundle["rng"], bundle["catalog_order_cursor"],
            bundle["pending_search"], bundle.get("allocation"), bundle.get("retry_seed"),
            sorted(bundle.get("best_visible", {}).items())]
    raw = json.dumps(data, default=encode_tensor, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _reconcile(target, bundle):
    search = bundle["pending_search"]
    model = bundle["learner"]
    return dict(current=_counts(target.db), roots=(target.restored_head["inputs"]["roots"]
                                                    if isinstance(target, Source) else target.publisher.verify()),
                model_version=model["version"], compact_weights_sha256=learning.compact_weights_digest(model),
                continuation=_continuation(bundle),
                reporting=novelty.reporting_digest(bundle["random_proposals"]),
                jobs=len(search["jobs"]), ready_fits=len(search.get("ready_fits", ())),
                discarded=not search.get("pending_training_examples"),
                original_repairs=target.db.execute(
                    "SELECT count(*) FROM original_rechecks WHERE NOT completed").fetchone()[0],
                pending=target.db.execute("SELECT count(*) FROM work_items").fetchone()[0], audits=target.db.execute(
                    "SELECT count(*) FROM historical_audits").fetchone()[0])


def _key_pages(db, generation):
    # The native store materializes a result at execute(). Page the exact
    # primary tree by its typed key, including legacy text and embedded NULs.
    # An integer sorts before every TEXT or BLOB, including empty text.
    cursor = (-(1 << 63), 0)
    while True:
        rows = db.execute("""SELECT m.period,m.key,p.name,m.source_generation
            FROM template_keys m JOIN template_periods p ON p.id=m.period
            WHERE (m.period,m.key)>(?,?) AND m.generation<=?
            ORDER BY m.period,m.key LIMIT ?""", (*cursor, generation, _READ_PAGE)).fetchall()
        if not rows:
            return
        yield [(name, key.hex() if isinstance(key, bytes) else key, origin)
               for _,key,name,origin in rows]
        cursor = rows[-1][:2]


def _template_pages(source):
    args = (source.receipt["generation"],)
    if source.publisher and _has(source.db, "template_keys"):
        batches = _key_pages(source.db, args[0])
    elif source.publisher:
        batches = _source_pages(source.db, """SELECT rowid,period,digest,generation FROM proposal_templates
            WHERE generation<=? AND rowid>=? ORDER BY rowid LIMIT ?""", args)
    else:
        rows = source.db.execute("SELECT period,digest,generation FROM proposal_templates WHERE generation<=? ORDER BY period,digest", args)
        batches = iter(lambda: rows.fetchmany(_READ_PAGE), [])
    return batches


def _templates(source, db, progress):
    compact_keys = _has(db, "active_publication")
    if compact_keys:
        novelty.install_index(db)
    for batch in _template_pages(source):
        size = sum(len(v.encode()) if isinstance(v, str) else len(v) if isinstance(v, bytes) else 8
                   for row in batch for v in row)
        progress.check("proposal_templates", migration_capacity.write_budget(size, len(batch)))
        if compact_keys:
            novelty.import_templates(db, batch)
        else:
            db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)", [r[:2] for r in batch])
    progress.check("proposal_templates", 0)


def _historical_firsts(source, db):
    """Remember lifetime credit independently of today's eligible winners."""
    if not source.publisher:
        return
    db.execute("CREATE TABLE IF NOT EXISTS historical_firsts(entry TEXT PRIMARY KEY) WITHOUT ROWID")
    for table in ("learning_entries", "historical_firsts", "historical_audits"):
        if not _has(source.db, table):
            continue
        if table == "historical_audits":
            owner = "audit_events" if _has(source.db, "audit_events") else table
            for page in _source_pages(source.db, f"SELECT rowid,entry FROM {owner} "
                                       "WHERE rowid>=? AND representative ORDER BY rowid LIMIT ?"):
                db.executemany("INSERT OR IGNORE INTO historical_firsts VALUES (?)", page)
            continue
        after = ""
        while page := source.db.execute(f"SELECT entry FROM {table} WHERE entry>? ORDER BY entry LIMIT 512",
                                        (after,)).fetchall():
            db.executemany("INSERT OR IGNORE INTO historical_firsts VALUES (?)", page)
            after = page[-1][0]


def _prepare(source, target, destination, archive_transfer, *, workers, progress, history=None):
    revision = target.snapshot["revision"]
    db, bundle = target.db, source.bundle
    summary = source.summary.copy()
    if source.converted:
        bundle["random_proposals"] = source.converted
        summary["random_proposals"] = novelty.Novelty(source.converted).report()
    allocation, transfer = state.restore_allocation(bundle, summary, bundle["rng"]["search"])
    bundle["allocation"] = allocation.snapshot()
    report = allocation.report()
    summary.update(discovery_policy=allocation.identity, allocation=report,
                   independent_draw_rate=report["rate"],
                   archive_transfer=transfer if archive_transfer is None else archive_transfer)
    with compact.publication_transaction(db):
        if history is None:
            if source.publisher:
                rewrite_failures.inherit_quarantine(source, target)
            history = _rebuild(source, target, _native.CatalogReader(str(target.catalog)),
                               workers=workers, progress=progress)
            progress.begin("proposal_templates")
            _templates(source, db, progress)
            _historical_firsts(source, db)
        target.worker.verifier.validate()
        progress.emit(events=history["events"], total_events=history["events"], **history["classification"])
        progress.begin("pending_work")
        step = summary["training_metrics"].get("optimizer_steps", 0)
        db.execute("UPDATE learning_state SET step=?,version=?", (step, summary["model_version"]))
        pending = _pending(source, target)
    # Quarantine creates mandatory work even when maintenance is off. Stage
    # the same first page that a normal restore will see, without executing
    # it or enrolling any of the optional historical sweep.
    if db.execute("SELECT 1 FROM original_rechecks WHERE NOT completed LIMIT 1").fetchone():
        from . import review

        service = review.Service(target)
        while not target.ledger.pending():
            started = service.tick(only=review.REPAIRS)
            if not started and review.REPAIRS not in service.scanning:
                pending["blockers"]["unavailable_original_repairs"] = db.execute(
                    "SELECT count(*) FROM original_rechecks WHERE NOT completed").fetchone()[0]
                break
    progress.begin("reconcile")
    target.refresh()
    historical = dict(**history, entries=summary["sequences_solved"], programs=summary["verified_structures"])
    reconciled = _reconcile(target, bundle)
    current = reconciled["current"]
    from .migration_impact import reconcile
    impact = reconcile(source, target, history, progress)
    # The prior time series remains readable, but does not become a current
    # series by relabelling its capped tiers or carrying over its first events.
    summary["historical"] = {key: summary.pop(key) for key in (
        "discovery_events", "qualified_entries_by_band", "qualification_policy", "qualification_stop_reasons",
        "training_seal", "verification", "historical", "rewrite_metrics", "pending_rewrite_metrics",
        "current_discovery", "rewrite_checks", "rewrite_rules", "rewrite_guard", "comparison_rate",
        "discovery_clock", "new_full_solves_per_hour", "fresh_full_solves",
        "qualification_bands", "full_matches", "cross_target_matching", "cross_target_mode",
        "matching_metrics", "recipient_audits", "indexed_ids_in_probed_layouts", "visible_index",
        "archive_recovery_path", "archive_recovery_seconds", "archive_index_checks", "settings_history",
        "trial_allocations", "pending_by_stage", "proposal_deferral_depths")
        if key in summary}
    summary["historical"].update(historical)
    if source.converted:
        summary["historical"]["template_baseline"] = dict(
            count=source.reporting["baseline_count"], digest=source.reporting["baseline_digest"],
            period=source.reporting["period"], report=source.summary.get("random_proposals"))
    for key in ("training_snapshot", "discovery_events", "loop_pool", "qualification_membership",
                "membership_digest", "archive_format", "admission_order", "format", "generation", "revision"):
        bundle.pop(key, None)
    summary.update(qualification.current_progress(db, target.stats()))
    summary.update(target.rewrite_settings(), rewrite_checks=target.rewrite_report())
    summary["current_discovery"] = attribution.CurrentDiscovery(db).report()
    summary["discovery_clock"] = dict(from_generation=1, active_seconds=0., save_stalls=0.,
                                      scope="dispatch through commit, including saves")
    summary.update(catalog_revision=revision, solved_full=target.full, solved_short=target.short,
                   first_verified_entry=target.entry_ids[0] if target.entry_ids else None,
                   visible_terms_matched=sum(bundle["best_visible"].values()), reserved_terms_verified=target.reserved)
    summary = state.timed_summary(summary, summary["elapsed_seconds"])
    report = dict(operation="activate" if source.publisher else "migrate", source=source.receipt,
                  destination=str(destination), historical=historical, current=current, pending=pending,
                  target=dict(revision=revision, epoch=target.publisher.epoch,
                              snapshot_file=state.RecoveryPoints.digest(target.catalog / "snapshot.json"),
                              allocation=allocation.identity, archive_transfer=summary["archive_transfer"],
                              qualification=summary["qualification_policy"], **target.configuration),
                  impact=impact, rollback=dict(state=str(source.root), assets=source.assets,
                                                revision=source.receipt["source_revision"],
                                                catalog_revision=source.receipt["catalog_revision"],
                                                merges_later_learning=False),
                  expected=reconciled)
    if _has(db, "evidence_inventory"):
        installed = dict(summary, save_generation=1, catalog_reference=str(target.catalog.resolve()))
        report["installation"] = dict(configuration=target.configuration,
                                      summary=hashlib.sha256(encode(installed)).hexdigest())
    if source.reporting:
        report["reporting"] = source.reporting
    # Include the retained predecessor, the writable and pinned work images
    # and the prompt projection. This excludes future growth during training.
    work = db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
    assets = sum((source.root / path).stat().st_size for path in source.assets)
    prompts = sum(p.stat().st_size for p in (target.root / "prompts").iterdir() if p.is_file())
    report["storage_estimate_bytes"] = assets + 2*work + prompts + migration_capacity.learner_size(source)
    report["digest"] = evidence.receipt_key("migration/v1", encode(report))
    return report, summary


def _validate_restore(catalog, root):
    from .run import Run

    class Restore(Run):
        def start_workers(self, bundle, summary, pending, stopped, recovered):
            # Exercise normal search recovery right up to the dispatch boundary.
            # No proposal, worker, gradient or save belongs to the dry run.
            self.result = _reconcile(self.archive, bundle)

    # Keep optional follow disabled. Mandatory repairs still run through
    # normal restore, including the work staged during preview.
    run = Restore(catalog, root, "cpu", maintenance="off")
    try:
        return run.result
    finally:
        run.archive.close()


def _verify(catalog, root, expected):
    probe = subprocess.run([sys.executable, "-m", __name__, str(catalog), str(root)],
                           capture_output=True, text=True)
    if probe.returncode:
        raise ValueError(f"fresh-process restore failed: {probe.stderr.strip()}")
    actual = json.loads(probe.stdout)
    if actual != expected:
        raise ValueError("fresh-process restore disagrees with preview")
    return actual


def _retained(source, stage, progress):
    total = sum((source.root / name).stat().st_size for name in source.assets)
    progress.check("rollback_copy", total, indivisible=1 << 20)
    progress.begin("rollback_copy", total_bytes=total)
    copied = 0
    epoch = stage / "history" / f'epoch-{source.receipt["epoch"]}'
    for relative, expected in source.assets.items():
        dest = epoch / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        with (source.root / relative).open("rb") as src, dest.open("xb") as out:
            while chunk := src.read(1 << 20):
                progress.check("rollback_copy", len(chunk))
                out.write(chunk)
                copied += len(chunk)
                progress.update(copied, total, unit="bytes")
            out.flush()
            os.fsync(out.fileno())
        if state.RecoveryPoints.digest(dest) != expected:
            raise ValueError("source changed while retaining rollback evidence")
    # Sync all newly introduced ancestor links from the leaves up.
    migration_stage.sync_tree(stage/"history")
    state.fsync_directory(stage)
    progress.update(copied, total, unit="bytes", final=True)


def _installation_mailbox(root, catalog, report):
    # A quarantined rewrite enrolls its own repair even with maintenance
    # disabled. Only that exact system request can accompany a private copy.
    from .review import REPAIRS

    path = root/"requests.sqlite"
    if path.is_symlink() or path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("indirect installation request inbox")
    if not path.exists():
        return
    with closing(archive_reader.immutable_image(path)) as db:
        jobs = db.execute("""SELECT id,catalog,snapshot,operation,scope,requested,workers,budget
                             FROM requests LIMIT 2""").fetchall()
        repair = (REPAIRS, str(catalog.resolve()), report["target"]["snapshot"], "both", "follow",
                  "running", 1, 64 << 20)
        if (jobs and (not report["expected"]["original_repairs"] or jobs != [repair])
                or db.execute("SELECT 1 FROM request_scope LIMIT 1").fetchone()):
            raise ValueError("private installation request inbox changed")


def _install_seal(path, report, *, create=False):
    """Bind the physical generation-one pair, including work-only rows, to approval."""
    if "installation" not in report:
        return
    points = state.RecoveryPoints(path)
    records = points._records(strict=True)
    if len(records) != 1 or (points._watermark() or 0) > 1:
        raise ValueError("migration destination has advanced")
    row = points._marker(records[0])
    if row["generation"] != 1 or row["inputs"]["configuration"] != report["installation"]["configuration"]:
        raise ValueError("changed migration destination configuration")
    record = path/"installation.json"
    data = dict(approval=report["digest"], marker=records[0].name)
    if create:
        write_marker(record, data)
    elif record.is_symlink() or not record.is_file() or record.read_bytes() != encode(data):
        raise ValueError("changed migration destination pair")


def _compatible(path, catalog, report, progress):
    marker = path / "migration.json"
    if (path.is_symlink() or marker.is_symlink() or not marker.is_file()
            or marker.read_bytes() != encode(report)):
        raise ValueError("incompatible migration destination")
    from .recovery_inventory import rollback
    for retained, expected in rollback(path, report).items():
        if (not retained.is_relative_to(path) or retained.resolve() != retained or not retained.is_file()
                or retained.stat().st_nlink != 1 or state.RecoveryPoints.digest(retained) != expected):
            raise ValueError("damaged retained migration evidence")
    # A retry can find a private installation left before the fresh restore
    # or a published one left after rename. Neither copy has the stage's
    # file digests. Bind its own work image and cold groups to the approval.
    with _read(path, progress) as saved:
        if saved.receipt["generation"] != 1:
            raise ValueError("migration destination has advanced")
        _install_seal(path, report)
        _installation_mailbox(path, catalog, report)
        if "installation" in report and (saved.configuration != report["installation"]["configuration"]
                or hashlib.sha256(encode(saved.summary)).hexdigest() != report["installation"]["summary"]):
            raise ValueError("changed migration destination summary")
        observed = _reconcile(saved, saved.bundle)
        if ((saved.evidence.report if saved.evidence else None) != report.get("storage", {}).get("inventory")
                or observed != report["expected"]
                or saved.receipt["snapshot"] != report["target"]["snapshot"]
                or saved.receipt["epoch"] != report["target"]["epoch"]
                or saved.summary.get("archive_transfer") != report["target"]["archive_transfer"]):
            raise ValueError("changed migration destination")
        if saved.evidence is not None:
            saved.evidence.verify()
        return observed


def _protected_install(root):
    """Pin durable dependencies across the child that reopens working SQLite.

    The child may create caches and the original-repair inbox. Authenticate the
    inbox separately under its lock. Directory stamps on files alone cannot
    detect a newly planted member, so enumerate the protected trees twice.
    """
    from stat import S_ISREG

    def files(path):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("changed migration dependency")
        info = path.stat()
        if path.is_dir():
            for child in path.iterdir():
                yield from files(child)
        elif S_ISREG(info.st_mode) and info.st_nlink == 1:
            yield str(path.relative_to(root)), matching._stamp(path)
        else:
            raise ValueError("indirect migration dependency")

    return dict(item for name in ("history", "recovery", "prompts", "publisher.lock", "recovery-generation",
                                  "migration.json", "installation.json")
                if os.path.lexists(root/name) for item in files(root/name))


def _check_stage_inputs(report, stamps):
    if stamps is None:
        return
    stage = Path(report["stage"]["path"])
    if (migration_stage._read_marker(stage, report["digest"]) != report
            or {str(path.relative_to(stage)): matching._stamp(path)
                for path in migration_stage._files(stage, sealed=True, shards=migration_stage._shards(report))}
            != stamps):
        raise ValueError("changed reviewed migration stage")


def _install(source, catalog, staged, destination, report, progress, *, stage_stamps=None):
    # Keep recovery commits unreachable at NEW until the independent process
    # has validated the complete publication. The rename is the activation.
    partial = destination.with_name("." + destination.name + ".migrating")
    with locked_directory(destination.parent) as directory:
        if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
            before = _protected_install(destination)
            actual = _compatible(destination, catalog, report, progress)
            with archive_reader.stopped(destination, current=True), locked_directory(destination):
                _unchanged(source)
                _check_stage_inputs(report, stage_stamps)
                _installation_mailbox(destination, catalog, report)
                if before != _protected_install(destination):
                    raise ValueError("changed migration destination during retry")
                os.fsync(directory)
            return actual
        if partial.exists() or partial.is_symlink():
            _compatible(partial, catalog, report, progress)
        elif staged is None:
            return None
        else:
            _retained(source, staged, progress)
            _install_seal(staged, report, create=True)
            progress.check("install_receipt", 2*len(encode(report)))
            write_marker(staged / "migration.json", report)
            migration_stage.sync_tree(staged)
            staged.rename(partial)
            state.fsync_directory(staged.parent)
            os.fsync(directory)
        points = state.RecoveryPoints(partial)
        head = points._marker(points._records(strict=True)[0])
        size = checkpoint_pages.image_size(points.work_path(head), header=head.get("ranges"))
        progress.guard.protect(work=size, temp=size, python_temp=size)
        progress.guard.check("fresh_restore", dict(work=2*size, temp=size, python_temp=size))
        progress.begin("fresh_restore")
        _install_seal(partial, report)
        _installation_mailbox(partial, catalog, report)
        protected = _protected_install(partial)
        verified = _verify(catalog, partial, report["expected"])
        # A restoring child needs the exclusive publisher lock. Reacquire
        # both locks afterwards and keep them through the atomic rename.
        with archive_reader.stopped(partial, current=True) as lock, locked_directory(partial):
            if ("stage" in report and report["stage"]["catalogs"] != migration_stage.pins(source, catalog, progress)):
                raise ValueError("changed catalog before publication")
            _unchanged(source)
            _install_seal(partial, report)
            _installation_mailbox(partial, catalog, report)
            if state.RecoveryPoints(partial).next_generation() != 2:
                raise ValueError("private installation advanced")
            _check_stage_inputs(report, stage_stamps)
            if protected != _protected_install(partial):
                raise ValueError("changed migration dependency during restore")
            archive_reader.check_stopped(partial, current=True, lock=lock)
            partial.rename(destination)
            os.fsync(directory)
        return verified


def _predecessor(source, supplied, destination, *, catalog=None):
    """A recorded path is a hint. Authenticate it against the saved epoch."""
    reference = supplied or source.summary.get("catalog_reference")
    basis = "explicit" if supplied else "saved_reference"
    if catalog is not None and not supplied and not source.publisher:
        matching._inputs(catalog)
        if _native.CatalogReader(str(catalog)).revision == source.receipt["catalog_revision"]:
            # A host path can be inaccessible in the container. Reuse the
            # target only after checking each entry's original signed prompt.
            reference, basis = catalog, "target_revision"
    if not reference:
        if not source.publisher:
            source.receipt["predecessor_catalog"] = dict(basis="unavailable")
        return
    root = Path(reference).resolve()
    if destination.is_relative_to(root) or root.is_relative_to(destination):
        raise ValueError("migration destination overlaps predecessor catalog")
    try:
        matching._inputs(root)
        reader = _native.CatalogReader(str(root))
        if reader.revision != source.receipt["catalog_revision"]:
            raise ValueError("wrong predecessor catalog revision")
        inventory = matching._digest(root / "inventory.sqlite")
        if source.publisher:
            snapshot = matching.read_projection(source.root / "prompts", expected=source.receipt["snapshot"])
            objects = matching._digest(root / "result.json") if (root / "result.json").exists() else None
            if inventory != snapshot["inventory"] or objects != snapshot["objects"]:
                raise ValueError("wrong predecessor catalog identity")
    except (OSError, ValueError):
        if supplied is not None or basis == "target_revision":
            raise
        source.receipt["predecessor_catalog"] = dict(basis="unresolved_reference")
        return
    source.previous = reader
    source.previous_root = root
    source.receipt["predecessor_catalog"] = dict(revision=reader.revision, inventory=inventory, basis=basis)


def history(root):
    """Locate original, non-additive epochs after relocation. Recheck the outer inventory first."""
    root = Path(root).resolve()
    with _read(root) as current:
        if current.evidence is None:
            raise ValueError("expected an installed migration")
        _installed_assets(current, verify=True)
        epochs = []
        parent = current.receipt["epoch"]
        prior = root
        while parent:
            raw = (prior/"migration.json").read_bytes()
            report = json.loads(raw)
            digest = report.pop("digest")
            if (evidence.receipt_key(migration_stage._domain(report), encode(report)) != digest
                    or report["target"]["epoch"] != parent or report["source"]["epoch"] != parent-1):
                raise ValueError("broken retained epoch chain")
            parent -= 1
            prior = prior/"history"/f"epoch-{parent}"
            # An outer retained inventory includes every nested dependency.
            # Refer directly to the producing epoch, never its newer attestation.
            for name, expected in report["rollback"]["assets"].items():
                if Path(name).is_absolute() or ".." in Path(name).parts:
                    raise ValueError("invalid retained path")
                if current.assets.get(str((prior/name).relative_to(root))) != expected:
                    raise ValueError("incomplete retained epoch inventory")
            saved = report["source"]
            epochs.append(dict(epoch=parent, generation=saved["generation"], path=str(prior),
                               reader=saved["source_revision"], catalog_revision=saved["catalog_revision"],
                               format=saved["archive_format"], approval=digest,
                               scoring=saved.get("scoring"), includes_predecessors=parent>0 and not saved.get("initial_current")))
            if saved.get("initial_current"):
                if parent != 1:
                    raise ValueError("incomplete retained epoch chain")
                break
        _unchanged(current)
        return dict(active=current.receipt["epoch"], retained=epochs, additive=False)


def _unchanged(source):
    if source.lock:
        archive_reader.check_stopped(source.root, current=bool(source.publisher), lock=source.lock)
    for name, pin in source.stamps.items():
        path = source.root/name
        current = (matching._stamp(path), source.assets.get(name)) if path.exists() else None
        if path.is_symlink() or path.resolve() != path or current != pin:
            raise ValueError(f"changed stopped source asset: {name}")


def _build_stage(source, target, stage, destination, catalogs, *, archive_transfer, layout,
                 rows, shard_groups, workers, progress, resume, fault, stack):
    """Single ordered publication owner for new and resumed compact imports."""
    from . import migration_evidence
    from .evidence_store import SHARD_GROUPS

    settings = migration_stage.storage_settings(layout, rows or 128, shard_groups or SHARD_GROUPS)
    context = dict(destination=str(destination), stage=str(stage), catalogs=catalogs,
                   archive_transfer=archive_transfer, state=str(source.root))
    context["loop_probes"] = source.loop_probes
    if source.reporting:
        context["reporting"] = source.reporting
    if source.publisher:
        # Check every resumed occurrence against the inherited block list.
        with compact.publication_transaction(target.db):
            rewrite_failures.inherit_quarantine(source, target)
    owner = nullcontext(source) if source.publisher else archive_reader.native_source(source)
    with owner as native:
        history, inventory, scratch, verified_image_stamp = migration_evidence.build(
            native, target, stage, context, settings, progress, workers, resume, fault, stack)
        from .migration_finish import finish
        finish(native, target, scratch, inventory, progress, fault, verified_image_stamp)
    # The native cursor owns a materialized result. Hand the
    # template stream back only after its source handles close.
    if not source.publisher:
        source.db = stack.enter_context(closing(archive_reader.immutable_image(source.root/"archive.sqlite")))
    report, summary = _prepare(source, target, destination, archive_transfer,
                               workers=workers, progress=progress, history=history)
    report["storage"] = dict(**settings, inventory=inventory)
    report["storage_estimate_bytes"] += sum(size for size, _ in inventory["files"].values())
    return report, summary, scratch


def _publish_pair(source, target, report, summary, digest, progress):
    """Publishing a verified pair never reruns source checks or selects a layout."""
    _check_approval(report, digest)
    image = migration_capacity.image_size(target.db)
    learner = migration_capacity.learner_size(source)
    shards = sum(n for n, _ in migration_stage._shards(report).values())
    progress.guard.protect(work=max(image, learner, len(encode(report))))
    progress.check("publish", 2*image + 2*learner + shards + 2*len(encode(report))
                   + migration_capacity.CHUNK, sort=image, indivisible=max(image, learner))
    progress.begin("publish")
    target.publish(source.bundle, summary, lambda: summary["elapsed_seconds"])
    if "installation" in report:
        saved, = target.db.execute("SELECT summary FROM training_status").fetchone()
        if hashlib.sha256(saved.encode()).hexdigest() != report["installation"]["summary"]:
            raise ValueError("installed summary differs from reviewed continuation")


def _seal_preview(source, catalog, catalogs, stage, work, summary, report, scratch, progress, fault):
    from . import migration_evidence

    if report["pending"]["blockers"]:
        raise ValueError(f'blocked migration: {report["pending"]["blockers"]}')
    if catalogs != migration_stage.pins(source, catalog, progress):
        raise ValueError("changed inputs during staged preview")
    if scratch is not None:
        fault("before_seal")
        migration_evidence.freeze(scratch, report)
    _unchanged(source)
    def final_check():
        _unchanged(source)
        if migration_stage.pins(source, catalog, progress) != catalogs:
            raise ValueError("changed catalog before publication")

    migration_stage.seal(stage, work, source, summary, report, catalogs, progress, final_check=final_check)
    if scratch is not None:
        fault("after_seal")
        migration_evidence.discard(scratch, report, fault=fault)
        fault("sealed")


@dataclass(frozen=True)
class Operation:
    action: str
    source: Path
    catalog: Path
    destination: Path
    stage: Path | None
    digest: str | None
    layout: str | None
    rows: int | None
    shard_groups: int | None
    retire_loop_probes: bool


def migrate(state_path, catalog_path, destination_path, digest=None, *, stage=None, layout=None,
            estimate=False, resume=False, inspect_only=False, rows=None, shard_groups=None,
            retire_loop_probes=False, **options):
    """Select one transition. Every public write goes through a compact stage."""
    from . import evidence_store

    if any(type(flag) is not bool for flag in (estimate, resume, inspect_only, retire_loop_probes)):
        raise ValueError("invalid migration option, expected a boolean")
    if (sum((estimate, resume, inspect_only)) > 1 or inspect_only and digest is None
            or (estimate or resume) and digest is not None or layout not in (None, "sqlite", "parquet")):
        raise ValueError("invalid staged evidence layout or resume options")
    action = ("estimate" if estimate else "inspect" if inspect_only else "apply" if digest is not None
              else "resume" if resume else "preview")
    destination = Path(destination_path)
    if estimate and stage is None:
        stage = destination.with_name("." + destination.name + ".stage")
    if stage is None:
        raise ValueError("a private --stage is required for migration")
    stage = Path(stage).absolute()
    if stage != stage.resolve():
        raise ValueError("indirect migration stage")
    source, catalog = Path(state_path).resolve(), Path(catalog_path).resolve()
    for role in (source, catalog, destination.resolve()):
        if stage.is_relative_to(role) or role.is_relative_to(stage):
            raise ValueError("migration stage overlaps inputs or destination")
    evidence_store.validate_geometry(128 if rows is None else rows,
                                     evidence_store.SHARD_GROUPS if shard_groups is None else shard_groups)
    approval = None
    if digest is not None:
        approval = migration_stage.check_approval(stage, digest, layout, dict(
            rows=rows, shard_groups=shard_groups, retire_loop_probes=retire_loop_probes))
        layout = approval["storage"]["layout"]
    op = Operation(action, source, catalog, destination, stage, digest, layout or "sqlite",
                   rows, shard_groups, retire_loop_probes)
    return _execute(op, approval=approval, **options)


def _convert(state_path, catalog_path, destination_path, digest=None, *, previous_catalog=None, workers=None):
    """Expanded comparison oracle. It has no staging, approval or resume protocol."""
    op = Operation("control", Path(state_path), Path(catalog_path), Path(destination_path),
                   None, digest, None, None, None, False)
    return _execute(op, previous_catalog=previous_catalog, workers=workers)


def _execute(operation, *, approval=None, archive_transfer=None, previous_catalog=None, workers=None,
             progress=False, reserve_bytes=0, fault=lambda point: None, template_count=None, check_inputs=None):
    """Authenticate under lock, then estimate, prepare, inspect or install."""
    state_path, catalog_path, destination_path = operation.source, operation.catalog, operation.destination
    stage, digest, layout = operation.stage, operation.digest, operation.layout
    rows, shard_groups = operation.rows, operation.shard_groups
    retire_loop_probes = operation.retire_loop_probes
    estimate = operation.action == "estimate"
    resume = operation.action == "resume"
    inspect_only = operation.action == "inspect"
    if template_count not in (None, "estimated"):
        raise ValueError("estimated template reporting requires a staged migration")
    if workers is not None and (type(workers) is not int or workers < 1):
        raise ValueError("expected a positive migration worker count")
    if not isinstance(progress, Progress):
        progress = Progress(progress)
    progress.begin("validate_source")
    root, catalog = Path(state_path).resolve(), Path(catalog_path).resolve()
    destination = Path(destination_path)
    if destination.is_symlink():
        raise ValueError("refusing indirect migration destination")
    destination = destination.resolve()
    for pinned in (root, catalog):
        if destination.is_relative_to(pinned) or pinned.is_relative_to(destination):
            raise ValueError("migration destination overlaps pinned inputs")
    planned = Path(stage).absolute() if stage is not None else None
    guard = migration_capacity.guard_for(root, catalog, destination, planned, reserve_bytes, previous_catalog)
    progress.guard = guard
    if getattr(progress, "reserve_floors", None) is not None:
        guard.retain(progress.reserve_floors)
    progress.role = "work" if digest is not None else "preview"
    with _read(root, progress, template_count=template_count, approved=approval) as source, ExitStack() as stack:
        if source.loop_probes is not None:
            source.loop_probes["retired"] = retire_loop_probes
        if (layout or approval is not None) and not source.staged_source:
            raise ValueError("expected a stopped format-6 publication, fresh current run or installed evidence")
        _predecessor(source, previous_catalog, destination, catalog=catalog)
        migration_capacity.scratch_paths(source.previous_root)
        if stage is not None:
            stage = migration_stage.location(stage, source, catalog, destination,
                                             creating=digest is None, inspect_only=True)
        if source.publisher and source.staged_source and estimate:
            _installed_assets(source, verify=False)
        capacity_options = dict(staged=stage is not None, layout=layout, rows=rows, shard_groups=shard_groups)

        def assess():
            estimate = migration_capacity.assess(source, catalog, guard, **capacity_options)
            pins = migration_stage.pins(source, catalog, progress)
            estimate["authenticated_inputs"] = hashlib.sha256(encode([source.assets, pins])).hexdigest()
            if not source.publisher and not estimate["blockers"]:
                estimate["queue_validation"] = _pending_census(source, catalog)
                estimate["blockers"].update(estimate["queue_validation"]["blockers"])
            return estimate
        if estimate:
            if check_inputs is not None:
                check_inputs(source, migration_stage.pins(source, catalog, progress))
            progress.begin("estimate")
            forecast = assess()
            if source.reporting:
                forecast["reporting"] = source.reporting
            return forecast
        early = migration_capacity.blockers(source)
        if early:
            if check_inputs is not None and digest is None:
                forecast = assess()
                check_inputs(source, migration_stage.pins(source, catalog, progress), forecast=forecast)
            if digest is not None:
                raise ValueError(f"blocked migration: {early}")
            return dict(operation="activate" if source.publisher else "migrate", status="blocked",
                        pending=dict(blockers=early, loop_probes=source.loop_probes),
                        rollback=dict(assets=source.assets),
                        advice=("review the sampler inventory and opt in to retire validated loop probes"
                                if early.keys() == {"drain_loop_probes"} and source.loop_probes
                                else "drain work or cancel pending requests, save and preview again"))
        if source.publisher and source.staged_source and stage:
            # The dependency walk verifies each immutable replica under this pin.
            _installed_assets(source, verify=True)
        if digest is None or stage is None:
            rollback = sum((root / name).stat().st_size for name in source.assets)
            required = Counter(work=rollback)
            required[progress.role] += migration_capacity.CHUNK
            guard.check("preparation", required)
            if stage is not None:
                forecast = assess()
                progress.load_forecast(forecast, resume)
                progress.begin("capacity", forecast=forecast)
                if forecast["conversion"] == "insufficient":
                    raise ValueError("insufficient space for staged conversion, run --estimate for device limits")
                state.ensure_durable_directory(stage.parent)
            if not resume and check_inputs is not None and stage is not None:
                # Guarded admission must happen before creating private files.
                check_inputs(source, migration_stage.pins(source, catalog, progress), forecast=forecast)
        if stage is not None and not inspect_only:
            # Reserve history belongs to the workspace. It cannot change the
            # program, scientific digest, or approval of an immutable stage.
            owner = hashlib.sha256(encode([str(root), str(stage), str(destination), str(catalog)])).hexdigest()
            guard.bind(stage.with_name("." + stage.name + ".reserve.json"), owner,
                       required=resume or digest is not None)
        if digest is not None and not inspect_only:
            state.ensure_durable_directory(destination.parent)
        reuse = operation.action in ("apply", "inspect")
        if reuse:
            state.fsync_directory(stage.parent)
            stack.enter_context(locked_directory(stage, shared=True))
            report, stamps = migration_stage.approved(stage, source, catalog, destination, digest,
                                                      archive_transfer, progress, source.reporting)
            if check_inputs is not None:
                check_inputs(source, report["stage"]["catalogs"])
            if inspect_only:
                progress.stage_stamps = stamps
                return report
            _check_approval(report, digest)
            # Retry a completed or interrupted activation before copying work.
            installed = _install(source, catalog, None, destination, report, progress, stage_stamps=stamps)
            if installed is not None:
                progress.begin("installed")
                return dict(report, reconciled=installed)
        elif stage is not None:
            catalogs = migration_stage.pins(source, catalog, progress)
            if check_inputs is not None and resume:
                # Decide on the authenticated source under its lock, before creating the private archive.
                check_inputs(source, catalogs, forecast=forecast)
        parent = destination.parent if digest is not None else stage.parent if stage else None
        directory = stack.enter_context(tempfile.TemporaryDirectory(dir=parent))
        work = Path(directory) / "import"
        progress.root = work
        inventory = (catalog / "inventory.sqlite").stat().st_size
        progress.check("catalog_projection", migration_capacity.CHUNK + 4*inventory, sort=inventory,
                       indivisible=inventory)
        progress.begin("catalog_projection")
        if reuse:
            rollback = sum((root / name).stat().st_size for name in source.assets)
            progress.check("restore_stage", report["stage"]["bytes"] + rollback, indivisible=migration_capacity.CHUNK)
            migration_stage.copy_prompts(stage, work, report)
        with CurrentArchive(catalog, work, epoch=source.receipt["epoch"] + 1) as target:
            if reuse:
                source.bundle, summary = migration_stage.restore(stage, target, report, stamps, progress)
                progress.begin("reconcile")
                if _reconcile(target, source.bundle) != report["expected"]:
                    raise ValueError("staged continuation disagrees with preview")
            elif layout:
                report, summary, scratch = _build_stage(
                    source, target, stage, destination, catalogs, archive_transfer=archive_transfer,
                    layout=layout, rows=rows, shard_groups=shard_groups, workers=workers,
                    progress=progress, resume=resume, fault=fault, stack=stack)
            else:
                # Expanded comparison control. Public preparation always supplies a layout.
                scratch = None
                report, summary = _prepare(source, target, destination, archive_transfer,
                                           workers=workers, progress=progress)
            if digest is not None:
                _publish_pair(source, target, report, summary, digest, progress)
        if digest is None:
            if stage:
                _seal_preview(source, catalog, catalogs, stage, work, summary, report, scratch, progress, fault)
            progress.begin("preview_complete", last_committed_ordinal=report["historical"]["events"] if stage else 0)
            return report
        report["reconciled"] = _install(source, catalog, work, destination, report, progress,
                                         stage_stamps=stamps if reuse else None)
        progress.begin("installed")
        return report


def _check_approval(report, digest):
    if report["digest"] != digest:
        raise ValueError("preview digest does not match operation, publication or inputs")
    if report["pending"]["blockers"]:
        raise ValueError(f'resume the source and drain blocked work first: {report["pending"]["blockers"]}')


def command(args):
    result = migrate(args.state, args.catalog, args.destination, args.apply, archive_transfer=args.archive_transfer,
                     previous_catalog=args.previous_catalog, workers=args.workers, progress=args.progress,
                     stage=args.stage, estimate=args.estimate, reserve_bytes=args.reserve_bytes,
                     template_count=args.template_count, layout=args.layout, resume=args.resume,
                     retire_loop_probes=args.retire_loop_probes)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    print(json.dumps(_validate_restore(*sys.argv[1:])))
