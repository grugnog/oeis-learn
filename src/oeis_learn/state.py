"""Verified representatives and generation-scoped archive reads."""

import hashlib
import json
import os
import pickle
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import threading
from collections import Counter
from contextlib import ExitStack, closing, contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path

import torch

from . import checkpoint_staging
from . import _native, checkpoint_cleanup, checkpoint_pages, checkpoint_reports, qualification
from .archive_reader import require_current
from .evidence_scratch import publish as publish_marker
from .learning import compact_model, compact_weights_digest
from .tested import encode
from .timing import CoordinatorTiming


# Each deletion must recheck the full dependency graph including in-place
# writes, which a directory timestamp alone cannot detect. Bound that work
# independently of a backlog left by an interrupted publication.
CLEANUP_BATCH = 32
ORPHAN_BATCH = 65536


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
    with points._select(metadata=True) as (record, publisher, reasons, _):
        db = publisher.db
        summary = points.reconcile_clock(record, json.loads(
            db.execute("SELECT summary FROM training_status").fetchone()[0]))
        summary.update(checkpoint_digest=record["work"], recovery_warnings=reasons)
        if entry:
            summary.update(checkpoint_reports.entry_status(publisher, entry))
        return summary


def replay(catalog, state, entry, *, generation=None):
    """Re-execute the saved selection from its original inputs, with a private empty cache."""
    points = RecoveryPoints(state)
    directory = Path(state) / "prompts"
    with points.publication(generation) as (record, publisher):
        rows = checkpoint_reports.replay(catalog, directory, entry, record, publisher)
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
def verified_files(*, timing=None, previous=None):
    """Reuse checks under the pin, limiting a writer to the last successful cut."""
    if _reads.get() is not None:
        yield
        return
    current = {}
    token = _reads.set((current, timing, previous))
    try:
        yield
        if previous is not None:
            previous.clear()
            previous.update(current)
    finally:
        _reads.reset(token)


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size, st.st_nlink


def _observed(path):
    try:
        return _stamp(path.lstat())
    except FileNotFoundError:
        return None


def _unchanged(files):
    return all(_observed(p) == stamp for p, stamp in files.items())


def _read_marker(path):
    """Return the identity of the descriptor that supplied the authenticated bytes."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise ValueError("indirect recovery marker")
    stamp = _stamp(before)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError("changed recovery marker")
        raw = stream.read()
        if _stamp(os.fstat(stream.fileno())) != stamp or _observed(path) != stamp:
            raise ValueError("changed recovery marker")
    return raw, stamp


def metadata_seal(row):
    """Bind the verified logical publication to the exact frozen SQL image.

    Only a writer which completed full validation publishes this receipt.
    The last clock sample is collected under the freeze. It has no effect
    on the queries and is still authenticated by the outer commit digest.
    """
    payload = {k: v for k, v in row.items() if k not in ("verified_metadata", "discovery_clock")}
    return hashlib.sha256(encode(["publication-metadata/v1", payload])).hexdigest()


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
        self.closed = False
        self.owner = threading.current_thread()
        self.writer = None
        self.rejected = []
        self.evidence = None
        from .publication import CheckpointSeals
        self.seals = CheckpointSeals(self.timing)
        self._validated = {}
        self._writer_digests = {}
        self._verified_scores = {}
        self._verified_images = {}
        self._deferred = {}
        self.pending = None
        self._failed = False
        self._frozen_learner = None
        self._score_export = None
        self._marker_names = None
        self._template_proof = None
        self._template_census = None

    def check_owner(self):
        if threading.current_thread() is not self.owner:
            raise RuntimeError("only the checkpoint owner can publish or close")

    def check_writer(self):
        self.check_owner()
        if self.closed or self.writer is None:
            raise RuntimeError("no checkpoint writer")
        self.writer.check_writer()

    def cancel(self):
        self.check_owner()
        if self.pending is not None:
            self._failed = True
            pending, self.pending = self.pending, None
            pending.future.cancel()
            # The executor is last on the stack. Join it before dropping the
            # shared pin or stage, without observing or publishing its result.
            pending.assets.close()

    @staticmethod
    def digest(path):
        active = _reads.get()
        if active is None:
            with path.open("rb") as f:
                return hashlib.file_digest(f, "sha256").hexdigest()
        cache, timing, previous = active
        key = _stamp(path.lstat())
        if key in cache:
            return cache[key]
        if previous is not None and key in previous:
            cache[key] = previous[key]
            if timing is not None and timing.enabled:
                timing.counters["reused_verified_file_bytes"] += key[4]
            return cache[key]
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
            if key != _stamp(os.fstat(f.fileno())) or key != _stamp(path.lstat()):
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
        published = self.has_publication()
        if not published:
            if self._watermark() is None:
                self._remember(0)
            if not self.root.exists():
                return False
        else:
            latest = int(self._records()[0].name[:16])
            if latest > (self._watermark() or 0):
                self._remember(latest)
            self._sweep_restore()
        try:
            with checkpoint_pages.pin(self.root, exclusive=True):
                checkpoint_staging.sweep(self.root)
                checkpoint_pages.sweep_scratch(self.root, remove=True)
        except BlockingIOError:
            pass  # A reader may still be materializing one of these images.
        except (OSError, ValueError) as error:
            print(f"Recovery scratch cleanup deferred ({error})", file=sys.stderr)
        return published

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

    def next_generation(self, *, refresh=False):
        records = self._records(refresh=refresh)
        return max(self._watermark() or 0, int(records[0].name[:16]) if records else 0) + 1

    def _records(self, *, strict=False, refresh=False):
        if not strict and not refresh and getattr(self, "_checking", None) is not None:
            return list(self._checking)
        if self.root.is_symlink():
            raise ValueError("indirect recovery directory")
        try:
            # glob suppresses directory read errors. A denied directory is
            # not evidence that this is a new study.
            before = _stamp(self.root.lstat())
            # A same-tick rename can preserve every directory stamp field.
            # Selection and retirement must see a fresh listing. The writer
            # can still share names between pair checks within a save.
            if strict or refresh or self._marker_names is None or self._marker_names[0] != before:
                markers, unexpected = [], False
                with os.scandir(self.root) as files:
                    for item in files:
                        if item.name.endswith(".commit"):
                            if re.fullmatch(r"[0-9]{16}-[0-9a-f]{64}\.commit", item.name):
                                markers.append(self.root / item.name)
                            else:
                                unexpected = True
                if self.timing.enabled:
                    self.timing.counters["recovery_directory_walks"] += 1
                self._marker_names = before, sorted(markers, reverse=True), unexpected
            if strict and self._marker_names[2]:
                raise ValueError("unexpected recovery marker")
            return list(self._marker_names[1])
        except FileNotFoundError:
            return []

    def _install(self, path, *, record=None, field=None, head=None):
        with self.timing.span("bundle_hash"):
            key = self.digest(path)
            if field == "learner" and head and head["learner"] == key:
                record[field] = key
                self._pair_learner(record, path.parent, pending=path)
                return key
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

    def prompt_paths(self, row, *, dependencies=None):
        """The authenticated catalog identity and its exact visible inputs."""
        from .matching import read_projection

        prompts = self.root.parent / "prompts"
        config = row["inputs"]["configuration"]
        if prompts.is_symlink():
            raise ValueError("redirected catalog projection")
        visible = config["visible"]
        if not all(re.fullmatch("[0-9a-f]{64}", visible[k]) for k in ("projection", "digest")):
            raise ValueError("incompatible catalog projection")
        paths = [prompts / name for name in (visible["projection"], visible["digest"],
                                               "projection.json", "ranges.json")]
        before = {p: _stamp(p.lstat()) for p in [prompts, *paths]}
        if any(p.is_symlink() or not p.is_file() or before[p][-1] != 1 for p in paths):
            raise ValueError("indirect or changed catalog projection")
        projection = read_projection(prompts, expected=config["snapshot"])
        if (projection["visible"] != visible["projection"]
                or json.loads(paths[-1].read_bytes()) != visible
                or self.digest(paths[1]) != visible["digest"] or not _unchanged(before)):
            raise ValueError("incompatible catalog projection")
        if dependencies is not None:
            for path, stamp in before.items():
                if dependencies.setdefault(path, stamp) != stamp:
                    raise ValueError("changed shared catalog projection")
        return paths

    def _pin_inputs(self, row, files):
        if "visible" in row["inputs"]["configuration"]:
            self.prompt_paths(row, dependencies=files)
        if "ranges" not in row:
            # A frozen standalone image cannot acquire a journal between
            # immutable verification and publication or retirement.
            work = self.work_path(row)
            for suffix in ("-wal", "-shm", "-journal"):
                sibling = work.with_name(work.name + suffix)
                if _observed(sibling) is not None:
                    raise ValueError("unexpected checkpoint sidecar")
                files[sibling] = None

    def learner_path(self, row):
        """The digest authenticates the same serialized bytes in either physical slot."""
        key = row["learner"]
        return self.root / (key + ".replica" if row.get("learner_replica") else key)

    def _pair_learner(self, row, staging, *, pending=None):
        """Alternate verified files for identical adjacent bundles, including review-only saves."""
        head = self.head
        if not head.get("learner_replica"):
            row["learner_replica"] = True
        key = row["learner"]
        source, target = self.learner_path(head), self.learner_path(row)
        original = _stamp(source.lstat())
        if source.is_symlink() or original[-1] != 1 or self.digest(source) != key:
            raise ValueError("changed recovery learner")
        if target.is_symlink():
            raise ValueError("indirect learner replica")
        damaged = None
        if target.exists():
            if target.stat().st_nlink != 1 or source.samefile(target):
                raise ValueError("indirect learner replica")
            if self.digest(target) == key:
                return
            damaged = checkpoint_pages.owned(target, digest=key)
            if not damaged:
                raise ValueError("unowned recovery learner, repair from the stopped backup")
        # Use an independent write, never a hard link or copy-on-write clone.
        # Repair a missing or damaged alternate only from verified bytes.
        if pending is None:
            pending = staging / "replica"
            with source.open("rb") as reader, checkpoint_staging.create(pending) as writer:
                shutil.copyfileobj(reader, writer, 1 << 20)
                if self.timing.enabled:
                    self.timing.counters["bundle_written_bytes"] += writer.tell()
        checkpoint_pages.claim(pending, target, key)
        with pending.open("rb") as stream:
            os.fsync(stream.fileno())
        if (self.digest(pending) != key or _observed(source) != original
                or _observed(target) != damaged):
            raise ValueError("changed learner during replication")
        # Readers with an existing descriptor keep their inode. No bytes
        # referenced by a good publication are modified in place.
        os.replace(pending, target)

    @staticmethod
    def _check_inputs(inputs, *, private=False):
        # Even the earliest format-1 work images identify a snapshot and
        # all three roots. Check structure before comparing caller settings.
        config = inputs.get("configuration")
        roots = inputs.get("roots")
        if (not isinstance(config, dict) or not isinstance(config.get("snapshot"), str)
                or not re.fullmatch("[0-9a-f]{64}", config["snapshot"]) or not isinstance(roots, dict)
                or type(roots.get("generation")) is not int or roots["generation"] < 0
                or not {"evidence", "membership", "learning"}.issubset(roots)
                or not private and isinstance(roots["evidence"], dict)):
            raise ValueError("missing recovery configuration or membership roots")

    def save(self, db, manifest, bundle, *, summary=None, reuse_learner=False, background=False):
        self.check_owner()
        if self.writer is None:
            # Standalone publishers have no session to own a pending capture.
            ensure_durable_directory(self.root.parent)
            with closing(_native.DiscoveryWriter(self.root.parent)) as writer:
                self.writer = writer
                try:
                    return self.save(db, manifest, bundle, summary=summary, reuse_learner=reuse_learner)
                finally:
                    self.writer = None
        self.check_writer()
        if self.pending or self._failed:
            raise RuntimeError("unresolved checkpoint")
        if background and (summary is None or not self.can_defer(db)):
            raise RuntimeError("ineligible background checkpoint")
        self._check_inputs(manifest, private=background)
        if db.in_transaction:
            raise RuntimeError("cannot checkpoint a partially published slice")
        ensure_durable_directory(self.root)
        n = self.next_generation(refresh=True)
        cut = self._records(), _observed(self.receipt), encode(self.head)
        parent = [self.head["generation"], self.head["work"]] if self.head else None
        if n > 1 and not parent:
            raise ValueError("restore the existing checkpoint before saving")
        record = dict(format=1, generation=n, parent=parent, inputs=manifest)
        if parent and parent[0] + 1 < n:
            # Keep all rejected names and reserve their numbers permanently.
            # The marker records why this writer resumed on a different parent.
            reasons = dict(self.rejected)
            if n-1 not in reasons:
                raise ValueError("changed generation since recovery")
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
        with ExitStack() as assets, ExitStack() as stack:
            assets.enter_context(checkpoint_pages.pin(self.root))
            staging = assets.enter_context(checkpoint_staging.directory(self.root))
            split = self.split or self.head and "ranges" in self.head
            stack.enter_context(verified_files(timing=self.timing, previous=self._writer_digests))
            if self.evidence is not None or self.head and "evidence" in self.head:
                from .evidence_snapshots import pair

                with self.timing.span("evidence_pair"):
                    copied, reused = pair(db, self.root, self.head, self.evidence, record, staging, timing=self.timing)
                    if self.timing.enabled:
                        self.timing.counters["evidence_written_bytes"] += copied
                        self.timing.counters["evidence_reused_bytes"] += reused
            with self.timing.span("freeze_ledger"):
                # The immutable backup must pass the full integrity scan in
                # _verify_new before its marker can become selectable.
                token = db.freeze(n, version, defer_integrity=True)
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
                with self.timing.span("archive_ranges"), self.timing.scan("pack"):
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
                    with checkpoint_staging.create(path):
                        pass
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
            if background:
                from .pending_checkpoint import PendingCheckpoint

                # Fixed fields only. The verifier recomputes these receipts
                # from scratch and must produce exactly this private marker.
                for field in ("transition", "imported"):
                    if field in self.head:
                        record[field] = self.head[field]
                record["verified_metadata"] = metadata_seal(record)
                marker, raw, name = self._prepare(db, token, staging, record)
                current, _, previous = _reads.get()
                try:
                    self.pending = PendingCheckpoint(self, marker, raw, name, cut, assets.pop_all(),
                                                     {**previous, **current})
                except BaseException:
                    self._failed = True
                    raise
                return None
            self._checking = cut[0]
            try:
                dependencies, retire = self._check_pair(record, staging, split)
            finally:
                self._checking = None
            marker, raw, name = self._prepare(db, token, staging, record)
            self._commit(marker, raw, name, cut, dependencies, split)
        self._reclaim(record, dependencies, retire)
        return record

    def can_defer(self, db):
        if (self.writer is None or not self.head or self.split or "ranges" in self.head
                or self.head["generation"] not in self._validated):
            return False
        if "transition" not in self.head and (self.evidence is not None or db.execute(
                "SELECT 1 FROM sqlite_schema WHERE name IN ('historical_firsts','template_keys','audit_rank_guard')"
        ).fetchone()):
            return False
        return self.evidence is None or self.evidence.report.get("imported") is not None or "imported" in self.head

    def _check_pair(self, record, staging, split=False):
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
        return dependencies, retire

    def _prepare(self, db, token, staging, record):
        # The original freeze is the sole authority to prepare a marker.
        # Pending files live below a private directory outside the inventory.
        if getattr(self, "clock_at_commit", None):
            record["discovery_clock"] = self.clock_at_commit()
        marker = staging / "commit"
        raw = json.dumps(record, allow_nan=False, sort_keys=True).encode()
        name = db.prepare_marker(token, marker, raw)
        return (marker, _observed(marker)), raw, name

    def _commit(self, prepared, raw, name, cut, dependencies, split=False):
        marker, identity = prepared
        n = int(name[:16])
        with self.timing.span("commit_generation"):
            self.range_fault("before_marker")
            fsync_directory(self.root)
            if split:
                self.range_fault("marker_synced")
            if (_read_marker(marker) != (raw, identity)
                    or name != f"{n:016d}-{hashlib.sha256(raw).hexdigest()}.commit"):
                raise ValueError("changed private checkpoint marker")
            if (self.next_generation(refresh=True) != n
                    or (self._records(), _observed(self.receipt), encode(self.head)) != cut):
                raise ValueError("changed generation before publication")
            if not _unchanged(dependencies):
                raise ValueError("changed verified checkpoint before publication")
            self.check_writer()
            if _observed(marker) != identity:
                raise ValueError("changed private checkpoint marker")
            if n == 1:
                # Consume the first-start proof in the very same rename
                # that publishes the first commit. A crash just afterwards
                # cannot leave a zero watermark authorizing a fresh start.
                os.replace(marker, self.receipt)
                fsync_directory(self.root.parent)
                marker = self.receipt
                first, moved = _read_marker(marker)
                if first != raw or moved[:2] != identity[:2]:
                    raise ValueError("changed first recovery marker")
            if os.path.lexists(self.root / name):
                raise ValueError("changed generation before publication")
            publish_marker(marker, self.root / name)
            self._marker_names = None
            fsync_directory(self.root)
            self._remember(n)
            fsync_directory(self.root)
        # Retain the immutable JSON representation. The live writer
        # can own tuples or reuse mutable parts of the submitted report.
        self.timing.committed(n)
        self.head = json.loads(raw)
        self._remember_validation(self.head)

    def _reclaim(self, record, dependencies, retire):
        # Never upgrade a reader's shared lock in place. Recheck the whole
        # inventory after taking the exclusive lock on this side of commit.
        if retire:
            try:
                with self.timing.span("retire"), checkpoint_pages.pin(self.root, exclusive=True):
                    self.check_writer()
                    history = self.history(dependencies)
                    if any(self.forked(row) for _, row in history):
                        raise ValueError("fallback history requires explicit complete cleanup")
                    if history[-1][1] != record or not _unchanged(dependencies):
                        raise ValueError("changed recovery pair")
                    from .recovery_inventory import pin_history
                    with verified_files(timing=self.timing):
                        pin_history(self, history, retire, dependencies)
                        self._pin_scores(history, retire, dependencies)
                    self._retire(history, retire, dependencies=dependencies)
            except self._damaged as exc:
                self._defer(retire, "reader" if isinstance(exc, BlockingIOError) else "inventory")
                print(f"Checkpoint cleanup deferred ({exc})", file=sys.stderr)

    def settle(self, *, wait):
        self.check_owner()
        if self._failed:
            raise RuntimeError("checkpoint verification failed, restart from a verified save")
        pending = self.pending
        if pending is None or not wait and not pending.future.done():
            return None
        pending.check_owner()
        try:
            return pending.finish(self)
        except BaseException:
            self._failed = True
            raise
        finally:
            self.pending = None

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
        self._pin_inputs(row, files)
        with checkpoint_pages.readable(self.work_path(row), header=row.get("ranges")) as image:
            if self.digest(image) != row["work"]:
                raise ValueError("corrupt work segment")
            if self._frozen_learner is None:
                saved = self._load_learner(row)
            else:
                stamp, saved = self._frozen_learner
                if files[self.learner_path(row)] != stamp:
                    raise ValueError("changed frozen learner")
            with closing(_native.Store(image, readonly=True, immutable=True)) as db:
                report = None
                if "evidence" in row:
                    with evidence_snapshots.open_installed(db, self.root, row, timing=self.timing) as reader:
                        report = reader.report
                        with self.timing.span("verify_imported"):
                            evidence_snapshots.verify_imported(db, report, row, self.head, self)
                        if self.timing.enabled:
                            self.timing.counters["verified_imported_events"] += report["events"]
                            self.timing.counters["verified_imported_blocks"] += report["blocks"]
                        evidence_snapshots.recheck(reader, files)
                elif db.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_session'").fetchone():
                    raise ValueError("missing checkpoint evidence reference")
                if self.timing.enabled:
                    self.timing.counters["new_work_image_bytes"] += image.stat().st_size
                if self._frozen_learner is not None:
                    with self.timing.span("prefetch_work"), self.timing.scan("prefetch"):
                        advised = checkpoint_pages.prefetch(image)
                        if self.timing.enabled:
                            self.timing.counters["checkpoint_prefetch_bytes"] += advised
                self._verify_image(db, row, saved, self.head, None, report, True)
        row["verified_metadata"] = metadata_seal(row)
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

        Never substitute another marker, learner or replica. A changed file
        stamp requires a new hash. An unknown cut needs full SQL checks.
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
        if dependencies is not None:
            dependencies[selected[0]] = _observed(selected[0])
        row = self._marker(selected[0])
        if self._validated[generation] != hashlib.sha256(encode(row)).digest():
            raise ValueError("changed fallback checkpoint")
        if dependencies is not None:
            self._pin_inputs(row, dependencies)
            for path in [self.learner_path(row), *self.work_paths(row)]:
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

    def _defer(self, paths, reason):
        if not self.timing.enabled:
            return
        fresh = set(paths) - self._deferred.keys()
        for path in fresh.copy():
            try:
                path.lstat()
            except FileNotFoundError:
                fresh.remove(path)
            except OSError:
                pass
        self._deferred.update(dict.fromkeys(fresh, reason))
        self.timing.counters["checkpoint_defer_" + reason] += len(fresh)
        checkpoint_pages.account_originals(self.timing, fresh, "checkpoint_deferred_bytes")
        self._account_debt()

    def _account_debt(self):
        if self.timing.enabled:
            for path in list(self._deferred):
                try:
                    path.lstat()
                except FileNotFoundError:
                    del self._deferred[path]
                except OSError:
                    pass
            checkpoint_pages.account_originals(self.timing, self._deferred, "checkpoint_outstanding_bytes", gauge=True)

    def _compact(self, record, staging):
        """Prepare replacements, retaining two verified standalone pairs."""
        candidates = []
        if not self.head or not self.head.get("parent") or self.profile_only():
            return {}
        try:
            generation, work = self.head["parent"]
            # Identify superseded originals before proving their contents.
            # A failed proof is a reason to retain them, never to lose the cost.
            if work not in (self.head["work"], record["work"]):
                candidates.extend((self.root / work, self.root / (work + ".replica")))
            if self.timing.enabled:
                old = next((p for p in self._records() if int(p.name[:16]) == generation), None)
                if old is not None:
                    row = self._marker(old)
                    if ("compact_weights_sha256" in row and self.learner_path(row) not in
                            (self.learner_path(self.head), self.learner_path(record))):
                        candidates.append(self.learner_path(row))
            with self.timing.span("verify_prior"):
                prior = self._retained_pair(generation, require_learner=False)
            if prior["work"] != work:
                raise ValueError("changed checkpoint ancestry")
            # A fork can have other unrepaired dependencies. Defer all
            # reclamation on it to an explicit complete cleanup walk.
            if self.forked(record) or self.forked(self.head):
                raise ValueError("fallback history requires explicit complete cleanup")
            candidates.clear()
            if "ranges" not in prior and work not in (self.head["work"], record["work"]):
                path = self.work_path(prior)
                if path.is_file():
                    candidates.append(path)
            old = self.learner_path(prior)
            if (old not in (self.learner_path(self.head), self.learner_path(record))
                    and "compact_weights_sha256" in prior and old.is_file()):
                if self._frozen_learner is None:
                    candidates.append(old)
                else:
                    # Leave all PyTorch serialization to the coordinator.
                    self._score_export = prior
        except self._damaged as exc:
            self._defer(candidates, "proof")
            print(f"Kept historical checkpoint assets ({exc})", file=sys.stderr)
            return {}
        return self._pack_originals(prior, staging, candidates, {})

    def _pack_originals(self, prior, staging, candidates, retire):
        checkpoint_pages.account_originals(self.timing, candidates, "checkpoint_packing_bytes")
        try:
            for path in candidates:
                retire[path] = self._replacement(prior, path, staging)
        except self._damaged as exc:
            affected = set(candidates).union(retire)
            if self._score_export:
                affected.add(self.learner_path(self._score_export))
            self._score_export = None
            self._defer(affected, "replacement")
            print(f"Kept historical checkpoint assets ({exc})", file=sys.stderr)
            return {}
        return retire

    def _replacement(self, row, path, staging):
        if not (stamp := checkpoint_pages.owned(path)):
            raise ValueError("unowned recovery asset")
        if path == self.work_path(row):
            previous = self.root / row["parent"][1] if row.get("parent") else None
            with self.timing.span("archive_ranges"), self.timing.scan("pack"):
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
                with checkpoint_staging.create(pending) as stream:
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

    def _training_projection(self, config):
        from . import matching

        prompts = self.root.parent / "prompts"
        try:
            snapshot = matching.read_projection(prompts, expected=config["snapshot"])
            with matching.open_ranges(prompts, config["visible"], indexed=True) as index:
                # The read-only mapping owns its pages after the sealed fd
                # closes. The checkpoint dependencies still pin the originals.
                return index, snapshot
        except (FileNotFoundError, ValueError) as error:
            raise RecoveryUnavailable(f"unavailable catalog projection: {error}") from error

    def _check_training(self, db, row, saved, projection=None, *, staged=False, template_proof=None):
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
        index, snapshot = projection if projection is not None else self._training_projection(config)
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
                observer = novelty.Novelty.restore(bundle.get("random_proposals"),
                                                   summary.get("random_proposals"))
                observer.attach(probe.archive, proof=template_proof)
                probe.restore(bundle, summary, probe)
            else:
                # A historical scoring bundle can omit search state.
                probe.learner.restore(model, trained=bool(model["version"] and entries))
            if ("compact_weights_sha256" in row
                    and compact_weights_digest(model) != row["compact_weights_sha256"]):
                raise ValueError("inconsistent compact learner digest")
            if training and observer.variety is None:
                return observer.saved_membership, observer.template_count, observer.template_sum

    def _marker(self, path):
        raw, stamp = _read_marker(path)
        if hashlib.sha256(raw).hexdigest() != path.stem[17:]:
            raise ValueError("commit digest")
        row = self._parse_marker(raw, int(path.stem[:16]))
        if _observed(path) != stamp:
            raise ValueError("changed recovery marker")
        return row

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

    def history(self, dependencies=None):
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
            if dependencies is not None:
                dependencies.setdefault(marker, _observed(marker))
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

    def _pin_scores(self, history, pending, dependencies):
        """Protect every historical scoring path before automatic retirement.

        Full cleanup has already verified these independently. The writer
        can reuse its own checks only through an unchanged file identity.
        """
        recent = self._recent(history)
        verified = {}
        for marker, row in history:
            stamp = _stamp(marker.lstat())
            if dependencies.setdefault(marker, stamp) != stamp:
                raise ValueError("changed recovery marker")
            if row["generation"] in recent:
                continue
            learner = self.learner_path(row)
            score = self._compact_path(row) if learner in pending else self.scoring_path(row)
            stamp = _stamp(score.lstat())
            if dependencies.setdefault(score, stamp) != stamp:
                raise ValueError("changed historical scoring path")
            # Both kinds of names include the expected digest. A path
            # shared by many generations only needs one validation.
            if score not in verified and self._verified_scores.get(score) != stamp:
                if score == learner:
                    if (score.is_symlink() or stamp[-1] != 1
                            or (self._writer_digests.get(stamp) or self.digest(score)) != row["learner"]):
                        raise ValueError("changed historical scoring bundle")
                else:
                    self._read_compact(row, score)
            verified[score] = stamp
        self._verified_scores = verified

    def _retire(self, history, pending, report=None, *, dependencies=None):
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
                self.range_fault("before_unlink")
                if self.writer is not None:
                    self.check_writer()
                if dependencies and not _unchanged(dependencies):
                    raise ValueError("changed recovery pair before retirement")
                if any(_stamp(item.lstat()) != stamp for item, stamp in assets.items()):
                    raise ValueError("changed recovery replacement")
                info = path.lstat()
                try:
                    self._unlink(path, assets[path], report)
                finally:
                    if self.timing.enabled and _observed(path) is None:
                        self.timing.counters["checkpoint_reclaimed_bytes"] += info.st_size
                        self.timing.counters["checkpoint_reclaimed_allocated_bytes"] += info.st_blocks*512
                        self._deferred.pop(path, None)
        finally:
            fsync_directory(self.root)

    @staticmethod
    def _unlink(path, stamp, report):
        stat = path.lstat()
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

    def dependencies(self, *, verify=False, allow_shared=False, deep=False, before_image=None,
                     _restored_head=None, _inspect=False):
        """Return all markers and physical dependencies under the caller's pin.

        An estimate uses the head's authenticated inventory for each bound
        replica. Only the verified walk can authorize copying or retirement.
        """
        from . import evidence_snapshots

        history = self.history()
        # A stopped migration already restored the head under this pin.
        # Recheck the bytes and all replicas here. Only the logical scan of
        # that same certified image can be shared across the two readers.
        if _restored_head is not None and history[-1][1] != _restored_head:
            raise ValueError("changed migration recovery head")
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
                    self._independent(row, parent)
                    sealed = (not deep and not paired and "ranges" not in row
                              and (not ref or key in inventories)
                              and row.get("verified_metadata") == metadata_seal(row)
                              and checkpoint_pages.verify_pack(self.work_path(row), paths))
                    if not sealed:
                        if before_image:
                            before_image(row)
                        with self._select(n, require_learner=paired, _pinned=True,
                                          _restored=not deep and row == _restored_head,
                                          _cut=(marker, row, parent), _inventories=inventories) as selected:
                            _, publisher, _, _ = selected
                            if ref and key not in inventories:
                                if not _inspect or deep or publisher.evidence.layout != "parquet":
                                    publisher.evidence.verify()
                                inventories[key] = publisher.evidence
                                paths.extend(item[0] for item in publisher.evidence.groups.files.values())
                    if not paired:
                        if score == self.learner_path(row):
                            self._load_learner(row)
                        else:
                            self._read_compact(row, score)
                elif ref and key not in inventories:
                    if head_report is None:
                        with self._select(n, require_learner=False, _pinned=True,
                                          _restored=row == _restored_head) as (_, publisher, _, _):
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

    def verified_history(self, *, allow_shared=False, deep=False):
        """Verify a complete portable inventory under the caller's read or exclusive pin."""
        return self.dependencies(verify=True, allow_shared=allow_shared, deep=deep)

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
        checkpoint_cleanup.observe_cache(report, self.root.parent, self._damaged)

    def cleanup_report(self, *, apply=False):
        """Inspect deferred work, or retry only positively owned retirements."""
        from .recovery_inventory import Purpose, census, walk

        if self.closed and apply:
            # A retained reader is not a former writer's authority. Obtain
            # a new stopped-source pin before starting a maintenance session.
            from .archive_reader import stopped
            from .migration_io import locked_directory
            with stopped(self.root.parent, current=True), locked_directory(self.root.parent):
                return RecoveryPoints(self.root.parent, timing=self.timing).cleanup_report(apply=True)
        if self.writer is not None and apply:
            self.check_writer()

        report = checkpoint_cleanup.start(apply=apply)
        keep, reclaimable, pending = set(), {}, {}
        before = None
        try:
            with checkpoint_pages.pin(self.root, exclusive=True), verified_files(timing=self.timing):
                if apply:
                    checkpoint_staging.sweep(self.root)
                cut = walk(self, Purpose.RETIREMENT if apply else Purpose.INSPECTION)
                report["evidence_check"] = "full" if apply else "replica hashes, no Parquet payload audit"
                history, keep = cut.history, cut.paths
                guard = {p: _stamp(p.lstat()) for p in keep}
                prompts = {}
                for _, row in history:
                    if row["generation"] in self._recent(history):
                        self._pin_inputs(row, prompts)
                checkpoint_cleanup.observe_history(report, self, history)
                candidates = {}
                reserved = set()
                for row, path in self._candidates(history):
                    if path == self.work_path(row):
                        reserved.add(row["work"])
                    stamp = checkpoint_pages.owned(path)
                    if not stamp:
                        keep.add(path)
                        if "missing retirement ownership" not in report["retained"]:
                            report["retained"].append("missing retirement ownership")
                            if apply:
                                report["status"] = "deferred"
                                report["reasons"].append("Verified original retained without ownership attributes.")
                        continue
                    candidates[path] = row, stamp
                # These packs may be partially installed. The exact retry
                # must finish them before either source can be retired.
                transactions = {}
                orphans = checkpoint_pages.orphans(self.root, keep, reserved=reserved,
                                                    directories=transactions)
                self._cache_report(report)
                report["external_scratch_allocated_bytes"] = checkpoint_pages.sweep_scratch(self.root, remove=False)
                reclaimable = dict(orphans)
                reclaimable.update((p, stamp) for p, (_, stamp) in candidates.items())
                before = census(self.root.parent, keep, reclaimable, verified=True)
                report["expected_allocated_bytes"] = before["allocation_by_role"].get("reclaimable", 0)
                report["inventory_complete"] = True
                if apply:
                    with checkpoint_staging.directory(self.root) as tmp:
                        for path, (row, stamp) in candidates.items():
                            if len(pending) >= CLEANUP_BATCH:
                                break
                            if stamp != _stamp(path.lstat()):
                                raise ValueError("changed retirement candidate")
                            if path == self.work_path(row):
                                checkpoint_pages.repair_partial(path, keep, lambda p, st: self._unlink(p, st, report))
                            pending[path] = self._replacement(row, path, Path(tmp))
                            keep.update(pending[path])
                            # A completed replacement can borrow a range
                            # which had no consumers during the first census.
                            for item in pending[path]:
                                if item in orphans:
                                    del orphans[item]
                                    del reclaimable[item]
                            report["rewritten"] += 1
                    if history != self.history() or not _unchanged(guard):
                        raise ValueError("changed recovery inventory")
                    prompts.update((p, stamp) for p, stamp in guard.items() if p not in pending)
                    for assets in pending.values():
                        for path, stamp in assets.items():
                            if path not in pending and prompts.setdefault(path, stamp) != stamp:
                                raise ValueError("changed shared replacement")
                    self._retire(history, pending, report, dependencies=prompts)
                    changed = set()
                    try:
                        # The pin excludes legitimate publishers. Check the large
                        # immutable shard set at both boundaries and the small
                        # current cut and each target before every unlink.
                        critical = {p: guard[p] for marker, row in history
                                    if row["generation"] in self._recent(history)
                                    for p in (marker, self.learner_path(row), self.work_path(row)) if p in guard}
                        removed = 0
                        if not _unchanged(prompts):
                            raise ValueError("changed recovery dependency during cleanup")
                        for group in checkpoint_pages.orphan_groups(self.root, orphans):
                            if removed and removed + len(group) > ORPHAN_BATCH:
                                break
                            for path in group:
                                if not _unchanged(critical):
                                    raise ValueError("changed recovery dependency during cleanup")
                                checkpoint_pages.check_orphan_parent(path.parent, transactions)
                                changed.add(path.parent)
                                self._unlink(path, orphans[path], report)
                                removed += 1
                        if not _unchanged(prompts):
                            raise ValueError("changed recovery dependency during cleanup")
                    finally:
                        for directory in changed:
                            fsync_directory(directory)
                    checkpoint_pages.discard_empty(transactions)
        except self._damaged as exc:
            report["status"] = "deferred"
            report["reasons"].append("reader or publisher holds a pin" if isinstance(exc, BlockingIOError)
                                     else f"{exc}. Repair the exact damaged assets from backup before retrying.")
        self._account_debt()
        return checkpoint_cleanup.finish(report, self.root.parent, before, keep, reclaimable, apply=apply)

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

    def _verify_image(self, db, row, saved, parent, projection, report=None, publishing=False):
        from . import evidence_snapshots
        from .publication import Publisher
        from .training_snapshot import verify_steps

        with self.timing.span("verify_ledger"), self.timing.scan("ledger"):
            integrity_ns = db.verify_ledger()
            if self.timing.enabled:
                self.timing.counters["verified_integrity_ns"] += integrity_ns
        # Only this standalone reader performs large random parent probes.
        # Keep the sequential integrity scan and all live connections small.
        if publishing:
            db.execute("PRAGMA cache_size=-65536")
        with self.timing.span("verify_transition"):
            proof = evidence_snapshots.verify_baseline(
                db, row, parent, self, publishing=publishing, report=report,
                observer=(saved or {}).get("bundle", {}).get("random_proposals"))
        if "ranges" in row:
            if row.get("tail") != evidence_snapshots.tail(db):
                raise ValueError("changed working tail")
        config = row["inputs"]["configuration"]
        snapshot, epoch = db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
        publisher = Publisher(db, snapshot, epoch) if snapshot == config["snapshot"] else None
        with self.timing.span("verify_publication"):
            seals = self.seals if publishing and report is not None else None
            expected = row["inputs"]["roots"]
            actual = publisher.verify(seals=seals) if publisher is not None else None
            if self._frozen_learner is not None and isinstance(expected["evidence"], dict):
                # A valid SQL image with different rows is still the wrong cut.
                # Compare every raw leaf, even if its expansion was cached.
                if (seals is None or seals.inputs is None or actual is None
                        or expected["evidence"] != {"publication_inputs": list(seals.inputs)}
                        or actual["evidence"] != seals.evidence):
                    raise ValueError("changed publication inputs during backup")
                expected = dict(expected, evidence=seals.evidence)
            if actual != expected:
                raise ValueError("changed membership at recovery")
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='replay_inputs'").fetchone():
            stored, = db.execute("SELECT config FROM replay_inputs").fetchone()
            if json.loads(stored) != config:
                raise ValueError("inconsistent recovery configuration")
        with self.timing.span("verify_steps"):
            verify_steps(db, row, parent)
        if publishing and self._frozen_learner is not None:
            self._training_proof = proof
            with self.timing.span("verify_projection"):
                self._projection = self._training_projection(config)
        elif saved is not None and "summary" in saved:
            with self.timing.span("verify_training"):
                publisher.verified_templates = self._check_training(db, row, saved, projection, template_proof=proof)
        if proof is not None:
            publisher.verified_template_census = proof[-1]
            if self.timing.enabled:
                keys, logical = proof[-1]
                self.timing.counters["verified_template_keys"] += keys
                self.timing.counters["verified_template_logical_bytes"] += logical
        return publisher

    def _metadata(self, db, row, require_learner):
        """Use only a digest-matched image whose producer verified all logical roots."""
        from .publication import Publisher

        if require_learner:
            path = self.learner_path(row)
            if path.is_symlink() or path.stat().st_nlink != 1 or self.digest(path) != row["learner"]:
                raise ValueError("corrupt learner segment")
        config = row["inputs"]["configuration"]
        if "visible" in config:
            self.prompt_paths(row)
        if "evidence" in row:
            # Preserve the installed reader compatibility check with a
            # single SQL header read. Do not open the external payloads.
            layout, completed = db.execute("SELECT layout,completed FROM evidence_session").fetchone()
            if completed != 1 or layout not in ("sqlite", "parquet"):
                raise ValueError("inconsistent installed evidence inventory")
            if layout == "parquet":
                from .evidence_parquet import backend

                backend()
        snapshot, epoch, generation = db.execute("SELECT snapshot,epoch,generation FROM discovery_epoch").fetchone()
        if snapshot != config["snapshot"] or generation != row["inputs"]["roots"]["generation"]:
            raise ValueError("changed membership at recovery")
        return Publisher(db, snapshot, epoch)

    @contextmanager
    def _select(self, generation=None, *, require_learner=True, restoring=False, expected=None, projection=None,
                metadata=False,
                _pinned=False, _cut=None, _inventories=None, _restored=False):
        """Keep the verified immutable image open until its reader or installer finishes."""
        from . import evidence_snapshots
        from .allocation import PolicyChange

        if not _pinned:
            if not self.root.exists():
                raise NoValidRecoveryPoint("no valid recovery point")
            with checkpoint_pages.pin(self.root), verified_files(timing=self.timing):
                with self._select(generation, require_learner=require_learner, restoring=restoring,
                                  expected=expected, projection=projection, metadata=metadata, _pinned=True) as verified:
                    yield verified
            return
        reasons = []
        markers = [_cut[0]] if _cut else self._records(refresh=True)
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
                    image_stamp = _stamp(image.lstat())
                    if self.digest(image) != row["work"]:
                        raise ValueError("corrupt work segment")
                    source = stack.enter_context(closing(_native.Store(image, readonly=True, immutable=True)))
                    # Certification is specific to this marker and the entire
                    # authenticated SQL image. A metadata query uses no external
                    # history and cannot attest that a replica is restorable.
                    certified = ((metadata or _restored) and not restoring
                                 and row.get("verified_metadata") == metadata_seal(row)
                                 and ("evidence" not in row or "transition" in row))
                    if certified:
                        saved = None
                        publisher = self._metadata(source, row, require_learner)
                    else:
                        saved = self._load_learner(row, restoring=restoring) if require_learner else None
                    reader = None
                    if "evidence" in row:
                        if not (metadata and certified):
                            reader = stack.enter_context(evidence_snapshots.open_installed(
                                source, self.root, row, inventories=_inventories))
                    elif source.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_session'").fetchone():
                        raise ValueError("missing checkpoint evidence reference")
                    if not certified:
                        publisher = self._verify_image(source, row, saved, parent, projection,
                                                       reader.report if reader else None)
                    publisher.evidence = reader
                    if _observed(image) != image_stamp:
                        raise ValueError("changed work segment during recovery")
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
    def publication(self, generation=None, *, metadata=False):
        """Open a specific immutable generation, independent of live work."""
        with self._select(generation, require_learner=generation is None, metadata=metadata) as (record, owner, _, _):
            yield record, owner

    @staticmethod
    def reconcile_clock(record, summary):
        if "discovery_clock" in record:
            summary["discovery_clock"] = record["discovery_clock"]
            if "current_discovery" in summary:
                summary.update(timed_summary(summary, summary["elapsed_seconds"]))
        return summary

    def restore(self, db, expected, *, projection=None, generation=None):
        from .publication import CheckpointSeals

        self.seals = CheckpointSeals(self.timing)
        self._writer_digests.clear()
        self._verified_scores.clear()
        self._verified_images.clear()
        self._template_proof = None
        self._template_census = None
        with (verified_files(timing=self.timing, previous=self._writer_digests),
              self._select(generation, restoring=True, expected=expected,
                           projection=projection) as (row, owner, reasons, saved)):
            db.restore_from(owner.db)
            if templates := getattr(owner, "verified_templates", None):
                # One use on the exact newly installed database. Any intervening
                # change (including a separate connection) forces a fresh check.
                from .novelty import template_cut

                cut = db, row["generation"], template_cut(db)
                self._template_proof = (*cut, *templates)
                if census := getattr(owner, "verified_template_census", None):
                    self._template_census = (*cut, census)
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
