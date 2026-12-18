"""File and publication receipts for the host-side sampler validation command."""

from contextlib import closing, contextmanager
import fcntl
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import runpy
from tempfile import NamedTemporaryFile


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def atomic_output(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".pending", delete=False) as stream:
            temporary = Path(stream.name)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path, data):
    with atomic_output(path) as stream:
        stream.write(json.dumps(data, sort_keys=True, indent=2, allow_nan=False).encode() + b"\n")
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@cache
def archive_reader():
    # The host controller needs the same publication checks as the installed learner.
    source = Path(__file__).resolve().parents[1] / "src/oeis_learn/archive_reader.py"
    return runpy.run_path(str(source))


def checkpoint(state):
    reader = archive_reader()
    with closing(reader["open_reader"](state, immutable=True)) as db:
        db.execute("BEGIN")
        head = reader["latest"](db)
        if head is None:
            raise ValueError(f"no completed generation in {state}")
        number, _ = head
        receipt, status, name = reader["publication"](db, number)
    if name != f"generation-{number:08d}.pt" or not (state / name).is_file():
        raise ValueError(f"checkpoint for generation {number} is unavailable in {state}")
    return dict(generation=number, digest=receipt["checkpoint_digest"], status=status)


@contextmanager
def stopped_source(path):
    lockfile = path / "writer.lock"
    if not lockfile.is_file():
        raise ValueError("source writer.lock is missing; supply a closed discovery state")
    with lockfile.open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("source trainer is active; supply a stopped source snapshot") from error
        for suffix in ("-wal", "-journal"):
            sidecar = path / f"archive.sqlite{suffix}"
            if sidecar.is_file() and sidecar.stat().st_size:
                raise ValueError(f"source has a live SQLite {suffix[1:].upper()}; close its archive connections")
        yield


def catalog_identity(root):
    """Seal every mounted object and committed index page, including WAL contents."""
    if not (root / "inventory.sqlite").is_file():
        raise ValueError("catalog inventory.sqlite is missing")
    seal = hashlib.sha256()
    objects = 0

    def unreadable(error):
        raise error

    for base, dirs, files in os.walk(root, onerror=unreadable):
        dirs.sort()
        if any((Path(base) / name).is_symlink() for name in dirs):
            raise ValueError("unexpected directory link in catalog")
        for name in sorted(files):
            path = Path(base) / name
            relative = path.relative_to(root).as_posix()
            if relative == "inventory.sqlite-shm":
                continue  # SQLite shared memory contains transient index and lock state.
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"unexpected catalog object {relative}")
            seal.update(json.dumps([relative, file_digest(path)]).encode())
            objects += 1
    return dict(objects=objects, sha256=seal.hexdigest())
