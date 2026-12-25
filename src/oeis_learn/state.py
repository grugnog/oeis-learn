"""Verified representatives and generation-scoped archive reads."""

import hashlib
import json
import os
import pickle
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

import torch

from . import _native, checkpoint_pages, qualification
from .archive_reader import immutable_image, require_current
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
    record, reasons = points.record()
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
    escalating = json.loads(group.policy)[1] == "prefix-fuel/v1"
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
        # A partially lost search must not be mistaken for an older
        # scoring-only bundle, even when both RNG and cursor are absent.
        training = (bool({"rng", "catalog_order_cursor", "best_visible"} & bundle.keys())
                    or "jobs" in search or {"training_metrics", "sequences_solved"} <= summary.keys())
        if training and not {"learner", "rng", "catalog_order_cursor", "pending_search",
                             "best_visible"} <= bundle.keys():
            raise ValueError("incomplete search checkpoint")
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

    def _select(self, generation=None, *, require_learner=True, before=None, restoring=False, rejected=()):
        # Search state can reject a structurally sound pair after we return it.
        # Keep those reasons even if there are no older markers to try.
        reasons = list(rejected)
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
                    with checkpoint_pages.readable(image) as path_to_db, closing(immutable_image(path_to_db)) as db:
                        self._check_training(db, row, saved)
            except (torch.OutOfMemoryError, torch.AcceleratorError):
                # A transient allocation failure must not rewind a valid run.
                raise
            except self._damaged as exc:
                # The marker name is validated by _records. Use its generation
                # even when the contents cannot be trusted or decoded.
                reasons.append((int(path.name[:16]), str(exc)))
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

    def restore(self, db, expected, *, before=None, projection=None, rejected=()):
        from .publication import Publisher

        while True:
            row, saved, rejected = self._select(before=before, restoring=True, rejected=rejected)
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
