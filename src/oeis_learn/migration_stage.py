"""A sealed but inactive migration. An operator-supplied digest authorizes reuse."""

import hashlib
import json
import os
import shutil
from contextlib import closing
from pathlib import Path

import torch

from . import _native, archive_reader, evidence, learning, matching, state
from .checkpoint_files import ensure_durable_directory, fsync_directory
from .migration_io import Progress, locked_directory, write_marker
from .migration_impact import EXPORT
from .tested import encode


DOMAIN = "migration/staged/v2"
MARKER = "preview.json"


def storage_settings(rows, shard_groups):
    import zlib
    from .evidence_parquet import backend
    from .evidence_store import DOMAIN as evidence_format, LIMIT, validate_geometry
    validate_geometry(rows, shard_groups)
    engine = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        engine.update(encode([path.name, matching._digest(path)]))
    engine.update(matching._digest(Path(_native.__file__)).encode())

    settings = dict(layout="parquet", rows=rows, shard_groups=shard_groups, bytes_per_group=LIMIT,
                    build=_native.build_revision(), engine="ordered-publication/v7", modules=engine.hexdigest(),
                    evidence_format=evidence_format, zlib=zlib.ZLIB_RUNTIME_VERSION,
                    pyarrow=backend().__version__, compression="zstd")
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
        ensure_durable_directory(stage.parent)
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
    query = "SELECT DISTINCT entry FROM recipient_verdicts"
    if source.db.execute("SELECT 1 FROM sqlite_schema WHERE name='historical_audits'").fetchone():
        query += " UNION SELECT entry FROM historical_audits"
    # A single distinct set contains at most one key per recipient. Repeating
    # this union per page would rescan every historical occurrence per page.
    return source.db.execute(query + " ORDER BY entry")


def _catalog(source, root, progress):
    """Pin original files too. The inventory alone cannot detect a replaced b-file."""
    inputs = matching._inputs(root)
    cache = vars(source).setdefault("_catalog_pins", {})
    def stamp(path):
        if path.is_symlink() or path.resolve() != path or path.exists() and not path.is_file():
            raise ValueError("redirected catalog original")
        return matching._stamp(path) if path.exists() else None
    if root in cache:
        prior, originals, receipt = cache[root]
        if (inputs != prior or any(stamp(path) != original for path, original in originals.items())
                or matching._inputs(root) != prior):
            raise ValueError("changed catalog before publication")
        return receipt
    originals = {}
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
                originals[path] = stamp(path)
                if originals[path] is not None:
                    original = matching._digest(path)
                    if stamp(path) != originals[path]:
                        raise ValueError("catalog changed while authenticating original")
            digest.update(encode([entry, original, reader.reuse_identity(entry, reader.revision)]))
            progress.update(count, None, unit="entries")
    if matching._inputs(root) != inputs:
        raise ValueError("catalog changed during migration")
    receipt = dict(path=str(root), files=files, originals=digest.hexdigest())
    cache[root] = inputs, originals, receipt
    return receipt


def pins(source, catalog, progress):
    progress.begin("pin_catalog")
    roots = [catalog]
    if source.previous_root and source.previous_root != catalog:
        roots.append(source.previous_root)
    return [_catalog(source, root, progress) for root in roots]


def _files(root, *, sealed, shards):
    expected = {EXPORT, "work.sqlite", "bundle.pt", "summary.json", "prompts"}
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
    for p in [root / EXPORT, root / "work.sqlite", root / "bundle.pt", root / "summary.json", *(root / "prompts").iterdir(),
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
        if sealed and path.parent == root/"shards":
            # Reader.embedded consumes this same file under the stage lock.
            # The cache key includes inode, ctime, mtime, size and link count.
            digest = state.RecoveryPoints.digest(path)
            completed += before[2]
            progress.update(completed, total, unit="bytes")
        else:
            h = hashlib.sha256()
            with path.open("rb") as f:
                if not sealed:
                    os.fsync(f.fileno())
                while chunk := f.read(1 << 20):
                    h.update(chunk)
                    completed += len(chunk)
                    progress.update(completed, total, unit="bytes")
            digest = h.hexdigest()
        if before != matching._stamp(path):
            raise ValueError("changed migration stage file")
        name = str(path.relative_to(root))
        files[name], stamps[name] = digest, before
    progress.update(completed, total, unit="bytes", final=True)
    if (set(paths) != set(_files(root, sealed=sealed, shards=shards))
            or any(matching._stamp(path) != stamps[str(path.relative_to(root))] for path in paths)):
        raise ValueError("changed migration stage inventory")
    for name, (size, digest) in shards.items():
        if files["shards/"+name] != digest or (root/"shards"/name).stat().st_size != size:
            raise ValueError("damaged migration shard")
    return files, total, stamps


def _shards(report):
    return report["storage"]["inventory"]["files"]


def sync_tree(root):
    def failed(error):
        raise error
    for directory, _, _ in os.walk(root, topdown=False, onerror=failed):
        fsync_directory(Path(directory))


def continuation(bundle):
    """Bind optimizer state, continuation seeds and the exact pending order."""
    def encode_tensor(tensor):
        if isinstance(tensor, torch.Tensor):
            digest = hashlib.sha256()
            learning.update_tensor_digest(digest, tensor)
            return [str(tensor.dtype), list(tensor.shape), digest.hexdigest()]
        if isinstance(tensor, bytes):
            return {"bytes": hashlib.sha256(tensor).hexdigest()}
        raise TypeError("unrecognized learner continuation")

    data = [bundle["learner"]["optimizer"], bundle["rng"], bundle["catalog_order_cursor"],
            bundle["pending_search"], bundle.get("allocation"), bundle.get("retry_seed"),
            sorted(bundle.get("best_visible", {}).items())]
    raw = json.dumps(data, default=encode_tensor, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _validate_closed(ready, report, progress):
    """Exercise the same search, template and learner checks as a normal restore."""
    progress.begin("verify_continuation")
    summary = json.loads((ready/"summary.json").read_bytes())
    bundle = torch.load(ready/"bundle.pt", weights_only=True, map_location="cpu", mmap=True)
    config = report["target"]
    row = dict(inputs=dict(configuration=config), generation=1,
               compact_weights_sha256=report["expected"]["compact_weights_sha256"])
    with closing(_native.Store(ready/"work.sqlite", readonly=True, immutable=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("invalid closed migration database")
        state.RecoveryPoints(ready)._check_training(db, row, dict(bundle=bundle, summary=summary), staged=True)
        from .evidence_snapshots import inventory
        if inventory(db) != report["storage"]["inventory"]:
            raise ValueError("changed closed migration inventory")
        if continuation(bundle) != report["expected"]["continuation"]:
            raise ValueError("changed staged continuation")


def seal(stage, work, source, summary, report, catalogs, progress, *, final_check):
    # CurrentArchive has closed its WAL and released the publisher lock.
    # Only the database, prompt projection and converted continuation survive.
    ready = work.parent / "ready"
    ready.mkdir(mode=0o700)
    with closing(archive_reader.immutable_image(work / "current.sqlite")):
        pass
    (work / "current.sqlite").rename(ready / "work.sqlite")
    (work / "prompts").rename(ready / "prompts")
    (work / EXPORT).rename(ready / EXPORT)
    from .migration_capacity import CHUNK, learner_size

    payload = encode(summary)
    progress.guard.protect(preview=learner_size(source))
    progress.check("seal", 2*learner_size(source) + len(payload) + CHUNK, indivisible=learner_size(source))
    torch.save(source.bundle, ready / "bundle.pt")
    (ready / "summary.json").write_bytes(payload)
    shards = _shards(report)
    if shards:
        (work / "shards").rename(ready / "shards")
        fsync_directory(ready / "shards")
    _validate_closed(ready, report, progress)
    files, size, stamps = _manifest(ready, sealed=False, progress=progress, shards=shards)
    report["stage"] = dict(format=2, path=str(stage),
                           files=files, catalogs=catalogs, bytes=size)
    from .migration_capacity import WORKING_SIDECARS, installation_bytes
    image = (ready/"work.sqlite").stat().st_size
    prompts = sum(p.stat().st_size for p in (ready/"prompts").iterdir())
    learner = (ready/"bundle.pt").stat().st_size
    segments = sum(n for n, _ in shards.values())
    rollback = sum((source.root/k).stat().st_size for k in source.assets)
    # Installed sizes use the actual sealed inputs. The temporary bootstrap
    # journal is charged separately by copy_image, before the transfer.
    manifest = 0
    while True:
        totals = installation_bytes(rollback=rollback, working=image+WORKING_SIDECARS, prompts=prompts,
                                    other=81_920+manifest, recovery=image+segments+learner+8192,
                                    stage=size+manifest)
        report["storage_components"] = totals
        report["storage_estimate_bytes"] = totals["after_install"]
        needed = len(encode(dict(report, digest="0"*64)))
        if needed == manifest:
            break
        manifest = needed
    progress.check("preview_receipt", 2*manifest)
    report["digest"] = evidence.receipt_key(DOMAIN, encode(report))
    write_marker(ready / MARKER, report)
    sync_tree(ready)
    with locked_directory(stage.parent) as directory:
        if stage.exists() or stage.is_symlink():
            raise ValueError("migration stage already exists")
        final_check()
        if {str(path.relative_to(ready)): matching._stamp(path)
                for path in _files(ready, sealed=True, shards=shards)} != stamps:
            raise ValueError("changed stage before publication")
        ready.rename(stage)
        fsync_directory(ready.parent)
        os.fsync(directory)
    return stamps


def _read_marker(stage, digest):
    marker = stage / MARKER
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_nlink != 1:
        raise ValueError("missing or indirect migration stage marker")
    raw = marker.read_bytes()
    report = json.loads(raw)
    if not isinstance(report, dict) or encode(report) != raw:
        raise ValueError("migration stage digest does not match reviewed preview")
    stored = report.pop("digest", None)
    if (digest is not None and stored != digest) or evidence.receipt_key(DOMAIN, encode(report)) != stored:
        raise ValueError("migration stage digest does not match reviewed preview")
    report["digest"] = stored
    return report


def check_approval(stage, digest, options):
    """Reject wrong domains and geometry before opening a large stopped source."""
    if stage.is_symlink() or not stage.is_dir():
        raise ValueError("missing or indirect migration stage")
    report = _read_marker(stage, digest)
    stored = report.get("storage")
    if not stored or stored.get("layout") != "parquet" or report["stage"]["format"] != 2:
        raise ValueError("expected a compact staged migration")
    if report["stage"]["path"] != str(stage.resolve()) or report["pending"].get("loop_probes"):
        raise ValueError("stale or unsupported migration stage")
    for field in ("rows", "shard_groups"):
        if options.get(field) is not None and options[field] != stored[field]:
            raise ValueError("incompatible approved evidence layout")
    if storage_settings(stored["rows"], stored["shard_groups"]) != {
            k: v for k, v in stored.items() if k != "inventory"}:
        raise ValueError("incompatible migration build or source")

    return report


def approved(stage, source, catalog, destination, digest, archive_transfer, progress, reporting=None):
    report = _read_marker(stage, digest)
    if report.get("reporting") != reporting:
        raise ValueError("incompatible template reporting approval")
    details = report["stage"]
    allocation, transfer = state.restore_allocation(source.bundle, source.summary, source.bundle["rng"]["search"])
    if archive_transfer is not None:
        transfer = archive_transfer
    storage = report["storage"]
    actual = {k: v for k, v in storage.items() if k != "inventory"}
    if (not source.staged_source or storage["inventory"]["layout"] != "parquet"
            or actual != storage_settings(storage["rows"], storage["shard_groups"])):
        raise ValueError("incompatible migration build or source")
    if (details["format"] != 2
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


def recheck(report, stamps):
    """Recheck the marker and inspected identities before changing either tree."""
    stage = Path(report["stage"]["path"])
    if stage.resolve() != stage or encode(_read_marker(stage, report["digest"])) != encode(report):
        raise ValueError("changed sealed stage")
    shards = _shards(report)
    if stamps is None:
        files, size, _ = _manifest(stage, sealed=True, progress=Progress(), shards=shards)
        if files != report["stage"]["files"] or size != report["stage"]["bytes"]:
            raise ValueError("damaged sealed stage")
    else:
        actual = {str(path.relative_to(stage)): matching._stamp(path)
                  for path in _files(stage, sealed=True, shards=shards)}
        if actual != stamps or actual.keys() != report["stage"]["files"].keys():
            raise ValueError("changed stage after inspection")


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


def copy_image(target, source, progress, phase, *, pending=0):
    """Replace only the disposable bootstrap database under its publisher lock."""
    from .migration_capacity import WORKING_SIDECARS, image_size

    if target.generation or target.points.head is not None:
        raise ValueError("cannot import into a published archive")
    size, bootstrap = image_size(source), image_size(target.db)
    # A rollback journal protects only the overwritten bootstrap pages.
    # Keep the existing second image allowance or larger bootstrap with
    # journal framing. Neither allocation can consume the device reserve.
    progress.check(phase, size + max(size, 2*bootstrap) + 2*pending + WORKING_SIDECARS,
                   indivisible=max(size, bootstrap, pending))
    if target.db.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
        raise ValueError("migration image copy requires an exclusive rollback journal")
    # Native restore_from reapplies the live writer policy after copying.
    target.db.restore_from(source)
    if target.db.execute("PRAGMA journal_mode").fetchone() != ("wal",):
        raise ValueError("migration image did not resume WAL mode")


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
        copy_image(target, saved, progress, "restore_copy")
        progress.update(pages, pages, unit="pages", final=True)
    if matching._stamp(path) != before:
        raise ValueError("changed staged database")
    from .evidence_store import Reader
    from .evidence_snapshots import inventory as embedded_inventory

    inventory = report["storage"]["inventory"]
    if embedded_inventory(target.db) != inventory:
        raise ValueError("inconsistent reviewed inventory")
    target.points.evidence = target._resources.enter_context(
        Reader.embedded(target.db, stage/"shards", inventory, None))
    target.points.evidence.verify()
    return bundle, json.loads(summary)


def install_seal(path, report, *, create=False):
    """Bind the physical generation-one pair, including work-only rows, to approval."""
    points = state.RecoveryPoints(path)
    records = points._records(strict=True)
    if len(records) != 1 or (points._watermark() or 0) > 1:
        raise ValueError("migration destination has advanced")
    row = points._marker(records[0])
    if row["generation"] != 1 or row["inputs"]["configuration"] != report["installation"]["configuration"]:
        raise ValueError("changed migration destination configuration")
    record = path/"installation.json"
    data = dict(approval=report["digest"], marker=records[0].name)
    if create:
        write_marker(record, data)
    elif record.is_symlink() or not record.is_file() or record.read_bytes() != encode(data):
        raise ValueError("changed migration destination pair")
