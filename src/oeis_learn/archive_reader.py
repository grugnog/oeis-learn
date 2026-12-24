"""Read archive publication metadata without initializing the learner."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

FORMAT = 1
ARCHIVE_FORMAT = 6
FORMAT_GUIDANCE = "Use Git revision 535462c4 for formats 1–5 or the writing revision. Keep the original intact."


def check_stopped_format(path):
    """Reject unknown stopped databases before SQLite can create sidecars or a writer lock."""
    if not path.is_file():
        return
    for suffix in ("-wal", "-journal"):
        try:
            if path.with_name(path.name + suffix).stat().st_size:
                return  # The transaction-aware check after opening must decide.
        except FileNotFoundError:
            pass
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] or db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
            check_format(db)


def open_reader(state, *, immutable=False):
    path = Path(state) / "archive.sqlite"
    check_stopped_format(path)
    if immutable:
        return immutable_image(path)
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def check_format(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version != ARCHIVE_FORMAT:
        raise ValueError(f"unsupported archive format {version}, expected {ARCHIVE_FORMAT}. {FORMAT_GUIDANCE}")
    if db.execute(
        "SELECT 1 FROM generations WHERE format!=? LIMIT 1", (FORMAT,)
    ).fetchone():
        raise ValueError(f"unsupported checkpoint generation format. {FORMAT_GUIDANCE}")


def read_assets(db, key, guests):
    rule = db.execute("SELECT guest,payload FROM rules WHERE id=?", (key,)).fetchone()
    if rule is None:
        raise ValueError("missing archived rule")
    guest_id, payload = rule
    if hashlib.sha256((guest_id + payload).encode()).hexdigest() != key:
        raise ValueError("archived rule digest mismatch")
    if guest_id not in guests:
        guest = db.execute("SELECT bytes FROM guests WHERE id=?", (guest_id,)).fetchone()
        if guest is None or hashlib.sha256(guest[0]).hexdigest() != guest_id:
            raise ValueError("missing or changed archived guest")
        guests[guest_id] = guest[0]
    return json.loads(payload), guests[guest_id]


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
