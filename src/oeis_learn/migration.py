"""Import a stopped discovery publication without running a search or a check."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path

import torch

from . import (
    _native, archive_reader, attribution, checkpoint_pages, compact, evidence, learning,
    matching, migration_capacity, migration_request, migration_source, migration_stage,
    novelty, publication, qualification, rewrite_failures, state,
)
from .evaluation import CurrentArchive
from .checkpoint_files import ensure_durable_directory, fsync_directory, verified_files
from .migration_io import Progress, locked_directory, write_marker
from .migration_pending import convert as _pending
from .tested import encode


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
    from .migration_checks import budget_error

    db = source.db
    guest = bytes(_native.guest_bytes())
    guest_id = hashlib.sha256(guest).hexdigest()
    ordinal = 1

    def receipt(identity):
        try:
            return source.publisher.activation_receipt(identity)
        except publication.ActivationLimit as error:
            raise budget_error(ordinal, str(error)) from error

    def decisions_for(proposal):
        try:
            return list(source.publisher.owner_comparisons(proposal, budget=_native.EVIDENCE_BYTES))
        except publication.ActivationLimit as error:
            raise budget_error(ordinal, str(error)) from error

    def historical_check(verdict, record):
        # Optional predictions belong to a separate receipt. The immutable
        # verdict must retain its original bytes and evidence identity.
        check = dict(record["check"])
        prediction = qualification.read_extension(db, verdict)
        if prediction is not None:
            check["possible_extension"] = prediction
        return check

    previous = migration_source.has(db, "historical_audits")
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
                    record = receipt(prior)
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
            ordinal += 1
        if records is not None and next(records, None) is not None:
            raise ValueError("missing historical audit")
    _, offers, _ = db.publication_tables()
    live = publication.live_origins(db)
    dependencies = migration_source.has(db, "selection_history")
    decisions = migration_source.has(db, "rewrite_decisions")
    paired = migration_source.has(db, "comparison_links")
    for identity, offered, representative, withdrawal in _source_rows(db, f"""
            SELECT v.rowid,v.id,(SELECT min(generation) FROM membership_events
                                 WHERE verdict=v.id AND kind!='withdrawal'),
                   EXISTS(SELECT 1 FROM current_examples c WHERE c.verdict=v.id),
                   (SELECT min(m.generation) FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
            FROM recipient_verdicts v WHERE v.rowid>=? AND EXISTS (
                SELECT 1 FROM {live} l WHERE l.evaluation=v.evaluation)
            ORDER BY v.rowid LIMIT ?"""):
        record = receipt(identity)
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
            comparisons = decisions_for(proposal_id) if paired and identity == first else []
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
            ordinal += 1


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


def _task(event, target, current_guest):
    key, data, guest, revoked = event
    data["revoked"] = bool(revoked or rewrite_failures.blocked(target.db, data.get("history")))
    return key, data, None if guest == current_guest else guest


def _index_history(db, progress):
    from .review import index_history

    for_sort = migration_capacity.image_size(db)
    if progress.guard:
        progress.guard.protect(**{progress.role: for_sort}, temp=for_sort)
    progress.check("audit_indexes", 2*for_sort, sort=2*for_sort, indivisible=for_sort)
    progress.begin("audit_indexes")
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


def _write(records, publisher, writer, progress, *, totals, proofs):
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
            selection = writer.selection(data["history"], proposal, identity, data["binding"])
            history = encode(selection)
            size = getattr(record, "publication_bytes", None)
            progress.debit("selection", len(history) + (size if size is not None else len(encode(batch))))
            verdict = publisher._publish(batch, (), proof=proofs[identity], occurrence=selection)[entry]
            link = verdict, proposal, identity
        fields, audit = _audit_fields(key, data, result, verdict)
        writer.add_occurrence(fields, link, audit)
        totals.add(fields)
        progress.active_ordinal = None
        if start is not None:
            progress.nested["publication"] += time.monotonic() - start
    return totals.report()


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
                                                    if isinstance(target, migration_source.Source) else target.publisher.verify()),
                model_version=model["version"], compact_weights_sha256=learning.compact_weights_digest(model),
                continuation=_continuation(bundle),
                reporting=novelty.reporting_digest(bundle["random_proposals"]),
                jobs=len(search["jobs"]), ready_fits=len(search.get("ready_fits", ())),
                discarded=not search.get("pending_training_examples"),
                original_repairs=target.db.execute(
                    "SELECT count(*) FROM original_rechecks WHERE NOT completed").fetchone()[0],
                pending=target.db.execute("SELECT count(*) FROM work_items").fetchone()[0],
                audits=migration_capacity.audit_count(target.db))


def _historical_firsts(source, db):
    """Remember lifetime credit independently of today's eligible winners."""
    db.execute("CREATE TABLE IF NOT EXISTS historical_firsts(entry TEXT PRIMARY KEY) WITHOUT ROWID")
    for table in ("learning_entries", "historical_firsts", "historical_audits"):
        if not migration_source.has(source.db, table):
            continue
        if table == "historical_audits":
            owner = "audit_events" if migration_source.has(source.db, "audit_events") else table
            for page in _source_pages(source.db, f"SELECT rowid,entry FROM {owner} "
                                       "WHERE rowid>=? AND representative ORDER BY rowid LIMIT ?"):
                db.executemany("INSERT OR IGNORE INTO historical_firsts VALUES (?)", page)
            continue
        after = ""
        while page := source.db.execute(f"SELECT entry FROM {table} WHERE entry>? ORDER BY entry LIMIT 512",
                                        (after,)).fetchall():
            db.executemany("INSERT OR IGNORE INTO historical_firsts VALUES (?)", page)
            after = page[-1][0]


def _prepare(source, target, destination, archive_transfer, *, progress, history):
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
    for key in ("training_snapshot", "discovery_events", "qualification_membership",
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
    report = dict(operation="activate", source=source.receipt,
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
    installed = dict(summary, save_generation=1, catalog_reference=str(target.catalog.resolve()))
    report["installation"] = dict(configuration=target.configuration,
                                  summary=hashlib.sha256(encode(installed)).hexdigest())
    if source.reporting:
        report["reporting"] = source.reporting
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
    copied, pins = 0, {}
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
        stamp = matching._stamp(dest)
        if state.RecoveryPoints.digest(dest) != expected or stamp != matching._stamp(dest):
            raise ValueError("source changed while retaining rollback evidence")
        pins[str(dest.relative_to(stage))] = stamp
    # Sync all newly introduced ancestor links from the leaves up.
    migration_stage.sync_tree(stage/"history")
    fsync_directory(stage)
    progress.update(copied, total, unit="bytes", final=True)
    return pins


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
    with migration_source.read(path, progress) as saved:
        if saved.receipt["generation"] != 1:
            raise ValueError("migration destination has advanced")
        migration_stage.install_seal(path, report)
        _installation_mailbox(path, catalog, report)
        if (saved.configuration != report["installation"]["configuration"]
                or hashlib.sha256(encode(saved.summary)).hexdigest() != report["installation"]["summary"]):
            raise ValueError("changed migration destination summary")
        observed = _reconcile(saved, saved.bundle)
        if (saved.evidence is None or saved.evidence.report != report["storage"]["inventory"]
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
            with archive_reader.stopped(destination), locked_directory(destination):
                if ("stage" in report and report["stage"]["catalogs"] != migration_stage.pins(source, catalog, progress)):
                    raise ValueError("changed catalog during completed retry")
                migration_source.unchanged(source)
                _check_stage_inputs(report, stage_stamps)
                _installation_mailbox(destination, catalog, report)
                if before != _protected_install(destination):
                    raise ValueError("changed migration destination during retry")
                os.fsync(directory)
            return actual
        if partial.exists() or partial.is_symlink():
            pins = _protected_install(partial)
            _compatible(partial, catalog, report, progress)
        elif staged is None:
            return None
        else:
            pins = _retained(source, staged, progress)
            migration_stage.install_seal(staged, report, create=True)
            progress.check("install_receipt", 2*len(encode(report)))
            write_marker(staged / "migration.json", report)
            migration_stage.sync_tree(staged)
            staged.rename(partial)
            fsync_directory(staged.parent)
            os.fsync(directory)
        points = state.RecoveryPoints(partial)
        head = points._marker(points._records(strict=True)[0])
        size = checkpoint_pages.image_size(points.work_path(head), header=head.get("ranges"))
        progress.guard.protect(work=size, temp=size, python_temp=size)
        progress.guard.check("fresh_restore", dict(work=2*size, temp=size, python_temp=size))
        progress.begin("fresh_restore")
        migration_stage.install_seal(partial, report)
        _installation_mailbox(partial, catalog, report)
        protected = _protected_install(partial)
        if any(protected.get(name) != stamp for name, stamp in pins.items()):
            raise ValueError("changed retained migration evidence")
        verified = _verify(catalog, partial, report["expected"])
        # A restoring child needs the exclusive publisher lock. Reacquire
        # both locks afterwards and keep them through the atomic rename.
        with archive_reader.stopped(partial) as lock, locked_directory(partial):
            if ("stage" in report and report["stage"]["catalogs"] != migration_stage.pins(source, catalog, progress)):
                raise ValueError("changed catalog before publication")
            migration_source.unchanged(source)
            migration_stage.install_seal(partial, report)
            _installation_mailbox(partial, catalog, report)
            if state.RecoveryPoints(partial).next_generation() != 2:
                raise ValueError("private installation advanced")
            _check_stage_inputs(report, stage_stamps)
            if protected != _protected_install(partial):
                raise ValueError("changed migration dependency during restore")
            archive_reader.check_stopped(partial, lock=lock)
            partial.rename(destination)
            os.fsync(directory)
        return verified


def history(root):
    """Locate original, non-additive epochs after relocation. Recheck the outer inventory first."""
    root = Path(root).resolve()
    with migration_source.read(root) as current:
        if current.evidence is None:
            raise ValueError("expected an installed migration")
        migration_source.installed_assets(current, verify=True)
        epochs = []
        parent = current.receipt["epoch"]
        prior = root
        while parent:
            raw = (prior/"migration.json").read_bytes()
            report = json.loads(raw)
            digest = report.pop("digest")
            if (evidence.receipt_key(migration_stage.DOMAIN, encode(report)) != digest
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
        migration_source.unchanged(current)
        return dict(active=current.receipt["epoch"], retained=epochs, additive=False)


def _build_stage(source, target, stage, destination, catalogs, *, archive_transfer,
                 rows, shard_groups, workers, progress, resume, fault, stack):
    """Single ordered publication owner for new and resumed compact imports."""
    from . import migration_evidence
    from .evidence_store import SHARD_GROUPS

    settings = migration_stage.storage_settings(rows or 128, shard_groups or SHARD_GROUPS)
    context = dict(destination=str(destination), stage=str(stage), catalogs=catalogs,
                   archive_transfer=archive_transfer, state=str(source.root))
    if source.reporting:
        context["reporting"] = source.reporting
    # Check every resumed occurrence against the inherited block list.
    with compact.publication_transaction(target.db):
        rewrite_failures.inherit_quarantine(source, target)
    history, inventory, scratch, verified_image_stamp = migration_evidence.build(
        source, target, stage, context, settings, progress, workers, resume, fault, stack)
    from .migration_finish import finish
    finish(source, target, scratch, inventory, progress, fault, verified_image_stamp)
    report, summary = _prepare(source, target, destination, archive_transfer, progress=progress, history=history)
    report["storage"] = dict(**settings, inventory=inventory)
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
    saved, = target.db.execute("SELECT summary FROM training_status").fetchone()
    if hashlib.sha256(saved.encode()).hexdigest() != report["installation"]["summary"]:
        raise ValueError("installed summary differs from reviewed continuation")


def _seal_preview(source, catalog, catalogs, stage, work, summary, report, scratch, progress, fault):
    from . import migration_evidence

    if report["pending"]["blockers"]:
        raise ValueError(f'blocked migration: {report["pending"]["blockers"]}')
    if catalogs != migration_stage.pins(source, catalog, progress):
        raise ValueError("changed inputs during staged preview")
    fault("before_seal")
    migration_evidence.freeze(scratch, report)
    migration_source.unchanged(source)
    def final_check():
        migration_source.unchanged(source)
        if migration_stage.pins(source, catalog, progress) != catalogs:
            raise ValueError("changed catalog before publication")

    stamps = migration_stage.seal(stage, work, source, summary, report, catalogs, progress, final_check=final_check)
    fault("after_seal")
    migration_evidence.discard(scratch, report, stamps=stamps, fault=fault)
    fault("sealed")


def _census(source, catalog, guard, options, progress):
    catalogs = migration_stage.pins(source, catalog, progress)
    estimate = migration_capacity.assess(source, catalog, guard, **options)
    estimate["authenticated_inputs"] = hashlib.sha256(encode([source.assets, catalogs])).hexdigest()
    if catalogs != migration_stage.pins(source, catalog, progress):
        raise ValueError("changed catalog during census")
    migration_source.unchanged(source)
    return estimate, catalogs


def migrate(state_path, catalog_path, destination_path, digest=None, *, stage=None,
            estimate=False, resume=False, inspect_only=False, rows=None, shard_groups=None,
            **options):
    operation = migration_request.validate(
        state_path, catalog_path, destination_path, digest, stage=stage, estimate=estimate,
        resume=resume, inspect_only=inspect_only, rows=rows, shard_groups=shard_groups,
        **options)
    return _execute(operation, **options)


def _execute(operation, *, archive_transfer=None, previous_catalog=None, workers=None,
             progress=False, reserve_bytes=0, fault=lambda point: None, template_count=None):
    """Authenticate under lock, then estimate, prepare, inspect or install."""
    root, catalog, destination = operation.source, operation.catalog, operation.destination
    stage, digest = operation.stage, operation.digest
    rows, shard_groups = operation.rows, operation.shard_groups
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
    guard = migration_capacity.guard_for(root, catalog, destination, stage, reserve_bytes, previous_catalog)
    progress.guard = guard
    progress.role = "work" if digest is not None else "preview"
    with migration_source.read(root, progress, template_count=template_count) as source, ExitStack() as stack:
        if not source.staged_source:
            raise ValueError("expected a fresh current run or installed evidence")
        migration_source.predecessor(source, previous_catalog, destination)
        migration_capacity.scratch_paths(source.previous_root)
        stage = migration_stage.location(stage, source, catalog, destination,
                                         creating=digest is None, inspect_only=True)
        capacity_options = dict(rows=rows, shard_groups=shard_groups)

        if estimate:
            migration_source.installed_assets(source, verify=False)
            progress.begin("estimate")
            forecast, catalogs = _census(source, catalog, guard, capacity_options, progress)
            if source.reporting:
                forecast["reporting"] = source.reporting
            return forecast
        early = migration_capacity.blockers(source)
        if early:
            if digest is not None:
                raise ValueError(f"blocked migration: {early}")
            return dict(operation="activate", status="blocked",
                        pending=dict(blockers=early), rollback=dict(assets=source.assets),
                        advice="drain work or cancel pending requests, save and preview again")
        migration_source.installed_assets(source, verify=True)
        if digest is None:
            rollback = sum((root / name).stat().st_size for name in source.assets)
            required = Counter(work=rollback)
            required[progress.role] += migration_capacity.CHUNK
            guard.check("preparation", required)
            forecast, catalogs = _census(source, catalog, guard, capacity_options, progress)
            progress.load_forecast(forecast, resume)
            progress.begin("capacity", forecast=forecast)
            if forecast["conversion"] == "insufficient":
                raise ValueError("insufficient space for staged conversion, run --estimate for device limits")
            ensure_durable_directory(stage.parent)
        if not inspect_only:
            # Reserve history belongs to the workspace. It cannot change the
            # program, scientific digest, or approval of an immutable stage.
            owner = hashlib.sha256(encode([str(root), str(stage), str(destination), str(catalog)])).hexdigest()
            guard.bind(stage.with_name("." + stage.name + ".reserve.json"), owner,
                       required=resume or digest is not None)
        if digest is not None and not inspect_only:
            ensure_durable_directory(destination.parent)
        reuse = operation.reviewed
        if reuse:
            fsync_directory(stage.parent)
            stack.enter_context(locked_directory(stage, shared=True))
            stack.enter_context(verified_files())
            report, stamps = migration_stage.approved(stage, source, catalog, destination, digest,
                                                      archive_transfer, progress, source.reporting)
            if inspect_only:
                progress.stage_stamps = stamps
                return report
            _check_approval(report, digest)
            # Retry a completed or interrupted activation before copying work.
            installed = _install(source, catalog, None, destination, report, progress, stage_stamps=stamps)
            if installed is not None:
                progress.begin("installed")
                return dict(report, reconciled=installed)
        parent = destination.parent if reuse else stage.parent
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
            else:
                report, summary, scratch = _build_stage(
                    source, target, stage, destination, catalogs, archive_transfer=archive_transfer,
                    rows=rows, shard_groups=shard_groups, workers=workers,
                    progress=progress, resume=resume, fault=fault, stack=stack)
            if digest is not None:
                _publish_pair(source, target, report, summary, digest, progress)
        if digest is None:
            _seal_preview(source, catalog, catalogs, stage, work, summary, report, scratch, progress, fault)
            progress.begin("preview_complete", last_committed_ordinal=report["historical"]["events"])
            return report
        report["reconciled"] = _install(source, catalog, work, destination, report, progress,
                                         stage_stamps=stamps)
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
                     template_count=args.template_count, resume=args.resume)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    print(json.dumps(_validate_restore(*sys.argv[1:])))
