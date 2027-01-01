"""Authority and work bounds for reads, staged rotation and deferred cleanup."""

from contextlib import closing
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from unittest.mock import Mock

import pytest

from fixtures.drivers import reclaimed_bytes

from oeis_learn import checkpoint_cleanup, checkpoint_pages as pages, repack, review, state
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"


def _study(catalog, tmp_path, saves=1):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "study"
    with CurrentArchive(root, path) as run:
        for i in range(saves):
            run.publish({"index": i}, {}, lambda: 0)
        return root, path, run.points


def test_repack_opens_and_budgets_each_review_cut_once(catalog, tmp_path, monkeypatch):
    root, path, points = _study(catalog, tmp_path, 4)
    history = points.history()
    scopes = {}
    for generation in (1, 2):
        with points.publication(generation) as (record, owner):
            config = record["inputs"]["configuration"]
            through = review.watermark(owner.db)
            for operation in review.OPERATIONS:
                identity = review.review_identity(config, owner.epoch, operation)
                scopes[generation, operation] = dict(generation=generation, through=through,
                    digest=review._scope_digest(record, identity, through))
    with closing(review.controls(path)) as inbox:
        for i in range(27):
            operation = review.OPERATIONS[i % 3]
            generation = 2 if i in (8, 26) else 1
            review.request(inbox, str(i), root, config["snapshot"], operation, "once", 1, 100,
                           inputs=scopes[generation, operation])
    materialize = Mock(wraps=pages.materialize)
    budget = Mock(wraps=repack._budget)
    monkeypatch.setattr(pages, "materialize", materialize)
    monkeypatch.setattr(repack, "_budget", budget)
    with pages.pin(points.root):
        assert repack._pinned(points, history, Mock()) == {1, 2}
    assert materialize.call_count == budget.call_count == 2
    with closing(review.controls(path)) as inbox:
        inbox.execute("UPDATE request_scope SET digest='invalid' WHERE id='26'")
    with pages.pin(points.root), pytest.raises(ValueError, match="review scope"):
        repack._pinned(points, history, Mock())


def test_cold_metadata_opens_no_external_payload_or_transition_scan(stopped_publication, tmp_path):
    from oeis_learn import migration

    old = stopped_publication
    path, stage = tmp_path / "state", tmp_path / "approved"
    args = old.state, old.catalog, path
    report = migration.migrate(*args, stage=stage, rows=1, shard_groups=1)
    migration.migrate(*args, report["digest"], stage=stage)
    with CurrentArchive(old.catalog, path) as live:
        review.checkpoint(live)
        assert len(live.points.evidence.groups.files) > 1
    # New process, no authenticated files or writer receipts in memory.
    code = """
import sys
from oeis_learn import cli, evidence_snapshots
def guard(event, args):
    if event == 'open' and str(args[0]).endswith('.parquet'):
        raise AssertionError(args[0])
def unexpected(*args, **kwargs):
    raise AssertionError('cold logical verification for certified metadata')
sys.addaudithook(guard)
evidence_snapshots.verify_baseline = unexpected
for command in [['status'], ['status', '--entry', 'A000001'],
                ['list', 'programs', '--limit', '1'], ['list', 'sequences', '--entry', 'A999999']]:
    assert cli.main([*command, '--state', sys.argv[1]]) == 0
"""
    subprocess.run([sys.executable, "-c", code, str(path)], check=True, capture_output=True)
    # The damaged shard remains a hard failure for a cold recovery or cleanup.
    points = state.RecoveryPoints(path)
    marker = points._records()[0]
    row = points._marker(marker)
    for mutation in ("DROP TABLE audit_rank_guard",
                     "INSERT INTO proposal_templates VALUES('older','changed',1)"):
        altered = tmp_path / "altered"
        shutil.copyfile(points.work_path(row), altered)
        with closing(sqlite3.connect(altered)) as db, db:
            db.execute(mutation)
        changed = dict(row, work=points.digest(altered))
        altered.rename(points.work_path(changed))
        raw = json.dumps(changed, sort_keys=True).encode()
        replacement = marker.with_name(f'0000000000000002-{hashlib.sha256(raw).hexdigest()}.commit')
        prior = marker.rename(tmp_path / "held")
        replacement.write_bytes(raw)
        assert state.saved_status(path)["save_generation"] == 1
        replacement.unlink()
        prior.rename(marker)
    prompt = points.prompt_paths(row)[1]
    raw = prompt.read_bytes()
    prompt.write_bytes(b"!" * len(raw))
    with pytest.raises(state.NoValidRecoveryPoint):
        state.saved_status(path)
    prompt.write_bytes(raw)
    shard = points.evidence_paths(row)[0]
    shard.write_bytes(b"!" * shard.stat().st_size)
    assert points.record()[0]["generation"] == 1
    assert points.cleanup_report(apply=True)["status"] == "deferred"
    # Old marker, even with a recomputed outer digest, must take the full path.
    del row["verified_metadata"]
    raw = json.dumps(row, sort_keys=True).encode()
    marker.unlink()
    marker.with_name(f'0000000000000002-{hashlib.sha256(raw).hexdigest()}.commit').write_bytes(raw)
    assert state.saved_status(path)["save_generation"] == 1


@pytest.mark.parametrize("failure", [errno.ENOTSUP, errno.ENOSYS, errno.EPERM])
def test_unavailable_file_attributes_defer_retirement_but_keep_rotations(catalog, tmp_path, monkeypatch, failure):
    root, path, points = _study(catalog, tmp_path, 2)

    def unsupported(*args, **kwargs):
        raise OSError(failure, "no user attributes")

    # Attribute support disappears before the first pack, even on a system
    # where previous files still expose their existing ownership receipts.
    read = os.getxattr
    def read_existing(name, *args, **kwargs):
        if isinstance(name, Path) and "pages" in name.parts:
            unsupported()
        return read(name, *args, **kwargs)

    monkeypatch.setattr(os, "setxattr", unsupported)
    monkeypatch.setattr(os, "getxattr", read_existing)
    with CurrentArchive(root, path) as run:
        for i in range(3, 6):
            run.publish({"index": i}, {}, lambda: 0)
    assert not list((points.root / "pages").glob(".archive-*"))
    monkeypatch.setattr(os, "getxattr", unsupported)
    with CurrentArchive(root, path) as run:
        assert run.generation == 5
        for i in range(1, 6):
            assert run.points.record(i)[0]["generation"] == i
        assert run.points.cleanup_report(apply=True)["removed_files"] == 0


def _owned(path, data=b"orphan"):
    path.write_bytes(data)
    pages.claim(path, path, hashlib.sha256(data).hexdigest())
    return path


@pytest.mark.parametrize("interruption", [".pack", ".idx", ".json", "done"])
def test_only_owned_interrupted_recovery_files_are_reclaimed(catalog, tmp_path, monkeypatch, interruption):
    _, _, points = _study(catalog, tmp_path, 4)
    history = points.history()
    assets = {p for _, row in history for p in points.work_paths(row)}
    folder = points.root / "pages"
    data = b"spare" * 100000
    key = hashlib.sha256(data).hexdigest()
    work = _owned(points.root / key, data)
    install = os.replace
    def interrupt(src, dest):
        install(src, dest)
        if dest.suffix == interruption:
            raise InterruptedError("partial pack")
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupt)
        if interruption == "done":
            pages.archive(work, retire=False)
        else:
            with pytest.raises(InterruptedError):
                pages.archive(work, retire=False)
    for slot in (0, 1):
        _owned(points.root / f"{key}.{slot}.parquet", data)
    # The retired pilot's file names grant no authority in an installed cut.
    retired = _owned(points.root / f"{'b'*64}.0.sqlite", data)
    unknown = points.root / f"{'c'*64}.0.parquet"
    unknown.write_bytes(b"operator")
    foreign = folder / (".archive-" + "f"*64)
    foreign.mkdir()
    (foreign / "archive.pack").write_bytes(b"unowned")
    expected = sum(p.stat().st_blocks * 512 for p in points.root.rglob("*")
                   if p.is_file() and (p.name.startswith(key) or p.parent.name == ".archive-" + key))
    inspected = points.cleanup_report()
    assert inspected["expected_allocated_bytes"] == expected and inspected["removed_files"] == 0
    result = points.cleanup_report(apply=True)
    assert result["status"] == "complete" and result["removed_allocated_bytes"] == expected
    assert not [p for p in points.root.rglob("*") if key in p.name]
    assert all(p.is_file() for p in assets) and points.history() == history
    assert reclaimed_bytes(points) == 0
    assert retired.read_bytes() == data
    assert unknown.read_bytes() == b"operator" and (foreign / "archive.pack").read_bytes() == b"unowned"


def test_cleanup_limits_dependency_probes_and_detects_mid_batch_damage(catalog, tmp_path, monkeypatch):
    _, _, points = _study(catalog, tmp_path, 3)
    newest = points.work_path(points.head)
    original = newest.read_bytes()
    total = 23
    paths = {_owned(points.root / f"{n:064x}.0.parquet") for n in range(total)}
    remove = pages.remove_owned

    def change(path, stamp):
        remove(path, stamp)
        newest.write_bytes(b"!" * len(original))

    with monkeypatch.context() as patch:
        patch.setattr(pages, "remove_owned", change)
        report = points.cleanup_report(apply=True)
    assert report["status"] == "deferred" and report["removed_files"] == 1
    assert sum(p.exists() for p in paths) == total - 1
    newest.write_bytes(original)
    monkeypatch.setattr(checkpoint_cleanup, "ORPHAN_BATCH", 4)
    remaining = total - 1
    while remaining:
        report = points.cleanup_report(apply=True)
        assert report["removed_files"] == min(4, remaining)
        remaining -= report["removed_files"]
        assert report["remaining_files"] == remaining
        assert report["status"] == ("deferred" if remaining else "complete")
    assert reclaimed_bytes(points) == 0


def test_cleanup_dependency_probes_are_independent_of_backlog(catalog, tmp_path, monkeypatch):
    from oeis_learn import recovery_inventory

    _, _, points = _study(catalog, tmp_path)
    # Add real files to the pinned set without importing a new corpus.
    pinned = {_owned(points.root / f"{n:064x}.0.parquet") for n in range(256)}
    walk = recovery_inventory.walk
    def inventory(*args, **kwargs):
        cut = walk(*args, **kwargs)
        cut.paths.update(pinned)
        return cut

    lstat = Path.lstat
    probes = 0
    def count(path):
        nonlocal probes
        probes += int(path in pinned)
        return lstat(path)

    monkeypatch.setattr(recovery_inventory, "walk", inventory)
    monkeypatch.setattr(Path, "lstat", count)
    monkeypatch.setattr(checkpoint_cleanup, "ORPHAN_BATCH", 4)
    counts = []
    for added in (8, 64):
        for n in range(added):
            _owned(points.root / f"{added*100+n:064x}.1.parquet")
        probes = 0
        result = points.cleanup_report(apply=True)
        assert result["removed_files"] == 4 and result["status"] == "deferred"
        counts.append(probes)
    assert counts[0] == counts[1] <= 10 * len(pinned)
    assert all(path.exists() for path in pinned)


def test_stage_and_apply_copy_without_image_sized_wal(stopped_publication, tmp_path, monkeypatch):
    from oeis_learn import migration, migration_finish, migration_stage

    old = stopped_publication
    args = old.state, old.catalog, tmp_path / "installed"
    stage = tmp_path / "approved"
    phases = []
    finish, restore, publish = migration_finish.finish, migration_stage.restore, migration._publish_pair

    def check(target, phase):
        root = target.root
        wal = root / "current.sqlite-wal"
        assert target.db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        size = (root / "current.sqlite").stat().st_size
        phases.append((phase, size, wal.stat().st_size if wal.exists() else 0))

    def finished(source, target, *args, **kwargs):
        result = finish(source, target, *args, **kwargs)
        check(target, "final_copy")
        return result

    def applied(stage, target, *args, **kwargs):
        result = restore(stage, target, *args, **kwargs)
        check(target, "restore_copy")
        return result

    def published(source, target, *args, **kwargs):
        result = publish(source, target, *args, **kwargs)
        check(target, "publish")
        return result

    monkeypatch.setattr(migration_finish, "finish", finished)
    monkeypatch.setattr(migration_stage, "restore", applied)
    monkeypatch.setattr(migration, "_publish_pair", published)
    preview = migration.migrate(*args, stage=stage)
    result = migration.migrate(*args, preview["digest"], stage=stage)
    assert result["reconciled"] == preview["expected"]
    assert [name for name, _, _ in phases] == ["final_copy", "restore_copy", "publish"]
    assert all(wal * 2 < image for _, image, wal in phases), phases
    assert phases[1][2] == 0
    assert phases[-1][2] + 32768 <= 98_304


def test_cleanup_rechecks_transaction_before_removing_its_children(catalog, tmp_path, monkeypatch):
    _, _, points = _study(catalog, tmp_path)
    key = "5" * 64
    txn = points.root / "pages" / (".archive-" + key)
    txn.mkdir(parents=True)
    data = b"private"
    child = txn / "archive.pack"
    child.write_bytes(data)
    assert pages.claim(child, txn.parent / (key + ".pack"), hashlib.sha256(data).hexdigest())
    assert pages.claim(txn, txn, "3" * 64)
    orphan = _owned(points.root / (key + ".1.parquet"))
    remove = pages.remove_owned

    def change(path, stamp):
        remove(path, stamp)
        os.removexattr(txn, pages.OWNER)

    monkeypatch.setattr(pages, "remove_owned", change)
    result = points.cleanup_report(apply=True)
    assert result["status"] == "deferred" and result["removed_files"] == 1
    assert not orphan.exists() and child.read_bytes() == data


def test_periodic_capture_allows_later_work_without_publishing_it(catalog, tmp_path, monkeypatch):
    from threading import Event, get_ident
    import torch
    from oeis_learn.run import Run

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path/"overlap"
    entered, release = Event(), Event()
    owner = get_ident()
    original = state.CheckpointVerifier._verify_new
    probe = state.CheckpointVerifier._check_training

    def blocked(points, row):
        if row["generation"] == 2:
            assert get_ident() != owner
            assert not any(hasattr(points, field) for field in ("writer", "_commit", "save", "settle"))
            entered.set()
            assert release.wait(30)
        return original(points, row)

    def training(*args, **kwargs):
        assert get_ident() == owner
        return probe(*args, **kwargs)

    with closing(Run(root, path, "cpu", seed=3)) as run:
        run.save()
        monkeypatch.setattr(state.CheckpointVerifier, "_verify_new", blocked)
        monkeypatch.setattr(state.CheckpointVerifier, "_check_training", training)
        run.last_save -= 3601
        try:
            assert run.maybe_save() and entered.wait(15)
            assert run.progress()["save_generation"] == state.saved_status(path)["save_generation"] == 1
            assert run.archive.admission_generation == run.progress()["pending_generation"] == 2
            assert not run.maybe_save()
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as outsider:
                with pytest.raises(RuntimeError, match="owner"):
                    outsider.submit(run.archive.points.settle, wait=True).result(5)
            assert run.archive.points.pending is not None
            run.archive.db.execute("INSERT INTO evaluation_counts VALUES('later',1)")
            torch.rand(2)
            advanced = torch.get_rng_state()
        finally:
            release.set()
        run.settle_checkpoint()
        assert torch.equal(advanced, torch.get_rng_state())
        assert run.archive.generation == 2
        with run.archive.points.publication(2) as (_, image):
            assert image.db.execute("SELECT n FROM evaluation_counts WHERE key='later'").fetchone() is None
        assert run.archive.db.execute("SELECT n FROM evaluation_counts WHERE key='later'").fetchone() == (1,)
        run.finish()
    with closing(Run(root, path, "cpu")) as run:
        assert run.archive.generation == 3
        assert run.archive.db.execute("SELECT n FROM evaluation_counts WHERE key='later'").fetchone() == (1,)


@pytest.mark.parametrize("loss", ["disk", "worker", "marker", "learner", "work", "journal", "generation"])
def test_pending_failure_is_terminal_and_keeps_two_pairs(catalog, tmp_path, monkeypatch, loss):
    from oeis_learn.run import Run

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path/"abort"
    original = state.CheckpointVerifier._verify_new

    def fail(points, row):
        if loss == "disk":
            raise OSError(errno.ENOSPC, "disk full")
        if loss == "worker":
            raise RuntimeError("lost verifier")
        if loss == "learner":
            os.utime(points.learner_path(row), ns=(0, 0))
        return original(points, row)

    with closing(Run(root, path, "cpu")) as run:
        run.save()
        run.save()
        prior = run.archive.points._records()
        monkeypatch.setattr(state.CheckpointVerifier, "_verify_new", fail)
        run.last_save -= 3601
        assert run.maybe_save()
        pending = run.archive.points.pending
        if loss == "generation":
            pending.future.result(timeout=30)
            run.archive.points._remember(pending.generation)
        if loss in ("work", "journal", "marker"):
            pending.future.result(timeout=30)
            target = run.archive.points.work_path(pending.record)
            if loss == "marker":
                pending.marker.write_bytes(b"{}")
            elif loss == "work":
                os.utime(target, ns=(0, 0))
            else:
                target.with_name(target.name+"-journal").write_bytes(b"bad")
        with pytest.raises((RuntimeError, ValueError, OSError)):
            run.settle_checkpoint()
        with pytest.raises(RuntimeError, match="checkpoint"):
            run.batch()
        with pytest.raises(RuntimeError, match="checkpoint"):
            run.finish()
        assert run.archive.points._records() == prior
    points = state.RecoveryPoints(path)
    assert [points.record(k)[0]["generation"] for k in (1, 2)] == [1, 2]


def test_wrong_thread_close_keeps_pending_writer(catalog, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from oeis_learn.run import Run

    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    root = tmp_path / "owner"
    with closing(Run(source, root, "cpu")) as run, ThreadPoolExecutor(1) as other:
        run.save()
        run.save(periodic=True)
        run.archive.points.pending.future.result(timeout=30)
        for close in (run.close, run.archive.close):
            with pytest.raises(RuntimeError, match="owner"):
                other.submit(close).result(5)
            with pytest.raises(BlockingIOError):
                CurrentArchive(source, root)
        run.settle_checkpoint()
        assert run.archive.generation == 2
    run.close()
    with CurrentArchive(source, root) as live:
        assert live.generation == 2


def test_abnormal_close_cancels_verified_capture(catalog, tmp_path):
    from oeis_learn.run import Run

    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    root = tmp_path / "cancel"
    with pytest.raises(KeyboardInterrupt):
        with Run(source, root, "cpu") as run:
            run.save()
            run.save(periodic=True)
            points = run.archive.points
            pending = points.pending
            pending.future.result(timeout=30)
            raise KeyboardInterrupt()
    assert points.pending is None and points._failed and not pending.marker.exists()
    assert points._watermark() == 1
    with CurrentArchive(source, root) as live:
        assert live.generation == 1


def test_lock_replacement_revokes_publication(catalog, tmp_path):
    from oeis_learn.run import Run
    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    root = tmp_path / "replace"
    with closing(Run(source, root, "cpu")) as run:
        run.save()
        run.save(periodic=True)
        path = root / "publisher.lock"
        path.unlink()
        path.touch()
        with pytest.raises(BlockingIOError):
            CurrentArchive(source, root)
        with pytest.raises((ValueError, OSError), match="writer"):
            run.settle_checkpoint()
    with CurrentArchive(source, root) as live:
        assert live.generation == 1


@pytest.mark.parametrize("fault", ["competing", "watermark", "private", "fallback"])
def test_synchronous_marker_rechecks_capture(catalog, tmp_path, fault):
    from oeis_learn.run import Run

    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    root = tmp_path / "conflict"
    with closing(Run(source, root, "cpu")) as run:
        run.save()
        points = run.archive.points
        old, = points._records()

        def change(where):
            if where != "before_marker":
                return
            if fault == "competing":
                (points.root / ("0000000000000002-" + "0"*64 + ".commit")).touch()
            elif fault == "watermark":
                points._remember(2)
            else:
                path = old if fault == "fallback" else next(points.root.glob("*/commit"))
                new = tmp_path/"copy"
                new.write_bytes(path.read_bytes())
                new.replace(path)

        points.checkpoint_fault = change
        with pytest.raises(ValueError, match="changed"):
            run.save()
        assert len(points._records(refresh=True)) == 1 + (fault == "competing")


def test_stage_reclamation_requires_same_child_and_directory(tmp_path):
    from oeis_learn import checkpoint_staging as stage

    with stage.directory(tmp_path) as directory:
        with stage.create(directory/"learner") as out:
            out.write(b"owned")
        with stage.create(directory/"part") as out:
            out.write(b"old")
        other = tmp_path/"new"
        other.write_bytes(b"old")
        other.replace(directory/"part")
        (directory/"notes").write_bytes(b"operator")
        (directory/"indirect").symlink_to(directory/"notes")
    assert {p.name for p in directory.iterdir()} == {"notes", "part", "indirect"}
    stage.sweep(tmp_path)
    assert (directory/"part").read_bytes() == b"old"


def test_dead_private_pack_stage_reclaimed_on_writer_open(catalog, tmp_path):
    import subprocess
    import sys
    root, path, points = _study(catalog, tmp_path)
    folder = points.root/"pages"
    folder.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-c", """
import os, sys
from pathlib import Path
from oeis_learn import checkpoint_staging as stage
with stage.directory(Path(sys.argv[1])) as temp:
    with stage.create(temp/"archive.pack") as pack:
        pack.write(b'pending')
        pack.flush()
    os._exit(0)
""", str(folder)], check=True)
    assert list(folder.glob(".checkpoint-*"))
    with CurrentArchive(root, path):
        assert not list(folder.glob(".checkpoint-*"))


@pytest.mark.parametrize("periodic", [False, True])
@pytest.mark.parametrize("fault", ["rewrite", "replace"])
def test_authenticated_fallback_cannot_change_after_read(catalog, tmp_path, monkeypatch, periodic, fault):
    from oeis_learn.run import Run

    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    root = tmp_path/"changed"
    with closing(Run(source, root, "cpu")) as run:
        run.save()
        points = run.archive.points
        old, = points._records()
        marker = type(points)._marker
        reads = []
        def change(self, path):
            row = marker(self, path)
            if path == old:
                reads.append(1)
                if len(reads) == 2:
                    if fault == "rewrite":
                        path.write_bytes(b"0"*path.stat().st_size)
                    else:
                        copy = tmp_path/"swap"
                        copy.write_bytes(path.read_bytes())
                        copy.replace(path)
            return row
        monkeypatch.setattr(state.CheckpointVerifier, "_marker", change)
        with pytest.raises(ValueError, match="changed"):
            run.save(periodic=periodic)
            run.settle_checkpoint()
        assert len(reads) >= 2 and points._records(refresh=True) == [old]


def test_sweep_failure_cancels_capture_and_releases_both_locks(catalog, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from oeis_learn.pending_checkpoint import Capture
    from oeis_learn.run import Run

    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path/"sweep-error"
    entered, release = Event(), Event()
    verify = Capture.verify

    def wait(capture):
        assert not hasattr(capture, "writer") and not hasattr(capture, "assets")
        assert capture.seals.timing is None
        entered.set()
        assert release.wait(30)
        return verify(capture)

    monkeypatch.setattr(Capture, "verify", wait)
    with closing(Run(source, path, "cpu")) as run, ThreadPoolExecutor(1) as other:
        run.save()
        run.save(periodic=True)
        pending = run.archive.points.pending
        try:
            assert entered.wait(30)
            with pytest.raises(RuntimeError, match="owner"):
                other.submit(run.close).result(10)
            with pytest.raises(BlockingIOError):
                CurrentArchive(source, path)
        finally:
            release.set()
        monkeypatch.setattr(run.archive.attempt_samples, "sweep", Mock(side_effect=OSError("sweep failed")))
        with pytest.raises(OSError, match="sweep failed"):
            run.close()
        assert pending.future.done() and not pending.marker.exists()
    with CurrentArchive(source, path) as replacement:
        assert replacement.generation == 1


def test_digest_reuse_rechecks_replaced_inode_and_changed_content(tmp_path):
    from oeis_learn.checkpoint_files import digest, verified_files
    from oeis_learn.timing import CoordinatorTiming

    timer = CoordinatorTiming(True)
    learner = tmp_path / "learner"
    learner.write_bytes(b"captured learner")
    receipts = {}
    for _ in range(2):
        with verified_files(timing=timer, previous=receipts):
            assert digest(learner) == hashlib.sha256(b"captured learner").hexdigest()
    assert timer.counters["verified_files"] == 1
    assert timer.counters["reused_verified_file_bytes"] == learner.stat().st_size
    replacement = tmp_path / "replacement"
    replacement.write_bytes(learner.read_bytes())
    replacement.replace(learner)
    with verified_files(timing=timer, previous=receipts):
        assert digest(learner) == hashlib.sha256(b"captured learner").hexdigest()
    assert timer.counters["verified_files"] == 2
    learner.write_bytes(b"modified learner")
    with verified_files(timing=timer, previous=receipts):
        assert digest(learner) == hashlib.sha256(b"modified learner").hexdigest()
    assert timer.counters["verified_files"] == 3
