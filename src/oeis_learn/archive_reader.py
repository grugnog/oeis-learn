"""Read archive publication metadata without initializing the learner."""

import json
import os
import re
import sqlite3
from pathlib import Path

from . import compact

FORMAT = 1
ARCHIVE_FORMAT = compact.VERSION


def open_reader(state, *, immutable=False):
    path = Path(state) / "archive.sqlite"
    uri = path.resolve().as_uri() + "?mode=ro"
    # The workstation handoff pins a stopped, checkpointed source under its writer lock.
    if immutable or os.environ.get("OEIS_IMMUTABLE_SOURCE") == str(path.parent.resolve()):
        uri += "&immutable=1"
    return sqlite3.connect(uri, uri=True)


def check_format(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in range(1, ARCHIVE_FORMAT + 1):
        raise ValueError(f"unsupported archive format {version}, expected 1 through {ARCHIVE_FORMAT}")
    if db.execute(
        "SELECT 1 FROM generations WHERE format!=? LIMIT 1", (FORMAT,)
    ).fetchone():
        raise ValueError("unsupported checkpoint generation format")


def latest(db):
    check_format(db)
    return db.execute("""SELECT id,summary FROM generations WHERE summary IS NOT NULL
        AND id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)
        ORDER BY id DESC LIMIT 1""").fetchone()


def publication(db, generation):
    check_format(db)
    row = db.execute("""SELECT bundle,digest,summary FROM generations
        WHERE id=? AND summary IS NOT NULL AND id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)""",
        (generation,)).fetchone()
    if row is None or not re.fullmatch(r"[0-9a-f]{64}", row[1] or ""):
        raise ValueError(f"generation {generation} has no completed publication")
    bundle, digest, summary = row
    status = json.loads(summary)
    revision, = db.execute("SELECT value FROM info WHERE key='revision'").fetchone()
    if (status.get("save_generation") != generation or status.get("catalog_revision") != revision
            or not status.get("run_id") or type(status.get("model_version")) is not int):
        raise ValueError("invalid publication identity")
    receipt = dict(generation=generation, checkpoint_digest=digest, catalog_revision=revision,
                   run_id=status["run_id"], model_version=status["model_version"],
                   source_revision=status.get("source_revision"))
    return receipt, status, bundle
