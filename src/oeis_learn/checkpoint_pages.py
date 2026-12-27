"""Seal ordered SQLite ranges and verify them against the original frozen backup."""

from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import zlib


PAGE_BYTES = 64 << 10


def _stage_range(path, block):
    """A worker may write only a private, previously absent staging file."""
    with path.open("xb") as out:
        out.write(zlib.compress(block, 1))
        out.flush()
        os.fsync(out.fileno())


def _stage_image(image, folder, staging, workers):
    # A short queue lets compression and sync overlap. Only the owner
    # installs files and orders the manifest. It never depends on which
    # worker finishes first, including when a range repeats in flight.
    from concurrent.futures import ThreadPoolExecutor

    pending = {}
    reused = written = 0
    parts = []
    digest = hashlib.sha256()

    def install_first():
        nonlocal written
        key = next(iter(pending))
        pending.pop(key).result()
        written += (staging / key).stat().st_size
        (staging / key).replace(folder / key)

    with ThreadPoolExecutor(max_workers=workers) if workers > 1 else nullcontext() as pool:
        created = set()
        while block := image.read(PAGE_BYTES):
            digest.update(block)
            key = hashlib.sha256(block).hexdigest()
            parts.append(key)
            if key in created:
                continue
            created.add(key)
            if (folder/key).exists():
                reused += (folder/key).stat().st_size
                continue
            if pool is None:
                _stage_range(staging / key, block)
                written += (staging / key).stat().st_size
                (staging / key).replace(folder / key)
            else:
                if len(pending) == workers * 2:
                    install_first()
                pending[key] = pool.submit(_stage_range, staging / key, block)
        while pending:
            install_first()
    return digest.hexdigest(), parts, reused, written


def archive(path, *, retire=True, workers=1, timing=None):
    """Keep the newest two standalone. Convert an older image atomically."""
    from .state import ensure_durable_directory, fsync_directory

    if type(workers) is not int or workers not in (1, 2):
        raise ValueError("expected one or two archive workers")
    if not path.is_file() or path.is_symlink():
        return
    folder = path.parent / "pages"
    if folder.is_symlink():
        raise ValueError("indirect recovery ranges")
    ensure_durable_directory(folder)
    with tempfile.TemporaryDirectory(dir=folder) as tmp, path.open("rb") as image:
        digest, parts, reused, written = _stage_image(image, folder, Path(tmp), workers)
        if timing is not None and timing.enabled:
            timing.counters["range_written_bytes"] += written
            timing.counters["range_reused_bytes"] += reused
        if digest != path.name:
            return
        manifest = Path(tmp) / "ranges"
        with manifest.open("x") as out:
            json.dump(parts, out)
            out.flush()
            os.fsync(out.fileno())
        manifest.replace(folder / (path.name + ".json"))
        fsync_directory(folder)
        # Verify the exact committed bytes before releasing the old full copy.
        with timing.span("verify_ranges") if timing is not None else nullcontext():
            materialize(path)
        if retire:
            path.unlink()
            fsync_directory(path.parent)
        return True


@contextmanager
def pin(directory, *, exclusive=False):
    """Serialize retirement against image publication and cold readers."""
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB if exclusive else fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def _replica(pages, slot):
    if type(slot) is not int or slot not in (0, 1):
        raise ValueError("invalid range replica")
    folder = pages / f"replica-{slot}"
    if pages.is_symlink() or folder.is_symlink():
        raise ValueError("indirect recovery ranges")
    return folder


def freeze(source, root, slot, workers, fault, *, timing=None):
    """Seal one complete image on one side of the two independent stores."""
    from .state import ensure_durable_directory, fsync_directory

    if type(workers) is not int or workers not in (1, 2):
        raise ValueError("expected one or two archive workers")
    folder = _replica(root / "pages", slot)
    ensure_durable_directory(folder)
    with tempfile.TemporaryDirectory(dir=folder) as tmp, source.open("rb") as stream:
        tmp = Path(tmp)
        fault("before_range")
        digest, keys, reused, written = _stage_image(stream, folder, tmp, workers)
        if timing is not None and timing.enabled:
            timing.counters["range_written_bytes"] += written
            timing.counters["range_reused_bytes"] += reused
        with timing.span("range_sync") if timing is not None else nullcontext():
            fsync_directory(folder)
        fault("after_range")
        # The exact same frozen image may occur on consecutive saves. Even
        # its small manifest must have an independent copy in each slot.
        manifest = folder / (digest + ".json")
        raw = json.dumps(dict(format=2, slot=slot, keys=keys), separators=(",", ":")).encode()
        if manifest.is_symlink() or manifest.exists() and manifest.read_bytes() != raw:
            raise ValueError("conflicting recovery manifest")
        with timing.span("range_sync") if timing is not None else nullcontext():
            if not manifest.exists():
                path = tmp / "manifest"
                with path.open("xb") as data:
                    data.write(raw)
                    data.flush()
                    os.fsync(data.fileno())
                os.replace(path, manifest)
            fsync_directory(folder)
        fault("manifest")
        header = dict(slot=slot, digest=hashlib.sha256(raw).hexdigest(), bytes=stream.tell(),
                      count=len(keys), reused=reused)
        with timing.span("verify_ranges") if timing is not None else nullcontext():
            materialize(root / digest, header=header)
        return digest, header


def verify_cut(path, header):
    if not isinstance(header, dict):
        raise ValueError("invalid split work address")
    next(segments(path, header=header))


def segments(path, *, header=None):
    """Return the exact manifest and ordered files without expanding the image."""
    folder = path.parent / "pages"
    name = path.name + ".json"
    if folder.is_symlink():
        raise ValueError("indirect recovery ranges")
    if header is not None:
        if not isinstance(header, dict):
            raise ValueError("invalid split work address")
        folder = _replica(folder, header.get("slot"))
    elif not (folder / name).exists():
        # Earlier callers know only the digest. Current recovery and export
        # always pass the marker, so a missing replica cannot borrow its peer.
        for slot in (0, 1):
            candidate = _replica(folder, slot)
            if (candidate / name).is_file():
                folder = candidate
                break
    manifest = folder / name
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_nlink != 1:
        raise ValueError("missing or indirect recovery manifest")
    raw = manifest.read_bytes()
    keys = json.loads(raw)
    if isinstance(keys, dict):
        if (set(keys) != {"format", "keys", "slot"} or keys["format"] != 2
                or folder != _replica(path.parent / "pages", keys["slot"])):
            raise ValueError("invalid recovery manifest")
        keys = keys["keys"]
    elif header is not None or folder.name != "pages":
        raise ValueError("invalid recovery manifest")
    if not isinstance(keys, list) or not keys:
        raise ValueError("invalid recovery manifest")
    if header is not None and (type(header.get("count")) is not int or header["count"] != len(keys)
                               or type(header.get("bytes")) is not int
                               or not (len(keys)-1)*PAGE_BYTES < header["bytes"] <= len(keys)*PAGE_BYTES
                               or hashlib.sha256(raw).hexdigest() != header.get("digest")):
        raise ValueError("changed recovery ranges")
    yield manifest
    for key in keys:
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("invalid recovery range")
        part = folder / key
        if part.is_symlink() or not part.is_file() or part.stat().st_nlink != 1:
            raise ValueError("missing or indirect recovery range")
        yield part


def materialize(path, target=None, *, header=None):
    digest = hashlib.sha256()
    parts = segments(path, header=header)
    next(parts)  # skip the manifest
    previous = PAGE_BYTES
    for part in parts:
        # A valid final image digest alone does not authenticate the shared
        # range names or bound expansion of a damaged compressed segment.
        if previous != PAGE_BYTES or part.stat().st_size > PAGE_BYTES + 1024:
            raise ValueError("invalid recovery range length")
        reader = zlib.decompressobj()
        try:
            block = reader.decompress(part.read_bytes(), PAGE_BYTES + 1)
        except zlib.error as exc:
            raise ValueError("damaged recovery range") from exc
        if (not reader.eof or reader.unused_data or reader.unconsumed_tail
                or not 0 < len(block) <= PAGE_BYTES or hashlib.sha256(block).hexdigest() != part.name):
            raise ValueError("corrupt recovery range")
        previous = len(block)
        digest.update(block)
        if target is not None:
            target.write(block)
    if header is not None and header["bytes"] != (header["count"]-1)*PAGE_BYTES + previous:
        raise ValueError("invalid recovery range length")
    if digest.hexdigest() != path.name:
        raise ValueError("corrupt work segment")


@contextmanager
def readable(path, *, header=None):
    """Historical inspection must never write to the inspected publication."""
    if path.is_symlink():
        raise ValueError("indirect recovery image")
    if header is None and path.is_file():
        yield path
    else:
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / path.name
            with image.open("xb") as target:
                if header is None:
                    materialize(path, target)
                else:
                    materialize(path, target, header=header)
            yield image


def reclaim(root, keep):
    """Only the private replica directories contain expendable orphan ranges."""
    from .state import fsync_directory

    directories, candidates = [], []
    for slot in (0, 1):
        directory = _replica(root / "pages", slot)
        if not directory.exists():
            continue
        directories.append(directory)
        for path in directory.iterdir():
            if path in keep or not re.fullmatch(r"[0-9a-f]{64}(?:\.json)?", path.name):
                continue
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError("indirect recovery object")
            candidates.append(path)
    # Complete the inventory before the first unlink. Retry the directory
    # barriers even if interruption left no candidate files on the next pass.
    removed = 0
    try:
        for path in candidates:
            removed += path.stat().st_size
            path.unlink()
    finally:
        for directory in directories:
            fsync_directory(directory)
    return removed
