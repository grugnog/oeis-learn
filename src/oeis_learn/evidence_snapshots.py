"""Independent replicas for private stores and installed immutable evidence."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from . import evidence_store as store, state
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


def _copy(source, paths, report, tmp):
    copied = reused = 0
    for name, path in paths.items():
        size, digest = report["files"][name]
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError("indirect evidence replica")
        if path.exists() and path.stat().st_size == size and state.RecoveryPoints.digest(path) == digest:
            reused += size
            continue
        part = tmp/"part"
        origin = source[name][0] if isinstance(source, dict) else source/name
        with origin.open("rb") as src, part.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        if state.RecoveryPoints.digest(part) != digest:
            raise ValueError("changed evidence during save")
        os.replace(part, path)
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
        with locked_directory(root), tempfile.TemporaryDirectory(dir=root) as tmp:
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
            fault("before_install")
            os.replace(tmp/"seal", marker)
            state.fsync_directory(root)
            fault("installed")
            # Retire superseded receipts before reclaiming any of their objects.
            for old in commits:
                if old not in keep:
                    old.unlink()
            state.fsync_directory(root)
            keep.update(paths.values())
            for part in root.iterdir():
                if part not in keep and OBJECT.fullmatch(part.name):
                    part.unlink()
            state.fsync_directory(root)
            return dict(generation=generation, slot=slot, copied=copied, reused=reused,
                        marker_bytes=marker.stat().st_size)


def inventory(db):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_session'").fetchone():
        return None
    raw, = db.execute("SELECT data FROM evidence_inventory WHERE id=1").fetchone()
    report = json.loads(raw)
    domain, pins, layout, complete = db.execute(
        "SELECT domain,pins,layout,completed FROM evidence_session").fetchone()
    if (domain != store.DOMAIN or layout not in ("parquet", "sqlite") or complete != 1
            or layout != report["layout"] or sha256(pins).hexdigest() != report["pins"]
            or encode(report) != raw):
        raise ValueError("inconsistent installed evidence inventory")
    return report


def open_installed(db, root, record):
    report = inventory(db)
    if report is None or record.get("evidence", {}).get("digest") != sha256(encode(report)).hexdigest():
        raise ValueError("missing or changed installed evidence")
    paths = _paths(root, report, record["evidence"]["slot"])
    return store.Reader.embedded(db, root, report, paths)


def pair(db, root, head, reader, record, tmp):
    report = inventory(db)
    if reader is None or report != reader.report:
        raise ValueError("missing or changed live evidence")
    digest = sha256(encode(report)).hexdigest()
    if head and head.get("evidence", {}).get("digest") != digest:
        raise ValueError("changed recovery evidence")
    # After fallback the next generation number may skip a slot. Always
    # alternate from the actual parent, never from the marker number.
    slot = 1-head["evidence"]["slot"] if head else 0
    paths = _paths(root, report, slot)
    _copy(reader.groups.files, paths, report, tmp)
    record["evidence"] = dict(slot=slot, digest=digest)
