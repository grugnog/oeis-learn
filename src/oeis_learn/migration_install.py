"""Reconcile staged state, prove fresh-process restore and install an approved activation."""

import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing

from . import (
    archive_reader, checkpoint_pages, learning, matching, migration_capacity, migration_source,
    migration_stage, novelty, state,
)
from .checkpoint_files import fsync_directory
from .migration_io import locked_directory, write_marker
from .tested import encode


def _counts(db):
    entries, programs = db.execute("SELECT count(DISTINCT entry),count(*) FROM current_examples").fetchone()
    bindings, = db.execute("SELECT count(*) FROM current_support").fetchone()
    return dict(entries=entries, programs=programs, bindings=bindings)


def reconcile(target, bundle):
    search = bundle["pending_search"]
    model = bundle["learner"]
    return dict(current=_counts(target.db), roots=(target.restored_head["inputs"]["roots"]
                                                    if isinstance(target, migration_source.Source) else target.publisher.verify()),
                model_version=model["version"], compact_weights_sha256=learning.compact_weights_digest(model),
                continuation=migration_stage.continuation(bundle),
                reporting=novelty.reporting_digest(bundle["random_proposals"]),
                jobs=len(search["jobs"]), ready_fits=len(search.get("ready_fits", ())),
                discarded=not search.get("pending_training_examples"),
                original_repairs=target.db.execute(
                    "SELECT count(*) FROM original_rechecks WHERE NOT completed").fetchone()[0],
                pending=target.db.execute("SELECT count(*) FROM work_items").fetchone()[0],
                audits=migration_capacity.audit_count(target.db))


def _validate_restore(catalog, root):
    from .run import Run

    class Restore(Run):
        def start_workers(self, bundle, summary, pending, stopped, recovered):
            # Exercise normal search recovery right up to the dispatch boundary.
            # No proposal, worker, gradient or save belongs to the dry run.
            self.result = reconcile(self.archive, bundle)

    # Keep optional follow disabled. Mandatory repairs still run through
    # normal restore, including the work staged during preview.
    run = Restore(catalog, root, "cpu", maintenance="off")
    try:
        return run.result
    finally:
        run.archive.close()


def _verify(catalog, root, expected):
    probe = subprocess.run([sys.executable, "-m", __name__, str(catalog), str(root)],
                           capture_output=True, text=True)
    if probe.returncode:
        raise ValueError(f"fresh-process restore failed: {probe.stderr.strip()}")
    actual = json.loads(probe.stdout)
    if actual != expected:
        raise ValueError("fresh-process restore disagrees with preview")
    return actual


def _retained(source, stage, progress):
    total = sum((source.root / name).stat().st_size for name in source.assets)
    progress.check("rollback_copy", total, indivisible=1 << 20)
    progress.begin("rollback_copy", total_bytes=total)
    copied, pins = 0, {}
    epoch = stage / "history" / f'epoch-{source.receipt["epoch"]}'
    for relative, expected in source.assets.items():
        dest = epoch / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        with (source.root / relative).open("rb") as src, dest.open("xb") as out:
            while chunk := src.read(1 << 20):
                progress.check("rollback_copy", len(chunk))
                out.write(chunk)
                copied += len(chunk)
                progress.update(copied, total, unit="bytes")
            out.flush()
            os.fsync(out.fileno())
        stamp = matching._stamp(dest)
        if state.RecoveryPoints.digest(dest) != expected or stamp != matching._stamp(dest):
            raise ValueError("source changed while retaining rollback evidence")
        pins[str(dest.relative_to(stage))] = stamp
    # Sync all newly introduced ancestor links from the leaves up.
    migration_stage.sync_tree(stage/"history")
    fsync_directory(stage)
    progress.update(copied, total, unit="bytes", final=True)
    return pins


def _installation_mailbox(root, catalog, report):
    # A quarantined rewrite enrolls its own repair even with maintenance
    # disabled. Only that exact system request can accompany a private copy.
    from .review import REPAIRS

    path = root/"requests.sqlite"
    if path.is_symlink() or path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("indirect installation request inbox")
    if not path.exists():
        return
    with closing(archive_reader.immutable_image(path)) as db:
        jobs = db.execute("""SELECT id,catalog,snapshot,operation,scope,requested,workers,budget
                             FROM requests LIMIT 2""").fetchall()
        repair = (REPAIRS, str(catalog.resolve()), report["target"]["snapshot"], "both", "follow",
                  "running", 1, 64 << 20)
        if (jobs and (not report["expected"]["original_repairs"] or jobs != [repair])
                or db.execute("SELECT 1 FROM request_scope LIMIT 1").fetchone()):
            raise ValueError("private installation request inbox changed")


def _compatible(path, catalog, report, progress):
    marker = path / "migration.json"
    if (path.is_symlink() or marker.is_symlink() or not marker.is_file()
            or marker.read_bytes() != encode(report)):
        raise ValueError("incompatible migration destination")
    from .recovery_inventory import rollback
    for retained, expected in rollback(path, report).items():
        if (not retained.is_relative_to(path) or retained.resolve() != retained or not retained.is_file()
                or retained.stat().st_nlink != 1 or state.RecoveryPoints.digest(retained) != expected):
            raise ValueError("damaged retained migration evidence")
    # A retry can find a private installation left before the fresh restore
    # or a published one left after rename. Neither copy has the stage's
    # file digests. Bind its own work image and cold groups to the approval.
    with migration_source.read(path, progress) as saved:
        if saved.receipt["generation"] != 1:
            raise ValueError("migration destination has advanced")
        migration_stage.install_seal(path, report)
        _installation_mailbox(path, catalog, report)
        if (saved.configuration != report["installation"]["configuration"]
                or hashlib.sha256(encode(saved.summary)).hexdigest() != report["installation"]["summary"]):
            raise ValueError("changed migration destination summary")
        observed = reconcile(saved, saved.bundle)
        if (saved.evidence is None or saved.evidence.report != report["storage"]["inventory"]
                or observed != report["expected"]
                or saved.receipt["snapshot"] != report["target"]["snapshot"]
                or saved.receipt["epoch"] != report["target"]["epoch"]
                or saved.summary.get("archive_transfer") != report["target"]["archive_transfer"]):
            raise ValueError("changed migration destination")
        if saved.evidence is not None:
            saved.evidence.verify()
        return observed


def _protected_install(root):
    """Pin durable dependencies across the child that reopens working SQLite.

    The child may create caches and the original-repair inbox. Authenticate the
    inbox separately under its lock. Directory stamps on files alone cannot
    detect a newly planted member, so enumerate the protected trees twice.
    """
    from stat import S_ISREG

    def files(path):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("changed migration dependency")
        info = path.stat()
        if path.is_dir():
            for child in path.iterdir():
                yield from files(child)
        elif S_ISREG(info.st_mode) and info.st_nlink == 1:
            yield str(path.relative_to(root)), matching._stamp(path)
        else:
            raise ValueError("indirect migration dependency")

    return dict(item for name in ("history", "recovery", "prompts", "publisher.lock", "recovery-generation",
                                  "migration.json", "installation.json")
                if os.path.lexists(root/name) for item in files(root/name))


def install(source, catalog, staged, destination, report, progress, *, stage_stamps):
    # Keep recovery commits unreachable at NEW until the independent process
    # has validated the complete publication. The rename is the activation.
    partial = destination.with_name("." + destination.name + ".migrating")
    with locked_directory(destination.parent) as directory:
        if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
            before = _protected_install(destination)
            actual = _compatible(destination, catalog, report, progress)
            with archive_reader.stopped(destination), locked_directory(destination):
                if report["stage"]["catalogs"] != migration_stage.pins(source, catalog, progress):
                    raise ValueError("changed catalog during completed retry")
                migration_source.unchanged(source)
                migration_stage.recheck(report, stage_stamps)
                _installation_mailbox(destination, catalog, report)
                if before != _protected_install(destination):
                    raise ValueError("changed migration destination during retry")
                os.fsync(directory)
            return actual
        if partial.exists() or partial.is_symlink():
            pins = _protected_install(partial)
            _compatible(partial, catalog, report, progress)
        elif staged is None:
            return None
        else:
            pins = _retained(source, staged, progress)
            migration_stage.install_seal(staged, report, create=True)
            progress.check("install_receipt", 2*len(encode(report)))
            write_marker(staged / "migration.json", report)
            migration_stage.sync_tree(staged)
            staged.rename(partial)
            fsync_directory(staged.parent)
            os.fsync(directory)
        points = state.RecoveryPoints(partial)
        head = points._marker(points._records(strict=True)[0])
        size = checkpoint_pages.image_size(points.work_path(head), header=head.get("ranges"))
        progress.guard.protect(work=size, temp=size, python_temp=size)
        progress.guard.check("fresh_restore", dict(work=2*size, temp=size, python_temp=size))
        progress.begin("fresh_restore")
        migration_stage.install_seal(partial, report)
        _installation_mailbox(partial, catalog, report)
        protected = _protected_install(partial)
        if any(protected.get(name) != stamp for name, stamp in pins.items()):
            raise ValueError("changed retained migration evidence")
        verified = _verify(catalog, partial, report["expected"])
        # A restoring child needs the exclusive publisher lock. Reacquire
        # both locks afterwards and keep them through the atomic rename.
        with archive_reader.stopped(partial) as lock, locked_directory(partial):
            if report["stage"]["catalogs"] != migration_stage.pins(source, catalog, progress):
                raise ValueError("changed catalog before publication")
            migration_source.unchanged(source)
            migration_stage.install_seal(partial, report)
            _installation_mailbox(partial, catalog, report)
            if state.RecoveryPoints(partial).next_generation() != 2:
                raise ValueError("private installation advanced")
            migration_stage.recheck(report, stage_stamps)
            if protected != _protected_install(partial):
                raise ValueError("changed migration dependency during restore")
            archive_reader.check_stopped(partial, lock=lock)
            partial.rename(destination)
            os.fsync(directory)
        return verified


if __name__ == "__main__":
    print(json.dumps(_validate_restore(*sys.argv[1:])))
