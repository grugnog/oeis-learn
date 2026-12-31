"""Writer-private checkpoint stages. Never recursively delete a directory."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

ATTRIBUTE = "user.oeis.checkpoint"
UNSUPPORTED = (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EPERM)
PREFIX = ".checkpoint-"


def _label(path, parent, info):
    # Also issued by the native create_new path for the work image and marker.
    return f"stage/v1 {parent.st_ino} {info.st_ino} {path.name}".encode()


def _tag(path, fd):
    try:
        os.setxattr(fd, ATTRIBUTE, _label(path, path.parent.stat(), os.fstat(fd)))
    except OSError as exc:
        if exc.errno not in UNSUPPORTED:
            raise


@contextmanager
def create(path, mode="xb"):
    with path.open(mode) as stream:
        if path.parent.name.startswith(PREFIX):
            _tag(path, stream.fileno())
        yield stream


def _matches(path, parent, info):
    try:
        return os.getxattr(path, ATTRIBUTE, follow_symlinks=False) == _label(path, parent, info)
    except OSError as exc:
        if exc.errno not in (*UNSUPPORTED, errno.ENODATA):
            raise
        return False


def _discard(folder, expected=None):
    from .state import fsync_directory, _stamp

    try:
        info = folder.lstat()
    except FileNotFoundError:
        return  # Promoted to a durable .archive transaction.
    if not stat.S_ISDIR(info.st_mode) or expected and not os.path.samestat(info, expected):
        return
    if not _matches(folder, folder.parent.lstat(), info):
        # The creating process still has this exact directory open, even on
        # a volume without xattrs. Never infer ownership of files inside it.
        if expected and not any(folder.iterdir()) and os.path.samestat(info, folder.lstat()):
            folder.rmdir()
            fsync_directory(folder.parent)
        return
    changed = False
    for path in folder.iterdir():
        child = path.lstat()
        if (stat.S_ISREG(child.st_mode) and child.st_nlink == 1 and _matches(path, info, child)
                and os.path.samestat(info, folder.lstat()) and _stamp(child) == _stamp(path.lstat())):
            path.unlink()
            changed = True
    if os.path.samestat(info, folder.lstat()) and not any(folder.iterdir()):
        folder.rmdir()
        changed = True
    if changed:
        fsync_directory(folder.parent)
    return changed


@contextmanager
def directory(parent):
    from .state import fsync_directory

    path = parent / (PREFIX + uuid4().hex)
    path.mkdir(mode=0o700)
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        identity = os.fstat(fd)
        _tag(path, fd)
        fsync_directory(parent)
        yield path
    finally:
        try:
            _discard(path, identity)
        finally:
            os.close(fd)


def sweep(root, limit=32):
    """Only under the writer and exclusive image pin. Ignore legacy tmp names."""
    pages = root / "pages"
    for base in (root, pages, pages/"replica-0", pages/"replica-1"):
        if base.is_symlink() or pages.is_symlink() or not base.is_dir():
            continue
        for path in base.iterdir():
            if re.fullmatch(r"\.checkpoint-[0-9a-f]{32}", path.name) and _discard(path):
                limit -= 1
                if not limit:
                    return
