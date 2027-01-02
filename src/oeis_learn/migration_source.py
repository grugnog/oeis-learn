"""Read and authenticate the stopped source for an activation."""

import json
import os
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

import torch

from . import (
    _native, archive_reader, checkpoint_pages, evidence, learning, matching, migration_stage,
    novelty, publication, state,
)
from .checkpoint_files import verified_files
from .migration_io import locked_directory
from .tested import encode


@dataclass
class Source:
    root: Path
    db: _native.Store
    receipt: dict
    bundle: dict
    summary: dict
    assets: dict
    publisher: publication.Publisher
    visible: object | None = None
    previous: object | None = None
    previous_root: Path | None = None
    evidence: object | None = None
    reporting: dict | None = None
    converted: dict | None = None
    stamps: dict | None = None
    configuration: dict | None = None
    lock: object | None = None
    restored_head: dict | None = None
    template_proof: tuple | None = None
    template_census: tuple | None = None

    @property
    def staged_source(self):
        return self.evidence is not None or bool(self.receipt.get("initial_current"))


def _asset(source, relative):
    path = source.root / relative
    if (path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1
            or not path.is_relative_to(source.root)):
        raise ValueError(f"redirected source asset {relative}")
    stamp = matching._stamp(path)
    source.assets[str(relative)] = state.RecoveryPoints.digest(path)
    if stamp != matching._stamp(path):
        raise ValueError("stopped source changed while hashing")
    if source.stamps is None:
        source.stamps = {}
    # A reused file identity must still refer to its original content pin.
    source.stamps[str(relative)] = (stamp, source.assets[str(relative)])
    return path


def current(root, stack, progress=None):
    points = state.RecoveryPoints(root)
    # An activation cannot use an older fallback. Authenticate the head
    # marker and budget any range expansion before opening even a reader.
    markers = points._records()
    if not markers:
        raise ValueError("no valid recovery point")
    stack.enter_context(checkpoint_pages.pin(points.root))
    head = points._marker(markers[0])
    if (points._watermark() or 0) > head["generation"]:
        raise ValueError("advanced recovery watermark has no matching latest generation")
    if progress and progress.guard:
        image = points.work_path(head)
        plain = "ranges" not in head and image.is_file()
        size = checkpoint_pages.image_size(image, header=head.get("ranges"))
        # SQLite owns the temporary restore database. Compressed ranges
        # also materialize a Python temporary image for the duration of restore.
        progress.guard.protect(temp=size, python_temp=0 if plain else size)
        progress.guard.check("current_restore", dict(temp=2*size, python_temp=0 if plain else size))
    db = stack.enter_context(closing(_native.Store("")))
    config = head["inputs"]["configuration"]
    try:
        recovered, saved, rejected = points.restore(db, config, generation=head["generation"])
    except state.NoValidRecoveryPoint as error:
        # Never try an older publication during activation. Its recovery size
        # and inputs have not passed this head's preflight.
        raise ValueError(f"recover the damaged current save before activating a new epoch ({error})") from error
    row = head
    if rejected or recovered != row:
        raise ValueError("recover the damaged current save before activating a new epoch")
    epoch, = db.execute("SELECT epoch FROM discovery_epoch").fetchone()
    publisher = publication.Publisher(db, config["snapshot"], epoch=epoch)
    # restore() verifies the closed image and roots before copying it into
    # this private connection. Reuse that proof only for this stopped read.
    summary = saved["summary"]
    receipt = dict(generation=row["generation"], checkpoint_digest=row["learner"], epoch=epoch,
                   archive_format="current", snapshot=config["snapshot"],
                   **{k: summary.get(k) for k in ("catalog_revision", "run_id", "model_version", "source_revision")})
    source = Source(root, db, receipt, saved["bundle"], summary, {}, publisher=publisher, evidence=points.evidence, configuration=config)
    source.restored_head = row
    source.template_proof = points._template_proof
    source.template_census = points._template_census
    # A fresh current run has no imported history. Never treat a damaged
    # installation as such an origin.
    if (points.evidence is None and epoch == 1 and not has(db, "historical_audits")
            and not any(os.path.lexists(root/name) for name in ("migration.json", "installation.json", "history"))):
        receipt["initial_current"] = True
    if points.evidence is not None:
        stack.enter_context(points.evidence)
        for path, *_ in points.evidence.groups.files.values():
            _asset(source, path.relative_to(root))
    directory = root / "prompts"
    if (directory / "projection.json").exists():
        manifest = matching.read_projection(directory, expected=config["snapshot"])
        ranges = config["visible"]
        if ranges["projection"] != manifest["visible"]:
            raise ValueError("wrong predecessor projection")
        if (directory / ranges["digest"]).is_file():
            path = stack.enter_context(matching.open_ranges(directory, ranges))
            source.visible = _native.CatalogIndex(path, ranges["digest"])
    for name in (points.learner_path(row).name, points._records()[0].name):
        _asset(source, Path("recovery") / name)
    for path in points.work_paths(row):
        _asset(source, path.relative_to(root))
    source.stamps["requests.sqlite"] = None
    if (root / "requests.sqlite").exists():
        with closing(archive_reader.immutable_image(_asset(source, "requests.sqlite"))) as inbox:
            # The command inbox is durable independently of the publisher.
            # Compare against the *saved* job states, never a live report.
            jobs = dict(db.execute("SELECT id,state FROM review_jobs")) if has(db, "review_jobs") else {}
            automatic = inbox.execute("SELECT requested FROM requests WHERE id=?",
                                      ("follow-" + config["snapshot"],)).fetchone()
            if automatic == ("canceled",) and "maintenance" in summary:
                summary["maintenance"] = dict(summary["maintenance"], mode="off")
            waiting = 0
            for job, mode in inbox.execute("SELECT id,requested FROM requests WHERE requested!='canceled'"):
                if jobs.get(job) == "complete" or job == "original-rechecks":
                    continue
                if (job == "follow-" + config["snapshot"] and mode == "running"
                        and summary.get("maintenance", {}).get("mode") == "follow"):
                    # The saved operator setting subscribes to the activated epoch.
                    continue
                waiting += 1
            receipt["outstanding_requests"] = waiting
    return source


def installed_assets(source, *, verify):
    """Acquire portable dependencies from a single pinned reader graph."""
    from .recovery_inventory import Purpose, walk
    points = state.RecoveryPoints(source.root)
    cut = walk(points, Purpose.INSTALL if verify else Purpose.COST, epoch=source.receipt["epoch"],
               restored_head=source.restored_head)
    if source.receipt.get("initial_current"):
        source.stamps["migration.json"] = None
    elif cut.approval is None and "migration.json" not in {p.name for p in cut.paths}:
        raise ValueError("missing predecessor migration receipt")
    for path in sorted(cut.paths):
        relative = path.relative_to(source.root)
        if str(relative) not in source.assets:
            _asset(source, relative)
        if path in cut.expected and source.assets[str(relative)] != cut.expected[path]:
            raise ValueError("changed retained predecessor asset")


@contextmanager
def read(root, progress=None, *, template_count=None):
    archive_reader.require_current(root)
    with archive_reader.stopped(root) as lock, ExitStack() as stack:
        # Mailbox writers take the compatible shared directory lock even
        # when this stopped epoch does not yet have a requests database.
        stack.enter_context(locked_directory(root))
        stack.enter_context(verified_files())
        source = current(root, stack, progress)
        source.lock = lock
        unchanged(source)
        if progress:
            progress.begin("validate_references")
        if source.db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("broken archived reference")
        saved = source.bundle["learner"]
        digest = learning.compact_weights_digest(saved)
        if (saved["version"] != source.summary["model_version"]
                or source.summary.get("compact_weights_sha256", digest) != digest):
            raise ValueError("incompatible model receipt")
        source.receipt["compact_weights_sha256"] = digest
        with torch.random.fork_rng(devices=[]):
            learning.Learner(torch.device("cpu")).restore(saved, trained=bool(source.summary["model_version"]
                                                                             and source.summary["sequences_solved"]))
        saved = source.bundle["random_proposals"]
        observer = novelty.Novelty.restore(saved, source.summary.get("random_proposals"))
        if observer.variety is None:
            if progress:
                progress.begin("validate_templates")
            seed = _native.TemplateVariety(observer.period) if template_count else None
            generation = source.receipt["generation"]
            census = None
            if seed is not None or novelty.verified_membership(
                source.template_proof, source.db, generation, observer.saved_membership
            ) is None:
                _, census = novelty.verify_migration_templates(saved, source.db, generation, seed=seed)
            source.template_proof = None
            if census is not None:
                source.template_census = (source.db, generation, novelty.template_cut(source.db), census)
            if seed is not None:
                observer.variety = seed
                source.converted = observer.snapshot()
                if (source.converted["counts"] != saved["counts"]
                        or source.converted["history"] != saved["history"]):
                    raise ValueError("template conversion changed the retained draw sample")
        if observer.variety is not None:
            source.reporting = dict(
                version=1, requested=template_count, source=saved.get("template_method", "exact"),
                target=novelty.ESTIMATOR, period=observer.period,
                baseline_count=saved.get("template_count"), baseline_digest=saved.get("template_digest"),
                source_state=novelty.reporting_digest(saved),
                target_state=novelty.reporting_digest(source.converted or saved),
                validation=novelty.estimate_metadata(observer.period)["validation"],
                limit="No membership lookup for subsequent draws. Roll back with the original save and build.")

        unchanged(source)
        yield source


def has(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() is not None


def predecessor(source, supplied, destination):
    """A recorded path is a hint. Authenticate it against the saved epoch."""
    reference = supplied or source.summary.get("catalog_reference")
    basis = "explicit" if supplied else "saved_reference"
    if not reference:
        return
    root = Path(reference).resolve()
    if destination.is_relative_to(root) or root.is_relative_to(destination):
        raise ValueError("migration destination overlaps predecessor catalog")
    try:
        matching._inputs(root)
        reader = _native.CatalogReader(str(root))
        if reader.revision != source.receipt["catalog_revision"]:
            raise ValueError("wrong predecessor catalog revision")
        inventory = matching._digest(root / "inventory.sqlite")
        snapshot = matching.read_projection(source.root / "prompts", expected=source.receipt["snapshot"])
        objects = matching._digest(root / "result.json") if (root / "result.json").exists() else None
        if inventory != snapshot["inventory"] or objects != snapshot["objects"]:
            raise ValueError("wrong predecessor catalog identity")
    except (OSError, ValueError):
        if supplied is not None:
            raise
        source.receipt["predecessor_catalog"] = dict(basis="unresolved_reference")
        return
    source.previous = reader
    source.previous_root = root
    source.receipt["predecessor_catalog"] = dict(revision=reader.revision, inventory=inventory, basis=basis)


def unchanged(source):
    if source.lock:
        archive_reader.check_stopped(source.root, lock=source.lock)
    for name, pin in source.stamps.items():
        path = source.root/name
        current = (matching._stamp(path), source.assets.get(name)) if path.exists() else None
        if path.is_symlink() or path.resolve() != path or current != pin:
            raise ValueError(f"changed stopped source asset: {name}")


def history(root):
    """Locate original, non-additive epochs after relocation. Recheck the outer inventory first."""
    root = Path(root).resolve()
    with read(root) as current:
        if current.evidence is None:
            raise ValueError("expected an installed migration")
        installed_assets(current, verify=True)
        epochs = []
        parent = current.receipt["epoch"]
        prior = root
        while parent:
            raw = (prior/"migration.json").read_bytes()
            report = json.loads(raw)
            digest = report.pop("digest")
            if (evidence.receipt_key(migration_stage.DOMAIN, encode(report)) != digest
                    or report["target"]["epoch"] != parent or report["source"]["epoch"] != parent-1):
                raise ValueError("broken retained epoch chain")
            parent -= 1
            prior = prior/"history"/f"epoch-{parent}"
            # An outer retained inventory includes every nested dependency.
            # Refer directly to the producing epoch, never its newer attestation.
            for name, expected in report["rollback"]["assets"].items():
                if Path(name).is_absolute() or ".." in Path(name).parts:
                    raise ValueError("invalid retained path")
                if current.assets.get(str((prior/name).relative_to(root))) != expected:
                    raise ValueError("incomplete retained epoch inventory")
            saved = report["source"]
            epochs.append(dict(epoch=parent, generation=saved["generation"], path=str(prior),
                               reader=saved["source_revision"], catalog_revision=saved["catalog_revision"],
                               format=saved["archive_format"], approval=digest,
                               scoring=saved.get("scoring"), includes_predecessors=parent>0 and not saved.get("initial_current")))
            if saved.get("initial_current"):
                if parent != 1:
                    raise ValueError("incomplete retained epoch chain")
                break
        unchanged(current)
        return dict(active=current.receipt["epoch"], retained=epochs, additive=False)
