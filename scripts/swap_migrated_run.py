"""Exchange the stopped migration and default state directories. Never launch a trainer."""

import argparse
from contextlib import ExitStack
import ctypes
import json
import os
from pathlib import Path
import re

if __package__:
    from . import checkpoint_overlap, verify_migrated_run as base
else:
    import checkpoint_overlap
    import verify_migrated_run as base


def atomic(left, right):
    """One Linux namespace operation. Never substitute a copy or two ordinary renames."""
    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, "renameat2"):
        raise ValueError("atomic directory exchange unavailable")
    cwd, exchange = -100, 2
    if libc.renameat2(cwd, os.fsencode(left), cwd, os.fsencode(right), exchange):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    for path in (left.parent, right.parent):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def review(new, build):
    """Bind the stopped pair to the reviewed installation. Check presence without reading all payloads."""
    marker = json.loads(base.read(new/"installation.json"))["marker"]
    identity = [build["build"]["revision"], build["image"].removeprefix("sha256:"), "hip", Path(marker).stem[17:]]
    if base.digest(identity) != checkpoint_overlap.receipt()["installation"]:
        raise ValueError("different installation from reviewed restart")
    first = json.loads(base.read(new/"recovery"/marker, 8 << 20))
    report = json.loads(base.read(new/"migration.json", 64 << 20))
    history = report["storage"]["inventory"]
    if (first["evidence"] != dict(digest=base.digest(history), slot=0, through=history["events"])
            or history["layout"] != "parquet" or not history["files"]):
        raise ValueError("changed evidence inventory")
    for name in ("work", "learner"):
        key = first[name]
        if (not re.fullmatch("[0-9a-f]{64}", key) or not (new/"recovery"/key).is_file()
                or not base.stamp(new/"recovery"/key)[2]):
            raise ValueError(f"missing initial {name} file")
    for size, key in history["files"].values():
        if not re.fullmatch("[0-9a-f]{64}", key) or base.stamp(new/"recovery"/(key+".0.parquet"))[2] != size:
            raise ValueError("missing or truncated Parquet shard")
    expected = {k for k in report["stage"]["files"] if k.startswith("prompts/")}
    actual = {str(p.relative_to(new)) for p in (new/"prompts").iterdir() if p.is_file()}
    if not (new/"requests.sqlite").is_file() or not expected or expected != actual:
        raise ValueError("missing requests or changed prompt inventory")


def exchange(work, *, undo=False):
    default = Path.home()/"oeis-state"
    other = work/"new"
    for path in (default, other):
        base.directory(path)
        if path.stat().st_uid != os.getuid() or path.stat().st_dev != path.parent.stat().st_dev:
            raise ValueError("expected owned state directories on the same filesystem")
    if default.stat().st_dev != other.stat().st_dev:
        raise ValueError("cannot exchange across filesystems")
    if not ((default if undo else other)/"installation.json").is_file():
        raise ValueError("wrong exchange direction or missing installation")
    print("Checking the stopped publication, inventory and writer locks", flush=True)
    with ExitStack() as held:
        with base.protected(work, work.parent, exchanged=undo, retain=held) as (new, catalog, request, _, _):
            if Path(request["paths"][0]) != default:
                raise ValueError("original path was not the default state")
            old = other if undo else default
            if os.path.lexists(old/"recovery") or os.path.lexists(old/"installation.json"):
                raise ValueError("ambiguous original directory")
            review(new, request["build"])
            before = (default.stat(), other.stat())
        if not all(os.path.samestat(path.lstat(), prior) for path, prior in zip((default, other), before)):
            raise ValueError("state directory changed before exchange")
        atomic(default, other)
        if not all(os.path.samestat(path.lstat(), prior) for path, prior in zip((default, other), reversed(before))):
            raise ValueError("inspect both locations after exchange")
    active, original = (other, default) if undo else (default, other)
    print(f"New format at {active}. Original at {original}. Catalog at {catalog}. Training remains stopped.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--to-default", type=Path, metavar="WORKSPACE", help="put the verified installation at ~/oeis-state")
    mode.add_argument("--undo-before-training", type=Path, metavar="WORKSPACE", help="restore the original paths")
    args = parser.parse_args(argv)
    exchange(args.to_default or args.undo_before_training, undo=args.undo_before_training is not None)


if __name__ == "__main__":
    main()
