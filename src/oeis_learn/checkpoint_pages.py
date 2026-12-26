"""Share immutable SQLite ranges across older recovery points."""

from contextlib import contextmanager, nullcontext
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
    parts = []
    digest = hashlib.sha256()

    def install_first():
        key = next(iter(pending))
        pending.pop(key).result()
        (staging / key).replace(folder / key)

    with ThreadPoolExecutor(max_workers=workers) if workers > 1 else nullcontext() as pool:
        while block := image.read(PAGE_BYTES):
            digest.update(block)
            key = hashlib.sha256(block).hexdigest()
            parts.append(key)
            if key in pending or (folder / key).exists():
                continue
            if pool is None:
                _stage_range(staging / key, block)
                (staging / key).replace(folder / key)
            else:
                if len(pending) == workers * 2:
                    install_first()
                pending[key] = pool.submit(_stage_range, staging / key, block)
        while pending:
            install_first()
    return digest.hexdigest(), parts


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
        digest, parts = _stage_image(image, folder, Path(tmp), workers)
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


def segments(path):
    """Return the files needed by a clone, without expanding its SQLite image."""
    folder = path.parent / "pages"
    manifest = folder / (path.name + ".json")
    if folder.is_symlink() or manifest.is_symlink() or not manifest.is_file():
        raise ValueError("missing or indirect recovery ranges")
    yield manifest
    keys = json.loads(manifest.read_bytes())
    if not isinstance(keys, list) or not keys:
        raise ValueError("invalid recovery manifest")
    for key in keys:
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("invalid recovery range")
        part = folder / key
        if part.is_symlink() or not part.is_file():
            raise ValueError("missing or indirect recovery range")
        yield part


def materialize(path, target=None):
    digest = hashlib.sha256()
    parts = segments(path)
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
    if digest.hexdigest() != path.name:
        raise ValueError("corrupt work segment")


@contextmanager
def readable(path):
    """Historical inspection must never write to the inspected publication."""
    if path.is_symlink():
        raise ValueError("indirect recovery image")
    if path.is_file():
        yield path
    else:
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / path.name
            with image.open("xb") as target:
                materialize(path, target)
            yield image
