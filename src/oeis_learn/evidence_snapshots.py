"""Independent replicas for private stores and installed immutable evidence."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time

from . import checkpoint_staging
from . import _native, checkpoint_pages, evidence_store as store, state
from .migration_io import locked_directory, write_marker
from .tested import encode

OWNER = "evidence-saves-v1"
COMMIT = re.compile(r"([0-9]{16})-([0-9a-f]{64})\.commit")
OBJECT = re.compile(r"[0-9a-f]{64}\.[01]\.(sqlite|parquet)")


def _paths(root, report, slot):
    if type(slot) is not int or slot not in (0, 1):
        raise ValueError("invalid evidence replica")
    paths = {}
    for name, (_, key) in report["files"].items():
        target = f"{key}.{slot}{Path(name).suffix}"
        if not OBJECT.fullmatch(target):
            raise ValueError("invalid evidence object")
        paths[name] = root/target
    return paths


def _commits(root, *, writing=False):
    owner = root/OWNER
    if root.resolve() != root or (writing and (owner.is_symlink() or not owner.is_file()
                                               or owner.read_bytes() != encode(dict(domain=store.DOMAIN)))):
        raise ValueError("unrecognized private evidence saves")
    return sorted((p for p in root.iterdir() if COMMIT.fullmatch(p.name)), reverse=True)


def _newest(root, commits):
    for marker in commits:
        try:
            generation, digest = COMMIT.fullmatch(marker.name).groups()
            if marker.is_symlink() or not marker.is_file() or marker.stat().st_nlink != 1:
                continue
            raw = marker.read_bytes()
            if sha256(raw).hexdigest() != digest:
                continue
            saved = json.loads(raw)
            if saved["generation"] != int(generation):
                continue
            paths = _paths(root, saved["report"], saved["slot"])
            reader = store.Reader._replica(root, saved["report"], paths)
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            continue
        return marker, saved, paths, reader
    raise ValueError("no usable evidence save")


@contextmanager
def restore(directory):
    """Pin the entire chosen inventory until its last read completes."""
    root = Path(directory).absolute()
    with locked_directory(root, shared=True):
        _, saved, _, reader = _newest(root, _commits(root))
        with reader:
            yield saved["generation"], reader


def _copy(source, paths, report, tmp, *, timing=None):
    metrics = timing.counters if timing is not None and timing.enabled else None
    copied = reused = 0
    for name, path in paths.items():
        size, digest = report["files"][name]
        if metrics is not None:
            start = time.monotonic_ns()
            metrics["evidence_files"] += 1
        try:
            info = path.lstat()
        except FileNotFoundError:
            info = None
        if info and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError("indirect evidence replica")
        if metrics is not None:
            metrics["evidence_metadata_ns"] += time.monotonic_ns() - start
        if info and info.st_size == size:
            if metrics is not None:
                start, before = time.monotonic_ns(), metrics["verified_files"]
            match = state.RecoveryPoints.digest(path) == digest
            if metrics is not None:
                metrics["evidence_digest_ns"] += time.monotonic_ns() - start
                hit = before == metrics["verified_files"]
                metrics["evidence_digest_hits" if hit else "evidence_digest_misses"] += 1
            if match:
                reused += size
                continue
        if metrics is not None:
            start = time.monotonic_ns()
        replaced = checkpoint_pages.owned(path, digest=digest) if info else None
        if info and not replaced:
            raise ValueError("unowned conflicting evidence replica")
        part = tmp/"part"
        origin = source[name][0] if isinstance(source, dict) else source/name
        with origin.open("rb") as src, checkpoint_staging.create(part) as dst:
            shutil.copyfileobj(src, dst)
            checkpoint_pages.claim(part, path, digest)
            dst.flush()
            os.fsync(dst.fileno())
        if state.RecoveryPoints.digest(part) != digest:
            raise ValueError("changed evidence during save")
        if replaced:
            if state._stamp(path.lstat()) != replaced:
                raise ValueError("changed evidence replica before repair")
        elif path.exists() or path.is_symlink():
            raise ValueError("unexpected evidence replica")
        os.replace(part, path)
        if metrics is not None:
            metrics["evidence_repairs"] += int(bool(replaced))
            metrics["evidence_copy_ns"] += time.monotonic_ns() - start
        copied += size
    return copied, reused


def save(source, directory, digest, *, fault=lambda point: None):
    """Rotate slots. Reuse only immutable files already verified in the destination slot."""
    root, source = Path(directory).absolute(), Path(source).absolute()
    if (root.resolve() != root or source.resolve() != source
            or source.is_relative_to(root) or root.is_relative_to(source)):
        raise ValueError("invalid evidence save location")
    with store.Reader(source, digest) as reader:
        if not root.exists():
            root.mkdir(mode=0o700)
            write_marker(root/OWNER, dict(domain=store.DOMAIN))
            state.fsync_directory(root)
            state.fsync_directory(root.parent)
        with locked_directory(root), state.verified_files(), tempfile.TemporaryDirectory(dir=root) as tmp:
            tmp = Path(tmp)
            commits = _commits(root, writing=True)
            keep = set()
            generation, slot = 1, 0
            if commits:
                generation = int(COMMIT.fullmatch(commits[0].name)[1])+1
                previous, saved, paths, last = _newest(root, commits)
                with last:
                    slot = 1-saved["slot"]
                    keep.update([previous, *paths.values()])
            report = reader.report
            paths = _paths(root, report, slot)
            copied, reused = _copy(source, paths, report, tmp)
            state.fsync_directory(root)
            fault("copied")
            with store.Reader._replica(root, report, paths):
                pass
            record = dict(generation=generation, slot=slot, report=report)
            write_marker(tmp/"seal", record)
            key = sha256(encode(record)).hexdigest()
            marker = root/f"{generation:016d}-{key}.commit"
            checkpoint_pages.claim(tmp/"seal", marker, key)
            fault("before_install")
            os.replace(tmp/"seal", marker)
            state.fsync_directory(root)
            fault("installed")
            result = dict(generation=generation, slot=slot, copied=copied, reused=reused,
                          marker_bytes=marker.stat().st_size)
            # A missing or invalid inventory can never authorize reclamation.
            # Finish the entire walk before the first destructive operation.
            keep.update(paths.values())
            try:
                if _commits(root, writing=True) != [marker, *commits]:
                    return result
                for item in [marker, *commits]:
                    with _newest(root, [item])[-1]:
                        pass
                retire = {old: checkpoint_pages.owned(old) for old in commits if old not in keep}
                if not all(retire.values()):
                    return result
                obsolete = {part: stamp for part in root.iterdir() if part not in keep and OBJECT.fullmatch(part.name)
                            and (stamp := checkpoint_pages.owned(part))}
            except (OSError, ValueError):
                return result
            fault("before_retire")
            for old, stamp in retire.items():
                checkpoint_pages.remove_owned(old, stamp)
            state.fsync_directory(root)
            fault("retired")
            for part, stamp in obsolete.items():
                checkpoint_pages.remove_owned(part, stamp)
            state.fsync_directory(root)
            return result


def imported_seal(db, bounds=None):
    """Bind ordinal evidence and the immutable prefix of append-only dictionaries."""
    limits, digest = _native.imported_digest(db, bounds)
    return dict(domain="installed/immutable/v1", bounds=list(limits), digest=digest)


def verify_imported(db, report, row, parent, points):
    expected = report.get("imported")
    if expected is None:
        # Existing installations predate the approval-time seal. Establish
        # it from the authenticated parent, never from its mutable successor.
        expected = (parent or {}).get("imported")
        if expected is None:
            if not parent:
                raise ValueError("missing imported evidence seal, prepare a new approved stage")
            with points.publication(parent["generation"]) as (_, publisher):
                expected = imported_seal(publisher.db)
        row["imported"] = expected
    if imported_seal(db, expected["bounds"]) != expected:
        raise ValueError("changed imported evidence partition")


def _manifest(db):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_session'").fetchone():
        return None
    saved = db.execute("SELECT data FROM evidence_inventory WHERE id=1").fetchone()
    session = db.execute("SELECT domain,pins,layout,completed FROM evidence_session").fetchone()
    if not saved or not session:
        raise ValueError("missing installed evidence inventory")
    raw, = saved
    report = json.loads(raw)
    domain, pins, layout, complete = session
    if (domain != store.DOMAIN or layout not in ("parquet", "sqlite") or complete != 1
            or layout != report["layout"] or sha256(pins).hexdigest() != report["pins"]
            or encode(report) != raw):
        raise ValueError("inconsistent installed evidence inventory")
    return report


def inventory(db, *, timing=None):
    report = _manifest(db)
    if report is None:
        return None
    if timing is not None and timing.enabled:
        started = time.monotonic_ns()
    # Ordinals are unique integer primary keys. Count plus both ends proves
    # that the indexed archive covers precisely 1..N before the live tail.
    events = report["events"]
    bounds = db.execute("""SELECT (SELECT count(*) FROM evidence_occurrences),
        (SELECT coalesce(min(ordinal),0) FROM evidence_occurrences),
        (SELECT coalesce(max(ordinal),0) FROM evidence_occurrences),
        (SELECT count(*) FROM evidence_blocks)""").fetchone()
    if timing is not None and timing.enabled:
        timing.counters["evidence_bounds_ns"] += time.monotonic_ns() - started
    if type(events) is not int or bounds != (events, int(events > 0), events, report["blocks"]):
        raise ValueError("changed sealed evidence boundary")
    return report


def tail(db):
    """Pin live cursor positions in the same frozen image as sealed ordinals."""
    # All four rowid lookups use the rightmost index leaf. Full evidence
    # payloads remain authenticated by the ordered ranges and work digest.
    receipts, verdicts, comparisons, rewrites, steps = db.execute("""
        SELECT (SELECT coalesce(max(rowid),0) FROM proposals_seen),
               (SELECT coalesce(max(rowid),0) FROM recipient_verdicts),
               (SELECT coalesce(max(rowid),0) FROM comparison_log),
               (SELECT coalesce(max(rowid),0) FROM rewrite_decisions),
               (SELECT step FROM learning_state)""").fetchone()
    return dict(receipts=receipts, verdicts=verdicts, comparisons=comparisons, rewrites=rewrites, steps=steps)


def recheck(reader, dependencies=None):
    from .evidence_parquet import stamp

    for path, _, expected in reader.groups.files.values():
        info = path.lstat()
        if info.st_nlink != 1 or stamp(info) != expected:
            raise ValueError("changed evidence inventory during verification")
        if dependencies is not None:
            dependencies[path] = state._stamp(info)


def open_installed(db, root, record, *, inventories=None, timing=None):
    report = inventory(db, timing=timing)
    if report is None or record.get("evidence", {}).get("digest") != sha256(encode(report)).hexdigest():
        raise ValueError("missing or changed installed evidence")
    slot = record["evidence"]["slot"]
    if type(slot) is not int or slot not in (0, 1):
        raise ValueError("invalid evidence replica")
    if "ranges" in record or "through" in record["evidence"]:
        through = record["evidence"].get("through")
        if type(through) is not int or through != report["events"]:
            raise ValueError("changed sealed evidence boundary")
    key = slot, record["evidence"]["digest"]
    if inventories is not None and key in inventories:
        return store.Reader.bind(db, inventories[key])
    return store.Reader.embedded(db, root, report, _paths(root, report, slot))


def pair(db, root, head, reader, record, tmp, *, timing=None):
    # Pairing needs only the authenticated file list. The mandatory
    # open_installed on the frozen backup checks every ordinal boundary
    # before publication, without counting the entire live table twice.
    measured = timing is not None and timing.enabled
    if measured:
        start = time.monotonic_ns()
    report = _manifest(db)
    if reader is None or report != reader.report:
        raise ValueError("missing or changed live evidence")
    digest = sha256(encode(report)).hexdigest()
    if head and head.get("evidence", {}).get("digest") != digest:
        raise ValueError("changed recovery evidence")
    # After fallback the next generation number may skip a slot. Always
    # alternate from the actual parent, never from the marker number.
    slot = 1-head["evidence"]["slot"] if head else 0
    if measured:
        timing.counters["evidence_inventory_ns"] += time.monotonic_ns() - start
        start = time.monotonic_ns()
    paths = _paths(root, report, slot)
    if measured:
        timing.counters["evidence_paths_ns"] += time.monotonic_ns() - start
    copied = _copy(reader.groups.files, paths, report, tmp, timing=timing)
    record["evidence"] = dict(slot=slot, digest=digest, through=report["events"])
    return copied


def verify_baseline(db, row, parent, points, *, publishing, report=None, observer=None):
    """Protect the completed migration indexes separately from the append-only tail."""
    installed = "evidence" in row
    expected = (parent if publishing else row) or {}
    expected = expected.get("transition")
    if not installed and expected is None and not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name IN ('historical_firsts','template_keys','audit_rank_guard')"
    ).fetchone():
        return
    if installed:
        approved = (report if report is not None else inventory(db)).get("transition")
        if approved is not None:
            if expected is not None and expected != approved:
                raise ValueError("changed approved transition")
            expected = approved
    if expected is None and publishing and parent is not None:
        # A legacy marker lacks a transition receipt. Only the authenticated
        # previous image may establish one for a new generation.
        with points.publication(parent["generation"]) as (_, prior):
            expected = _native.transition_digest(prior.db)
    if observer is not None:
        from .novelty import transition_templates

        digest, proof = transition_templates(db, observer, row["generation"])
    else:
        digest, proof = _native.transition_digest(db), None
    if expected is not None and digest != expected:
        raise ValueError("changed historical membership, review ranks or template baseline")
    if publishing:
        row["transition"] = digest
    return proof
