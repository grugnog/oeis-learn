"""Physical file identity and digest reuse within verified recovery cuts."""

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import os


def fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def ensure_durable_directory(path):
    """Persist parent entries top down, including a retry of an interrupted mkdir."""
    missing = [path]
    while not missing[-1].parent.exists():
        missing.append(missing[-1].parent)
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        fsync_directory(directory.parent)


_reads = ContextVar("recovery_authenticated_files", default=None)


@contextmanager
def verified_files(*, timing=None, previous=None):
    """Reuse checks under the pin, limiting a writer to the last successful cut."""
    if _reads.get() is not None:
        yield
        return
    current = {}
    token = _reads.set((current, timing, previous))
    try:
        yield
        if previous is not None:
            previous.clear()
            previous.update(current)
    finally:
        _reads.reset(token)


def file_stamp(st):
    return st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size, st.st_nlink


def observed(path):
    try:
        return file_stamp(path.lstat())
    except FileNotFoundError:
        return None


def unchanged(files):
    return all(observed(p) == stamp for p, stamp in files.items())


def digest(path):
    active = _reads.get()
    if active is None:
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    cache, timing, previous = active
    key = file_stamp(path.lstat())
    if key in cache:
        return cache[key]
    if previous is not None and key in previous:
        cache[key] = previous[key]
        if timing is not None and timing.enabled:
            timing.counters["reused_verified_file_bytes"] += key[4]
        return cache[key]
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
        if key != file_stamp(os.fstat(f.fileno())) or key != file_stamp(path.lstat()):
            raise ValueError("changed recovery asset during verification")
    if timing is not None and timing.enabled:
        timing.counters["verified_file_bytes"] += key[4]
        timing.counters["verified_files"] += 1
    cache[key] = digest
    return digest


def captured_digests():
    """Give the verifier its own snapshot of this writer's checked files."""
    current, _, previous = _reads.get()
    return {**previous, **current}
