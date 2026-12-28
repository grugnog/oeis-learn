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
from contextvars import ContextVar
from pathlib import Path

import torch

from . import _native, checkpoint_pages, qualification
from .archive_reader import require_current
from .learning import compact_model, compact_weights_digest
from .tested import encode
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
    if not points.has_publication():
        return {"save_generation": None}
    with points._select() as (record, publisher, reasons, _):
        db = publisher.db
        summary = points.reconcile_clock(record, json.loads(
            db.execute("SELECT summary FROM training_status").fetchone()[0]))
        summary.update(checkpoint_digest=record["work"], recovery_warnings=reasons)
        if entry:
            qualifications, audits, active = [], [], []
            for identity, membership in _entry_receipts(db, entry):
                proof = publisher.status_verdict(identity)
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
    cursor = 0
    while True:
        page = db.execute("""SELECT v.rowid,v.id, CASE
            WHEN EXISTS(SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
                THEN 'withdrawn'
            WHEN NOT json_extract(v.result,'$.eligible') THEN 'failed'
            WHEN EXISTS(SELECT 1 FROM current_examples e WHERE e.verdict=v.id) THEN 'active'
            ELSE 'support' END
        FROM recipient_verdicts v WHERE v.entry=? AND v.rowid>? ORDER BY v.rowid LIMIT 64""",
                          (entry, cursor)).fetchall()
        for cursor, identity, membership in page:
            yield identity, membership
        if len(page) < 64:
            break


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


_reads = ContextVar("recovery_authenticated_files", default=None)


@contextmanager
def verified_files(*, timing=None):
    """Reuse byte checks only while the caller holds one immutable cut."""
    if _reads.get() is not None:
        yield
        return
    token = _reads.set(({}, timing))
    try:
        yield
    finally:
        _reads.reset(token)


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size, st.st_nlink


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
        self.rejected = []
        self.evidence = None
        self._validated = {}

    @staticmethod
    def digest(path):
        active = _reads.get()
        if active is None:
            with path.open("rb") as f:
                return hashlib.file_digest(f, "sha256").hexdigest()
        cache, timing = active
        key = _stamp(path.stat())
        if key in cache:
            return cache[key]
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
            if key != _stamp(os.fstat(f.fileno())) or key != _stamp(path.stat()):
                raise ValueError("changed recovery asset during verification")
        if timing is not None and timing.enabled:
            timing.counters["verified_file_bytes"] += key[4]
            timing.counters["verified_files"] += 1
        cache[key] = digest
        return digest

    @property
    def receipt(self):
        return self.root.parent / "recovery-generation"

    def _watermark(self):
        if self.receipt.is_symlink():
            raise ValueError("indirect recovery generation, repair the publication")
        try:
            raw = self.receipt.read_bytes()
        except FileNotFoundError:
            return None
        if raw.startswith(b"{"):
            # The first marker waits at this name immediately before
            # publication. Its presence proves that rename did not happen.
            try:
                row = self._parse_marker(raw, 1)
                if row["parent"] is None and self.receipt.stat().st_nlink == 1:
                    return 0
            except (ValueError, KeyError, TypeError):
                pass
        if not re.fullmatch(rb"published/v1 [0-9]{16}\n", raw):
            raise ValueError("invalid recovery generation, repair the publication")
        return int(raw.split()[1])

    def _remember(self, number):
        """A zero is written before the first tail can exist. Advance only
        after the marker is durable, independently of the recovery tree.
        """
        directory = self.root.parent
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
            stream.write(f"published/v1 {number:016d}\n".encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(Path(stream.name), self.receipt)
        fsync_directory(directory)

    def has_publication(self):
        """Read-only check. Never infer a new study from silence."""
        if self._records():
            return True
        generation = self._watermark()
        directory = self.root.parent
        evidence = any((directory / name).exists() for name in ("migration.json", "history"))
        tail = any((directory / ("current.sqlite" + s)).exists() for s in ("", "-wal", "-shm", "-journal"))
        objects = list(self.root.iterdir()) if self.root.exists() else []
        if (generation or evidence or generation is None and (objects or tail)
                or any(p.name.endswith(".commit") or re.match(r"[0-9]{16}-", p.name) for p in objects)):
            raise ValueError("published recovery markers missing or malformed, repair from the stopped backup")
        return False

    def initialized(self):
        """Establish a durable first-start cut under the publisher lock."""
        if not self.has_publication():
            if self._watermark() is None:
                self._remember(0)
            return False
        latest = int(self._records()[0].name[:16])
        if latest > (self._watermark() or 0):
            self._remember(latest)
        self._sweep_restore()
        try:
            with checkpoint_pages.pin(self.root, exclusive=True):
                checkpoint_pages.sweep_scratch(self.root, remove=True)
        except BlockingIOError:
            pass  # A reader may still be materializing one of these images.
        except (OSError, ValueError) as error:
            print(f"Recovery scratch cleanup deferred ({error})", file=sys.stderr)
        return True

    def _sweep_restore(self):
        directory = self.root.parent
        for owner in directory.iterdir():
            if not re.fullmatch(r"\.restoring-[0-9a-f]{16}\.owner", owner.name):
                continue
            receipt = owner.lstat()
            if owner.is_symlink() or not owner.is_file() or receipt.st_nlink != 1:
                continue
            path = owner.with_suffix("")
            if path.is_symlink():
                continue
            # A crash after the atomic install can leave just its receipt.
            # In that case only the receipt, never current.sqlite, is stale.
            installed = not path.exists()
            if installed:
                path = directory / "current.sqlite"
            if path.is_symlink() or not path.is_file():
                continue
            info = path.stat()
            expected = f"restore/v1 {info.st_dev} {info.st_ino}\n".encode()
            if (owner.read_bytes() == expected and info.st_nlink == 1 and _stamp(info) == _stamp(path.lstat())
                    and _stamp(receipt) == _stamp(owner.lstat())):
                if not installed:
                    path.unlink()
                if _stamp(receipt) == _stamp(owner.lstat()):
                    owner.unlink()
                fsync_directory(directory)

    def next_generation(self):
        records = self._records()
        return max(self._watermark() or 0, int(records[0].name[:16]) if records else 0) + 1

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

    def _install(self, path, *, record=None, field=None, head=None):
        with self.timing.span("bundle_hash"):
            key = self.digest(path)
            replica = bool(head and head[field] == key and not head.get(field + "_replica"))
            if replica:
                record[field + "_replica"] = True
            dest = self.root / (key + ".replica" if replica else key)
            if dest.is_symlink() or dest.exists() and (dest.stat().st_nlink != 1 or self.digest(dest) != key):
                raise ValueError("conflicting checkpoint object")
            if not dest.exists():
                checkpoint_pages.claim(path, dest, key)
                with self.timing.span("bundle_fsync"), path.open("rb") as stream:
                    os.fsync(stream.fileno())
                os.replace(path, dest)
        return key

    def work_path(self, row):
        return self.root / (row["work"] + (".replica" if row.get("work_replica") else ""))

    def prompt_paths(self, row):
        """The authenticated catalog identity and its exact visible inputs."""
        from .matching import read_projection

        prompts = self.root.parent / "prompts"
        config = row["inputs"]["configuration"]
        if prompts.is_symlink():
            raise ValueError("redirected catalog projection")
        projection = read_projection(prompts, expected=config["snapshot"])
        visible = config["visible"]
        if (projection["visible"] != visible["projection"]
                or not re.fullmatch("[0-9a-f]{64}", visible["digest"])
                or json.loads((prompts / "ranges.json").read_bytes()) != visible):
            raise ValueError("incompatible catalog projection")
        paths = [prompts / name for name in (visible["projection"], visible["digest"],
                                               "projection.json", "ranges.json")]
        if (any(path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 for path in paths)
                or self.digest(paths[1]) != visible["digest"]):
            raise ValueError("indirect or changed catalog projection")
        return paths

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
        if target.exists():
            if target.stat().st_nlink != 1 or source.samefile(target):
                raise ValueError("indirect learner replica")
            if self.digest(target) == key:
                return
            raise ValueError("conflicting recovery learner, repair from the stopped backup")
        # Use an independent write, never a hard link or copy-on-write clone.
        # Repair a missing or damaged alternate only from verified bytes.
        pending = staging / "replica"
        with source.open("rb") as reader, pending.open("xb") as writer:
            shutil.copyfileobj(reader, writer, 1 << 20)
            checkpoint_pages.claim(pending, target, key)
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
        n = self.next_generation()
        parent = [self.head["generation"], self.head["work"]] if self.head else None
        if n > 1 and not parent:
            raise ValueError("restore the existing checkpoint before saving")
        record = dict(format=1, generation=n, parent=parent, inputs=manifest)
        if parent and parent[0] + 1 < n:
            # Keep all rejected names and reserve their numbers permanently.
            # The marker records why this writer resumed on a different parent.
            reasons = dict(self.rejected)
            if n > parent[0] + 1_000_000:
                raise ValueError("implausible missing generation range, repair the publication")
            record["rejected"] = [[g, reasons.get(g, "missing recovery marker")]
                                  for g in range(parent[0]+1, n)]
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
        observer = bundle.get("bundle", {}).get("random_proposals")
        report = (summary or {}).get("random_proposals")
        if observer is not None or report is not None:
            from .novelty import Novelty

            Novelty.restore(observer, report)
        model = bundle.get("bundle", {}).get("learner")
        if model is not None and model["version"] != version:
            raise ValueError("learner version differs from checkpoint")
        with ExitStack() as stack:
            staging = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=self.root)))
            split = self.split or self.head and "ranges" in self.head
            stack.enter_context(checkpoint_pages.pin(self.root))
            stack.enter_context(verified_files(timing=self.timing))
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
                record["work"] = self._install(staging / "work", record=record, field="work", head=self.head)
            # Old archives with an embedded summary need a one-time rewrite.
            if reuse_learner and self.head and "summary" in self.head:
                record["learner"] = self.head["learner"]
                with self.timing.span("bundle_replica"):
                    self._pair_learner(record, staging)
            else:
                path = staging / "learner"
                with self.timing.span("serialize_bundle"):
                    torch.save(bundle, path)
                if self.timing.enabled:
                    self.timing.counters["bundle_written_bytes"] += path.stat().st_size
                record["learner"] = self._install(path, record=record, field="learner", head=self.head)
            if summary is not None and (model := bundle["bundle"].get("learner")) is not None:
                with self.timing.span("compact_weights"):
                    if self.head and self.head["learner"] == record["learner"] and "compact_weights_sha256" in self.head:
                        record["compact_weights_sha256"] = self.head["compact_weights_sha256"]
                    else:
                        record["compact_weights_sha256"] = compact_weights_digest(model)
            with self.timing.span("verify_new"):
                dependencies = self._verify_new(record) or {}
            if self.head:
                with self.timing.span("verify_fallback"):
                    previous = self._retained_pair(self.head["generation"], require_learner=True,
                                                   dependencies=dependencies)
                    if previous != self.head:
                        raise ValueError("changed fallback checkpoint")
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
                if dependencies and any(_stamp(p.lstat()) != stamp for p, stamp in dependencies.items()):
                    raise ValueError("changed verified checkpoint before publication")
                if n == 1:
                    # Consume the first-start proof in the very same rename
                    # that publishes the first commit. A crash just afterwards
                    # cannot leave a zero watermark authorizing a fresh start.
                    os.replace(marker, self.receipt)
                    fsync_directory(self.root.parent)
                    marker = self.receipt
                os.replace(marker, self.root / name)
                fsync_directory(self.root)
                self._remember(n)
                fsync_directory(self.root)
            # Retain the immutable JSON representation. The live writer
            # can own tuples or reuse mutable parts of the submitted report.
            self.head = json.loads(raw)
            self._remember_validation(self.head)
        # Never upgrade a reader's shared lock in place. Recheck the whole
        # inventory after taking the exclusive lock on this side of commit.
        if retire:
            try:
                with self.timing.span("retire"), checkpoint_pages.pin(self.root, exclusive=True):
                    history = self.history()
                    if any(self.forked(row) for _, row in history):
                        raise ValueError("fallback history requires explicit complete cleanup")
                    if (history[-1][1] != record
                            or any(_stamp(p.lstat()) != stamp for p, stamp in dependencies.items())):
                        raise ValueError("changed recovery pair")
                    self._retire(history, retire)
            except self._damaged as exc:
                print(f"Checkpoint cleanup deferred ({exc})", file=sys.stderr)
        return record

    def _verify_new(self, row):
        """Publication is mandatory verification. Only reclamation may defer."""
        from . import evidence_snapshots

        if self.head:
            if self._parent(row, self._records()) != self.head:
                raise ValueError("changed recovery parent")
            if (self.learner_path(row) == self.learner_path(self.head)
                    or "ranges" not in row and self.work_path(row) == self.work_path(self.head)):
                raise ValueError("dependent recovery pair")
        paths = self.work_paths(row) + [self.learner_path(row)]
        files = {p: _stamp(p.lstat()) for p in paths}
        with checkpoint_pages.readable(self.work_path(row), header=row.get("ranges")) as image:
            if self.digest(image) != row["work"]:
                raise ValueError("corrupt work segment")
            saved = self._load_learner(row)
            with closing(_native.Store(image, readonly=True, immutable=True)) as db:
                if "evidence" in row:
                    with evidence_snapshots.open_installed(db, self.root, row) as reader:
                        evidence_snapshots.verify_imported(db, reader.report, row, self.head, self)
                        evidence_snapshots.recheck(reader, files)
                elif db.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_session'").fetchone():
                    raise ValueError("missing checkpoint evidence reference")
                self._verify_image(db, row, saved, self.head, None)
        return files

    def _remember_validation(self, row):
        # In-memory only, scoped to the one exclusive publisher session. A
        # resumed writer must earn this receipt through normal restore first.
        n = row["generation"]
        self._validated[n] = hashlib.sha256(encode(row)).digest()
        while len(self._validated) > 2:
            del self._validated[min(self._validated)]

    def _retained_pair(self, generation, *, require_learner, dependencies=None):
        """Reprove the exact bytes previously validated by this same writer.

        Never substitute another marker, learner or replica. Rehash every
        physical dependency in this cut. An unknown cut needs full SQL checks.
        """
        from .evidence_snapshots import open_installed, recheck

        if generation not in self._validated:
            row = self.record(generation, require_learner=require_learner)[0]
            if not require_learner:
                return row
            self._remember_validation(row)
        markers = self._records()
        selected = [p for p in markers if int(p.name[:16]) == generation]
        if len(selected) != 1:
            raise ValueError("missing or ambiguous fallback marker")
        row = self._marker(selected[0])
        if self._validated[generation] != hashlib.sha256(encode(row)).digest():
            raise ValueError("changed fallback checkpoint")
        if dependencies is not None:
            for path in [selected[0], self.learner_path(row), *self.work_paths(row)]:
                dependencies[path] = _stamp(path.lstat())
        if require_learner:
            path = self.learner_path(row)
            if path.is_symlink() or path.stat().st_nlink != 1 or self.digest(path) != row["learner"]:
                raise ValueError("changed fallback learner")
        with checkpoint_pages.readable(self.work_path(row), header=row.get("ranges")) as image:
            if self.digest(image) != row["work"]:
                raise ValueError("changed fallback work segment")
            if "evidence" in row:
                with (closing(_native.Store(image, readonly=True, immutable=True)) as db,
                      open_installed(db, self.root, row) as reader):
                    if dependencies is not None:
                        recheck(reader, dependencies)
        return row

    def _compact(self, record, staging):
        """Prepare replacements, retaining two verified standalone pairs."""
        retire = {}
        if not self.head or not self.head.get("parent") or self.profile_only():
            return retire
        try:
            generation, work = self.head["parent"]
            with self.timing.span("verify_prior"):
                prior = self._retained_pair(generation, require_learner=False)
            if prior["work"] != work:
                raise ValueError("changed checkpoint ancestry")
            # A fork can have other unrepaired dependencies. Defer all
            # reclamation on it to an explicit complete cleanup walk.
            if self.forked(record) or self.forked(self.head):
                raise ValueError("fallback history requires explicit complete cleanup")
            if "ranges" not in prior and work not in (self.head["work"], record["work"]):
                path = self.work_path(prior)
                if path.is_file():
                    retire[path] = self._replacement(prior, path, staging)
            old = self.learner_path(prior)
            if (old not in (self.learner_path(self.head), self.learner_path(record))
                    and "compact_weights_sha256" in prior and old.is_file()):
                retire[old] = self._replacement(prior, old, staging)
        except self._damaged as exc:
            print(f"Kept historical checkpoint assets ({exc})", file=sys.stderr)
            return {}
        return retire

    def _replacement(self, row, path, staging):
        if not (stamp := checkpoint_pages.owned(path)):
            raise ValueError("unowned recovery asset")
        if path == self.work_path(row):
            previous = self.root / row["parent"][1] if row.get("parent") else None
            with self.timing.span("archive_ranges"):
                proof = checkpoint_pages.archive(path, retire=False, workers=self.range_workers,
                                                 timing=self.timing, base=previous)
        else:
            self._export_model(row, staging)
            compact = self._compact_path(row)
            proof = {compact: _stamp(compact.stat())}
        proof[path] = stamp
        return proof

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

        if path.is_symlink() or path.stat().st_nlink != 1:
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
            if path.is_symlink() or path.stat().st_nlink != 1 or self.digest(path) != row["learner"]:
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
            saved["summary"] = json.loads(json.dumps(row["summary"]))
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

    def _check_training(self, db, row, saved, projection=None, *, staged=False):
        from . import matching, novelty
        from .run import SearchRestore

        bundle, summary = saved["bundle"], saved["summary"]
        if not staged:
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
        return self._parse_marker(raw, int(path.stem[:16]))

    def _parse_marker(self, raw, generation):
        row = json.loads(raw)
        if type(row["format"]) is int and row["format"] > 1:
            raise RecoveryUnavailable("unsupported recovery format, use its producing revision")
        if (type(row["format"]) is not int or row["format"] != 1 or type(row["generation"]) is not int
                or row["generation"] <= 0 or row["generation"] != generation):
            raise ValueError("invalid recovery point")
        self._check_inputs(row["inputs"])
        if (("ranges" in row) != ("tail" in row)
                or "ranges" in row and not isinstance(row["ranges"], dict)):
            raise ValueError("invalid recovery ranges")
        for field in ("learner_replica", "work_replica"):
            if field in row and (row[field] is not True or field == "work_replica" and "ranges" in row):
                raise ValueError("invalid recovery replica slot")
        for name in ("work", "learner"):
            if not re.fullmatch("[0-9a-f]{64}", row[name]):
                raise ValueError(f"invalid {name} address")
        return row

    def work_paths(self, row):
        """Enumerate in logical order. Repeated ranges denote repeated bytes."""
        work = self.work_path(row)
        if "ranges" in row:
            return list(checkpoint_pages.segments(work, header=row["ranges"]))
        if work.is_symlink():
            raise ValueError("indirect recovery work")
        return [work] if work.is_file() else list(checkpoint_pages.segments(work))

    def history(self):
        """Complete physical inventory in publication order, including repaired forks.

        Generation numbers are never reused. A fallback's child names its
        actual parent. Rejected markers and objects remain obligations until
        restored from backup. A selected profile alone has no deletion rights.
        """
        if self.profile_only():
            raise ValueError("incomplete profile clone cannot authorize retirement or portable export")
        markers = self._records(strict=True)
        if (not markers or int(markers[0].name[:16]) != len(markers)
                or (self._watermark() or 0) > len(markers)):
            raise ValueError("incomplete recovery inventory, repair missing or duplicate markers from backup")
        rows = []
        for n, marker in enumerate(reversed(markers), 1):
            row = self._marker(marker)
            parent = row.get("parent")
            if (row["generation"] != n or n == 1 and parent is not None
                    or n > 1 and (not parent or not 0 < parent[0] < n
                                 or rows[parent[0]-1][1]["work"] != parent[1])):
                raise ValueError("incomplete recovery ancestry")
            if "rejected" in row:
                skipped = row["rejected"]
                if (not self.forked(row) or not isinstance(skipped, list)
                        or len(skipped) != n-parent[0]-1
                        or any(g != ordinal or not isinstance(reason, str)
                               for ordinal, (g, reason) in enumerate(skipped, parent[0]+1))):
                    raise ValueError("incomplete recovery rejection history, repair from backup")
            rows.append((marker, row))
        return rows

    @staticmethod
    def forked(row):
        # Older writers kept the exact parent but did not persist a reason
        # for bypassing a generation. All skipped commits still have to pass
        # the complete history check before any retirement or export.
        return row.get("parent") is not None and row["parent"][0]+1 != row["generation"]

    def profile_only(self):
        flag = self.root.parent / ".profile-clone"
        return flag.exists() or flag.is_symlink()

    @staticmethod
    def _recent(history):
        head = history[-1][1]
        recent = {head["generation"]}
        if head.get("parent"):
            recent.add(head["parent"][0])
        return recent

    def _retire(self, history, pending, report=None):
        """Unlink only verified, unchanged, superseded copies in the owned tree."""
        recent = self._recent(history)
        keep = set()
        for _, row in history:
            if row["generation"] in recent or "compact_weights_sha256" not in row:
                keep.add(self.learner_path(row))
            if row["generation"] in recent:
                keep.update(self.work_paths(row))
        if not keep.isdisjoint(pending):
            raise ValueError("changed recovery inventory")
        for assets in pending.values():
            if any(_stamp(path.lstat()) != stamp for path, stamp in assets.items()):
                raise ValueError("changed replacement after verification")
        try:
            for path, assets in pending.items():
                if any(_stamp(item.lstat()) != stamp for item, stamp in assets.items()):
                    raise ValueError("changed recovery replacement")
                self._unlink(path, assets[path], report)
        finally:
            fsync_directory(self.root)

    @staticmethod
    def _unlink(path, stamp, report):
        stat = path.stat()
        try:
            checkpoint_pages.remove_owned(path, stamp)
        finally:
            # An interrupted cleanup may fail after an unlink already took
            # effect. Count only names observed absent, including on retry.
            if report is not None:
                try:
                    path.lstat()
                except FileNotFoundError:
                    report["removed_files"] += 1
                    report["removed_bytes"] += stat.st_size
                    report["removed_allocated_bytes"] += stat.st_blocks * 512

    def dependencies(self, *, verify=False, allow_shared=False):
        """Return all markers and physical dependencies under the caller's pin.

        An estimate uses the head's authenticated inventory for each bound
        replica. Only the verified walk can authorize copying or retirement.
        """
        from . import evidence_snapshots

        history = self.history()
        recent = self._recent(history)
        keep, protected, inventories = set(), set(), {}
        head_report = None
        with verified_files(timing=self.timing):
            for marker, row in reversed(history):
                n = row["generation"]
                paired = n in recent
                paths = self.work_paths(row)
                score = self.learner_path(row) if paired else self.scoring_path(row)
                paths.append(score)
                ref = row.get("evidence")
                key = (ref["slot"], ref["digest"]) if ref else None
                if verify:
                    # The marker and parent have already been authenticated in
                    # this walk. Never rescan a 60k-file directory per marker.
                    parent = history[row["parent"][0]-1][1] if row["parent"] else None
                    with self._select(n, require_learner=paired, _pinned=True,
                                      _cut=(marker, row, parent), _inventories=inventories) as selected:
                        _, publisher, _, _ = selected
                        if not paired:
                            if score == self.learner_path(row):
                                self._load_learner(row)
                            else:
                                self._read_compact(row, score)
                        if ref and key not in inventories:
                            publisher.evidence.verify()
                            inventories[key] = publisher.evidence
                            paths.extend(item[0] for item in publisher.evidence.groups.files.values())
                elif ref and key not in inventories:
                    if head_report is None:
                        with self.publication(n) as (_, publisher):
                            head_report = publisher.evidence.report
                    if hashlib.sha256(encode(head_report)).hexdigest() != ref["digest"]:
                        raise ValueError("changed installed evidence inventory")
                    inventories[key] = None
                    paths.extend(evidence_snapshots._paths(self.root, head_report, ref["slot"]).values())
                if paired:
                    shared = protected.intersection(paths)
                    if (shared and not (allow_shared and "ranges" not in row and shared == {self.work_path(row)})
                            or any(path.stat().st_nlink != 1 for path in paths)):
                        raise ValueError("expected independent recovery checkpoints, repack to repair legacy sharing")
                    protected.update(paths)
                keep.add(marker)
                keep.update(paths)
            if verify:
                for reader in inventories.values():
                    evidence_snapshots.recheck(reader)
                if history != self.history():
                    raise ValueError("changed recovery inventory")
        return history, keep

    def verified_history(self, *, allow_shared=False):
        """Verify a complete portable inventory under the caller's read or exclusive pin."""
        return self.dependencies(verify=True, allow_shared=allow_shared)

    def _candidates(self, history):
        recent = self._recent(history)
        keep_learners = {self.learner_path(row) for _, row in history
                         if row["generation"] in recent or "compact_weights_sha256" not in row}
        keep_work = {row["work"] for _, row in history if row["generation"] in recent}
        seen = set()
        for _, row in history:
            if row["generation"] in recent:
                continue
            paths = []
            if "ranges" not in row and row["work"] not in keep_work:
                paths.append(self.work_path(row))
            if self.learner_path(row) not in keep_learners:
                paths.append(self.learner_path(row))
            for path in paths:
                if path not in seen and path.exists():
                    seen.add(path)
                    yield row, path

    def _cache_report(self, report):
        """Observe cache pressure without opening a writer or evicting any rows."""
        from .evaluation import CurrentArchive

        root = self.root.parent
        for path in root.iterdir():
            if path.is_symlink() or not path.is_file():
                continue
            if path.name.startswith(("cache.sqlite", "executions.sqlite")):
                report["cache_allocated_bytes"] += path.stat().st_blocks * 512
            if path.name.startswith(".restoring-"):
                report["scratch_allocated_bytes"] += path.stat().st_blocks * 512
        cache = root / "executions.sqlite"
        if not cache.exists():
            return
        try:
            with closing(_native.Store(cache, readonly=True, immutable=True)) as db:
                size, owners, idle = db.execute("""SELECT bytes,
                        (SELECT count(*) FROM owners), (SELECT count(*) FROM idle)
                        FROM usage WHERE singleton=1""").fetchone()
                report["execution_cache"] = dict(
                    logical_bytes=size, owners=owners, idle=idle, target_bytes=CurrentArchive.execution_target,
                    overage_bytes=max(0, size - CurrentArchive.execution_target))
        except self._damaged as exc:
            # A disposable cache with a pending WAL cannot serve as an
            # immutable observation. Its contents never grant delete rights.
            report["execution_cache"] = dict(unavailable=str(exc))

    def cleanup_report(self, *, apply=False):
        """Inspect deferred work, or retry only positively owned retirements."""
        report = dict(status="complete" if apply else "inspection", reasons=[], expected_allocated_bytes=0,
                      removed_bytes=0, removed_allocated_bytes=0, removed_files=0, sqlite_free_pages=0,
                      staged_allocated_bytes=0, cache_allocated_bytes=0, scratch_allocated_bytes=0,
                      unowned_allocated_bytes=0, remaining_allocated_bytes=0, rewritten=0,
                      live_allocated_bytes=0, created_allocated_bytes=0, cache_recomputations=0,
                      inventory_complete=False, retained=[])
        try:
            with checkpoint_pages.pin(self.root, exclusive=True), verified_files(timing=self.timing):
                history, keep = self.verified_history()
                report["generations"] = len(history)
                report["fallbacks"] = [
                    dict(generation=row["generation"], parent=row["parent"][0],
                         rejected=row.get("rejected"), reasons_recorded="rejected" in row)
                    for _, row in history if self.forked(row)]
                candidates = {}
                for row, path in self._candidates(history):
                    stamp = checkpoint_pages.owned(path)
                    if not stamp:
                        report["unowned_allocated_bytes"] += path.stat().st_blocks * 512
                        continue
                    candidates[path] = row, stamp
                orphans = checkpoint_pages.orphans(self.root, keep, report)
                for path in self.root.iterdir():
                    if path in keep or path.name == "pages" or path.is_symlink():
                        continue
                    if path.is_dir():
                        report["staged_allocated_bytes"] += checkpoint_pages.staged_bytes(path)
                        continue
                    if re.fullmatch(r"[0-9a-f]{64}(?:\.replica)?", path.name):
                        if stamp := checkpoint_pages.owned(path):
                            orphans[path] = stamp
                        else:
                            report["unowned_allocated_bytes"] += path.stat().st_blocks*512
                self._cache_report(report)
                report["scratch_allocated_bytes"] += checkpoint_pages.sweep_scratch(self.root, remove=False)
                report["expected_allocated_bytes"] = sum(
                    path.stat().st_blocks*512 for path in {*orphans, *candidates})
                report["live_allocated_bytes"] = sum(path.stat().st_blocks*512 for path in keep)
                report["inventory_complete"] = True
                if apply:
                    with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                        pending = {}
                        for path, (row, stamp) in candidates.items():
                            if stamp != _stamp(path.lstat()):
                                raise ValueError("changed retirement candidate")
                            if path == self.work_path(row):
                                outputs = [self.root / "pages" / (row["work"] + suffix)
                                           for suffix in (".pack", ".idx", ".json")]
                            else:
                                outputs = [self._compact_path(row)]
                            absent = [p for p in outputs if not p.exists()]
                            pending[path] = self._replacement(row, path, Path(tmp))
                            report["created_allocated_bytes"] += sum(
                                p.stat().st_blocks*512 for p in absent if p in pending[path])
                            report["rewritten"] += 1
                    if history != self.history():
                        raise ValueError("changed recovery inventory")
                    self._retire(history, pending, report)
                    try:
                        for path, stamp in orphans.items():
                            self._unlink(path, stamp, report)
                    finally:
                        for directory in {p.parent for p in orphans}:
                            fsync_directory(directory)
        except self._damaged as exc:
            report["status"] = "deferred"
            report["reasons"].append("reader or publisher holds a pin" if isinstance(exc, BlockingIOError)
                                     else f"{exc}. Repair the exact damaged assets from backup before retrying.")
        report["remaining_allocated_bytes"] = (
            report["expected_allocated_bytes"] - report["removed_allocated_bytes"]
            + report["staged_allocated_bytes"] + report["unowned_allocated_bytes"]
            + report["scratch_allocated_bytes"])
        report["net_reclaimed_allocated_bytes"] = report["removed_allocated_bytes"] - report["created_allocated_bytes"]
        if report["unowned_allocated_bytes"]:
            report["retained"].append("unknown file ownership")
        if report["staged_allocated_bytes"]:
            report["retained"].append("unverified staging files")
        if report["scratch_allocated_bytes"]:
            report["retained"].append("scratch files are checked on exclusive publisher startup")
        return report

    def cleanup(self):
        """Compatibility wrapper for the measurement harness."""
        result = self.cleanup_report(apply=True)
        return result["removed_bytes"] if result["status"] == "complete" else None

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
        self._independent(row, parent)
        return parent

    @staticmethod
    def _independent(row, parent):
        for asset in ("ranges", "evidence"):
            if parent and asset in parent and (asset not in row or parent[asset]["slot"] == row[asset]["slot"]):
                raise ValueError("recovery generations must use independent replicas")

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
                _pinned=False, _cut=None, _inventories=None):
        """Keep the verified immutable image open until its reader or installer finishes."""
        from .allocation import PolicyChange

        if not _pinned:
            if not self.root.exists():
                raise NoValidRecoveryPoint("no valid recovery point")
            with checkpoint_pages.pin(self.root), verified_files(timing=self.timing):
                with self._select(generation, require_learner=require_learner, restoring=restoring,
                                  expected=expected, projection=projection, _pinned=True) as verified:
                    yield verified
            return
        reasons = []
        markers = [_cut[0]] if _cut else self._records()
        numbers = Counter(int(p.name[:16]) for p in markers)
        if not _cut and generation is None and (latest := self._watermark()) and latest not in numbers:
            reasons.append((latest, "missing recovery marker"))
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
                    row = _cut[1] if _cut else self._marker(path)
                    if expected is not None and row["inputs"]["configuration"] != expected:
                        raise RecoveryUnavailable("checkpoint configuration or catalog changed")
                    parent = _cut[2] if _cut else self._parent(row, markers)
                    if _cut:
                        self._independent(row, parent)
                    work = self.work_path(row)
                    if ("ranges" not in row and not work.is_file()
                            and not (self.root / "pages" / (row["work"] + ".json")).is_file()):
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

                        publisher.evidence = stack.enter_context(open_installed(
                            source, self.root, row, inventories=_inventories))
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

        with checkpoint_pages.readable(self.work_path(row), header=row.get("ranges")) as image:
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

    def restore(self, db, expected, *, projection=None, generation=None):
        with self._select(generation, restoring=True, expected=expected,
                          projection=projection) as (row, owner, reasons, saved):
            db.restore_from(owner.db)
            if owner.evidence is not None:
                # Preserve the verified paths and stamps but start with a
                # closed footer on the independent live connection.
                from .evidence_store import Reader

                self.evidence = Reader.bind(db, owner.evidence)
        if "summary" in saved:
            self.reconcile_clock(row, saved["summary"])
        self.head = row
        self._remember_validation(row)
        self.rejected = reasons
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
