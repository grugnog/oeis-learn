"""Dependency sets under a reader pin, independent of physical storage accounting."""

from dataclasses import dataclass
from enum import Enum, auto
import hashlib
import json
import os
from pathlib import Path
import stat

from .storage_categories import storage_category


class Purpose(Enum):
    DIAGNOSIS = auto()  # One publication, including a partial profile clone.
    PORTABLE = auto()   # A new independently verifiable copy, including its inbox.
    INSTALL = auto()    # The retained epoch of a policy activation.
    COST = auto()       # Estimate only. Never evidence of a complete backup.
    INSPECTION = auto()  # Check replica hashes without decoding the sealed payloads.
    RETIREMENT = auto() # Requires the exclusive pin and a separate ownership proof.


@dataclass
class Inventory:
    purpose: Purpose
    history: list
    paths: set[Path]
    expected: dict[Path, str]
    approval: str | None = None


def rollback(root, report):
    """Resolve only the names authenticated by the previous activation."""
    epoch = report["source"]["epoch"]
    if type(epoch) is not int or epoch < 0:
        raise ValueError("invalid portable rollback epoch")
    previous = Path(root) / "history" / f"epoch-{epoch}"
    expected = {}
    for name, key in report["rollback"]["assets"].items():
        if Path(name).is_absolute() or ".." in Path(name).parts or str(Path(name)) != name:
            raise ValueError("invalid portable rollback path")
        expected[previous / name] = key
    if "archive.sqlite" in report["rollback"]["assets"]:
        # Older activations created a stopped writer lock alongside OLD.
        expected.setdefault(previous / "writer.lock", hashlib.sha256(b"").hexdigest())
    return expected


def walk(points, purpose, *, deep=False, epoch=None, before_image=None, restored_head=None):
    """Collect paths under the caller's pin. Never grant permission to unlink.

    Check both physical replicas even if all logical digests match. Costing
    can resolve immutable object names from the latest bound inventory.
    """
    from . import evidence, migration_stage
    from .tested import encode

    if not isinstance(purpose, Purpose):
        raise ValueError("unknown recovery inventory purpose")
    root = points.root.parent
    if purpose == Purpose.DIAGNOSIS:
        with points._select(_pinned=True) as (head, publisher, _, _):
            marker, = [p for p in points._records() if int(p.name[:16]) == head["generation"]]
            paths = {marker, points.learner_path(head), *points.work_paths(head)}
            if "visible" in head["inputs"]["configuration"]:
                paths.update(points.prompt_paths(head))
            if publisher.evidence is not None:
                paths.update(item[0] for item in publisher.evidence.groups.files.values())
            return Inventory(purpose, [(marker, head)], paths, {})
    history, paths = points.dependencies(verify=purpose != Purpose.COST, allow_shared=purpose == Purpose.PORTABLE,
                                         deep=deep, before_image=before_image,
                                         _restored_head=restored_head, _inspect=purpose == Purpose.INSPECTION)
    cut = Inventory(purpose, history, paths, {})
    head = history[-1][1]
    if "visible" in head["inputs"]["configuration"]:
        paths.update(points.prompt_paths(head))
    if purpose not in (Purpose.INSPECTION, Purpose.RETIREMENT) or (root / "publisher.lock").exists():
        paths.add(root / "publisher.lock")
    if points.receipt.exists() or points.receipt.is_symlink():
        paths.add(points.receipt)
    inbox = root / "requests.sqlite"
    if purpose == Purpose.PORTABLE and (inbox.exists() or inbox.is_symlink()):
        paths.add(inbox)
    marker = root / "migration.json"
    if (not os.path.lexists(marker) and "evidence" not in head
            and not any(os.path.lexists(root / name) for name in ("history", "installation.json"))):
        return cut
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_nlink != 1:
        raise ValueError("missing or indirect portable migration receipt")
    raw = marker.read_bytes()
    report = json.loads(raw)
    digest = report.pop("digest")
    domain = migration_stage._domain(report) if "stage" in report else "migration/v1"
    if (raw != encode(dict(report, digest=digest)) or evidence.receipt_key(domain, encode(report)) != digest
            or report["target"]["snapshot"] != head["inputs"]["configuration"]["snapshot"]
            or epoch is not None and report["target"]["epoch"] != epoch
            or "evidence" in head and hashlib.sha256(encode(report["storage"]["inventory"])).hexdigest()
            != head["evidence"]["digest"]):
        raise ValueError("changed portable migration receipt")
    cut.expected[marker] = hashlib.sha256(raw).hexdigest()
    if "installation" in report:
        first, root_row = history[0]
        if root_row["inputs"]["configuration"] != report["installation"]["configuration"]:
            raise ValueError("changed installation configuration")
        cut.approval = digest
        seal = encode(dict(approval=digest, marker=first.name))
        cut.expected[root / "installation.json"] = hashlib.sha256(seal).hexdigest()
    cut.expected.update(rollback(root, report))
    for name, key in report.get("stage", {}).get("files", {}).items():
        if name.startswith("prompts/"):
            if ".." in Path(name).parts:
                raise ValueError("invalid predecessor asset path")
            cut.expected[root / name] = key
    paths.update(cut.expected)
    if purpose in (Purpose.INSPECTION, Purpose.RETIREMENT):
        # Copy and activation validate each file during acquisition instead.
        for path, digest in cut.expected.items():
            if (path.resolve() != path.absolute() or not path.is_file() or path.stat().st_nlink != 1
                    or points.digest(path) != digest):
                raise ValueError("changed retained predecessor asset")
    return cut


def census(root, keep, candidates, *, verified):
    """Count every regular inode once. Names and categories never confer ownership."""
    from collections import Counter
    from .state import _stamp

    def fail(error):
        raise error

    def role(path, info):
        if path in candidates and _stamp(info) == candidates[path]:
            return "reclaimable"
        if path in keep:
            return "pinned"
        parts = path.relative_to(root).parts
        first = parts[0]
        if first.startswith(("cache.sqlite", "executions.sqlite", "tested.sqlite")):
            return "cache"
        if first.startswith(".restoring-"):
            return "scratch"
        if first == "recovery":
            if len(parts) > 2 and parts[1] != "pages":
                return "staged"
            if len(parts) > 3 and (parts[2] not in ("replica-0", "replica-1") or len(parts) > 4):
                return "staged"
            return "unknown" if verified else "pinned"
        if (first.startswith(("current.sqlite", "requests.sqlite"))
                or first in {"history", "prompts", "publisher.lock", "publisher.guard", "recovery-generation",
                             "migration.json", "installation.json", "attempt-samples", "progress"}):
            return "live"
        return "unknown"

    seen, categories = {}, Counter()
    aliases = links = 0
    for base, dirs, files in os.walk(root, onerror=fail):
        for subdir in dirs.copy():
            if (Path(base) / subdir).is_symlink():
                dirs.remove(subdir)
                links += 1
        for name in sorted(files):
            path = Path(base) / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                links += int(stat.S_ISLNK(info.st_mode))
                continue
            key = info.st_dev, info.st_ino
            group = role(path, info)
            if key in seen:
                aliases += 1
                # A pinned alias dominates a descriptive classification.
                if group != "pinned":
                    continue
            else:
                category = storage_category("state", path.relative_to(root).parts)
                categories[category] += info.st_blocks * 512
            seen[key] = group, info.st_size, info.st_blocks * 512
    totals = Counter()
    devices = {}
    for (device, _), (group, logical, allocated) in seen.items():
        summary = devices.setdefault(str(device), dict(files=0, logical=0, allocated=0))
        summary["files"] += 1
        summary["logical"] += logical
        summary["allocated"] += allocated
        totals[group] += allocated
    return dict(physical_files=len(seen), physical_aliases=aliases, physical_links=links,
                remaining_files=sum(group == "reclaimable" for group, _, _ in seen.values()),
                physical_allocated_bytes=sum(totals.values()), physical_devices=devices,
                physical_logical_bytes=sum(row["logical"] for row in devices.values()),
                allocation_by_role=dict(totals), allocation_by_category=dict(categories))


def pin_history(points, history, pending, dependencies):
    """Prove all older images, including the physical owners of borrowed frames.

    Called under the exclusive pin. The two current replicas and pending
    replacements already have full proofs. Cache only unchanged file identities
    and recheck their union again immediately before retiring any originals.
    """
    from . import checkpoint_pages
    from .state import _observed, _unchanged

    recent = points._recent(history)
    replicas = {(ref["slot"], ref["digest"]) for _, row in history
                if row["generation"] in recent and (ref := row.get("evidence"))}
    checked = {}
    for _, row in history:
        if row["generation"] in recent:
            continue
        if (ref := row.get("evidence")) and (ref["slot"], ref["digest"]) not in replicas:
            raise ValueError("unverified historical evidence replica")
        path = points.work_path(row)
        key = path, repr(row.get("ranges"))
        if "ranges" not in row:
            for suffix in ("-wal", "-shm", "-journal"):
                sibling = path.with_name(path.name + suffix)
                if _observed(sibling) is not None:
                    raise ValueError("unexpected historical checkpoint sidecar")
                dependencies[sibling] = None
        if path in pending:
            # Keep borrowed owners even after the first original disappears.
            proof = {p: stamp for p, stamp in pending[path].items() if p != path}
            # archive() has already materialized and checked this replacement.
            # A surviving standalone image will force a new check next time.
            checked[key] = proof
        else:
            if key in checked:
                continue
            proof = points._verified_images.get(key)
            if not proof or not _unchanged(proof) or (path.is_file() and path not in proof and "ranges" not in row):
                assets = points.work_paths(row)
                proof = {p: _observed(p) for p in assets}
                if "ranges" in row or not checkpoint_pages.verify_pack(path, assets):
                    with checkpoint_pages.readable(path, header=row.get("ranges")) as image:
                        if points.digest(image) != row["work"]:
                            raise ValueError("changed historical work image")
                if not _unchanged(proof):
                    raise ValueError("changed historical work dependencies")
            checked[key] = proof
        for asset, stamp in proof.items():
            if stamp is None or dependencies.setdefault(asset, stamp) != stamp:
                raise ValueError("changed historical dependency")
    points._verified_images = checked
