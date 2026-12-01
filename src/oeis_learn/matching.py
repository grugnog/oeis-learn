"""Prepare the revision-scoped visible index while holding the run's writer lock."""

import os
import sqlite3
from contextlib import closing

from . import _native
from .state import fsync_directory


def index_metadata(path, revision):
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM metadata WHERE format=? AND revision=?",
                         (_native.VISIBLE_INDEX_FORMAT, revision)).fetchone()
        return dict(row, bytes=path.stat().st_size) if row else None


def prepare_index(catalog, root, revision, stopped):
    path = root / "visible-index.sqlite"
    try:
        metadata = index_metadata(path, revision)
    except sqlite3.DatabaseError:
        metadata = None
    if metadata is None:
        staging = path.with_suffix(".sqlite.pending")
        staging.unlink(missing_ok=True)
        builder = _native.VisibleIndexBuilder(catalog, str(staging))
        try:
            while True:
                if stopped():
                    raise InterruptedError("visible index build interrupted")
                if builder.step():
                    break
        finally:
            del builder
        # The last SQLite transaction is durable before the directory entry switches.
        os.replace(staging, path)
        fsync_directory(root)
        metadata = index_metadata(path, revision)
    return str(path), metadata
