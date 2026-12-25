"""Share immutable SQLite ranges across older recovery points."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import zlib


def archive(path):
    """Keep the newest two standalone. Convert an older image atomically."""
    from .state import fsync_directory

    if not path.is_file() or path.is_symlink():
        return
    folder = path.parent / "pages"
    folder.mkdir(exist_ok=True)
    parts = []
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=folder) as tmp, path.open("rb") as image:
        while block := image.read(64 << 10):
            digest.update(block)
            key = hashlib.sha256(block).hexdigest()
            dest = folder / key
            if not dest.exists():
                part = Path(tmp) / key
                with part.open("xb") as out:
                    out.write(zlib.compress(block, 1))
                    out.flush()
                    os.fsync(out.fileno())
                part.replace(dest)
            parts.append(key)
        if digest.hexdigest() != path.name:
            return
        manifest = Path(tmp) / "ranges"
        with manifest.open("x") as out:
            json.dump(parts, out)
            out.flush()
            os.fsync(out.fileno())
        manifest.replace(folder / (path.name + ".json"))
        fsync_directory(folder)
        # Verify the exact committed bytes before releasing the old full copy.
        materialize(path)
        path.unlink()
        fsync_directory(path.parent)


def materialize(path, target=None):
    folder = path.parent / "pages"
    digest = hashlib.sha256()
    for key in json.loads((folder / (path.name + ".json")).read_bytes()):
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("invalid recovery range")
        try:
            block = zlib.decompress((folder / key).read_bytes())
        except zlib.error as exc:
            raise ValueError("damaged recovery range") from exc
        digest.update(block)
        if target is not None:
            target.write(block)
    if digest.hexdigest() != path.name:
        raise ValueError("corrupt work segment")


@contextmanager
def readable(path):
    """Historical inspection must never write to the inspected publication."""
    if path.is_file():
        yield path
    else:
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / path.name
            with image.open("xb") as target:
                materialize(path, target)
            yield image
