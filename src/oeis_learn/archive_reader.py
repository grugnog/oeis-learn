"""Read archive publication metadata without initializing the learner."""

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

FORMAT = 1
ARCHIVE_FORMAT = 6
FORMAT_GUIDANCE = "Use the Git revision that wrote this archive or a compatible reader. Keep the original intact."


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
    if not immutable:
        check_stopped_format(path)
    uri = path.resolve().as_uri() + "?mode=ro"
    # The workstation handoff pins a stopped, checkpointed source under its writer lock.
    wal = path.with_name("archive.sqlite-wal")
    if immutable or (os.environ.get("OEIS_IMMUTABLE_SOURCE") == str(path.parent.resolve())
                     and not (wal.exists() and wal.stat().st_size)):
        uri += "&immutable=1"
    return sqlite3.connect(uri, uri=True)


def check_format(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in range(1, ARCHIVE_FORMAT + 1):
        raise ValueError(f"unsupported archive format {version}, expected 1 through {ARCHIVE_FORMAT}. {FORMAT_GUIDANCE}")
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


def capture(db, source, directory, generation):
    """Pair a SQLite read transaction with an open checkpoint inode."""
    import shutil
    import tempfile
    from contextlib import closing

    for attempt in range(3):
        db.execute("BEGIN")
        try:
            head = latest(db)
            if not head:
                raise ValueError("no completed source generation")
            number = head[0] if generation is None else generation
            receipt, _, filename = publication(db, number)
            if filename != f"generation-{number:08d}.pt" or (source / filename).is_symlink():
                raise ValueError("invalid source bundle path")
            try:
                bundle = (source / filename).open("rb")
            except FileNotFoundError:
                if generation is not None or attempt == 2:
                    raise ValueError(f"missing retained checkpoint for generation {number}") from None
                continue
            with bundle, tempfile.TemporaryDirectory(dir=directory) as staging:
                stage = Path(staging)
                size = db.execute("PRAGMA page_count").fetchone()[0] * db.execute(
                    "PRAGMA page_size").fetchone()[0] + os.fstat(bundle.fileno()).st_size
                # Capture needs a private database and bundle while the prior
                # pin and any committed source WAL remain intact on disk.
                size += 2 * db.execute("PRAGMA page_size").fetchone()[0]
                if shutil.disk_usage(directory).free < size:
                    raise OSError(f"insufficient snapshot space, need at least {size} bytes")
                with closing(sqlite3.connect(stage / "source.sqlite")) as copy:
                    db.backup(copy, pages=4096)
                    db.rollback()
                    copy.execute("PRAGMA journal_mode=DELETE")
                    if publication(copy, number)[0] != receipt:
                        raise ValueError("snapshot publication mismatch")
                with (stage / "checkpoint.pt").open("xb") as out:
                    shutil.copyfileobj(bundle, out, 1 << 20)
                    out.flush()
                    os.fsync(out.fileno())
                for name in ("source.sqlite", "checkpoint.pt"):
                    (stage / name).replace(directory / name)
                return receipt
        finally:
            if db.in_transaction:
                db.rollback()
