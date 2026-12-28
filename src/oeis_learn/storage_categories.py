"""Physical storage labels shared by recovery and stand-alone profile readers."""


def storage_category(role, parts):
    """Assign one owner to each file. Keep the cheap HIP time series separate."""
    if role == "trial":
        # The installed sizing pilot uses private temporary parents for the
        # stage and NEW. Preserve the source, catalog and scratch separately.
        if len(parts) >= 3 and parts[1] in {"source", "catalog", "stage", "installed"}:
            return storage_category("state" if parts[1] == "installed" else parts[1], parts[2:])
        return "scratch" if parts[0] == "scratch" else "residual"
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
