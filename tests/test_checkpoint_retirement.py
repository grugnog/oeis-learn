"""Retiring owned work and interrupted private scratch under reader pins."""

import hashlib
import os
from contextlib import closing

import pytest

from fixtures.drivers import reclaimed_bytes
from fixtures.recovery_ranges import archived_ranges, checkpoint_study
from oeis_learn import checkpoint_rotation, state, checkpoint_pages as pages
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"


def test_cleanup_dry_run_late_retry_and_owned_only(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages, state
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source = tmp_path / "orphaned"
    with CurrentArchive(root, source) as live:
        points = live.points
        live.publish({"first": True}, {}, lambda: 0)
        first = points.work_path(points.head)
        with points.publication(1):
            for i in (2, 3, 4):
                live.publish({"generation": i}, {}, lambda: 0)
            assert first.is_file()
            assert "pin" in points.cleanup_report(apply=True)["reasons"][0]
        live.publish({"generation": 5}, {}, lambda: 0)
        with monkeypatch.context() as patch:
            def stop(*args):
                raise InterruptedError("before marker")
            patch.setattr(points, "_verify_new", stop)
            with pytest.raises(InterruptedError):
                live.publish({"interrupted": True}, {}, lambda: 0)
    directory = source.rename(tmp_path / "moved")
    points = state.RecoveryPoints(directory)
    foreign = points.root / hashlib.sha256(b"unowned").hexdigest()
    foreign.write_bytes(b"unowned")
    stage = points.root / "pages" / "interrupted" / "archive.pack"
    stage.parent.mkdir(parents=True)
    stage.write_bytes(b"unrecognized staged work")
    inspected = points.cleanup_report()
    assert inspected["status"] == "inspection" and not inspected["removed_files"]
    assert inspected["expected_allocated_bytes"] > 0 and inspected["unowned_allocated_bytes"] > 0
    assert inspected["inventory_complete"] and inspected["live_allocated_bytes"] > 0
    assert inspected["staged_allocated_bytes"] == stage.stat().st_blocks*512
    assert inspected["execution_cache"]["overage_bytes"] == 0
    assert inspected["cache_allocated_bytes"] and not inspected["cache_recomputations"]
    assert points.work_path(points.history()[0][1]).is_file()
    with monkeypatch.context() as patch:
        original = checkpoint_pages.remove_owned
        def swap(path, stamp):
            if path.name == first.name:
                path.rename(tmp_path / "quarantine")
                path.write_bytes(b"unrelated")
            original(path, stamp)
        patch.setattr(checkpoint_pages, "remove_owned", swap)
        assert points.cleanup_report(apply=True)["status"] == "deferred"
    replaced = points.root / first.name
    assert replaced.read_bytes() == b"unrelated"
    (tmp_path / "quarantine").replace(replaced)
    result = points.cleanup_report(apply=True)
    assert result["status"] == "complete" and result["removed_files"] >= 3
    assert result["removed_allocated_bytes"] == inspected["expected_allocated_bytes"]
    assert result["net_reclaimed_allocated_bytes"] == (
        result["removed_allocated_bytes"] - result["created_allocated_bytes"])
    assert reclaimed_bytes(points) == 0 and foreign.read_bytes() == b"unowned"
    assert stage.read_bytes() == b"unrecognized staged work"
    assert points.record(1)[0]["generation"] == 1


def test_cleanup_counts_interrupted_unlink_and_resumes(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    with CurrentArchive(root, tmp_path / "partial") as live:
        points = live.points
        live.publish({}, {}, lambda: 0)
        with points.publication(1):
            for n in range(2, 5):
                live.publish({"n": n}, {}, lambda: 0)
    unlink = checkpoint_pages.remove_owned

    def after_unlink(*args):
        unlink(*args)
        raise OSError("injected interruption")

    with monkeypatch.context() as patch:
        patch.setattr(checkpoint_pages, "remove_owned", after_unlink)
        result = points.cleanup_report(apply=True)
    assert result["status"] == "deferred" and result["removed_files"] == 1
    assert 0 < result["removed_allocated_bytes"] < result["expected_allocated_bytes"]
    retry = points.cleanup_report(apply=True)
    assert retry["status"] == "complete"
    assert retry["removed_allocated_bytes"] == result["remaining_allocated_bytes"]
    assert reclaimed_bytes(points) == 0


def test_restore_temp_sweep_needs_owned_inode_and_publisher_lock(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "restore-scratch"
    with CurrentArchive(root, directory) as live:
        live.publish({}, {}, lambda: 0)
        owned, foreign, replaced = (directory / f".restoring-{n:016x}" for n in range(3))
        for path in (owned, foreign, replaced):
            path.write_bytes(b"partial")
        stat = owned.stat()
        for path in (owned, replaced):
            path.with_suffix(".owner").write_text(f"restore/v1 {stat.st_dev} {stat.st_ino}\n")
        installed = directory / ".restoring-1111111111111111.owner"
        current = (directory / "current.sqlite").stat()
        installed.write_text(f"restore/v1 {current.st_dev} {current.st_ino}\n")
        with pytest.raises(BlockingIOError):
            CurrentArchive(root, directory)
        assert owned.exists()
    with CurrentArchive(root, directory) as live:
        assert live.generation == 1
        assert not installed.exists() and (directory / "current.sqlite").is_file()
        assert not owned.exists() and not owned.with_suffix(".owner").exists()
        assert foreign.read_bytes() == replaced.read_bytes() == b"partial"


def test_scratch_is_guarded_and_sigkill_residue_is_swept(catalog, tmp_path, monkeypatch):
    import subprocess
    import sys
    import tempfile
    from oeis_learn import checkpoint_pages
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source = tmp_path / "archive"
    with CurrentArchive(root, source) as session:
        session.publish({}, {}, lambda: 0)
        points = session.points
    archived_ranges(points)
    scratch = source / ".scratch"
    scratch.mkdir(mode=0o700)
    foreign = scratch / "oeis-work-unrelated"
    foreign.mkdir()
    (foreign / "foreign").write_bytes(b"unrelated")
    monkeypatch.setenv("TMPDIR", str(scratch))
    monkeypatch.setenv("SQLITE_TMPDIR", str(scratch))
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    code = """
import os, sys
from oeis_learn import checkpoint_pages
from oeis_learn.state import RecoveryPoints
p = RecoveryPoints(sys.argv[1])
row = p.history()[-1][1]
with checkpoint_pages.readable(p.work_path(row), header=row["ranges"]) as image:
    assert image.parent.parent == p.root.parent / ".scratch"
    os._exit(77)
"""
    stopped = subprocess.run([sys.executable, "-c", code, str(source)], capture_output=True, timeout=60)
    assert stopped.returncode == 77, stopped.stderr.decode()
    assert len(list(scratch.iterdir())) == 2
    with checkpoint_pages.pin(points.root):
        with CurrentArchive(root, source) as session:
            assert session.generation == 1 and len(list(scratch.iterdir())) == 2
    with CurrentArchive(root, source) as session:
        assert session.generation == 1 and list(scratch.iterdir()) == [foreign]


@pytest.mark.parametrize("phase", ["first-work", "pack"])
def test_killed_private_stage_releases_only_owned_work(catalog, tmp_path, phase):
    import subprocess
    import sys

    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    destination = tmp_path/phase
    code = """
import os, sys
from oeis_learn import checkpoint_pages
from oeis_learn.evaluation import CurrentArchive
with CurrentArchive(*sys.argv[1:3]) as run:
    if sys.argv[3] == 'first-work':
        def stop(path, **kwargs):
            assert kwargs['field'] == 'work' and path.stat().st_size
            os._exit(32)
        run.points._install = stop
    else:
        run.publish({}, {}, lambda: 1)
        run.publish({}, {}, lambda: 2)
        write = checkpoint_pages._write_pack
        def stop(*args):
            write(*args)
            os._exit(32)
        checkpoint_pages._write_pack = stop
    run.publish({}, {}, lambda: 3)
"""
    killed = subprocess.run([sys.executable, "-c", code, source, destination, phase])
    assert killed.returncode == 32
    recovery = destination/"recovery"
    stages = list(recovery.rglob(".checkpoint-*"))
    assert stages and sum(p.stat().st_blocks for stage in stages for p in stage.iterdir())
    legacy = recovery/"tmp-legacy"
    legacy.mkdir()
    (legacy/"notes").write_text("retain")
    with CurrentArchive(source, destination) as live:
        assert live.generation == (0 if phase == "first-work" else 2)
        assert not any(stage.exists() for stage in stages)
        live.publish({}, {}, lambda: 3)
        assert live.generation == (1 if phase == "first-work" else 3)
        assert (legacy/"notes").read_text() == "retain"


def test_periodic_pack_is_bounded_and_precedes_retirement(catalog, tmp_path, monkeypatch):
    from threading import Event, get_ident
    from oeis_learn.run import Run

    root, path = checkpoint_study(catalog, tmp_path)
    owner, packing, resume = get_ident(), Event(), Event()
    archive = pages.archive

    def pause(*args, **kw):
        assert get_ident() != owner
        packing.set()
        assert resume.wait(30)
        return archive(*args, **kw)

    with closing(Run(root, path, "cpu")) as run:
        run.save()
        previous = run.archive.points.work_path(run.archive.points.head)
        run.save()
        run.last_save -= 3601
        with monkeypatch.context() as patch:
            patch.setattr(pages, "archive", pause)
            try:
                assert run.maybe_save() and packing.wait(20)
                assert previous.exists()
                assert state.saved_status(path)["save_generation"] == 2
            finally:
                resume.set()
            run.settle_checkpoint()
        assert run.archive.generation == 3
        assert not previous.exists()
        assert run.archive.points.record(1, require_learner=False)[0]["generation"] == 1
        run.last_save -= 3601
        assert run.maybe_save()
        run.save()
        assert run.archive.generation == 5
        assert run.archive.points.pending is None


def test_reader_pin_defers_retirement_after_background_pack(catalog, tmp_path):
    from oeis_learn.timing import CoordinatorTiming

    root, path = checkpoint_study(catalog, tmp_path)
    timer = CoordinatorTiming("summary")
    with CurrentArchive(root, path, timing=timer) as session:
        session.publish({}, {}, lambda: 0)
        first = session.points.work_path(session.points.head)
        session.publish({}, {}, lambda: 0)
        with pages.pin(session.points.root):
            session.publish({}, {}, lambda: 0, background=True)
            assert session.settle_checkpoint(wait=True)["generation"] == 3
            assert first.exists()
    points = state.RecoveryPoints(path)
    assert points.record()[0]["generation"] == 3
    assert points.record(1)[0]["generation"] == 1
    assert timer.counters["checkpoint_deferred_bytes"] >= first.stat().st_size
    assert timer.counters["checkpoint_packing_bytes"] == timer.counters["checkpoint_deferred_bytes"]
    assert points.cleanup_report(apply=True)["status"] == "complete"
    assert not first.exists()
    assert points.record(1, require_learner=False)[0]["generation"] == 1


@pytest.mark.parametrize("periodic", [False, True])
def test_invalid_unrelated_pack_blocks_automatic_retirement(catalog, tmp_path, periodic):
    source, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        points = live.points
        for n in range(4):
            live.publish(dict(n=n), {}, lambda: n)
        first, _, third, _ = points.history()
        old = points.work_path(third[1])
        index = points.root/"pages"/(first[1]["work"]+".idx")
        raw = index.read_bytes()
        index.write_bytes(bytes(len(raw)))
        live.publish(dict(n=4), {}, lambda: 4, background=periodic)
        if periodic:
            live.settle_checkpoint(wait=True)
        assert old.is_file() and points.head["generation"] == 5
        index.write_bytes(raw)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not old.exists()
        assert points.cleanup_report(apply=True)["removed_files"] == 0


@pytest.mark.parametrize("missing", ["json", "idx", "pack"])
def test_interrupted_cleanup_repairs_owned_pack(catalog, tmp_path, missing, monkeypatch):
    source, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        points = live.points
        live.publish({}, {}, lambda: 1)
        old = points.work_path(points.head)
        live.publish({}, {}, lambda: 2)
        pages.archive(old, retire=False)
        (points.root/"pages"/(old.name+"."+missing)).unlink()
        with monkeypatch.context() as patch:
            patch.setattr(checkpoint_rotation, "prepare", lambda *args: ({}, None))
            live.publish({}, {}, lambda: 3)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not old.exists() and points.record(1, require_learner=False)[0]["generation"] == 1


def test_orphan_shards_are_reclaimed_without_rewalking_all_shards(catalog, tmp_path):
    source, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        live.publish({}, {}, lambda: 1)
        for i in range(2048):
            p = live.points.root/f"{i:064x}.1.parquet"
            p.write_bytes(b"orphan")
            pages.claim(p, p, hashlib.sha256(b"orphan").hexdigest())
        report = live.points.cleanup_report(apply=True)
        assert report["removed_files"] == 2048 and report["status"] == "complete"


def test_early_failure_charges_outstanding_original_once(catalog, tmp_path):
    from oeis_learn.timing import CoordinatorTiming
    root, path = checkpoint_study(catalog, tmp_path)
    timer = CoordinatorTiming("summary")
    with CurrentArchive(root, path, timing=timer) as session:
        session.publish({}, {}, lambda: 0)
        points = session.points
        work = points.work_path(points.head)
        session.publish({}, {}, lambda: 0)
        raw = work.read_bytes()
        work.write_bytes(bytes(len(raw)))
        session.publish({}, {}, lambda: 0)
        assert timer.counters["checkpoint_deferred_bytes"] == len(raw)
        assert timer.counters["checkpoint_outstanding_allocated_bytes"] == work.stat().st_blocks * 512
        checkpoint_rotation.defer(points, [work], "proof")
        assert timer.counters["checkpoint_deferred_bytes"] == len(raw)
        work.write_bytes(raw)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not timer.counters["checkpoint_outstanding_bytes"]


def test_unowned_historical_original_and_replacement_are_reserved(catalog, tmp_path):
    source, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        points = live.points
        live.publish({}, {}, lambda: 1)
        old = points.work_path(points.head)
        live.publish({}, {}, lambda: 2)
        pages.archive(old, retire=False)
        pack = set((points.root/"pages").glob(old.name+".*"))
        assert len(pack) == 3
        os.removexattr(old, pages.OWNER)
        live.publish({}, {}, lambda: 3)
        report = points.cleanup_report(apply=True)
        assert report["status"] == "deferred" and "missing retirement ownership" in report["retained"]
        assert all(p.is_file() for p in [*pack, old])
        assert points.record(1, require_learner=False)[0]["generation"] == 1
