"""Import a stopped discovery publication without running a search or a check."""

import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

import torch

from . import (
    _native, archive_reader, attribution, compact, evidence, learning,
    matching, novelty, publication, qualification, state, training_snapshot,
)
from .evaluation import CurrentArchive
from .tested import encode
from .timing import RecoveryTimer


@dataclass
class Source:
    root: Path
    db: sqlite3.Connection
    receipt: dict
    bundle: dict
    summary: dict
    assets: dict
    history: sqlite3.Connection | None = None
    publisher: publication.Publisher | None = None


def _asset(source, relative):
    path = source.root / relative
    if path.is_symlink() or not path.resolve().is_relative_to(source.root):
        raise ValueError(f"redirected source asset {relative}")
    source.assets[str(relative)] = state.RecoveryPoints.digest(path)
    return path


def _format6(root, stack):
    db = stack.enter_context(closing(archive_reader.open_reader(root, immutable=True)))
    latest = archive_reader.latest(db)
    if not latest:
        raise ValueError("no completed publication to migrate")
    generation, _ = latest
    receipt, summary, filename = archive_reader.publication(db, generation)
    count, maximum = db.execute("SELECT count(*),max(id) FROM generations").fetchone()
    if count != maximum or count != generation or filename != f"generation-{generation:08d}.pt":
        raise ValueError("incomplete format-6 save, restore it with its producing revision first")
    bundle = state.load_checkpoint(root / filename, receipt["checkpoint_digest"])
    source = Source(root, db, dict(receipt, archive_format=6, epoch=0), bundle, summary, {})
    _asset(source, "archive.sqlite")
    _asset(source, filename)
    counts, membership = db.execute("SELECT counts,membership FROM generations WHERE id=?", (generation,)).fetchone()
    if (bundle.get("format") != archive_reader.FORMAT or bundle.get("archive_format") != 6
            or bundle.get("generation") != generation or bundle.get("revision") != receipt["catalog_revision"]
            or bundle.get("withdrawal") or bundle.get("rebuild_inventory") or summary.get("rebuild_inventory")
            or summary["qualification_policy"] != qualification.POLICY
            or state.timed_summary(json.loads(counts), summary["elapsed_seconds"]) != summary
            or sum(bundle["best_visible"].values()) != summary["visible_terms_matched"]
            or any(bundle.get(key) != summary.get(key) for key in ("clean_source", "rebuild_source"))):
        raise ValueError("incompatible format-6 checkpoint or summary")
    state.ArchivedEvidence(db).validate_members(generation)
    qualification.admission_order(db, generation, bundle)
    manifest = db.execute("SELECT digest FROM qualification_manifests WHERE generation=?", (generation,)).fetchone()
    if membership != bundle["membership_digest"] or manifest != (bundle["qualification_membership"],):
        raise ValueError("incompatible saved discovery or qualification membership")
    if summary.get("training_seal"):
        rows = _native.training_seal(db, "{}")
        seal = hashlib.sha256(f'{training_snapshot.VERSION}/{receipt["checkpoint_digest"]}/{rows}'.encode())
        if seal.hexdigest() != summary["training_seal"]:
            raise ValueError("changed training seal")
    model = f"model-{generation:08d}.pt"
    if (root / model).exists():
        archived = torch.load(_asset(source, model), weights_only=True, map_location="cpu")
        state.check_model_receipt(archived, receipt, summary.get("compact_weights_sha256"))
    lineage = Path("history/lineage.sqlite")
    if (root / lineage).exists():
        source.history = stack.enter_context(closing(archive_reader.immutable_image(_asset(source, lineage))))
    return source


def _current(root, stack):
    points = state.RecoveryPoints(root)
    row, reasons = points.record()
    if reasons:
        raise ValueError("recover the damaged current save before activating a new epoch")
    # A private scratch image lets Publisher verify its projections without
    # ever obtaining a write handle to a saved content-addressed segment.
    db = stack.enter_context(closing(sqlite3.connect("", isolation_level=None)))
    config = row["inputs"]["configuration"]
    _, saved, _ = points.restore(db, config)
    epoch, = db.execute("SELECT epoch FROM discovery_epoch").fetchone()
    publisher = publication.Publisher(db, config["snapshot"], epoch=epoch)
    if publisher.verify() != row["inputs"]["roots"]:
        raise ValueError("changed active publication roots")
    summary = saved["summary"]
    receipt = dict(generation=row["generation"], checkpoint_digest=row["learner"], epoch=epoch,
                   archive_format="current", snapshot=config["snapshot"],
                   **{k: summary.get(k) for k in ("catalog_revision", "run_id", "model_version", "source_revision")})
    source = Source(root, db, receipt, saved["bundle"], summary, {}, publisher=publisher)
    for name in (row["learner"], row["work"], points._records()[0].name):
        _asset(source, Path("recovery") / name)
    if (root / "requests.sqlite").exists():
        with closing(archive_reader.immutable_image(_asset(source, "requests.sqlite"))) as inbox:
            # The command inbox is durable independently of the publisher.
            # Compare against the *saved* job states, never a live report.
            jobs = dict(db.execute("SELECT id,state FROM review_jobs")) if _has(db, "review_jobs") else {}
            waiting = 0
            for job, mode in inbox.execute("SELECT id,requested FROM requests WHERE requested!='canceled'"):
                if jobs.get(job) == "complete":
                    continue
                if (job == "follow-" + config["snapshot"] and mode == "running"
                        and summary.get("maintenance", {}).get("mode") == "follow"):
                    # The saved operator setting subscribes to the activated epoch.
                    continue
                waiting += 1
            receipt["outstanding_requests"] = waiting
    return source


@contextmanager
def _read(root):
    current = (root / "recovery").is_dir()
    if current and (root / "archive.sqlite").exists():
        raise ValueError("mixed archive formats in stopped source")
    with archive_reader.stopped(root, current=current), ExitStack() as stack:
        source = (_current if current else _format6)(root, stack)
        if source.db.execute("PRAGMA foreign_key_check").fetchone():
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
        novelty.verify_templates(source.bundle["random_proposals"], source.db, source.receipt["generation"])
        yield source


def _legacy_events(source):
    generation, revision = source.receipt["generation"], source.receipt["catalog_revision"]
    reader = compact.DirectReader(source.db, revision, RecoveryTimer())
    archived = state.ArchivedEvidence(source.db)
    rows = source.db.execute(compact.DIRECT_EVENTS, (generation, revision, generation))
    members = 0
    while batch := rows.fetchmany(128):
        reader.prefetch(batch)
        for row in batch:
            identity, gen, entry, representative, _, rule, _, wasm_id = row[:8]
            structure, payload = reader.read(row)
            members += representative
            wasm, assignment = reader.raw[wasm_id], payload["assignment"]
            rules, guest = archived.assets(rule)
            _native.validate_frozen(structure, assignment, wasm, payload["literals"])
            if json.loads(_native.tokens(structure)) != payload["target"]:
                raise ValueError("incompatible archived target")
            binding = dict(structure=structure, assignment=assignment, executable=dict(
                wasm=list(wasm), rules=rules, literals=payload["literals"]))
            try:
                history = compact.expand(payload.get("rewrite"), source.history)
            except compact.HistoryUnavailable:
                history = None
            data = dict(binding=binding, history=history, prompt=payload["prompt"],
                        qualification=payload["qualification"], rule=rule,
                        attempt=payload.get("attempt"), origin=payload.get("origin"),
                        guest_sha256=hashlib.sha256(guest).hexdigest())
            yield (identity, gen, entry, representative), data, guest, False
    if (members != source.summary["verified_structures"]
            or (members,) != source.db.execute("SELECT count(*) FROM discovery_members").fetchone()):
        raise ValueError("unreconciled archived representatives")


def _has(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() is not None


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

    where = ""
    if _has(db, "historical_audits"):
        where = "WHERE NOT EXISTS(SELECT 1 FROM historical_audits h WHERE h.verdict=v.id)"
        for row in db.execute("""SELECT id,generation,entry,representative,data,verdict
                              FROM historical_audits ORDER BY rowid"""):
            data, prior = json.loads(row[4]), row[5]
            if prior:
                record = source.publisher.verdict(prior)
                revoked = not db.execute("SELECT 1 FROM current_support WHERE verdict=?", (prior,)).fetchone()
                data.update(qualification=historical_check(prior, record), prompt=record["prompt"], revoked=revoked)
            yield row[:4], data, guest if data["guest_sha256"] == guest_id else b"", data.get("revoked", False)
    for identity, gen, representative, revoked in db.execute(f"""
            SELECT v.id,coalesce((SELECT min(generation) FROM membership_events WHERE verdict=v.id),0),
                   EXISTS(SELECT 1 FROM current_examples c WHERE c.verdict=v.id),
                   EXISTS(SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND kind='withdrawal')
            FROM recipient_verdicts v {where} ORDER BY v.rowid"""):
        record = source.publisher.verdict(identity)
        proposal = record["proposals"][0]
        data = dict(binding=record["binding"], prompt=record["prompt"], history=proposal["rewrite"],
                    origin=proposal["origin"], qualification=historical_check(identity, record), rule=record["rules"],
                    guest_sha256=proposal["rewrite"]["guest_sha256"], attempt=proposal,
                    revoked=bool(revoked))
        yield (identity, gen, record["entry"], representative), data, guest, revoked


def _reattest(target, source, identity, entry, data, check):
    """An attestation is a new receipt for the same executable, never a new fit."""
    batch = matching.FittedBatch(target.index, target.snapshot, rules=[], policy=target.configuration["policy"])
    batch.register(run=f"reattest/{identity}", cursor=0, entry=entry, origin=data["origin"] or attribution.historical(),
                   model_version=source.receipt["model_version"], solver="reattest",
                   policy="reattest/v1", rng_ref=identity, **data["binding"])
    group, = batch.start()
    if group.binding != data["binding"]:
        raise ValueError("attestation would change the selected executable")
    group.recipients = (entry,)
    qualification.restore_extension(group, entry, check, data["qualification"].get("possible_extension"))
    prepared = publication.prepare(group, {entry: check}, epoch=target.publisher.epoch)
    return target.publisher.publish(prepared)[entry]


def create_history(db):
    db.execute("""CREATE TABLE historical_audits(
        id TEXT PRIMARY KEY, generation INTEGER, entry TEXT, representative INTEGER,
        status TEXT, reason TEXT, prefix INTEGER, matched INTEGER, data TEXT, verdict TEXT)""")
    db.execute("CREATE INDEX audit_verdict ON historical_audits(verdict)")
    db.execute("CREATE INDEX audit_queue ON historical_audits(status,entry)")


def _rebuild(source, target, reader):
    db = target.db
    create_history(db)
    events = _active_events if source.publisher else _legacy_events
    reasons, statuses = Counter(), Counter()
    decisions = hashlib.sha256()
    for key, data, guest, revoked in events(source):
        identity, generation, entry, representative = key
        try:
            prompt = target.index.prompt(entry)
        except (KeyError, ValueError):
            prompt = None
        previous = data["qualification"]
        result = evidence.reassess(reader, entry, prompt, data["binding"], previous,
                                    previous_prompt=data["prompt"], previous_binding=data["binding"],
                                    guest=guest, history=data["history"], revoked=revoked)
        status, reason = result["status"], result["reason"]
        # Absence of an executable, its source or its original is a limitation
        # of this audit alone. Independent verified alternatives still count.
        if not prompt:
            status, reason = "unavailable", "prompt_unavailable"
        elif reason in {"incompatible_history", "changed_guest", "missing_selection", "changed_execution"}:
            status = "quarantined"
        verdict = None
        if status == "reusable":
            verdict = _reattest(target, source, identity, entry, data, result["check"])
        data.update(checkpoint=result.get("checkpoint"), coverage=result["coverage"])
        fields = (*key, status, reason, result["prefix"], previous["matched"], encode(data).decode(), verdict)
        db.execute("INSERT INTO historical_audits VALUES(?,?,?,?,?,?,?,?,?,?)", fields)
        decisions.update(encode(fields))
        reasons[reason] += 1
        statuses[status] += 1
    return dict(events=statuses.total(), classification=dict(statuses), reasons=dict(reasons),
                digest=decisions.hexdigest(), missing_originals=reasons["missing_history"],
                changed_splits=reasons["changed_split"], extensions=reasons["extension"] + reasons["legacy_cap"],
                quarantined=statuses["quarantined"])


def _pending(source, target):
    """Retain jobs that still reference the same visible input and solver."""
    bundle = source.bundle
    search = bundle["pending_search"]
    draws = search.get("pending_training_examples", 0)
    search["pending_training_examples"] = 0
    blockers = Counter()

    def same(entry, old):
        try:
            prompt = target.index.prompt(entry)
        except (KeyError, ValueError):
            return False
        return prompt and list(map(tuple, prompt)) == list(map(tuple, old))

    def refresh(prompt, label):
        if not same(prompt["entry"], prompt["terms"]):
            blockers[label] += 1
        else:
            prompt["revision"] = target.snapshot["revision"]

    if source.publisher:
        if source.receipt.get("outstanding_requests"):
            blockers["drain_or_cancel_requests"] = source.receipt["outstanding_requests"]
        if _has(source.db, "review_items"):
            active, = source.db.execute(
                "SELECT count(*) FROM review_items WHERE state IN ('sent','queued')").fetchone()
            if active:
                blockers["drain_or_cancel_review"] = active
        for table in ("work_items", "visible_delivery"):
            count, = source.db.execute(f"SELECT count(*) FROM {table}").fetchone()
            if count:
                blockers[f"drain_{table}"] = count
    loops = (bundle.get("loop_pool") or {}).get("records", ())
    for row in loops:
        if row[-1] or row[-2] is not None:
            blockers["drain_loop_probes"] += 1
    jobs = []
    fits = search.setdefault("ready_fits", [])
    previous = len(fits)
    for stage, job in search["jobs"]:
        refresh(job["prompt"], "pending_prompt_changed")
        job.setdefault("model_version", source.summary["model_version"])
        job.setdefault("origin", attribution.historical(job.get("proposal_source")))
        if stage in ("fast", "solver"):
            jobs.append((stage, job))
        elif stage in ("visible", "admit", "cross_admit"):
            fit = job["fit"]
            _native.validate_assignment(fit["structure"], fit["assignment"], fit["ground"],
                                        json.dumps(job["executable"]) if stage != "visible" else None)
            proposal = dict(run=source.receipt["run_id"], cursor=job["cursor"], entry=job["prompt"]["entry"],
                            origin=job["origin"], model_version=job["model_version"], solver=stage,
                            policy="converted-fit/v1", rng_ref=f'{source.receipt["run_id"]}/{job["cursor"]}',
                            structure=fit["structure"], assignment=fit["assignment"])
            if "executable" in job:
                proposal["executable"] = job["executable"]
            fits.append(proposal)
        else:
            blockers[f"drain_{stage}"] += 1
    search["jobs"] = jobs
    for job in search.get("transfer_ready", []):
        refresh(job["prompt"], "pending_transfer_changed")
    for pages in bundle["catalog_order_cursor"][3:]:
        for page in pages:
            for prompt, _ in page:
                refresh(prompt, "buffered_prompt_changed")
    if source.publisher and source.receipt["snapshot"] != target.snapshot["snapshot"] and previous:
        blockers["drain_ready_fits"] = previous
    changed = source.receipt["catalog_revision"] != target.snapshot["revision"]
    changed |= bool(source.publisher and source.receipt["snapshot"] != target.snapshot["snapshot"])
    # Retain visible correction candidates only under a proven unchanged split.
    # Parent snapshots without a prompt cannot establish that proof themselves.
    dropped = 0
    if changed:
        from . import retained
        from .timing import CoordinatorTiming

        parents, timing = {}, CoordinatorTiming(False)
        queries = """SELECT json_extract(data,'$.prompt') FROM historical_audits WHERE entry=? LIMIT 1"""
        for group in retained.batches(search, timing):
            for entry, values in group.items():
                row = target.db.execute(queries, (entry,)).fetchone()
                if row and same(entry, json.loads(row[0])):
                    parents[entry] = retained.Parents.from_checkpoint(len(json.loads(row[0])), *values)
                else:
                    dropped += 1
        for key in ("parents", "tied_parents"):
            search.pop(key, None)
        search.update(retained.capture(parents, timing))
        bundle["best_visible"] = {k: n for k, n in bundle["best_visible"].items() if k in parents}
        search.update(probed_layouts={}, milestones={}, coverage={}, decoded_history={})
    return dict(jobs=len(jobs), converted=len(fits)-previous, ready_fits=len(fits), blockers=dict(blockers),
                discarded_draws=draws if type(draws) is int else sum(draws), dropped_parents=dropped,
                transfers=len(search.get("transfer_ready", [])))


def _counts(db):
    entries, programs = db.execute("SELECT count(DISTINCT entry),count(*) FROM current_examples").fetchone()
    bindings, = db.execute("SELECT count(*) FROM current_support").fetchone()
    return dict(entries=entries, programs=programs, bindings=bindings)


def _continuation(bundle):
    """Bind optimizer state, continuation seeds and the exact pending order."""
    def encode_tensor(tensor):
        if isinstance(tensor, torch.Tensor):
            octets = tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
            return [str(tensor.dtype), list(tensor.shape), hashlib.sha256(bytes(octets.tolist())).hexdigest()]
        if isinstance(tensor, bytes):
            return {"bytes": hashlib.sha256(tensor).hexdigest()}
        raise TypeError("unrecognized learner continuation")

    data = [bundle["learner"]["optimizer"], bundle["rng"], bundle["catalog_order_cursor"],
            bundle["pending_search"], bundle.get("allocation")]
    raw = json.dumps(data, default=encode_tensor, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _reconcile(target, bundle):
    search = bundle["pending_search"]
    model = bundle["learner"]
    return dict(current=_counts(target.db), roots=target.publisher.verify(),
                model_version=model["version"], compact_weights_sha256=learning.compact_weights_digest(model),
                continuation=_continuation(bundle),
                jobs=len(search["jobs"]), ready_fits=len(search.get("ready_fits", ())),
                discarded=not search.get("pending_training_examples"),
                pending=target.ledger.pending(), audits=target.db.execute(
                    "SELECT count(*) FROM historical_audits").fetchone()[0])


def _prepare(source, target, destination, archive_transfer):
    revision = target.snapshot["revision"]
    db, bundle = target.db, source.bundle
    summary = source.summary.copy()
    allocation, transfer = state.restore_allocation(bundle, summary, bundle["rng"]["search"])
    bundle["allocation"] = allocation.snapshot()
    summary.update(discovery_policy=allocation.identity, allocation=allocation.report(),
                   independent_draw_rate=allocation.policy.independent_floor,
                   archive_transfer=transfer if archive_transfer is None else archive_transfer)
    with compact.publication_transaction(db):
        history = _rebuild(source, target, _native.CatalogReader(str(target.catalog)))
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)", source.db.execute(
            "SELECT period,digest FROM proposal_templates WHERE generation<=?", (source.receipt["generation"],)))
        step = summary["training_metrics"].get("optimizer_steps", 0)
        db.execute("UPDATE learning_state SET step=?,version=?", (step, summary["model_version"]))
        pending = _pending(source, target)
    target.refresh()
    historical = dict(**history, entries=summary["sequences_solved"], programs=summary["verified_structures"])
    reconciled = _reconcile(target, bundle)
    current = reconciled["current"]
    impact = dict(training_programs=max(0, historical["programs"] - current["programs"]),
                  donor_entries=max(0, historical["entries"] - current["entries"]))
    # The prior time series remains readable, but does not become a current
    # series by relabelling its capped tiers or carrying over its first events.
    summary["historical"] = {key: summary.pop(key) for key in (
        "discovery_events", "qualified_entries_by_band", "qualification_policy", "qualification_stop_reasons",
        "training_seal", "verification", "historical", "rewrite_metrics", "pending_rewrite_metrics",
        "current_discovery", "rewrite_checks", "rewrite_rules", "rewrite_guard", "comparison_rate")
        if key in summary}
    summary["historical"].update(historical)
    bundle.pop("training_snapshot", None)
    bundle.pop("discovery_events", None)
    bundle["loop_pool"] = None
    summary.update(qualification.current_progress(db, target.stats()))
    summary.update(target.rewrite_settings(), rewrite_checks=target.rewrite_report())
    summary["current_discovery"] = attribution.CurrentDiscovery(db).report()
    summary["discovery_events"] = attribution.DiscoveryEvents().summary()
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
    # Include the retained predecessor, the writable and pinned work images
    # and the prompt projection. This excludes future growth during training.
    work = db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
    assets = sum((source.root / path).stat().st_size for path in source.assets)
    prompts = sum(p.stat().st_size for p in (target.root / "prompts").iterdir() if p.is_file())
    report["storage_estimate_bytes"] = assets * 2 + 2 * work + prompts
    report["digest"] = evidence.receipt_key("migration/v1", encode(report))
    return report, summary


def _validate_restore(catalog, root):
    from .run import Run

    class Restore(Run):
        def start_workers(self, bundle, summary, pending, stopped, recovered):
            # Exercise normal search recovery right up to the dispatch boundary.
            # No proposal, worker, gradient or save belongs to the dry run.
            self.result = _reconcile(self.archive, bundle)

    # A saved follow policy takes effect on the operator's next launch.
    # Probing a staged publication must never enroll maintenance.
    run = Restore(catalog, root, "cpu", current=True, maintenance="off")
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


def _retained(source, stage):
    for relative, expected in source.assets.items():
        dest = stage / "history" / f'epoch-{source.receipt["epoch"]}' / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        with (source.root / relative).open("rb") as src, dest.open("xb") as out:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        if state.RecoveryPoints.digest(dest) != expected:
            raise ValueError("source changed while retaining rollback evidence")
        state.fsync_directory(dest.parent)


def _compatible(path, report):
    marker = path / "migration.json"
    if (path.is_symlink() or marker.is_symlink() or not marker.is_file()
            or marker.read_bytes() != encode(report)):
        raise ValueError("incompatible migration destination")
    for relative, expected in report["rollback"]["assets"].items():
        retained = path / "history" / f'epoch-{report["source"]["epoch"]}' / relative
        if (not retained.resolve().is_relative_to(path) or retained.is_symlink()
                or state.RecoveryPoints.digest(retained) != expected):
            raise ValueError("damaged retained migration evidence")


def _install(source, catalog, staged, destination, report):
    # Keep recovery commits unreachable at NEW until the independent process
    # has validated the complete publication. The rename is the activation.
    partial = destination.with_name("." + destination.name + ".migrating")
    directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
            _compatible(destination, report)
            with _read(destination) as saved:
                if saved.receipt["generation"] != 1:
                    raise ValueError("migration destination has advanced")
                if (saved.publisher.verify() != report["expected"]["roots"]
                        or _continuation(saved.bundle) != report["expected"]["continuation"]):
                    raise ValueError("changed migration destination")
            return report["expected"]
        if partial.exists() or partial.is_symlink():
            _compatible(partial, report)
        else:
            _retained(source, staged)
            with (staged / "migration.json").open("xb") as out:
                out.write(encode(report))
                out.flush()
                os.fsync(out.fileno())
            state.fsync_directory(staged)
            staged.rename(partial)
            os.fsync(directory)
        verified = _verify(catalog, partial, report["expected"])
        partial.rename(destination)
        os.fsync(directory)
        return verified
    finally:
        os.close(directory)


def migrate(state_path, catalog_path, destination_path, digest=None, *, archive_transfer=None):
    root, catalog = Path(state_path).resolve(), Path(catalog_path).resolve()
    destination = Path(destination_path)
    if destination.is_symlink():
        raise ValueError("refusing indirect migration destination")
    destination = destination.resolve()
    for pinned in (root, catalog):
        if destination.is_relative_to(pinned) or pinned.is_relative_to(destination):
            raise ValueError("migration destination overlaps pinned inputs")
    if digest is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
    with _read(root) as source, tempfile.TemporaryDirectory(
            dir=destination.parent if digest is not None else None) as directory:
        stage = Path(directory) / "import"
        with CurrentArchive(catalog, stage, epoch=source.receipt["epoch"] + 1) as target:
            report, summary = _prepare(source, target, destination, archive_transfer)
            if digest is None:
                return report
            if report["digest"] != digest:
                raise ValueError("preview digest does not match operation, publication or inputs")
            if report["pending"]["blockers"]:
                raise ValueError(f'resume the source and drain blocked work first: {report["pending"]["blockers"]}')
            target.publish(source.bundle, summary, lambda: summary["elapsed_seconds"])
        report["reconciled"] = _install(source, catalog, stage, destination, report)
        return report


def command(args):
    result = migrate(args.state, args.catalog, args.destination, args.apply, archive_transfer=args.archive_transfer)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    print(json.dumps(_validate_restore(*sys.argv[1:])))
