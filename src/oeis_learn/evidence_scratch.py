"""Linux private writer identity. No ownership state enters a portable publication."""

from contextlib import contextmanager
from hashlib import sha256
import os
import re
from stat import S_ISDIR, S_ISREG
import tempfile

from .tested import encode

_ATTR = "user.oeis-learn.private"
_SEGMENT = re.compile(r"events-[0-9]{16}\.parquet")


def publish(source, destination):
    """Rename one private file atomically, without replacing a competing publication."""
    import ctypes
    import errno

    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, "renameat2"):
        raise OSError(errno.ENOTSUP, "atomic no-replace rename required")
    at_fdcwd, noreplace = -100, 1
    if libc.renameat2(at_fdcwd, os.fsencode(source), at_fdcwd, os.fsencode(destination), noreplace):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def _id(stat):
    return stat.st_dev, stat.st_ino


def _read(path):
    try:
        return os.getxattr(path, _ATTR, follow_symlinks=False)
    except OSError as error:
        raise ValueError("missing private writer identity, preserve the stage for inspection") from error


class Files:
    """Bind claims to a single private directory, input cut, purpose and inode.

    File identity alone is insufficient because deleted inode numbers can
    be recycled. A copied attribute alone is insufficient for the same reason.
    Caller holds the private directory or comparison-parent lock throughout.
    """

    def __init__(self, root, pins=None, *, create=False):
        self.root = root
        info = root.lstat()
        if not S_ISDIR(info.st_mode) or root.resolve() != root:
            raise ValueError("indirect private stage")
        self.directory = _id(info)
        if create:
            salt = os.urandom(32)
            value = salt + bytes.fromhex(pins)
            try:
                os.setxattr(root, _ATTR, value + sha256(value + encode(self.directory)).digest(),
                            os.XATTR_CREATE, follow_symlinks=False)
            except OSError as error:
                raise ValueError("private scratch requires filesystem user extended attributes") from error
        self.token = _read(root)
        self.pins = self.token[32:64].hex()
        if (len(self.token) != 96 or pins is not None and self.pins != pins or
                self.token[64:] != sha256(self.token[:64] + encode(self.directory)).digest()):
            raise ValueError("changed private stage pins or directory")

    def _value(self, role, info):
        raw = role.encode("ascii")
        return sha256(self.token + encode(_id(info)) + raw).digest() + raw

    def claim(self, fd, role):
        # Only ever called for a descriptor created exclusively by this writer.
        info = os.fstat(fd)
        if not S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("invalid private scratch file")
        os.setxattr(fd, _ATTR, self._value(role, info), os.XATTR_CREATE)
        os.fsync(fd)

    def require(self, path, role=None):
        info = path.lstat()
        if (path.parent != self.root or _id(self.root.lstat()) != self.directory
                or not S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError("unexpected private stage contents")
        value = _read(path)
        if path.name == ".segment.tmp" and role is None:
            role = value[32:].decode("ascii", errors="replace")
            if not _SEGMENT.fullmatch(role):
                raise ValueError("invalid private segment claim")
        if (value != self._value(role or path.name, info)
                or not os.path.samestat(info, path.lstat())):
            raise ValueError("changed private writer, inode or shard")
        return [*_id(info), info.st_ctime_ns, info.st_size]

    def unlink(self, path, role, *, stamp=None):
        if path.exists() or path.is_symlink():
            current = self.require(path, role)
            if stamp is not None and current != stamp:
                raise ValueError("changed private scratch before retirement")
            path.unlink()

    @contextmanager
    def create(self, path, role):
        with path.open("xb") as out:
            self.claim(out.fileno(), role)
            yield out

    def write(self, path, value, role=None):
        with self.create(path, role or path.name) as out:
            out.write(encode(value))
            out.flush()
            os.fsync(out.fileno())


def private_journal(db, root, image="work.sqlite"):
    """Keep one identifiable rollback journal even across a hard interruption."""
    files = Files(root)
    journal = root/(image+"-journal")
    if db.execute("PRAGMA journal_mode=TRUNCATE").fetchone() != ("truncate",):
        raise ValueError("private scratch cannot keep a durable rollback journal")
    if journal.exists():
        files.require(journal)
    else:
        with files.create(journal, journal.name):
            pass


def check_scratch(parent):
    """Exercise the directory and file operations on the actual scratch device."""
    from pathlib import Path
    with tempfile.TemporaryDirectory(dir=parent) as folder:
        files = Files(Path(folder).resolve(), "00"*32, create=True)
        test = files.root/"probe"
        files.write(test, {})
        files.require(test)
        # A shard is published with link(2), which atomically refuses
        # an existing destination, including one created after the check.
        os.link(test, files.root/"link", follow_symlinks=False)
