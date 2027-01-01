"""Dependency sets under a reader pin, independent of physical storage accounting."""

from dataclasses import dataclass
from enum import Enum, auto
import hashlib
import json
import os
from pathlib import Path
import stat

from .checkpoint_files import file_stamp, observed, unchanged, verified_files
from .checkpoint_markers import metadata_seal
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


def recent_generations(history):
    head = history[-1][1]
    recent = {head["generation"]}
    if head.get("parent"):
        recent.add(head["parent"][0])
    return recent


def pin_scores(points, history, pending, dependencies):
    """Protect every historical scoring path before automatic retirement.

    Full cleanup has already verified these independently. The writer
    can reuse its own checks only through an unchanged file identity.
    """
    recent = recent_generations(history)
    verified = {}
    for marker, row in history:
        stamp = file_stamp(marker.lstat())
        if dependencies.setdefault(marker, stamp) != stamp:
            raise ValueError("changed recovery marker")
        if row["generation"] in recent:
            continue
        learner = points.learner_path(row)
        score = points._compact_path(row) if learner in pending else points.scoring_path(row)
        stamp = file_stamp(score.lstat())
        if dependencies.setdefault(score, stamp) != stamp:
            raise ValueError("changed historical scoring path")
        # Both kinds of names include the expected digest. A path
        # shared by many generations only needs one validation.
        if score not in verified and points._verified_scores.get(score) != stamp:
            if score == learner:
                if (score.is_symlink() or stamp[-1] != 1
                        or (points._writer_digests.get(stamp) or points.digest(score)) != row["learner"]):
                    raise ValueError("changed historical scoring bundle")
            else:
                points._read_compact(row, score)
        verified[score] = stamp
    points._verified_scores = verified


def dependencies(points, *, verify=False, allow_shared=False, deep=False, before_image=None,
                 restored_head=None, inspect_only=False):
    """Return all markers and physical dependencies under the caller's pin.

    An estimate uses the head's authenticated inventory for each bound
    replica. Only the verified walk can authorize copying or retirement.
    """
    from . import checkpoint_pages, evidence_snapshots
    from .tested import encode

    history = points.history()
    # A stopped migration already restored the head under this pin.
    # Recheck the bytes and all replicas here. Only the logical scan of
    # that same certified image can be shared across the two readers.
    if restored_head is not None and history[-1][1] != restored_head:
        raise ValueError("changed migration recovery head")
    recent = recent_generations(history)
    keep, protected, inventories = set(), set(), {}
    head_report = None
    with verified_files(timing=points.timing):
        for marker, row in reversed(history):
            n = row["generation"]
            paired = n in recent
            paths = points.work_paths(row)
            score = points.learner_path(row) if paired else points.scoring_path(row)
            paths.append(score)
            ref = row.get("evidence")
            key = (ref["slot"], ref["digest"]) if ref else None
            if verify:
                # The marker and parent have already been authenticated in
                # this walk. Never rescan a 60k-file directory per marker.
                parent = history[row["parent"][0]-1][1] if row["parent"] else None
                points._independent(row, parent)
                sealed = (not deep and not paired and "ranges" not in row
                          and (not ref or key in inventories)
                          and row.get("verified_metadata") == metadata_seal(row)
                          and checkpoint_pages.verify_pack(points.work_path(row), paths))
                if not sealed:
                    if before_image:
                        before_image(row)
                    with points._select(n, require_learner=paired, _pinned=True,
                                      _restored=not deep and row == restored_head,
                                      _cut=(marker, row, parent), _inventories=inventories) as selected:
                        _, publisher, _, _ = selected
                        if ref and key not in inventories:
                            if not inspect_only or deep:
                                publisher.evidence.verify()
                            inventories[key] = publisher.evidence
                            paths.extend(item[0] for item in publisher.evidence.groups.files.values())
                if not paired:
                    if score == points.learner_path(row):
                        points._load_learner(row)
                    else:
                        points._read_compact(row, score)
            elif ref and key not in inventories:
                if head_report is None:
                    with points._select(n, require_learner=False, _pinned=True,
                                      _restored=row == restored_head) as (_, publisher, _, _):
                        head_report = publisher.evidence.report
                if hashlib.sha256(encode(head_report)).hexdigest() != ref["digest"]:
                    raise ValueError("changed installed evidence inventory")
                inventories[key] = None
                paths.extend(evidence_snapshots._paths(points.root, head_report, ref["slot"]).values())
            if paired:
                shared = protected.intersection(paths)
                if (shared and not (allow_shared and "ranges" not in row and shared == {points.work_path(row)})
                        or any(path.stat().st_nlink != 1 for path in paths)):
                    raise ValueError("expected independent recovery checkpoints, repack to repair legacy sharing")
                protected.update(paths)
            keep.add(marker)
            keep.update(paths)
        if verify:
            for reader in inventories.values():
                evidence_snapshots.recheck(reader)
            if history != points.history():
                raise ValueError("changed recovery inventory")
    return history, keep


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
    history, paths = dependencies(points, verify=purpose != Purpose.COST, allow_shared=purpose == Purpose.PORTABLE,
                                  deep=deep, before_image=before_image, restored_head=restored_head,
                                  inspect_only=purpose == Purpose.INSPECTION)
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
    if (raw != encode(dict(report, digest=digest)) or evidence.receipt_key(migration_stage.DOMAIN, encode(report)) != digest
            or report["target"]["snapshot"] != head["inputs"]["configuration"]["snapshot"]
            or epoch is not None and report["target"]["epoch"] != epoch
            or "evidence" not in head or "installation" not in report
            or hashlib.sha256(encode(report["storage"]["inventory"])).hexdigest()
            != head["evidence"]["digest"]):
        raise ValueError("changed portable migration receipt")
    cut.expected[marker] = hashlib.sha256(raw).hexdigest()
    first, root_row = history[0]
    if root_row["inputs"]["configuration"] != report["installation"]["configuration"]:
        raise ValueError("changed installation configuration")
    cut.approval = digest
    seal = encode(dict(approval=digest, marker=first.name))
    cut.expected[root / "installation.json"] = hashlib.sha256(seal).hexdigest()
    cut.expected.update(rollback(root, report))
    for name, key in report["stage"]["files"].items():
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

    def fail(error):
        raise error

    def role(path, info):
        if path in candidates and file_stamp(info) == candidates[path]:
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

    recent = recent_generations(history)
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
                if observed(sibling) is not None:
                    raise ValueError("unexpected historical checkpoint sidecar")
                dependencies[sibling] = None
        # A split marker names its own manifest even if another generation
        # is packing identical work bytes at the standalone address.
        if "ranges" not in row and path in pending:
            # Keep borrowed owners even after the first original disappears.
            proof = {p: stamp for p, stamp in pending[path].items() if p != path}
            # archive() has already materialized and checked this replacement.
            # A surviving standalone image will force a new check next time.
            checked[key] = proof
        else:
            if key in checked:
                continue
            proof = points._verified_images.get(key)
            if not proof or not unchanged(proof) or (path.is_file() and path not in proof and "ranges" not in row):
                assets = points.work_paths(row)
                proof = {p: observed(p) for p in assets}
                if "ranges" in row or not checkpoint_pages.verify_pack(path, assets):
                    with checkpoint_pages.readable(path, header=row.get("ranges")) as image:
                        if points.digest(image) != row["work"]:
                            raise ValueError("changed historical work image")
                if not unchanged(proof):
                    raise ValueError("changed historical work dependencies")
            checked[key] = proof
        for asset, stamp in proof.items():
            if stamp is None or dependencies.setdefault(asset, stamp) != stamp:
                raise ValueError("changed historical dependency")
    points._verified_images = checked
