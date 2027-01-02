"""Inspect a stopped publication or assemble a separately named, resumable copy.

The original checkpoint bytes remain the recovery authority. A prepared
copy can reconstruct its v2 schedule from either signed predecessor.
"""

from collections import Counter
from contextlib import closing
from pathlib import Path
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time

from . import _native, archive_reader, checkpoint_pages, matching, recovery_inventory, service
from .checkpoint_files import ensure_durable_directory, file_stamp, fsync_directory, verified_files
from .compact import publication_transaction
from .evaluation import address, unpack
from .obligations import WorkLedger
from .state import CheckpointVerifier
from .tested import encode

FORMAT = "qualification-transition/v1"
PREVIOUS = 0x4F450001
CURRENT = 0x4F450002
RECEIPT = "qualification.json"
MAP = "qualification-owners.jsonl"
BLOCK = 8 << 20
_PRIVATE_STUDY = object()


def _path(path):
    path = Path(path).expanduser().absolute()
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f"unsafe path alias {path}")
    return path


def _file(path):
    if _path(path) != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"indirect or missing input {path}")
    return file_stamp(path.stat())


def _digest(path):
    before = _file(path)
    value = matching._digest(path)
    if _file(path) != before:
        raise ValueError(f"changed during hashing {path}")
    return value


def _catalog(root, catalog):
    prompt = matching.read_projection(root / "prompts")
    matching._inputs(catalog)
    reader = _native.CatalogReader(str(catalog))
    result = catalog / "result.json"
    if (reader.revision != prompt["revision"] or _digest(catalog / "inventory.sqlite") != prompt["inventory"]
            or (_digest(result) if result.exists() else None) != prompt["objects"]):
        raise ValueError("catalog differs from projection")
    return prompt


def _write(path, raw):
    pending = path.with_suffix(path.suffix + ".pending")
    if os.path.lexists(pending):
        _file(pending)
    with pending.open("wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)
    fsync_directory(path.parent)


def _progress(phase, root, started, **counts):
    print(json.dumps(dict(phase=phase, elapsed_s=round(time.monotonic()-started, 1),
                          free_bytes=shutil.disk_usage(root).free, **counts)), file=sys.stderr, flush=True)


def _copy(source, target, expected):
    """Verify the prefix on every resume. Publish only complete, fsynced bytes."""
    _path(target)
    if target.exists():
        if _digest(target) != expected:
            raise ValueError(f"changed completed copy {target}")
        return
    ensure_durable_directory(target.parent)
    pending = _path(target.with_name("." + target.name + ".partial"))
    if pending.exists():
        _file(pending)
    digest = hashlib.sha256()
    with source.open("rb") as src, pending.open("r+b" if pending.exists() else "x+b") as dst:
        while block := dst.read(BLOCK):
            if src.read(len(block)) != block:
                raise ValueError("changed partial copy")
            digest.update(block)
        while block := src.read(BLOCK):
            dst.write(block)
            digest.update(block)
        dst.flush()
        os.fsync(dst.fileno())
    if digest.hexdigest() != expected or _digest(pending) != expected:
        raise ValueError("changed source or private copy")
    os.replace(pending, target)
    fsync_directory(target.parent)


def _inventory(points, root, catalog, started):
    from .evaluation import _ArchiveSession
    snapshot = _catalog(root, catalog)
    cut = recovery_inventory.walk(points, recovery_inventory.Purpose.PORTABLE,
                                  before_image=lambda r: _progress("verify", root, started,
                                                                 generation=r["generation"]))
    wanted = recovery_inventory.recent_generations(cut.history)
    if len(wanted) != 2:
        raise ValueError("two independent restart generations required")
    generations = []
    for _, row in reversed(cut.history):
        if row["generation"] not in wanted:
            continue
        config = row["inputs"]["configuration"]
        if (config["snapshot"] != snapshot["snapshot"] or config["guest"] != _native.GUEST_SHA256
                or config["rules"] != list(_ArchiveSession.rules) or config["policy"] != _native.PREFIX_FUEL):
            raise ValueError("incompatible guest, catalog, rules or qualification policy")
        with checkpoint_pages.readable(points.work_path(row), header=row.get("ranges")) as path:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                version, = db.execute("PRAGMA user_version").fetchone()
                if version not in (PREVIOUS, CURRENT):
                    raise ValueError("incompatible work schema")
                groups = list(db.execute("SELECT queue,state,count(*) FROM work_items GROUP BY 1,2 ORDER BY 1,2"))
                turns = db.execute("SELECT tick,turn,used FROM work_clock").fetchone()
                deliveries, = db.execute("SELECT count(*) FROM visible_order").fetchone()
                recipients, = db.execute("SELECT coalesce(sum(recipients),0) FROM work_load").fetchone()
                generations.append(dict(generation=row["generation"], work=row["work"], learner=row["learner"],
                                        ledger=version, groups=[list(g) for g in groups],
                                        owners=sum(n for _, _, n in groups), deliveries=deliveries,
                                        recipients=recipients, tick=turns[0], turn=turns[1], used=turns[2],
                                        bytes=path.stat().st_size))
    if len(generations) != 2:
        raise ValueError("missing recovery predecessor")
    current = root / "current.sqlite"
    if current.exists():
        archive_reader.standalone(current)
    tail = _digest(current) if current.exists() else None
    # A mutable tail is inventoried, never substituted for a paired cut.
    files = {}
    stamps = {}
    for path in sorted(cut.paths):
        name = str(path.relative_to(root))
        stamp = _file(path)
        digest = points.digest(path)
        if digest != cut.expected.get(path, digest) or stamp != _file(path):
            raise ValueError(f"invalid pinned input {name}")
        files[name] = digest
        stamps[name] = stamp
    prior = {name: files.pop(name) for name in (MAP, RECEIPT) if name in files}
    version = cut.history[-1][1].get("summary", {}).get("source_revision")
    total = sum((root / p).stat().st_size for p in files)
    largest = max(r["bytes"] for r in generations)
    binding = dict(schema=FORMAT, catalog=snapshot["snapshot"], source_revision=version,
                   generations=generations, current_tail=tail, files=address(encode(files)), prior=prior,
                   settings="preserve-claims/v1", inbox=files.get("requests.sqlite"))
    report = dict(binding, digest=address(encode(binding)), operation="inspected",
                  dispositions=dict(history=len(cut.history), files=len(files), tail="rebuild from sealed pair"),
                  capacity=dict(copy_bytes=total, estimated_bytes=total + 3*largest,
                                uncertain=["working schedule", "SQLite journal", "unpacked recovery pages"],
                                free_bytes=shutil.disk_usage(root).free), blockers=[], unaccounted=[])
    return report, files, stamps, snapshot, cut.history[-1][1]["inputs"]["configuration"]


def _compatible(lease):
    if lease.queue != "check" or lease.state != "ready" or len(lease.results) != 2:
        return
    raw, progress = lease.results
    request, state = unpack(raw), unpack(progress)
    if address(raw).encode() != lease.versions:
        raise ValueError("invalid inherited request")
    if (any(request.get(key) for key in ("review", "probes", "remaining", "fallback", "skip_hits"))
            or "visible" not in state or state["visible"].get("unresolved")
            or any(state.get(k) for k in ("audit", "blocked", "repair", "comparing", "probes", "after"))):
        return
    return request


def reconcile(db, index, snapshot, *, emit=None, coalesce=True):
    """The occurrence already linked at screen publication owns its lineage.

    Only share identical outstanding ordinary checks, with exact cursor
    comparison. A different nonempty prefix retains its own obligation.
    """
    ledger = WorkLedger(db)
    service.initialize(db, ledger, index, snapshot)
    recovered = ledger.recover()
    counts = Counter(recovered=recovered, original=0, retained=0, suspended=0, attached=0, recipient_joins=0)
    digest = hashlib.sha256()
    # Page by stable original age. Retiring a visited row cannot skip its successor.
    db.execute("""CREATE TEMP TABLE transfer AS SELECT w.id,w.state,w.queue,w.epoch,w.born,w.waiting,
        w.allowance,w.execution,l.recipients FROM work_items w JOIN work_load l USING(id)
        ORDER BY w.execution,w.waiting,w.born,w.id""")
    previous = leader = None
    def pages():
        after = 0
        while rows := list(db.execute(
                "SELECT rowid,* FROM transfer WHERE rowid>? ORDER BY rowid LIMIT 256", (after,))):
            for row in rows:
                after = row[0]
                yield row[1:]
    try:
        for key, state, queue, epoch, born, waiting, allowance, execution, n in pages():
            counts["original"] += 1
            route = "suspended" if state == "parked" else "retained"
            owner = key
            if previous != execution:
                previous, leader = execution, None
            if coalesce and queue == "check" and state == "ready":
                lease = ledger.get(key)
                request = _compatible(lease)
                if request:
                    group = matching.reopen_group(index, snapshot, request)
                    policy = (group.identity, allowance, request.get("direct_fuel", False))
                    if leader and policy == leader[0] and ledger._limits.coalesce_check(db, leader[1], key):
                        owner = leader[1]
                        route = "attached"
                        counts["recipient_joins"] += n
                    elif not leader:
                        leader = policy, key
            counts[route] += 1
            entry = dict(work=key, owner=owner, duty=queue, disposition=route, recipients=n,
                         epoch=epoch, born=born, waiting=waiting, grant=allowance,
                         execution=execution.hex())
            digest.update(encode(entry) + b"\n")
            if emit:
                emit(entry)
    finally:
        db.execute("DROP TABLE temp.transfer")
    counts["distinct"] = ledger.pending()
    if (counts["original"] != counts["distinct"] + counts["attached"]
            or counts["distinct"] != counts["retained"] + counts["suspended"]):
        raise ValueError("nonconserving owner transition")
    return dict(counts, routing=digest.hexdigest())

def _converted(root, source, snapshot, config, generation, stream):
    """Exercise a full conversion for each generation without editing its marker."""
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        with (matching.open_ranges(root / "prompts", config["visible"], indexed=True) as index,
              closing(_native.Store(Path(tmp)/"current.sqlite", restore=True)) as db):
            db.restore_from(source, consolidate=True)
            def emit(row):
                stream.write(encode(dict(generation=generation, **row)) + b"\n")
            previous = source.execute("PRAGMA user_version").fetchone() == (PREVIOUS,)
            with publication_transaction(db):
                disposition = reconcile(db, index, snapshot, emit=emit, coalesce=previous)
            db.verify_ledger()
            return disposition


def _seal(root, report, config, snapshot, started):
    points = CheckpointVerifier(root)
    pending = root / (MAP + ".pending")
    if pending.exists():
        _file(pending)
    with pending.open("wb") as stream:
        for row in reversed(report["generations"]):
            generation = row["generation"]
            _progress("reconstruct", root, started, generation=generation, owners=row["owners"])
            with points._select(generation, expected=config) as (saved, owner, _, _):
                if saved["work"] != row["work"] or saved["learner"] != row["learner"]:
                    raise ValueError("changed recovery pair")
                counts = _converted(root, owner.db, snapshot, config, generation, stream)
                if counts["original"] != row["owners"]:
                    raise ValueError("lost ledger owner")
                row["dispositions"] = counts
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, root / MAP)
    report["map"] = _digest(root / MAP)
    report["operation"] = "prepared"
    _write(root / RECEIPT, encode(dict(report=report, seal=address(encode(report)))))


def _receipt(root):
    path = root / RECEIPT
    _file(path)
    record = json.loads(path.read_bytes())
    report = record["report"]
    if (report["schema"] != FORMAT or report["operation"] != "prepared" or report["blockers"]
            or report["unaccounted"] or record["seal"] != address(encode(report))
            or report["map"] != _digest(root / MAP)):
        raise ValueError("invalid qualification transition receipt")
    return report


def install_predecessor(root, row, source, dest, projection):
    """Reproduce the prepared transition only for this exact immutable cut."""
    report = _receipt(root)
    reference = next((r for r in report["generations"] if r["generation"] == row["generation"]
                      and r["learner"] == row["learner"] and r["work"] == row["work"]), None)
    if not reference or not projection or report["catalog"] != projection[1]["snapshot"]:
        raise ValueError("unapproved predecessor for this transition")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        with closing(_native.Store(Path(tmp) / "current.sqlite", restore=True)) as private:
            private.restore_from(source, consolidate=True)
            with publication_transaction(private):
                actual = reconcile(private, *projection)
            if actual != reference["dispositions"]:
                raise ValueError("divergent predecessor conversion")
            private.verify_ledger()
        # A live work name is deliberately never immutable. Close the only
        # writer and verify that no journal is needed before sealing a copy.
        image = Path(tmp) / "current.sqlite"
        archive_reader.standalone(image)
        frozen = image.rename(image.with_name("verified.sqlite"))
        with closing(_native.Store(frozen, readonly=True, immutable=True)) as upgraded:
            dest.restore_from(upgraded)


def _check_tree(root, files, *, partial=False):
    allowed = set(files) | {"job.json", RECEIPT, MAP}
    if partial:
        allowed.update((MAP + ".pending", RECEIPT + ".pending", "job.json.pending"))
        for name in files:
            path = Path(name)
            allowed.add(str(path.with_name("." + path.name + ".partial")))
    for path in root.rglob("*"):
        if path.is_symlink() or (not path.is_dir() and str(path.relative_to(root)) not in allowed):
            raise ValueError(f"unrelated destination content {path}")


def study(source, catalog, destination=None, expected=None):
    started = time.monotonic()
    source, catalog = _path(source), _path(catalog)
    if destination is not None:
        destination = _path(destination)
        stage = _path(destination.with_name("." + destination.name + ".preparing"))
        for target in (stage, destination):
            for origin in (source, catalog):
                if target.is_relative_to(origin) or origin.is_relative_to(target):
                    raise ValueError("overlap between source, catalog and destination")
    points = CheckpointVerifier(source)
    with (archive_reader.stopped(source) as lock, checkpoint_pages.pin(points.root), verified_files()):
        report, files, stamps, snapshot, config = _inventory(points, source, catalog, started)
        if destination is None:
            return report
        if expected is _PRIVATE_STUDY:
            # A single stopped pin spans inspection and preparation for
            # the profiler. The public CLI always requires a prior digest.
            expected = report["digest"]
        if report["digest"] != expected:
            raise ValueError("stopped inventory digest changed")
        if destination.exists():
            _check_tree(destination, files)
            previous = _receipt(destination)
            job = destination / "job.json"
            _file(job)
            if previous["digest"] != expected or job.read_bytes() != encode(dict(digest=expected)):
                raise ValueError("unrelated destination")
            for name, digest in files.items():
                if _digest(destination / name) != digest:
                    raise ValueError(f"destination changed {name}")
            return previous
        if not stage.exists():
            ensure_durable_directory(stage)
        with checkpoint_pages.pin(stage, exclusive=True):
            _check_tree(stage, files, partial=True)
            if not any(path.name != "job.json.pending" for path in stage.iterdir()):
                _write(stage / "job.json", encode(dict(digest=expected)))
            job = stage / "job.json"
            _file(job)
            if job.read_bytes() != encode(dict(digest=expected)):
                raise ValueError("unrelated or stale preparation")
            report["capacity"]["free_bytes"] = shutil.disk_usage(stage).free
            committed = 0
            for i, (name, digest) in enumerate(files.items(), 1):
                target = stage / name
                _copy(source / name, target, digest)
                checkpoint_pages.claim_copy(source / name, target, Path(name), digest)
                if name.startswith("recovery/") and not name.endswith(".commit"):
                    with target.open("rb") as stream:
                        os.fsync(stream.fileno())
                committed += stamps[name][4]
                if i % 128 == 0 or i == len(files):
                    _progress("copied", stage, started, files=i, total=len(files), committed=committed)
            _seal(stage, report, config, snapshot, started)
            _check_tree(stage, files)
            archive_reader.check_stopped(source, lock=lock)
            if (source / "requests.sqlite").exists() != ("requests.sqlite" in files):
                raise ValueError("changed review inbox")
            markers = {source / name for name in files
                       if (source / name).parent == points.root and name.endswith(".commit")}
            if set(points._records(strict=True)) != markers:
                raise ValueError("changed publication history")
            current = source / "current.sqlite"
            if (_catalog(source, catalog) != snapshot or
                    (_digest(current) if current.exists() else None) != report["current_tail"]):
                raise ValueError("changed stopped inputs")
            if any(_file(source / path) != stamp for path, stamp in stamps.items()):
                raise ValueError("changed publication during conversion")
            if destination.exists():
                raise ValueError("destination appeared during preparation")
            os.rename(stage, destination)
            fsync_directory(destination.parent)
            return report


def command(args):
    try:
        report = study(args.state, args.catalog, args.destination, args.expect)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error) as exc:
        report = dict(schema=FORMAT, operation="incomplete", digest=args.expect, source_revision=None,
                      catalog=None, generations=[], dispositions={}, capacity={}, unaccounted=[],
                      blockers=[dict(reason=str(exc), owner=args.state,
                                     action="Check the stopped source and destination, then resume")])
    print(json.dumps(report, sort_keys=True))
    return int(bool(report["blockers"]))
