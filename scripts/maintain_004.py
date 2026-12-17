"""One-time Spec 004 operator helpers. Inventory is read-only by default."""
import fcntl
import hashlib
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path


def inventory(paths, protected):
    """Only standalone, quiescent rehearsal output can be reclaimed early."""
    return [inspect_item(Path(path).absolute(), [Path(p).resolve() for p in protected]) for path in paths]


def inspect_item(path, protected):
    reasons = set()
    digest = hashlib.sha256()
    size = 0
    shared = 0
    if path != path.resolve() or not path.name.startswith(("oeis-004-rehearsal-", "oeis-004-review-")):
        reasons.add("outside disposable roots")
    if any(p == path or p in path.parents or path in p.parents for p in protected):
        reasons.add("required dependency")
    files = [path]
    while files:
        item = files.pop()
        try:
            st = item.lstat()
            identity = (str(item), st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_ctime_ns, st.st_nlink)
            digest.update(json.dumps(identity).encode())
            if st.st_uid != os.getuid() or st.st_dev != path.lstat().st_dev:
                reasons.add("different owner or mount")
                continue
            if stat.S_ISDIR(st.st_mode):
                files.extend(sorted(item.iterdir()))
                continue
            if not stat.S_ISREG(st.st_mode):
                reasons.add("link or special file")
                continue
            if item.name == "writer.lock":
                try:
                    with item.open("rb") as handle:
                        fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    reasons.add("busy")
            if item.suffix in (".sqlite", ".pt", ".zip", ".db") or item.name == "writer.lock":
                reasons.add("potential evidence")
            if st.st_nlink > 1:
                shared += st.st_blocks * 512
                reasons.add("shared inode")
            else:
                size += st.st_blocks * 512
        except OSError:
            reasons.add("inaccessible")
    return dict(path=str(path), identity=digest.hexdigest(), protected=sorted(reasons),
                allocated=size, shared=shared, reclaimable=0 if reasons else size)


def remove_reviewed(item, protected):
    """Only called for an individually approved disposable item, never during a build."""
    path = Path(item["path"])
    if not path.exists() and not path.is_symlink():
        return 0
    if item != inventory([path], protected)[0] or item["protected"] or not path.is_dir():
        raise ValueError("changed or protected retirement item")
    if not shutil.rmtree.avoids_symlink_attacks:
        raise ValueError("safe directory traversal unavailable")
    # Verify the directory identity again after quarantine.
    before = path.stat()
    destination = path.with_name(f".retire-{item['identity']}")
    if destination.exists() or destination.is_symlink():
        raise ValueError("retirement staging path exists")
    path.rename(destination)
    if not os.path.samestat(before, destination.lstat()):
        raise ValueError(f"changed retirement path, inspect {destination}")
    free = shutil.disk_usage(destination.parent).free
    shutil.rmtree(destination)
    return max(0, shutil.disk_usage(destination.parent).free - free)


def resources():
    """Report immutable IDs for review. No automatic image or container removal."""
    data = {}
    for command in ("ps", "images"):
        output = subprocess.run(["podman", command, "--all", "--no-trunc", "--format", "json"],
                                capture_output=True, check=True, text=True)
        data[command] = [row for row in json.loads(output.stdout)
                         if "oeis" in json.dumps(row).lower()]
    return data
