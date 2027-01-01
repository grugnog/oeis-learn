"""Seal ordered SQLite ranges and verify them against the original frozen backup."""

from collections import OrderedDict, deque
from contextlib import contextmanager, nullcontext
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
import zlib


from . import checkpoint_staging
from .timing import available_memory

PAGE_BYTES = 64 << 10
ARCHIVE_FILES = 3
OWNER = "user.oeis.recovery"
_NO_ATTRIBUTES = (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EPERM)


def prefetch(path):
    """Advise sequential reads ahead of the immutable image's random index probes.

    A hint has no bearing on validity. Skip it under pressure and count
    requested bytes separately from the verifier thread's charged reads.
    """
    advised = 0
    if not hasattr(os, "posix_fadvise") or not hasattr(os, "POSIX_FADV_WILLNEED"):
        return advised
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > (available_memory() or 0):
                return advised
            # Linux can cap a single WILLNEED request, even with length zero.
            while advised < info.st_size:
                length = min(1 << 20, info.st_size - advised)
                os.posix_fadvise(fd, advised, length, os.POSIX_FADV_WILLNEED)
                advised += length
        finally:
            os.close(fd)
    except OSError:
        pass
    return advised


def account_originals(timing, paths, counter, *, gauge=False):
    """Measure logical and allocated bytes separately, never infer free space."""
    if not timing.enabled:
        return
    logical = allocated = unknown = 0
    for path in set(paths):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            unknown += 1
        else:
            logical += info.st_size
            allocated += 512*info.st_blocks
    prefix = counter.removesuffix("_bytes")
    for key, value in ((counter, logical), (prefix+"_allocated_bytes", allocated), (prefix+"_unknown", unknown)):
        if gauge:
            timing.counters[key] = value
        else:
            timing.counters[key] += value


def archive_bound(size):
    return size + ((size + PAGE_BYTES - 1) // PAGE_BYTES) * (1024 + 76) + 512


def claim(source, target, digest):
    """Bind a freshly written inode to its final name before installation.

    A filesystem without user attributes can still save and restore data.
    Unknown ownership defers deletion, including after a metadata-losing copy.
    """
    try:
        os.setxattr(source, OWNER, f"recovery/v1 {target.name} {digest}".encode(), follow_symlinks=False)
    except OSError as error:
        if error.errno not in _NO_ATTRIBUTES:
            raise
        return False
    return True


def _receipt(path):
    try:
        return os.getxattr(path, OWNER, follow_symlinks=False)
    except OSError as error:
        if error.errno in (*_NO_ATTRIBUTES, errno.ENODATA):
            return None
        raise


def owned(path, *, digest=None, target=None):
    from .state import RecoveryPoints, _stamp

    if path.is_symlink() or not path.is_file():
        return None
    before = path.stat()
    if before.st_nlink != 1:
        return None
    receipt = _receipt(path)
    if receipt is None:
        return None
    expected = digest or RecoveryPoints.digest(path)
    if (receipt == f"recovery/v1 {(target or path).name} {expected}".encode()
            and _stamp(before) == _stamp(path.lstat())):
        return _stamp(before)


def remove_owned(path, stamp):
    from .state import _stamp

    if not stamp or _stamp(path.lstat()) != stamp:
        raise ValueError("changed retirement candidate")
    path.unlink()


def _stage_range(path, block):
    """A worker may write only a private, previously absent staging file."""
    with checkpoint_staging.create(path) as out:
        encoded = zlib.compress(block, 1)
        out.write(encoded)
        claim(path, path, hashlib.sha256(encoded).hexdigest())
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
        if (folder / key).is_symlink() or (folder / key).exists():
            raise ValueError("unexpected recovery range during installation")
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
            if (folder / key).is_symlink():
                raise ValueError("indirect recovery range")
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


_FRAME = struct.Struct(">32s32sQI")  # decoded SHA-256, owner work digest, offset, length


def _regular(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("missing or indirect recovery range")
    return path


def _packed(path):
    """Recognize retired format 3 without borrowing an active split replica."""
    folder = path.parent / "pages"
    marker = folder / (path.name[:64] + ".json")
    if folder.is_symlink() or marker.is_symlink():
        raise ValueError("indirect recovery manifest")
    if not marker.exists():
        return None
    data = json.loads(_regular(marker).read_bytes())
    if isinstance(data, list):
        return None  # Earlier standalone generations used a list of block digests.
    if (not isinstance(data, dict) or data.get("format") != 3
            or data.get("work") != path.name[:64] or type(data.get("bytes")) is not int
            or data["bytes"] <= 0 or type(data.get("packed")) is not int
            or not 0 <= data["packed"] <= archive_bound(data["bytes"])):
        raise ValueError("invalid packed recovery manifest")
    return marker, data


def _index(marker, data):
    """Bound memory to a frame and an index record, independent of archive size."""
    index = _regular(marker.with_suffix(".idx"))
    count = (data["bytes"]+PAGE_BYTES-1)//PAGE_BYTES
    if index.stat().st_size != count * _FRAME.size:
        raise ValueError("changed recovery range index size")
    sha = hashlib.sha256()
    with index.open("rb") as records:
        for _ in range(count):
            raw = records.read(_FRAME.size)
            if len(raw) != _FRAME.size:
                raise ValueError("truncated recovery range index")
            sha.update(raw)
            key, owner, offset, length = _FRAME.unpack(raw)
            if not 0 < length <= PAGE_BYTES+1024 or offset >= 2**63:
                raise ValueError("invalid packed recovery range")
            yield key, owner, offset, length
    if sha.hexdigest() != data["index"]:
        raise ValueError("changed recovery range index")


def _compress(block):
    return zlib.compress(block, 1)


def _write_pack(image, folder, digest, base, workers):
    """Reuse only matching positions in the previous index. Each entry points
    directly to physical bytes, so reads never chase a delta chain.
    """
    from concurrent.futures import ThreadPoolExecutor

    previous = _packed(base) if base else None
    prior = _index(*previous) if previous else iter(())
    queue = deque()
    sha, index_sha, pack_sha = hashlib.sha256(), hashlib.sha256(), hashlib.sha256()
    owner = bytes.fromhex(digest)
    reused = changed = 0

    def finish():
        key, ready, future = queue.popleft()
        if ready is None:
            encoded = future.result() if pool else future
            ready = key, owner, pack.tell(), len(encoded)
            pack.write(encoded)
            pack_sha.update(encoded)
        raw = _FRAME.pack(*ready)
        index.write(raw)
        index_sha.update(raw)

    with checkpoint_staging.create(folder / "archive.pack") as pack, checkpoint_staging.create(folder / "archive.idx") as index, (
            ThreadPoolExecutor(max_workers=workers) if workers > 1 else nullcontext()) as pool:
        while block := image.read(PAGE_BYTES):
            sha.update(block)
            key = hashlib.sha256(block).digest()
            item = next(prior, None)
            if item and item[0] == key:
                reused += item[-1]
                queue.append((key, item, None))
            else:
                changed += len(block)
                queue.append((key, None, pool.submit(_compress, block) if pool else _compress(block)))
            if len(queue) >= 2 * workers:
                finish()
        while queue:
            finish()
        # Authenticate even an unused suffix of the base index.
        for _ in prior:
            pass
        if sha.hexdigest() != digest:
            raise ValueError("changed historical checkpoint")
        for stream in (pack, index):
            stream.flush()
            os.fsync(stream.fileno())
        return dict(format=3, work=digest, bytes=image.tell(), packed=pack.tell(),
                    pack=pack_sha.hexdigest(), index=index_sha.hexdigest()), reused, changed


def _transaction(folder, digest, path, base, workers, timing):
    """Persist one exact set of outputs before exposing any of its names.

    A retry can finish the same renames even if another base has since
    become available. No new writer may overwrite a conflicting object.
    """
    from .state import RecoveryPoints, fsync_directory

    txn = folder / (".archive-" + digest)
    marker = folder / (digest + ".json")
    if not os.path.lexists(txn):
        if any(os.path.lexists(marker.with_suffix(ext)) for ext in (".pack", ".idx")):
            raise ValueError("partial recovery pack requires exclusive cleanup")
        with checkpoint_staging.directory(folder) as temp, path.open("rb") as image:
            temp = Path(temp)
            data, reused, changed = _write_pack(image, temp, digest, base, workers)
            if timing is not None and timing.enabled:
                frames = (data["bytes"]+PAGE_BYTES-1)//PAGE_BYTES
                timing.counters["range_frames"] += frames
                timing.counters["range_index_bytes"] += frames * _FRAME.size
                timing.counters["range_changed_bytes"] += changed
                timing.counters["range_written_bytes"] += data["packed"]
                timing.counters["range_reused_bytes"] += reused
            manifest = temp / "archive.json"
            owners = {item.hex() for _, item, *_ in _index(manifest, data)} - {digest}
            data["borrowed"] = {key: RecoveryPoints.digest(_regular(folder / (key + ".pack")))
                                for key in sorted(owners)}
            with checkpoint_staging.create(manifest, "x") as out:
                json.dump(data, out, separators=(",", ":"))
                out.flush()
                os.fsync(out.fileno())
            key = RecoveryPoints.digest(manifest)
            # A crash may leave either side of each rename. Bind each
            # file to its final name before exposing the transaction.
            for suffix, expected in ((".pack", data["pack"]), (".idx", data["index"]), (".json", key)):
                staged = manifest.with_suffix(suffix)
                claim(staged, marker.with_suffix(suffix), expected)
                with staged.open("rb") as stream:
                    os.fsync(stream.fileno())
            persistent = claim(temp, txn, key)
            fsync_directory(temp)
            if not persistent or _receipt(temp) is None:
                # Without xattrs only this call's private staging directory
                # is trusted. Never adopt an existing unowned transaction.
                _publish_pack(temp, marker)
                return
            temp.rename(txn)
            fsync_directory(folder)
    manifest = txn / "archive.json"
    if (txn.is_symlink() or not txn.is_dir()
            or _receipt(txn) != f"recovery/v1 {txn.name} {RecoveryPoints.digest(_regular(manifest))}".encode()):
        raise ValueError("unowned recovery pack transaction")
    _publish_pack(txn, marker)


def _publish_pack(txn, marker):
    from .state import RecoveryPoints, fsync_directory

    folder = marker.parent
    manifest = txn / "archive.json"
    data = json.loads(manifest.read_bytes())
    if data["work"] != marker.stem or data["format"] != 3:
        raise ValueError("changed recovery pack transaction")
    for suffix in (".pack", ".idx"):
        pending, target = manifest.with_suffix(suffix), marker.with_suffix(suffix)
        expected = data["pack" if suffix == ".pack" else "index"]
        if os.path.lexists(target):
            if RecoveryPoints.digest(_regular(target)) != expected or os.path.lexists(pending):
                raise ValueError("conflicting recovery pack")
        else:
            if RecoveryPoints.digest(_regular(pending)) != expected:
                raise ValueError("changed recovery pack transaction")
            os.replace(pending, target)
    # The manifest is the last rename. Persist both sides of each move.
    fsync_directory(txn)
    fsync_directory(folder)
    if os.path.lexists(marker):
        raise ValueError("conflicting recovery pack manifest")
    os.replace(manifest, marker)
    fsync_directory(txn)
    fsync_directory(folder)


def _sealed(marker):
    from .state import RecoveryPoints

    return owned(marker, digest="pack/v1 " + RecoveryPoints.digest(marker))


def verify_pack(path, assets):
    """Verify every compressed owner and the ordered index without SQL expansion.

    The owner receipt is issued only after a complete read against the
    digest in the original commit. Missing receipts and old manifests need
    a full verification. Restores always decode the requested image.
    """
    from .state import RecoveryPoints

    if path.is_file() or not (packed := _packed(path)):
        return False
    marker, data = packed
    if not _sealed(marker):
        return False
    owners = {item.stem: item for item in assets if item.suffix == ".pack"}
    expected = dict(data["borrowed"])
    expected[data["work"]] = data["pack"]
    if (set(owners) != set(expected)
            or RecoveryPoints.digest(_regular(marker.with_suffix(".idx"))) != data["index"]
            or any(RecoveryPoints.digest(_regular(item)) != expected[key] for key, item in owners.items())):
        raise ValueError("changed sealed recovery pack")
    return True


def archive(path, *, retire=True, workers=1, timing=None, base=None):
    """Publish at most three files per retired work image, then verify once."""
    from .state import ensure_durable_directory, fsync_directory, RecoveryPoints, _stamp

    if type(workers) is not int or workers not in (1, 2):
        raise ValueError("expected one or two archive workers")
    if not path.is_file():
        return
    digest = path.name[:64]
    original = _stamp(_regular(path).stat())
    if retire and owned(path, digest=digest) != original:
        raise ValueError("unowned recovery asset")
    folder = path.parent / "pages"
    if folder.is_symlink():
        raise ValueError("indirect recovery ranges")
    ensure_durable_directory(folder)
    marker = folder / (digest + ".json")
    if RecoveryPoints.digest(path) != digest:
        raise ValueError("changed historical checkpoint")
    if not marker.exists():
        _transaction(folder, digest, path, base, workers, timing)
    # Capture the exact physical replacement for deferred retirement. A
    # later exclusive check may reuse this proof only while every stamp agrees.
    assets = {item: _stamp(item.stat()) for item in segments(path)}
    assets[path] = original
    with timing.span("verify_ranges") if timing is not None else nullcontext():
        materialize(path)
    if any(_stamp(p.lstat()) != stamp for p, stamp in assets.items()):
        raise ValueError("changed recovery replacement")
    txn = folder / (".archive-" + digest)
    if txn.exists():
        manifest_digest = RecoveryPoints.digest(marker)
        if (txn.is_symlink() or not txn.is_dir()
                or _receipt(txn) != f"recovery/v1 {txn.name} {manifest_digest}".encode()):
            raise ValueError("unowned recovery pack transaction")
        claim(marker, marker, "pack/v1 " + manifest_digest)
        with marker.open("rb") as stream:
            os.fsync(stream.fileno())
        assets[marker] = _stamp(marker.stat())
        txn.rmdir()
    fsync_directory(folder)
    if retire:
        if any(_stamp(p.lstat()) != stamp for p, stamp in assets.items()):
            raise ValueError("changed recovery replacement")
        remove_owned(path, original)
        fsync_directory(path.parent)
    return assets


def _expand(encoded, key):
    reader = zlib.decompressobj()
    try:
        block = reader.decompress(encoded, PAGE_BYTES+1)
    except zlib.error as exc:
        raise ValueError("damaged recovery range") from exc
    if (not reader.eof or reader.unused_data or reader.unconsumed_tail
            or not 0 < len(block) <= PAGE_BYTES or hashlib.sha256(block).digest() != key):
        raise ValueError("corrupt recovery range")
    return block


def _unpack(marker, data, target):
    files = OrderedDict()
    digest = hashlib.sha256()
    remaining = data["bytes"]
    if _regular(marker.with_suffix(".pack")).stat().st_size != data["packed"]:
        raise ValueError("changed recovery range size")
    try:
        for key, owner, offset, length in _index(marker, data):
            if owner not in files:
                if len(files) >= 8:
                    files.popitem(last=False)[1].close()
                files[owner] = _regular(marker.parent / (owner.hex()+".pack")).open("rb")
            files.move_to_end(owner)
            stream = files[owner]
            stream.seek(offset)
            block = _expand(stream.read(length), key)
            if len(block) != min(remaining, PAGE_BYTES):
                raise ValueError("invalid recovery range length")
            digest.update(block)
            if target is not None:
                target.write(block)
            remaining -= len(block)
    finally:
        for stream in files.values():
            stream.close()
    if remaining or digest.hexdigest() != data["work"]:
        raise ValueError("corrupt work segment")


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
    with checkpoint_staging.directory(folder) as tmp, source.open("rb") as stream:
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
                with checkpoint_staging.create(path) as data:
                    data.write(raw)
                    claim(path, manifest, hashlib.sha256(raw).hexdigest())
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


def image_size(path, *, header=None):
    """Budget the expanded image, even when many ranges share one pack."""
    if header is not None:
        verify_cut(path, header)
        return header["bytes"]
    if path.is_file():
        return _regular(path).stat().st_size
    if packed := _packed(path):
        return packed[1]["bytes"]
    return (sum(1 for _ in segments(path))-1) * PAGE_BYTES


def segments(path, *, header=None):
    """Return the exact manifest and ordered files without expanding the image."""
    folder = path.parent / "pages"
    name = path.name[:64] + ".json"
    if header is None and (packed := _packed(path)):
        marker, data = packed
        yield marker
        yield marker.with_suffix(".idx")
        yield _regular(marker.with_suffix(".pack"))
        owners = {owner.hex() for _, owner, *_ in _index(marker, data)}
        for owner in sorted(owners - {data["work"]}):
            yield _regular(folder / (owner+".pack"))
        return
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
    if header is None and (packed := _packed(path)):
        return _unpack(*packed, target)
    digest = hashlib.sha256()
    parts = segments(path, header=header)
    next(parts)  # skip the manifest
    previous = PAGE_BYTES
    for part in parts:
        # A valid final image digest alone does not authenticate the shared
        # range names or bound expansion of a damaged compressed segment.
        if previous != PAGE_BYTES or part.stat().st_size > PAGE_BYTES + 1024:
            raise ValueError("invalid recovery range length")
        block = _expand(part.read_bytes(), bytes.fromhex(part.name))
        previous = len(block)
        digest.update(block)
        if target is not None:
            target.write(block)
    if header is not None and header["bytes"] != (header["count"]-1)*PAGE_BYTES + previous:
        raise ValueError("invalid recovery range length")
    if digest.hexdigest() != path.name[:64]:
        raise ValueError("corrupt work segment")


def _scratch(root):
    from .migration_capacity import scratch_paths

    scratch, _ = scratch_paths(root)
    configured = os.environ.get("TMPDIR")
    if configured and (Path(configured).is_symlink() or Path(configured).resolve() != scratch):
        raise ValueError("configured recovery scratch is not accessible")
    source = root.stat()
    return scratch, f"oeis-work-{source.st_dev:x}-{source.st_ino:x}-"


def _scratch_key(directory, path):
    container, file = directory.lstat(), path.lstat()
    return f"scratch/v1 {directory.name} {container.st_dev} {container.st_ino} {file.st_dev} {file.st_ino}"


def sweep_scratch(root, *, remove):
    """The caller holds the exclusive recovery pin. Never follow a temp link."""
    from .state import fsync_directory

    scratch, prefix = _scratch(root)
    allocated = 0
    for directory in scratch.glob(prefix+"*"):
        if directory.is_symlink() or not directory.is_dir():
            continue
        paths = list(directory.iterdir())
        if len(paths) != 1 or not re.fullmatch(r"[0-9a-f]{64}(?:\.replica)?", paths[0].name):
            continue
        path, = paths
        if stamp := owned(path, digest=_scratch_key(directory, path)):
            allocated += path.stat().st_blocks * 512
            if remove:
                remove_owned(path, stamp)
                fsync_directory(directory)
                directory.rmdir()
                fsync_directory(scratch)
    return allocated


@contextmanager
def readable(path, *, header=None):
    """Historical inspection must never write to the inspected publication."""
    if path.is_symlink() or path.is_file() and path.stat().st_nlink != 1:
        raise ValueError("indirect recovery image")
    if header is None and path.is_file():
        yield path
    else:
        scratch, prefix = _scratch(path.parent)
        with tempfile.TemporaryDirectory(dir=scratch, prefix=prefix) as tmp:
            image = Path(tmp) / path.name
            with image.open("xb") as target:
                claim(image, image, _scratch_key(image.parent, image))
                if header is None:
                    materialize(path, target)
                else:
                    materialize(path, target, header=header)
            yield image


def _abandoned(txn, key, directories):
    """Recognize an interrupted pack without following any foreign children."""
    if txn.is_symlink() or not txn.is_dir():
        return {}
    info = txn.lstat()
    receipt = _receipt(txn)
    if not receipt or not re.fullmatch(rb"recovery/v1 " + re.escape(txn.name.encode()) + rb" [0-9a-f]{64}", receipt):
        return {}
    pending = {}
    for child in txn.iterdir():
        if child.name not in ("archive.pack", "archive.idx", "archive.json"):
            return {}
        stamp = owned(child, target=txn.parent / (key + child.suffix))
        if not stamp:
            return {}
        pending[child] = stamp
    directories[txn] = (info.st_dev, info.st_ino, receipt)
    return pending


def check_orphan_parent(folder, directories):
    """Keep the original transaction authority through every child unlink."""
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError("indirect recovery object")
    if folder in directories:
        info = folder.lstat()
        if not folder.is_dir() or (info.st_dev, info.st_ino, _receipt(folder)) != directories[folder]:
            raise ValueError("changed recovery pack transaction")


def discard_empty(directories):
    """A previous cleanup may have stopped after the very last unlink."""
    from .state import fsync_directory

    for txn in directories:
        check_orphan_parent(txn, directories)
        if not any(txn.iterdir()):
            txn.rmdir()
            fsync_directory(txn.parent)


def orphans(root, keep, *, reserved=(), directories=None):
    """Return only positively owned deletion candidates. Census all files separately."""
    from .evidence_snapshots import OBJECT

    # A borrowed frame may retain only its owner's data file. Preserve the
    # whole stem until its last consumer disappears.
    reserved = set(reserved) | {p.stem for p in keep if p.suffix == ".pack"}
    candidates = {}
    for path in root.iterdir():
        if path in keep:
            continue
        if re.fullmatch(r"[0-9a-f]{64}(?:\.replica)?", path.name) or OBJECT.fullmatch(path.name):
            if stamp := owned(path):
                candidates[path] = stamp

    pages = root / "pages"
    if pages.is_symlink():
        raise ValueError("indirect recovery ranges")
    if pages.exists():
        for path in pages.iterdir():
            if path in keep:
                continue
            match = re.fullmatch(r"\.archive-([0-9a-f]{64})", path.name)
            if match and directories is not None and match[1] not in reserved:
                candidates.update(_abandoned(path, match[1], directories))
            elif (path.stem not in reserved and re.fullmatch(r"[0-9a-f]{64}\.(?:idx|pack|json)", path.name)
                  and not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1):
                stamp = owned(path)
                if not stamp and path.suffix == ".json":
                    stamp = _sealed(path)
                if stamp:
                    candidates[path] = stamp
    for slot in (0, 1):
        directory = _replica(pages, slot)
        if not directory.exists():
            continue
        for path in directory.iterdir():
            if path in keep or not re.fullmatch(r"[0-9a-f]{64}(?:\.json)?", path.name):
                continue
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError("indirect recovery object")
            if stamp := owned(path):
                candidates[path] = stamp
    return candidates


def repair_partial(path, keep, unlink):
    """Under exclusive cleanup, discard a torn orphan set before repacking.

    Never remove a borrowed pack, a transaction's files or an unproved remnant.
    The standalone source remains durable throughout any interrupted retry.
    """
    from .state import RecoveryPoints, fsync_directory

    folder, digest = path.parent / "pages", path.name[:64]
    files = [folder / (digest + ext) for ext in (".json", ".idx", ".pack")]
    found = [p for p in files if os.path.lexists(p)]
    if not found or found == files or os.path.lexists(folder / (".archive-" + digest)):
        return
    if not keep.isdisjoint(found) or RecoveryPoints.digest(_regular(path)) != digest:
        raise ValueError("cannot repair shared or unverified recovery pack")
    checked = {p: owned(p) or (p.suffix == ".json" and _sealed(_regular(p))) for p in found}
    if not all(checked.values()):
        raise ValueError("unowned partial recovery pack")
    for item, stamp in checked.items():
        unlink(item, stamp)
    fsync_directory(folder)


def orphan_groups(root, orphans):
    """Do not split a pack at a cleanup batch boundary. Drop its marker first."""
    groups = {}
    for path in orphans:
        if path.parent == root / "pages":
            groups.setdefault(path.stem, []).append(path)
        else:
            yield [path]
    for members in groups.values():
        yield sorted(members, key=lambda p: p.suffix != ".json")
