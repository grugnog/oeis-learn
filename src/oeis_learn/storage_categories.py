"""Physical storage labels shared by recovery and stand-alone profile readers."""

import os
from pathlib import Path
import stat


def storage_category(role, parts):
    """Assign one owner to each file. Keep the cheap HIP time series separate."""
    first, name = parts[0], parts[-1]
    if role != "state":
        return role
    if first == "recovery":
        if len(parts) > 2 and parts[1] == "pages":
            if name.endswith(".json"):
                return "manifests"
            return parts[2] if parts[2] in ("replica-0", "replica-1") else "ranges"
        if name.endswith(".parquet"):
            return "segments"
        if name.endswith(".commit"):
            return "commits"
    if first in {"recovery", "history", "cold", "models", "prompts", "visible-index",
                 "operations", "progress", "records", "rollback", "stage", "attempt-samples"}:
        return first
    if name.endswith(("-wal", "-shm", "-journal")):
        return "sidecars"
    if name in {"current.sqlite", "archive.sqlite"}:
        return "discovery"
    if name in {"executions.sqlite", "tested.sqlite", "requests.sqlite", "cache.sqlite"}:
        return name.removesuffix(".sqlite")
    if name.endswith(".pt"):
        return "models"
    if name.endswith((".jsonl", ".log")):
        return "progress"
    return "residual"


def inventory_entries(root, on_error):
    """Yield regular files and count symlinks without following them."""
    for base, dirs, files in os.walk(root, onerror=on_error):
        for name in dirs.copy():
            path = Path(base) / name
            if path.is_symlink():
                dirs.remove(name)
                yield path, None
        for name in sorted(files):
            path = Path(base) / name
            try:
                info = path.lstat()
            except FileNotFoundError as error:
                on_error(error)
                continue
            if stat.S_ISREG(info.st_mode):
                yield path, info
            elif stat.S_ISLNK(info.st_mode):
                yield path, None
