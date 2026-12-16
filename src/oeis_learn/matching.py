"""Prepare the revision-scoped visible index while holding the run's writer lock."""

import os
import sqlite3
import sys
from contextlib import closing

from . import _native
from .state import fsync_directory


def index_metadata(path, revision, *, immutable=False):
    if not path.is_file():
        return None
    uri = path.resolve().as_uri() + "?mode=ro"
    if immutable:
        for suffix in ("-wal", "-journal"):
            sidecar = path.with_name(path.name + suffix)
            if sidecar.is_file() and sidecar.stat().st_size:
                raise ValueError("the read-only visible index has pending SQLite changes")
        uri += "&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM metadata WHERE format=? AND revision=?",
                         (_native.VISIBLE_INDEX_FORMAT, revision)).fetchone()
        return dict(row, bytes=path.stat().st_size) if row else None


def prepare_index(catalog, root, revision, stopped, *, read_only=False):
    path = root / "visible-index.sqlite"
    try:
        metadata = index_metadata(path, revision, immutable=read_only)
    except sqlite3.DatabaseError:
        metadata = None
    if metadata is None:
        if read_only:
            raise ValueError("no matching visible index in the read-only publication")
        print(f"Building visible index for catalog {revision}", file=sys.stderr, flush=True)
        staging = path.with_suffix(".sqlite.pending")
        for suffix in ("", "-journal"):
            staging.with_name(staging.name + suffix).unlink(missing_ok=True)
        builder = _native.VisibleIndexBuilder(catalog, str(staging))
        try:
            while True:
                if stopped():
                    raise InterruptedError("visible index build interrupted")
                if builder.step():
                    break
        finally:
            del builder
        metadata = index_metadata(staging, revision)
        if metadata is None:
            raise ValueError("catalog revision changed during visible index construction")
        # The last SQLite transaction is durable before the directory entry switches.
        os.replace(staging, path)
        fsync_directory(root)
    return str(path), metadata
