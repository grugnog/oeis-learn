"""Offline, same-policy maintenance on a new, independently usable copy."""

from contextlib import ExitStack, closing
from itertools import groupby
import json
import os
from pathlib import Path
import shutil
import sqlite3
from stat import S_ISDIR, S_ISREG
import tempfile

from . import _native, archive_reader, checkpoint_pages, migration_capacity, state
from .checkpoint_files import file_stamp, fsync_directory, verified_files
from .checkpoint_markers import metadata_seal
from .migration_io import locked_directory, write_marker


def _stamp(path):
    stat = path.lstat()
    if not S_ISREG(stat.st_mode) or stat.st_nlink != 1:
        raise ValueError("indirect or aliased portable dependency")
    return file_stamp(stat)


def _directories(root, paths):
    """Authenticate each parent once for this pinned graph, even for 60k siblings."""
    directories = {root}
    for path in paths:
        if path == root or ".." in path.relative_to(root).parts:
            raise ValueError("invalid portable path")
        directory = path.parent
        while directory not in directories:
            directories.add(directory)
            directory = directory.parent
    stamps = {}
    for directory in sorted(directories):
        stat = directory.lstat()
        if not S_ISDIR(stat.st_mode):
            raise ValueError("indirect portable dependency directory")
        stamps[directory] = file_stamp(stat)
    return stamps


def _inventory(points, cut):
    """Verify every independently copied dependency against its original cut."""
    root, paths = points.root.parent, cut.paths
    expected, approval = cut.expected, cut.approval
    files = {}
    directories = _directories(root, paths)
    for path in sorted(paths):
        try:
            before = _stamp(path)
            digest = points.digest(path)
        except FileNotFoundError as exc:
            raise ValueError("missing portable dependency") from exc
        if expected.get(path, digest) != digest or _stamp(path) != before:
            raise ValueError("changed portable dependency")
        files[path.relative_to(root)] = digest, before
    return files, directories, approval


def _budget(guard, points, row, phase, *, writing=False):
    """Reserve simultaneous scratch and output before opening a compressed image."""
    work = points.work_path(row)
    size = checkpoint_pages.image_size(work, header=row.get("ranges"))
    scratch = size if "ranges" in row or not work.is_file() else 0
    # SQLite can spill runs and their merge at once. VACUUM leaves its
    # output on the destination device while the source image stays open.
    guard.protect(work=size if writing else 0, temp=size, python_temp=scratch)
    guard.check(phase, dict(work=2*size if writing else 0, temp=2*size, python_temp=scratch))


def _pinned(points, history, guard):
    """Authenticate finite review inputs and preserve their work addresses."""
    from . import review

    inbox = points.root.parent / "requests.sqlite"
    if not inbox.exists():
        return set()
    guard.check("review mailbox", dict(temp=2*inbox.stat().st_size))
    pinned = set()
    with closing(archive_reader.immutable_image(inbox)) as db:
        if (db.execute("PRAGMA quick_check").fetchone() != ("ok",)
                or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise ValueError("damaged review mailbox")
        scopes = db.execute("""SELECT generation,digest,through,operation,snapshot FROM request_scope s
                               LEFT JOIN requests r ON s.id=r.id ORDER BY s.generation""")
        for n, requests in groupby(scopes, key=lambda row: row[0]):
            if type(n) is not int or not 1 <= n <= len(history):
                raise ValueError("unknown review generation or operation")
            _budget(guard, points, history[n-1][1], "review history")
            with points.publication(n) as (row, publisher):
                if row != history[n-1][1]:
                    raise ValueError("changed review generation")
                config = row["inputs"]["configuration"]
                epoch, watermark = publisher.epoch, review.watermark(publisher.db)
            # Drop the expanded image before walking this generation's requests.
            for generation, digest, through, operation, snapshot in requests:
                if type(generation) is not int or operation not in review.OPERATIONS:
                    raise ValueError("unknown review generation or operation")
                identity = review.review_identity(config, epoch, operation)
                saved = json.loads(through)
                if (config["snapshot"] != snapshot or saved != list(watermark) or any(type(v) is not int for v in saved)
                        or review._scope_digest(row, identity, watermark) != digest):
                    raise ValueError("changed review scope")
            pinned.add(n)
    return pinned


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
    installed = {}
    for relative, (digest, stamp) in files.items():
        path = source / relative
        if path in skip:
            continue
        if _stamp(path) != stamp:
            raise ValueError("changed source before repack")
        guard.protect(work=stamp[4])
        guard.check("copy", dict(work=stamp[4]))
        dest = target / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        if relative.parts[0] == "recovery" and not dest.name.endswith(".commit"):
            sealed = dest.suffix == ".json" and checkpoint_pages._sealed(path)
            checkpoint_pages.claim(dest, dest, "pack/v1 " + digest if sealed else digest)
        if state.RecoveryPoints.digest(dest) != digest:
            raise ValueError("changed companion file")
        with dest.open("rb") as stream:
            os.fsync(stream.fileno())
        installed[dest] = _stamp(dest)
    return installed


def _refresh(points, head, part, guard, page_size, *, rewrite):
    """Start current.sqlite from the verified committed head, never the live WAL."""
    dest = points.root.parent / "current.sqlite"
    _budget(guard, points, head, "refresh", writing=True)
    with checkpoint_pages.readable(points.work_path(head), header=head.get("ranges")) as work:
        if rewrite:
            _rewrite(work, part, page_size)
        else:
            shutil.copyfile(work, part)
            if points.digest(part) != head["work"]:
                raise ValueError("changed refreshed image")
        with part.open("rb") as stream:
            os.fsync(stream.fileno())
        part.rename(dest)


def repack(source, destination, *, page_size=None, fault=lambda phase: None):
    """Rewrite standalone images or preserve a sealed split inventory byte for byte."""
    source, dest = Path(source).absolute(), Path(destination).absolute()
    if (source.resolve() != source or dest.resolve() != dest or dest.exists() or dest.is_symlink()
            or dest.is_relative_to(source) or source.is_relative_to(dest)):
        raise ValueError("repack needs a new independent destination")
    if page_size is not None and (type(page_size) is not int or not 512 <= page_size <= 65536
                                  or page_size & (page_size-1)):
        raise ValueError("invalid SQLite page size")
    temp, sort = migration_capacity.scratch_paths(source, dest)
    guard = migration_capacity.Guard(dict(work=dest.parent, temp=sort, python_temp=temp))
    from .recovery_inventory import Purpose, walk

    old = state.RecoveryPoints(source)
    with (archive_reader.stopped(source), locked_directory(source),
          checkpoint_pages.pin(old.root), verified_files(), ExitStack() as stack):
        # Validate all header bounds first, so a huge prior generation
        # cannot be discovered after the first expansion or copy.
        def check_history(row):
            _budget(guard, old, row, "verify history")

        for _, row in old.history():
            check_history(row)
        inventory = walk(old, Purpose.PORTABLE, before_image=check_history)
        history = inventory.history
        files, source_dirs, approval = _inventory(old, inventory)
        pinned = _pinned(old, history, guard)
        # A split or a repaired fork can have non-adjacent parent pointers.
        # Preserve every published address on such a cut.
        preserve = any("ranges" in row or old.forked(row) for _, row in history)
        recent = [] if preserve else history[-2:]
        images = {old.work_path(row) for _, row in recent}
        # A no-op work image may still serve an older marker.
        for _, row in history[:-2]:
            images.discard(old.work_path(row))
        folder = stack.enter_context(tempfile.TemporaryDirectory(dir=dest.parent))
        cut = Path(folder) / "cut"
        part = Path(folder) / "image"
        new = state.RecoveryPoints(cut)
        new.root.mkdir(parents=True)
        skip = images | {marker for marker, _ in recent}
        if approval:
            skip.add(source / "installation.json")
        installed = _copy(source, cut, files, skip, guard)
        if not recent:
            fault("image")
        rewritten = 0
        previous = None
        for _, record in recent:
            row = record.copy()
            image = old.work_path(row)
            _budget(guard, old, record, "repack", writing=True)
            if row["generation"] in pinned:
                shutil.copyfile(image, part)
                if new.digest(part) != row["work"]:
                    raise ValueError("changed review generation")
            else:
                _rewrite(image, part, page_size)
                rewritten += 1
            row.pop("work_replica", None)
            row["work"] = new._install(part, record=row, field="work", head=previous)
            installed.setdefault(new.work_path(row), _stamp(new.work_path(row)))
            if part.exists():
                part.unlink()  # This call's private, duplicate VACUUM output.
            if previous:
                row["parent"] = [previous["generation"], previous["work"]]
            # The source passed full verification. The rewritten image must
            # pass the same independent check before this marker is exposed.
            row["verified_metadata"] = metadata_seal(row)
            previous = row
            write_marker(part, row)
            marker = part.rename(new.root/f'{row["generation"]:016d}-{new.digest(part)}.commit')
            installed[marker] = _stamp(marker)
            fault("image")
        copied = new.history()
        if len(copied) != len(history):
            raise ValueError("missing repacked generations")
        if approval:
            # VACUUM can change the physical generation-one address. Bind its
            # new marker to the same approved logical publication.
            seal = cut / "installation.json"
            write_marker(seal, dict(approval=approval, marker=copied[0][0].name))
            installed[seal] = _stamp(seal)
        # Every unchanged asset was verified byte-for-byte while copying.
        # Re-open the two rewritten pairs independently, without decoding
        # the immutable occurrence history once per generation a second time.
        for _, row in copied[-2:]:
            _budget(guard, new, row, "verify repack")
            if new.record(row["generation"])[0] != row:
                raise ValueError("changed repacked generation")
        head = copied[-1][1]
        _refresh(new, head, part, guard, page_size, rewrite=preserve or head["generation"] in pinned)
        installed[cut / "current.sqlite"] = _stamp(cut / "current.sqlite")
        directories = _directories(cut, installed)
        for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
            if any(p not in installed and p not in directories for p in directory.iterdir()):
                raise ValueError("unexpected repack destination asset")
            fsync_directory(directory)
        fault("verified")
        with locked_directory(dest.parent):
            if (dest.exists() or dest.is_symlink()
                    or any(file_stamp(p.lstat()) != stamp for p, stamp in source_dirs.items())
                    or any(file_stamp(p.lstat()) != stamp for p, stamp in directories.items())
                    or any(_stamp(source / name) != stamp for name, (_, stamp) in files.items())
                    or any(_stamp(path) != stamp for path, stamp in installed.items())):
                raise ValueError("changed source or repack destination")
            cut.rename(dest)
            fsync_directory(Path(folder))
            fsync_directory(dest.parent)
        return dict(status="repacked", rewritten=rewritten, skipped_pinned=min(2, len(history))-rewritten,
                    generations=len(history), current_refreshed=True, page_size=page_size,
                    required_catalog_snapshot=head["inputs"]["configuration"]["snapshot"])
