"""Verified representatives and generation-scoped archive reads."""

import hashlib
import json
import os
import pickle
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack, closing, contextmanager, nullcontext
from pathlib import Path

import torch

from . import _native, checkpoint_pages, qualification
from .archive_reader import require_current
from .learning import compact_model, compact_weights_digest
from .timing import CoordinatorTiming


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


def saved_status(state, entry=None):
    points = RecoveryPoints(state)
    if not points._records():
        return {"save_generation": None}
    with points._select() as (record, publisher, reasons, _):
        db = publisher.db
        summary = points.reconcile_clock(record, json.loads(
            db.execute("SELECT summary FROM training_status").fetchone()[0]))
        summary.update(checkpoint_digest=record["work"], recovery_warnings=reasons)
        if entry:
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
        selected, trace = rewrite.select_bound(
            source, assignment, package, _native.guest_bytes(), rules=proof["rules"][1])
        if (trace["original"] != history["original"] or trace["version"] != history["version"]
                or trace["trace"] != history["trace"] or selected != proof["binding"]
                or history["selected"] != selected):
            raise ValueError("saved selection differs from rebuilt original")
        proposal["rewrite"]["selected"] = selected


def _replay_check(verifier, group, entry, check):
    probes = [(entry, s["ordinal"]) for s in check.get("sparse", ())]
    escalating = json.loads(group.policy)[1] == _native.PREFIX_FUEL
    cursor = verifier.start(group, escalating=escalating, exclusive=True,
                            allowance=check.get("allowance", 0), probes=probes)
    while True:
        delta = cursor.advance(256)
        if entry in delta["checks"]:
            return delta["checks"][entry]
        if not delta["pending"] or not (delta["positions"] or delta["new_calls"]):
            raise ValueError("recipient replay made no progress")


def replay(catalog, state, entry, *, generation=None):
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
    summary["new_full_solves_per_hour"] = total * 3600 / seconds if seconds else 0.
    return summary


class RecoveryUnavailable(ValueError):
    """The caller must restore these inputs or use a compatible revision."""


class NoValidRecoveryPoint(ValueError):
    """Every publication in the requested generation range was absent or damaged."""


class RecoveryPoints:
    """Publish the application bundle and the single writer's database together.

    Only a durable, digest-addressed commit makes a generation selectable.
    Unacknowledged lease state in the saved database is recovered on open.
    """

    _damaged = (OSError, ValueError, RuntimeError, KeyError, IndexError, AttributeError,
                TypeError, OverflowError, EOFError, sqlite3.DatabaseError, pickle.UnpicklingError)

    def __init__(self, root, *, timing=None):
        require_current(root)
        self.root = Path(root) / "recovery"
        self.timing = timing or CoordinatorTiming()
        self.range_workers = 1  # Only disposable storage trials select two.
        self.split = False
        self.range_fault = lambda point: None
        # A rejected head still reserves its number, but cannot be the parent.
        self.head = None
        self.evidence = None

    @staticmethod
    def digest(path):
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def _records(self, *, strict=False):
        if self.root.is_symlink():
            raise ValueError("indirect recovery directory")
        try:
            # glob suppresses directory read errors. A denied directory is
            # not evidence that this is a new study.
            markers = []
            for path in self.root.iterdir():
                if re.fullmatch(r"[0-9]{16}-[0-9a-f]{64}\.commit", path.name):
                    markers.append(path)
                elif strict and path.name.endswith(".commit"):
                    raise ValueError("unexpected recovery marker")
            return sorted(markers, reverse=True)
        except FileNotFoundError:
            return []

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

    def learner_path(self, row):
        """The digest authenticates the same serialized bytes in either physical slot."""
        key = row["learner"]
        return self.root / (key + ".replica" if row.get("learner_replica") else key)

    def _pair_learner(self, row, staging):
        """Alternate verified files for identical adjacent bundles, including review-only saves."""
        head = self.head
        if not head.get("learner_replica"):
            row["learner_replica"] = True
        key = row["learner"]
        source, target = self.learner_path(head), self.learner_path(row)
        if source.is_symlink() or self.digest(source) != key:
            raise ValueError("changed recovery learner")
        if target.is_symlink():
            raise ValueError("indirect learner replica")
        if target.exists() and not source.samefile(target) and self.digest(target) == key:
            return
        # Use an independent write, never a hard link or copy-on-write clone.
        # Repair a missing or damaged alternate only from verified bytes.
        pending = staging / "replica"
        with source.open("rb") as reader, pending.open("xb") as writer:
            shutil.copyfileobj(reader, writer, 1 << 20)
            writer.flush()
            os.fsync(writer.fileno())
            if self.timing.enabled:
                self.timing.counters["bundle_written_bytes"] += writer.tell()
        if self.digest(pending) != key:
            raise ValueError("changed learner during replication")
        os.replace(pending, target)

    @staticmethod
    def _check_inputs(inputs):
        # Even the earliest format-1 work images identify a snapshot and
        # all three roots. Check structure before comparing caller settings.
        config = inputs.get("configuration")
        roots = inputs.get("roots")
        if (not isinstance(config, dict) or not isinstance(config.get("snapshot"), str)
                or not re.fullmatch("[0-9a-f]{64}", config["snapshot"]) or not isinstance(roots, dict)
                or type(roots.get("generation")) is not int or roots["generation"] < 0
                or not {"evidence", "membership", "learning"}.issubset(roots)):
            raise ValueError("missing recovery configuration or membership roots")

    def save(self, db, manifest, bundle, *, summary=None, reuse_learner=False):
        self._check_inputs(manifest)
        if db.in_transaction:
            raise RuntimeError("cannot checkpoint a partially published slice")
        ensure_durable_directory(self.root)
        records = self._records()
        n = int(records[0].name[:16]) + 1 if records else 1
        parent = [self.head["generation"], self.head["work"]] if self.head else None
        record = dict(format=1, generation=n, parent=parent, inputs=manifest)
        if summary is not None:
            record["summary"] = json.loads(json.dumps(summary, allow_nan=False))
        from .training_snapshot import step_coverage

        with self.timing.span("verify_live_steps"):
            coverage = step_coverage(db)
        if coverage is not None:
            record["step_history"] = coverage
        elif self.head and "step_history" in self.head:
            raise ValueError("lost learning step history")
        version = (summary or {}).get("model_version")
        observer = bundle.get("bundle", {}).get("random_proposals") or {}
        report = (summary or {}).get("random_proposals") or {}
        if ("template_method" in observer or "template_variety" in observer
                or "estimated_canonical_submissions" in report or "variety" in report):
            from .novelty import Novelty

            Novelty.restore(observer, report)
        model = bundle.get("bundle", {}).get("learner")
        if model is not None and model["version"] != version:
            raise ValueError("learner version differs from checkpoint")
        with ExitStack() as stack:
            staging = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=self.root)))
            split = self.split or self.head and "ranges" in self.head
            stack.enter_context(checkpoint_pages.pin(self.root))
            if self.evidence is not None or self.head and "evidence" in self.head:
                from .evidence_snapshots import pair

                with self.timing.span("evidence_pair"):
                    copied, reused = pair(db, self.root, self.head, self.evidence, record, staging)
                    if self.timing.enabled:
                        self.timing.counters["evidence_written_bytes"] += copied
                        self.timing.counters["evidence_reused_bytes"] += reused
            with self.timing.span("freeze_ledger"):
                token = db.freeze(n, version)
                stack.callback(db.thaw, token)
            with self.timing.span("sqlite_backup"):
                db.backup_to(staging / "work", token)
            if split:
                from .evidence_snapshots import tail

                # The live owner rejects every query until thaw. Read the
                # boundary from exactly the backup being sealed.
                with closing(_native.Store(staging / "work", readonly=True, immutable=True)) as frozen:
                    record["tail"] = tail(frozen)
                # Alternate from the actual fallback, even when an unreadable
                # generation reserved a number between this pair.
                slot = 1-self.head["ranges"]["slot"] if self.head and "ranges" in self.head else 0
                with self.timing.span("archive_ranges"):
                    record["work"], record["ranges"] = checkpoint_pages.freeze(
                        staging/"work", self.root, slot, self.range_workers, self.range_fault, timing=self.timing)
            else:
                record["work"] = self._install(staging / "work")
            # Old archives with an embedded summary need a one-time rewrite.
            if reuse_learner and self.head and "summary" in self.head:
                record["learner"] = self.head["learner"]
            else:
                path = staging / "learner"
                with self.timing.span("serialize_bundle"):
                    torch.save(bundle, path)
                if self.timing.enabled:
                    self.timing.counters["bundle_written_bytes"] += path.stat().st_size
                record["learner"] = self._install(path)
            if self.head and self.head["learner"] == record["learner"]:
                with self.timing.span("bundle_replica"):
                    self._pair_learner(record, staging)
            if summary is not None and (model := bundle["bundle"].get("learner")) is not None:
                with self.timing.span("compact_weights"):
                    if self.head and self.head["learner"] == record["learner"] and "compact_weights_sha256" in self.head:
                        record["compact_weights_sha256"] = self.head["compact_weights_sha256"]
                    else:
                        record["compact_weights_sha256"] = compact_weights_digest(model)
            with self.timing.span("rotate"):
                if split:
                    self.range_fault("before_rotation")
                retire = self._compact(record, staging)
            # Sample after both large images are installed. The commit carries
            # the final interval without rewriting either image.
            if getattr(self, "clock_at_commit", None):
                record["discovery_clock"] = self.clock_at_commit()
            with self.timing.span("commit_generation"):
                if split:
                    self.range_fault("before_marker")
                marker = staging / "commit"
                raw = json.dumps(record, allow_nan=False, sort_keys=True).encode()
                name = db.prepare_marker(token, marker, raw)
                fsync_directory(self.root)
                if split:
                    self.range_fault("marker_synced")
                os.replace(marker, self.root / name)
                fsync_directory(self.root)
            self.head = record
        # Never upgrade a reader's shared lock in place. Recheck the whole
        # inventory after taking the exclusive lock on this side of commit.
        if retire:
            try:
                with self.timing.span("retire"), checkpoint_pages.pin(self.root, exclusive=True):
                    history = self.history()
                    if history[-1][1] != record:
                        raise ValueError("changed recovery head")
                    self._retire(history, set(retire))
            except self._damaged as exc:
                print(f"Checkpoint cleanup deferred ({exc})", file=sys.stderr)
        return record

    def _compact(self, record, staging):
        """Prepare replacements, retaining two verified standalone pairs."""
        retire = []
        if not self.head or not self.head.get("parent"):
            return retire
        try:
            generation, work = self.head["parent"]
            with self.timing.span("verify_prior"):
                prior, _ = self.record(generation, require_learner=False)
            if prior["work"] != work:
                raise ValueError("changed checkpoint ancestry")
            # Prove that the new pair and its fallback are both readable
            # before making any predecessor dependent on shared ranges.
            with self.timing.span("verify_fallback"):
                previous, _ = self.record(self.head["generation"])
            if previous != self.head:
                raise ValueError("changed fallback checkpoint")
            with self.timing.span("verify_new"):
                learner = self._load_learner(record)
                with (checkpoint_pages.readable(self.root/record["work"], header=record.get("ranges")) as frozen,
                      closing(_native.Store(frozen, readonly=True, immutable=True)) as image):
                    self._verify_image(image, record, learner, self.head, None)
            if "ranges" not in prior and work not in (self.head["work"], record["work"]):
                path = self.root / work
                with self.timing.span("archive_ranges"):
                    if checkpoint_pages.archive(path, retire=False, workers=self.range_workers, timing=self.timing):
                        retire.append(path)
            old = self.learner_path(prior)
            if (old not in (self.learner_path(self.head), self.learner_path(record))
                    and "compact_weights_sha256" in prior and old.is_file()):
                self._export_model(prior, staging)
                retire.append(old)
        except self._damaged as exc:
            print(f"Kept historical checkpoint assets ({exc})", file=sys.stderr)
            return []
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
        path = self.learner_path(row)
        with self.timing.span("bundle_checks") if restoring else nullcontext():
            if path.is_symlink() or self.digest(path) != row["learner"]:
                raise ValueError("corrupt learner segment")
            if restoring and self.timing.enabled:
                self.timing.counters["recovery_bundle_bytes"] += path.stat().st_size
        with self.timing.span("deserialize_bundle") if restoring else nullcontext():
            # A status read can check the archive without copying every tensor.
            saved = torch.load(path, map_location="cpu", weights_only=True, mmap=not restoring)
        return self._learner_publication(row, saved)

    @staticmethod
    def _learner_publication(row, saved):
        """Read the summary from its authenticated marker or earlier learner segment."""
        if not isinstance(saved, dict):
            raise ValueError("invalid recovery bundle")
        if "summary" in row:
            if "summary" in saved or not isinstance(saved.get("bundle"), dict):
                raise ValueError("inconsistent learner publication")
            saved["summary"] = dict(row["summary"])
        elif "summary" not in saved:
            return saved  # Work-only checkpoints carry no training summary.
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
        from . import matching, novelty
        from .run import SearchRestore

        bundle, summary = saved["bundle"], saved["summary"]
        persisted = json.loads(db.execute("SELECT summary FROM training_status").fetchone()[0])
        if json.loads(json.dumps(summary)) != persisted:
            raise ValueError("inconsistent recovery summaries")
        config = row["inputs"]["configuration"]
        snapshot_id, epoch, membership = db.execute(
            "SELECT snapshot,epoch,generation FROM discovery_epoch").fetchone()
        entries, = db.execute("SELECT count(DISTINCT entry) FROM current_examples").fetchone()
        if (summary.get("catalog_snapshot", snapshot_id) != snapshot_id
                or summary.get("policy_epoch", epoch) != epoch
                or summary.get("membership_generation", membership) != membership
                or summary.get("sequences_solved", entries) != entries):
            raise ValueError("inconsistent learner and work membership")

        # The immutable projection contains the exact prompts used by the
        # learner, including the list of excluded cursor positions. A missing
        # projection is an input problem shared by every generation.
        with ExitStack() as stack:
            if projection is None:
                prompts = self.root.parent / "prompts"
                try:
                    snapshot = matching.read_projection(prompts, expected=config["snapshot"])
                    handle = stack.enter_context(matching.open_ranges(prompts, config["visible"]))
                    index = _native.CatalogIndex(handle, config["visible"]["digest"])
                except (FileNotFoundError, ValueError) as error:
                    raise RecoveryUnavailable(f"unavailable catalog projection: {error}") from error
            else:
                index, snapshot = projection
            if summary.get("catalog_revision", snapshot["revision"]) != snapshot["revision"]:
                raise ValueError("inconsistent catalog revision")
            search = bundle.get("pending_search", {})
            # A partially lost search must not be mistaken for an older
            # scoring-only bundle, even when both RNG and cursor are absent.
            training = (bool({"rng", "catalog_order_cursor", "best_visible"} & bundle.keys())
                        or "jobs" in search or {"training_metrics", "sequences_solved"} <= summary.keys())
            if training and not {"learner", "rng", "catalog_order_cursor", "pending_search",
                                 "best_visible"} <= bundle.keys():
                raise ValueError("incomplete search checkpoint")
            fits = search.get("ready_fits", [])
            if fits != []:
                seen = {job["cursor"] for _, job in search["jobs"]}
                matching.validate_ready_fits(db, index, snapshot, fits, summary["run_id"],
                                             bundle["catalog_order_cursor"][2], seen, summary["model_version"],
                                             (bundle.get("allocation") or {}).get("identity"),
                                             retry_seed=bundle.get("retry_seed"))
            if "learner" not in bundle:
                return
            model = bundle["learner"]
            with torch.random.fork_rng(devices=[]):
                probe = SearchRestore(db, row["generation"], index, snapshot, entries)
                if training:
                    rng = bundle["rng"]
                    if "retry_seed" in bundle:
                        restore_retry_seed(bundle, rng["search"])
                    restore_allocation(bundle, summary, rng["search"])
                    novelty.Novelty.restore(bundle.get("random_proposals"),
                                            summary.get("random_proposals")).attach(probe.archive)
                    probe.restore(bundle, summary, probe)
                else:
                    # A historical scoring bundle can omit search state.
                    probe.learner.restore(model, trained=bool(model["version"] and entries))
                if ("compact_weights_sha256" in row
                        and compact_weights_digest(model) != row["compact_weights_sha256"]):
                    raise ValueError("inconsistent compact learner digest")

    def _marker(self, path):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("indirect recovery marker")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != path.stem[17:]:
            raise ValueError("commit digest")
        row = json.loads(raw)
        if type(row["format"]) is int and row["format"] > 1:
            raise RecoveryUnavailable("unsupported recovery format, use its producing revision")
        if (type(row["format"]) is not int or row["format"] != 1 or type(row["generation"]) is not int
                or row["generation"] <= 0 or row["generation"] != int(path.stem[:16])):
            raise ValueError("invalid recovery point")
        self._check_inputs(row["inputs"])
        if (("ranges" in row) != ("tail" in row)
                or "ranges" in row and not isinstance(row["ranges"], dict)):
            raise ValueError("invalid recovery ranges")
        if "learner_replica" in row and row["learner_replica"] is not True:
            raise ValueError("invalid learner replica slot")
        for name in ("work", "learner"):
            if not re.fullmatch("[0-9a-f]{64}", row[name]):
                raise ValueError(f"invalid {name} address")
        return row

    def work_paths(self, row):
        """Enumerate in logical order. Repeated ranges denote repeated bytes."""
        work = self.root / row["work"]
        if "ranges" in row:
            return list(checkpoint_pages.segments(work, header=row["ranges"]))
        if work.is_symlink():
            raise ValueError("indirect recovery work")
        return [work] if work.is_file() else list(checkpoint_pages.segments(work))

    def history(self):
        """Only a complete, linear publication can authorize retirement or repack."""
        markers = self._records(strict=True)
        if not markers or int(markers[0].name[:16]) != len(markers):
            raise ValueError("incomplete recovery inventory")
        rows, previous = [], None
        for n, marker in enumerate(reversed(markers), 1):
            row = self._marker(marker)
            if row["generation"] != n or row.get("parent") != previous:
                raise ValueError("incomplete recovery ancestry")
            previous = [n, row["work"]]
            rows.append((marker, row))
        return rows

    def _retire(self, history, pending=None):
        """Release a superseded copy only after its replacement is readable."""
        recent = [row for _, row in history[-2:]]
        keep = {self.learner_path(row) for _, row in history if "compact_weights_sha256" not in row}
        for row in recent:
            keep.add(self.learner_path(row))
            keep.update(self.work_paths(row))
        retire = set()
        for _, row in history[:-2]:
            image = self.root / row["work"]
            learner = self.learner_path(row)
            if ("ranges" not in row and image not in keep and image.is_file()
                    and (pending is None or image in pending)
                    and (self.root / "pages" / (row["work"] + ".json")).exists()):
                checkpoint_pages.materialize(image)
                retire.add(image)
            if (learner not in keep and learner.is_file() and (pending is None or learner in pending)
                    and self._compact_path(row).exists()):
                self._read_compact(row, self._compact_path(row))
                retire.add(learner)
        if pending is not None and retire != pending:
            raise ValueError("changed recovery inventory")
        removed = 0
        try:
            for path in retire:
                removed += path.stat().st_size
                path.unlink()
        finally:
            fsync_directory(self.root)
        return removed

    def verified_history(self):
        """Verify an entire pinned inventory for cleanup or portable export.

        The caller holds a shared or exclusive pin over the whole walk. Do
        not reacquire it per generation while holding an exclusive lock.
        """
        history = self.history()
        keep, recent = set(), set()
        for i, (_, expected) in enumerate(reversed(history)):
            with self._select(expected["generation"], require_learner=i < 2, _pinned=True) as verified:
                row, publisher, _, _ = verified
                if row != expected:
                    raise ValueError("changed recovery inventory")
                paths = self.work_paths(row)
                keep.update(paths)
                if publisher.evidence is not None:
                    publisher.evidence.verify()
                    paths.extend(path for path, *_ in publisher.evidence.groups.files.values())
                learner = self.learner_path(row)
                if i < 2:
                    paths.append(learner)
                    if not recent.isdisjoint(paths) or any(path.stat().st_nlink != 1 for path in paths):
                        raise ValueError("expected independent recovery checkpoints")
                    recent.update(paths)
                elif learner.exists():
                    self._load_learner(row)
                else:
                    self._read_compact(row, self.scoring_path(row))
        if history != self.history():
            raise ValueError("changed recovery inventory")
        return history, keep

    def cleanup(self):
        """Incomplete profile clones, damaged assets and readers all defer cleanup."""
        try:
            with checkpoint_pages.pin(self.root, exclusive=True):
                history, keep = self.verified_history()
                reclaimed = checkpoint_pages.reclaim(self.root, keep) if "ranges" in history[-1][1] else 0
                return reclaimed + self._retire(history)
        except self._damaged:
            return None

    def _parent(self, row, markers):
        if row.get("parent") is None:
            return None
        generation, digest = row["parent"]
        if (type(generation) is not int or not 0 < generation < row["generation"]
                or not re.fullmatch("[0-9a-f]{64}", digest)):
            raise ValueError("invalid recovery parent")
        # A stopped profile may retain just its selected pair. A predecessor
        # that is also present must agree exactly, including its step prefix.
        prior = [p for p in markers if int(p.name[:16]) == generation]
        if not prior:
            return None
        if len(prior) != 1:
            raise ValueError("ambiguous recovery parent")
        try:
            parent = self._marker(prior[0])
        except ValueError:
            # Each image authenticates its entire history. Loss of its
            # fallback marker cannot make the independent head unreadable.
            # An intact but conflicting parent must still be rejected.
            if (not prior[0].is_symlink() and prior[0].is_file()
                    and self.digest(prior[0]) != prior[0].stem[17:]):
                return None
            raise
        if parent["work"] != digest:
            raise ValueError("changed recovery parent")
        for asset in ("ranges", "evidence"):
            if asset in parent and (asset not in row or parent[asset]["slot"] == row[asset]["slot"]):
                raise ValueError("recovery generations must use independent replicas")
        return parent

    def _verify_image(self, db, row, saved, parent, projection):
        from .publication import Publisher
        from .training_snapshot import verify_steps

        db.verify_ledger()
        if "ranges" in row:
            from .evidence_snapshots import tail

            if row.get("tail") != tail(db):
                raise ValueError("changed working tail")
        config = row["inputs"]["configuration"]
        snapshot, epoch = db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
        publisher = Publisher(db, snapshot, epoch) if snapshot == config["snapshot"] else None
        if publisher is None or publisher.verify() != row["inputs"]["roots"]:
            raise ValueError("changed membership at recovery")
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='replay_inputs'").fetchone():
            stored, = db.execute("SELECT config FROM replay_inputs").fetchone()
            if json.loads(stored) != config:
                raise ValueError("inconsistent recovery configuration")
        verify_steps(db, row, parent)
        if saved is not None and "summary" in saved:
            self._check_training(db, row, saved, projection)
        return publisher

    @contextmanager
    def _select(self, generation=None, *, require_learner=True, restoring=False, expected=None, projection=None,
                _pinned=False):
        """Keep the verified immutable image open until its reader or installer finishes."""
        from .allocation import PolicyChange

        reasons = []
        markers = self._records()
        numbers = Counter(int(p.name[:16]) for p in markers)
        for path in markers:
            n = int(path.name[:16])
            if generation is not None and generation != n:
                continue
            if numbers[n] > 1:
                if reasons[-1:] != [(n, "ambiguous recovery generation")]:
                    reasons.append((n, "ambiguous recovery generation"))
                continue
            with ExitStack() as stack:
                try:
                    row = self._marker(path)
                    if expected is not None and row["inputs"]["configuration"] != expected:
                        raise RecoveryUnavailable("checkpoint configuration or catalog changed")
                    parent = self._parent(row, markers)
                    if not _pinned:
                        stack.enter_context(checkpoint_pages.pin(self.root))
                    work = self.root / row["work"]
                    if ("ranges" not in row and not work.is_file()
                            and not (self.root / "pages" / (work.name + ".json")).is_file()):
                        raise ValueError("missing work segment")
                    image = stack.enter_context(checkpoint_pages.readable(work, header=row.get("ranges")))
                    if self.digest(image) != row["work"]:
                        raise ValueError("corrupt work segment")
                    saved = self._load_learner(row, restoring=restoring) if require_learner else None
                    source = stack.enter_context(closing(_native.Store(image, readonly=True, immutable=True)))
                    publisher = self._verify_image(source, row, saved, parent, projection)
                    publisher.evidence = None
                    if "evidence" in row:
                        from .evidence_snapshots import open_installed

                        publisher.evidence = stack.enter_context(open_installed(source, self.root, row))
                    elif source.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_session'").fetchone():
                        raise ValueError("missing checkpoint evidence reference")
                except (torch.OutOfMemoryError, torch.AcceleratorError, RecoveryUnavailable, PolicyChange):
                    raise
                except self._damaged as error:
                    # Missing advertised segments are demonstrable damage.
                    # Transient device, filesystem and SQLite failures are not.
                    if isinstance(error, OSError) and not isinstance(error, FileNotFoundError):
                        raise
                    if isinstance(error, sqlite3.OperationalError) and not str(error).startswith((
                            "no such table", "no such column", "malformed", "Query returned no rows")):
                        raise
                    reasons.append((n, str(error)))
                    continue
                # Drop mapped learner tensors before a long read. Caller errors
                # (including installation) must never select an older generation.
                if not restoring:
                    saved = None
                yield row, publisher, reasons, saved
                return
        raise NoValidRecoveryPoint(f"no valid recovery point: {reasons}")

    def evidence_paths(self, row):
        """Resolve only assets bound by the selected marker and its work image."""
        if "evidence" not in row:
            return []
        from .evidence_snapshots import open_installed

        with checkpoint_pages.readable(self.root / row["work"], header=row.get("ranges")) as image:
            if self.digest(image) != row["work"]:
                raise ValueError("corrupt work segment")
            with closing(_native.Store(image, readonly=True, immutable=True)) as db:
                with open_installed(db, self.root, row) as reader:
                    return [path for path, *_ in reader.groups.files.values()]

    def record(self, generation=None, *, require_learner=True):
        with self._select(generation, require_learner=require_learner) as (row, _, reasons, _):
            return row, reasons

    def scoring_path(self, row):
        path = self.learner_path(row)
        if not path.exists() and "compact_weights_sha256" in row:
            return self._compact_path(row)
        return path

    def scoring_model(self, record):
        """Load only the committed model at the requested generation, on CPU."""
        from .learning import Learner

        path = self.scoring_path(record)
        if not path.is_file():
            return None, None, None
        if path == self.learner_path(record):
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
        with self._select(generation, require_learner=generation is None) as (record, owner, _, _):
            yield record, owner

    @staticmethod
    def reconcile_clock(record, summary):
        if "discovery_clock" in record:
            summary["discovery_clock"] = record["discovery_clock"]
            if "current_discovery" in summary:
                summary.update(timed_summary(summary, summary["elapsed_seconds"]))
        return summary

    def restore(self, db, expected, *, projection=None):
        with self._select(restoring=True, expected=expected, projection=projection) as (row, owner, reasons, saved):
            db.restore_from(owner.db)
            if owner.evidence is not None:
                # Preserve the verified paths and stamps but start with a
                # closed footer on the independent live connection.
                from .evidence_store import Reader

                self.evidence = Reader.bind(db, owner.evidence)
        if "summary" in saved:
            self.reconcile_clock(row, saved["summary"])
        self.head = row
        return row, saved, reasons


def restore_retry_seed(bundle, seed_state):
    """Start the stream for future retries without consuming a search draw.

    A checkpoint predating this stream establishes it at the saved search
    position. An earlier job's own retry receipt remains independent.
    """
    if bundle and "retry_seed" in bundle:
        seed = bundle["retry_seed"]
        if not isinstance(seed, str) or not re.fullmatch("[0-9a-f]{64}", seed):
            raise ValueError("invalid subset retry seed")
        return seed
    return hashlib.sha256(json.dumps(seed_state, separators=(",", ":")).encode()).hexdigest()


def restore_allocation(bundle, summary, seed_state, archive_transfer=None):
    """Recover the exact proposal streams before opening any fit queues.

    First activation of a historical publication uses a deterministic seed
    derived from its saved search RNG without advancing that RNG.
    """
    from .allocation import Allocation, PolicyChange

    snapshot = (bundle or {}).get("allocation")
    if snapshot is None:
        allocation = Allocation(hashlib.sha256(repr(seed_state).encode()).hexdigest())
    else:
        allocation = Allocation.restore(snapshot)
        if (summary.get("allocation") != allocation.report()
                or summary.get("discovery_policy") != allocation.identity):
            raise ValueError("incompatible proposal policy receipt")
    if summary and "archive_transfer" in summary:
        saved = summary["archive_transfer"]
        if archive_transfer is not None and saved != archive_transfer:
            raise PolicyChange("use migrate --preview to change the saved archive transfer policy")
        archive_transfer = saved
    return allocation, bool(archive_transfer)
