"""Offline, same-policy maintenance on a new, independently usable copy."""

from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from . import _native, archive_reader, migration_capacity, state
from .migration_io import locked_directory, write_marker


def _inventory(root):
    files = {}
    directories = [root]
    while directories:
        for path in directories.pop().iterdir():
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError("indirect or special file in stopped save")
            if path.is_dir():
                directories.append(path)
            else:
                files[path.relative_to(root)] = state.RecoveryPoints.digest(path)
    return files


def _pinned(root):
    # Finite reviews authenticate the physical work address. A previous
    # enrollment may also have recorded this digest inside a frozen scan.
    # Leave referenced images byte-identical until those scopes retire.
    inbox = root/"requests.sqlite"
    if not inbox.exists():
        return set()
    with closing(archive_reader.immutable_image(inbox)) as db:
        return {generation for generation, in db.execute("SELECT DISTINCT generation FROM request_scope")}


def _verify(points):
    markers = points._records()
    if not markers:
        raise ValueError("missing stopped checkpoints")
    rows = {}
    for i, marker in enumerate(markers):
        generation = int(marker.name[:16])
        with points._select(generation, require_learner=i < 2) as (row, publisher, _, _):
            if publisher.evidence is not None:
                publisher.evidence.verify()
            if i >= 2:
                if points.learner_path(row).exists():
                    points._load_learner(row)
                else:
                    points._read_compact(row, points.scoring_path(row))
            rows[marker] = row
    return rows


def _digest(path):
    with closing(_native.Store(path, readonly=True, immutable=True)) as db:
        if (db.execute("PRAGMA quick_check").fetchone() != ("ok",)
                or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise ValueError("damaged SQLite checkpoint")
        return _native.maintenance_digest(db)


def _rewrite(image, output, page_size):
    before = _digest(image)
    # Immutable SQLite handles can silently ignore a page size change.
    # Only open a plain, closed rollback-journal image in mode=ro.
    with image.open("rb") as stream:
        plain = stream.read(20)[18:] == b"\x01\x01"
    if not plain or any(Path(str(image)+suffix).exists() for suffix in ("-wal", "-journal", "-shm")):
        raise ValueError("expected a closed standalone checkpoint")
    with closing(sqlite3.connect(image.as_uri()+"?mode=ro", uri=True)) as db:
        if page_size is not None:
            db.execute(f"PRAGMA page_size={page_size}")
        db.execute("VACUUM INTO ?", (str(output),))
    with closing(archive_reader.immutable_image(output)) as db:
        if page_size is not None and db.execute("PRAGMA page_size").fetchone() != (page_size,):
            raise ValueError("wrong repacked page size")
    if before != _digest(output):
        raise ValueError("repack changed schema, values or cursor positions")


def _copy(source, target, files, skip, guard):
    for path, digest in files.items():
        if (source/path) in skip:
            continue
        guard.check("copy", dict(work=(source/path).stat().st_size))
        dest = target/path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source/path, dest)
        with dest.open("rb") as stream:
            os.fsync(stream.fileno())
        if state.RecoveryPoints.digest(dest) != digest:
            raise ValueError("changed companion file")


def repack(source, destination, *, page_size=None, fault=lambda phase: None):
    """Rewrite both standalone work images without changing any logical generation."""
    source, dest = Path(source).absolute(), Path(destination).absolute()
    if (source.resolve() != source or dest.resolve() != dest or dest.exists() or dest.is_symlink()
            or dest.is_relative_to(source) or source.is_relative_to(dest)):
        raise ValueError("repack needs a new independent destination")
    if page_size is not None and (type(page_size) is not int or not 512 <= page_size <= 65536
                                  or page_size & (page_size-1)):
        raise ValueError("invalid SQLite page size")
    temp, sort = migration_capacity.scratch_paths(source, dest)
    guard = migration_capacity.Guard(dict(work=dest.parent, temp=sort, python_temp=temp))
    old = state.RecoveryPoints(source)
    with archive_reader.stopped(source, current=True), tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        files = _inventory(source)
        records = _verify(old)
        # Older compressed images keep their original addresses and parent chain.
        recent = list(records)[:2]
        images = {old.root/records[m]["work"] for m in recent}
        if len(images) != len(recent) or any(not p.is_file() for p in images):
            raise ValueError("expected independent standalone checkpoints")
        cut = Path(folder)/"cut"
        new = state.RecoveryPoints(cut)
        new.root.mkdir(parents=True)
        pinned = _pinned(source)
        _copy(source, cut, files, images.union(recent), guard)
        changed = {}
        for marker in reversed(recent):
            row = records[marker].copy()
            image = old.root / row["work"]
            guard.check("repack", dict(work=image.stat().st_size))
            part = Path(folder)/"image"
            if row["generation"] in pinned:
                shutil.copyfile(image, part)
                if new.digest(part) != row["work"]:
                    raise ValueError("changed review generation")
            else:
                _rewrite(image, part, page_size)
            row["work"] = new._install(part)
            if row["work"] in changed.values():
                raise ValueError("repack would collapse independent checkpoints")
            if row["parent"] and row["parent"][0] in changed:
                parent = row["parent"][0]
                row["parent"] = [parent, changed[parent]]
            changed[row["generation"]] = row["work"]
            write_marker(part, row)
            part.rename(new.root/f'{row["generation"]:016d}-{new.digest(part)}.commit')
            fault("image")
        if len(_verify(new)) != len(records):
            raise ValueError("missing repacked generations")
        for directory, _, _ in os.walk(cut, topdown=False):
            state.fsync_directory(directory)
        fault("verified")
        with locked_directory(dest.parent):
            if dest.exists() or dest.is_symlink() or files != _inventory(source):
                raise ValueError("changed source or repack destination")
            cut.rename(dest)
            state.fsync_directory(dest.parent)
