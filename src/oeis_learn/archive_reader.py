"""Keep current publications separate from pinned, stopped migration inputs."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
import os
import sqlite3
from pathlib import Path


def require_current(root):
    """Do not create locks, sidecars or a fresh publication in a historical save."""
    path = Path(root) / "archive.sqlite"
    if path.exists() or path.is_symlink():
        raise ValueError("historical archive. Use migrate --preview --stage PATH on a stopped format-6 save, "
                         "or use its producing revision for historical replay")


def stopped(root, *, current):
    """Pin the same writer lock as the producing version, without creating it."""
    import fcntl

    path = Path(root) / ("publisher.lock" if current else "writer.lock")
    if not path.is_file() or path.is_symlink():
        raise ValueError("cannot establish ownership of a stopped publication")
    guard = path.open("rb")
    try:
        fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as exc:
        guard.close()
        raise ValueError("migration requires a stopped publication") from exc
    return guard


def immutable_image(path):
    """Read a standalone SQLite image without creating a journal or SHM file."""
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"missing or indirect source image {path.name}")
    for suffix in ("-wal", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError(f"immutable source has a nonempty SQLite {suffix[1:].upper()}")
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)


@contextmanager
def native_source(source):
    """Transfer both files while the outer stopped lock is held. Never open a file in both SQLite runtimes."""
    from . import _native, state

    if source.publisher or source.receipt["archive_format"] != 6:
        raise ValueError("expected a stopped format-6 publication")
    source.db.close()
    if source.history is not None:
        source.history.close()
    with ExitStack() as stack:
        def own(name):
            path = source.root / name
            if path.resolve() != path or not path.is_file():
                raise ValueError("indirect stopped source")
            before = path.stat()
            db = stack.enter_context(closing(_native.Store(path, readonly=True, immutable=True)))
            if (state.RecoveryPoints.digest(path) != source.assets[name]
                    or not os.path.samestat(before, path.stat())):
                raise ValueError("changed source during native handoff")
            return db

        archive = own("archive.sqlite")
        lineage = own("history/lineage.sqlite") if source.history is not None else None
        yield replace(source, db=archive, history=lineage)
