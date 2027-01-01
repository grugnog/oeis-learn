"""Keep current publications separate from pinned, stopped migration inputs."""

import os
import sqlite3
from pathlib import Path


def require_current(root):
    """Do not create locks, sidecars or a fresh publication in a historical save."""
    path = Path(root) / "archive.sqlite"
    if path.exists() or path.is_symlink():
        raise ValueError("historical archive. Use the producing revision for replay")


def standalone(path):
    """A stopped input cannot need journal replay or share a writable alias."""
    path = Path(path)
    if (not path.is_file() or path.resolve() != path.absolute()
            or path.stat().st_nlink != 1):
        raise ValueError(f"missing or indirect source image {path.name}")
    for suffix in ("-wal", "-journal", "-shm"):
        sidecar = path.with_name(path.name + suffix)
        if os.path.lexists(sidecar) and (sidecar.is_symlink() or not sidecar.is_file()
                or sidecar.stat().st_nlink != 1 or suffix != "-shm" and sidecar.stat().st_size):
            raise ValueError(f"immutable source has a nonempty SQLite {suffix[1:].upper()} or indirect sidecar")


def check_stopped(root, *, lock):
    if os.path.lexists(root/"switch.pending"):
        raise ValueError("pending producer switch on stopped source")
    path = root / "publisher.lock"
    if (path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1
            or not os.path.samestat(path.stat(), os.fstat(lock.fileno()))):
        raise ValueError("changed stopped source lock")
    db = root / "requests.sqlite"
    if os.path.lexists(db):
        standalone(db)
    elif any(os.path.lexists(str(db)+suffix) for suffix in ("-wal", "-journal", "-shm")):
        raise ValueError("orphan stopped SQLite sidecar")


def stopped(root):
    """Pin the same writer lock as the producing version, without creating it."""
    import fcntl

    path = Path(root) / "publisher.lock"
    if not path.is_file() or path.is_symlink():
        raise ValueError("cannot establish ownership of a stopped publication")
    require_current(root)
    guard = path.open("rb")
    try:
        fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as exc:
        guard.close()
        raise ValueError("migration requires a stopped publication") from exc
    try:
        check_stopped(Path(root), lock=guard)
    except BaseException:
        guard.close()
        raise
    return guard


def immutable_image(path):
    """Read a standalone SQLite image without creating a journal or SHM file."""
    path = Path(path)
    standalone(path)
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
