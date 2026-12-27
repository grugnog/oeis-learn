"""A sealed but inactive migration. An operator-supplied digest authorizes reuse."""

import hashlib
import json
import os
import shutil
from contextlib import closing
from pathlib import Path

import torch

from . import _native, archive_reader, evidence, matching, state
from .migration_io import locked_directory, write_marker
from .tested import encode


DOMAIN = "migration/staged/v1"
COMPACT_DOMAIN = "migration/staged/v2"
MARKER = "preview.json"


def storage_settings(layout, rows, shard_groups):
    import zlib
    from .evidence_store import DOMAIN as evidence_format, LIMIT

    settings = dict(layout=layout, rows=rows, shard_groups=shard_groups, bytes_per_group=LIMIT,
                    build=_native.build_revision(), engine="ordered-publication/v5",
                    evidence_format=evidence_format, zlib=zlib.ZLIB_RUNTIME_VERSION)
    if layout == "parquet":
        import pyarrow
        settings.update(pyarrow=pyarrow.__version__, compression="zstd")
    return settings


def location(path, source, catalog, destination, *, creating, inspect_only=False):
    stage = Path(path).absolute()
    if stage.resolve() != stage or stage.is_symlink():
        raise ValueError("indirect migration stage")
    partial = destination.with_name("." + destination.name + ".migrating")
    for pinned in (source.root, catalog, destination, partial, source.previous_root):
        if pinned and (stage.is_relative_to(pinned) or pinned.is_relative_to(stage)):
            raise ValueError("migration stage overlaps inputs or destination")
    if creating and stage.exists():
        raise ValueError("migration stage already exists, choose a fresh directory")
    if not creating and not stage.is_dir():
        raise ValueError("missing migration stage")
    if not inspect_only:
        stage.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = stage.parent
    while not stage_parent.exists():
        stage_parent = stage_parent.parent
    parent = destination.parent
    while not parent.exists():
        parent = parent.parent
    if stage_parent.stat().st_dev != parent.stat().st_dev:
        raise ValueError("migration stage and destination need the same filesystem")
    return stage


def _entries(source):
    if not source.publisher:
        return source.db.execute("SELECT DISTINCT entry FROM clean_events WHERE generation<=? ORDER BY entry",
                                 (source.receipt["generation"],))
    query = "SELECT DISTINCT entry FROM recipient_verdicts"
    if source.db.execute("SELECT 1 FROM sqlite_schema WHERE name='historical_audits'").fetchone():
        query += " UNION SELECT entry FROM historical_audits"
    return source.db.execute(query + " ORDER BY entry")


def _catalog(source, root, progress):
    """Pin original files too. The inventory alone cannot detect a replaced b-file."""
    inputs = matching._inputs(root)
    files = {name: matching._digest(root / name) for name in inputs}
    reader = _native.CatalogReader(str(root))
    digest = hashlib.sha256()
    with closing(archive_reader.immutable_image(root / "inventory.sqlite")) as db:
        for count, (entry,) in enumerate(_entries(source), 1):
            row = db.execute("SELECT result FROM processed WHERE aid=?", (entry,)).fetchone()
            raw = json.loads(row[0]).get("raw_path") if row and row[0] else None
            original = None
            if raw:
                path = root / raw
                if path.is_symlink() or not path.resolve().is_relative_to(root):
                    raise ValueError("redirected catalog original")
                if path.is_file():
                    original = matching._digest(path)
            digest.update(encode([entry, original, reader.reuse_identity(entry, reader.revision)]))
            progress.update(count, None, unit="entries")
    if matching._inputs(root) != inputs:
        raise ValueError("catalog changed during migration")
    return dict(path=str(root), files=files, originals=digest.hexdigest())


def pins(source, catalog, progress):
    progress.begin("pin_catalog")
    roots = [catalog]
    if source.previous_root and source.previous_root != catalog:
        roots.append(source.previous_root)
    return [_catalog(source, root, progress) for root in roots]


def _files(root, *, sealed, shards):
    expected = {"work.sqlite", "bundle.pt", "summary.json", "prompts"}
    if sealed:
        expected.add(MARKER)
    if shards:
        expected.add("shards")
        directory = root / "shards"
        if (directory.is_symlink() or not directory.is_dir()
                or {p.name for p in directory.iterdir()} != set(shards)):
            raise ValueError("unexpected migration shard inventory")
    if ({p.name for p in root.iterdir()} != expected or (root / "prompts").is_symlink()
            or not (root / "prompts").is_dir()):
        raise ValueError("incomplete or unexpected migration stage files")
    for p in [root / "work.sqlite", root / "bundle.pt", root / "summary.json", *(root / "prompts").iterdir(),
              *(root / "shards" / name for name in shards)]:
        if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1:
            raise ValueError("indirect migration stage file")
        yield p


def _manifest(root, *, sealed, progress, shards):
    files, stamps = {}, {}
    paths = list(_files(root, sealed=sealed, shards=shards))
    total = sum(p.stat().st_size for p in paths)
    progress.begin("verify_stage" if sealed else "seal_stage", total_bytes=total)
    completed = 0
    for path in paths:
        before = matching._stamp(path)
        h = hashlib.sha256()
        with path.open("rb") as f:
            if not sealed:
                os.fsync(f.fileno())
            while chunk := f.read(1 << 20):
                h.update(chunk)
                completed += len(chunk)
                progress.update(completed, total, unit="bytes")
        if before != matching._stamp(path):
            raise ValueError("changed migration stage file")
        name = str(path.relative_to(root))
        files[name], stamps[name] = h.hexdigest(), before
    progress.update(completed, total, unit="bytes", final=True)
    if (set(paths) != set(_files(root, sealed=sealed, shards=shards))
            or any(matching._stamp(path) != stamps[str(path.relative_to(root))] for path in paths)):
        raise ValueError("changed migration stage inventory")
    for name, (size, digest) in shards.items():
        if files["shards/"+name] != digest or (root/"shards"/name).stat().st_size != size:
            raise ValueError("damaged migration shard")
    return files, total, stamps


def _shards(report):
    if "storage" not in report:
        return {}
    return report["storage"]["inventory"]["files"]


def _domain(report):
    return COMPACT_DOMAIN if "storage" in report else DOMAIN


def seal(stage, work, source, summary, report, catalogs, progress):
    # CurrentArchive has closed its WAL and released the publisher lock.
    # Only the database, prompt projection and converted continuation survive.
    ready = work.parent / "ready"
    ready.mkdir(mode=0o700)
    with closing(archive_reader.immutable_image(work / "current.sqlite")):
        pass
    (work / "current.sqlite").rename(ready / "work.sqlite")
    (work / "prompts").rename(ready / "prompts")
    from .migration_capacity import CHUNK, learner_size

    payload = encode(summary)
    progress.check("seal", learner_size(source) + len(payload) + CHUNK)
    torch.save(source.bundle, ready / "bundle.pt")
    (ready / "summary.json").write_bytes(payload)
    shards = _shards(report)
    if shards:
        (work / "shards").rename(ready / "shards")
        state.fsync_directory(ready / "shards")
    files, size, _ = _manifest(ready, sealed=False, progress=progress, shards=shards)
    report.pop("digest")
    report["stage"] = dict(format=2 if "storage" in report else 1, path=str(stage),
                           files=files, catalogs=catalogs, bytes=size)
    report["storage_estimate_bytes"] += size
    report["digest"] = evidence.receipt_key(_domain(report), encode(report))
    write_marker(ready / MARKER, report)
    state.fsync_directory(ready / "prompts")
    state.fsync_directory(ready)
    with locked_directory(stage.parent) as directory:
        if stage.exists() or stage.is_symlink():
            raise ValueError("migration stage already exists")
        ready.rename(stage)
        os.fsync(directory)


def approved(stage, source, catalog, destination, digest, archive_transfer, progress, reporting=None):
    marker = stage / MARKER
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_nlink != 1:
        raise ValueError("missing or indirect migration stage marker")
    raw = marker.read_bytes()
    report = json.loads(raw)
    if (not isinstance(report, dict) or encode(report) != raw or report.pop("digest", None) != digest
            or evidence.receipt_key(_domain(report), encode(report)) != digest):
        raise ValueError("migration stage digest does not match reviewed preview")
    report["digest"] = digest
    if report.get("reporting") != reporting:
        raise ValueError("incompatible template reporting approval")
    details = report["stage"]
    allocation, transfer = state.restore_allocation(source.bundle, source.summary, source.bundle["rng"]["search"])
    if archive_transfer is not None:
        transfer = archive_transfer
    if "storage" in report:
        storage = report["storage"]
        actual = {k: v for k, v in storage.items() if k != "inventory"}
        if (source.publisher and source.evidence is None or storage["layout"] != storage["inventory"]["layout"]
                or actual != storage_settings(storage["layout"], storage["rows"], storage["shard_groups"])):
            raise ValueError("incompatible migration build or source")
    if (details["format"] != (2 if "storage" in report else 1)
            or details["path"] != str(stage) or report["destination"] != str(destination)
            or report["source"] != source.receipt or report["rollback"]["assets"] != source.assets
            or report["rollback"]["state"] != str(source.root)
            or allocation.identity != report["target"]["allocation"] or transfer != report["target"]["archive_transfer"]
            or details["catalogs"] != pins(source, catalog, progress)):
        raise ValueError("migration stage has stale inputs, policy or destination")
    files, size, stamps = _manifest(stage, sealed=True, progress=progress, shards=_shards(report))
    if files != details["files"] or size != details["bytes"]:
        raise ValueError("damaged migration stage")
    return report, stamps


def copy_prompts(stage, work, report):
    (work / "prompts").mkdir(parents=True)
    for name, expected in report["stage"]["files"].items():
        if name.startswith("prompts/"):
            path = stage / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("changed staged projection")
            shutil.copyfile(path, work / name)
            if matching._digest(work / name) != expected:
                raise ValueError("changed staged projection")


def restore(stage, target, report, stamps, progress):
    """Load only reviewed bytes into an independent, disposable working image."""
    progress.begin("restore_stage")
    config = report["target"]
    if (target.publisher.epoch != config["epoch"] or target.snapshot["revision"] != config["revision"]
            or any(config[k] != value for k, value in target.configuration.items())
            or config["qualification"] != evidence.ORIGINAL_POLICY):
        raise ValueError("changed migration stage configuration")
    files = report["stage"]["files"]
    # Load a private copy so a replacement between hashing and decoding cannot
    # change the bytes deserialized by the learner.
    payload = target.spool / "bundle.pt"
    shutil.copyfile(stage / "bundle.pt", payload)
    summary = (stage / "summary.json").read_bytes()
    if (matching._digest(payload) != files["bundle.pt"]
            or hashlib.sha256(summary).hexdigest() != files["summary.json"]):
        raise ValueError("changed migration continuation")
    bundle = torch.load(payload, weights_only=True, map_location="cpu")
    path = stage / "work.sqlite"
    before = stamps["work.sqlite"]
    if before != matching._stamp(path):
        raise ValueError("changed staged database")
    with closing(_native.Store(path, readonly=True, immutable=True)) as saved:
        pages, = saved.execute("PRAGMA page_count").fetchone()
        progress.update(0, pages, unit="pages")
        target.db.restore_from(saved)
        progress.update(pages, pages, unit="pages", final=True)
    if matching._stamp(path) != before:
        raise ValueError("changed staged database")
    if "storage" in report:
        from .evidence_store import Reader
        from .evidence_snapshots import inventory as embedded_inventory

        inventory = report["storage"]["inventory"]
        if embedded_inventory(target.db) != inventory:
            raise ValueError("inconsistent reviewed inventory")
        target.points.evidence = target._resources.enter_context(
            Reader.embedded(target.db, stage/"shards", inventory, None))
        target.points.evidence.verify()
    return bundle, json.loads(summary)
