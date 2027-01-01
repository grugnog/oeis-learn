"""Commit order and failure boundaries for the first and subsequent saves."""

import json
import os

import pytest

from fixtures.drivers import reclaimed_bytes
from fixtures.recovery_ranges import checkpoint_study
from oeis_learn import checkpoint_files, state
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"


def test_first_save_syncs_state_before_publishing(catalog, tmp_path, monkeypatch):
    from oeis_learn import state

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    directory = tmp_path / "nested" / "state"
    synced = []
    sync = state.fsync_directory

    def observe(path):
        sync(path)
        synced.append(path)

    monkeypatch.setattr(state, "fsync_directory", observe)
    monkeypatch.setattr(checkpoint_files, "fsync_directory", observe)
    with CurrentArchive(root, directory) as session:
        points = session.points
        replace = os.replace

        def fail(src, dst):
            if dst.suffix == ".commit":
                assert directory.parent in synced
                assert directory in synced
                assert points.root in synced
                raise OSError("before commit")
            replace(src, dst)

        for after in (False, True):
            with monkeypatch.context() as patch:
                def fail_directory(path):
                    if path == directory:
                        if after:
                            sync(path)
                        raise OSError("recovery directory sync")
                    sync(path)
                patch.setattr(state, "fsync_directory", fail_directory)
                with pytest.raises(OSError, match="recovery directory sync"):
                    session.publish({}, {}, lambda: 0)
            assert not points._records()
        with monkeypatch.context() as patch:
            patch.setattr(state, "publish_marker", fail)
            with pytest.raises(OSError, match="before commit"):
                session.publish({}, {}, lambda: 0)
        assert not points._records()
        session.publish({}, {}, lambda: 0)
        first = points._records()[0]
        assert synced[-1] == points.root
        with monkeypatch.context() as patch:
            def fail_after(path):
                if path == points.root and len(points._records()) == 2:
                    raise OSError("after commit")
                sync(path)
            patch.setattr(state, "fsync_directory", fail_after)
            with pytest.raises(OSError, match="after commit"):
                session.publish({}, {}, lambda: 0)
        assert first.exists()
        assert points.record(1)[0]["generation"] == 1


def test_invalid_checkpoint_never_retires_its_predecessors(catalog, tmp_path, monkeypatch):
    """Changing the work image during serialization invalidates the freeze."""
    import torch

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "split"
    with CurrentArchive(root, path) as run:
        for generation in (1, 2):
            run.publish({"item": generation}, {}, lambda: 0)
        records = [run.points.record(g)[0] for g in (1, 2)]
        save = torch.save

        def publish_while_serializing(*args, **kwargs):
            run.db.execute("UPDATE evaluation_counts SET n=n+1")
            run.db.execute("INSERT OR REPLACE INTO evaluation_counts VALUES('late',1)")
            save(*args, **kwargs)

        monkeypatch.setattr(torch, "save", publish_while_serializing)
        with pytest.raises(RuntimeError, match="frozen"):
            run.publish({"item": 3}, {}, lambda: 0)
        assert len(run.points._records()) == 2
        for row in records:
            assert all(run.points.digest(run.points.root / row[key]) == row[key] for key in ("work", "learner"))
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 2 and not restored.rejected


def test_install_failure_never_rewinds_a_verified_pair(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    with CurrentArchive(root, tmp_path / "state") as run:
        for generation in (1, 2):
            run.publish({"item": generation}, {}, lambda: 0)

    class Destination:
        def restore_from(self, source):
            summary, = source.execute("SELECT summary FROM training_status").fetchone()
            assert json.loads(summary)["save_generation"] == 2
            raise ValueError("installation failed")

    with pytest.raises(ValueError, match="^installation failed$"):
        run.points.restore(Destination(), run.configuration)


def test_restore_waits_for_verified_pair_before_discarding_corrupt_tail(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    directory = tmp_path / "remnants"
    with CurrentArchive(root, directory) as run:
        run.publish({"generation": 1}, {}, lambda: 0)
        row, _ = run.points.record()
    tail, work = directory / "current.sqlite", directory / "recovery" / row["work"]
    tail.write_bytes(b"interrupted staging image" * 50)
    original = work.read_bytes()
    work.write_bytes(b"corrupt durable image")
    with pytest.raises(ValueError, match="no valid recovery point"):
        CurrentArchive(root, directory)
    assert tail.read_bytes() == b"interrupted staging image" * 50
    work.write_bytes(original)
    with CurrentArchive(root, directory) as restored:
        assert restored.generation == 1 and restored.saved["bundle"] == {"generation": 1}
        assert restored.db.execute("PRAGMA journal_mode").fetchone() == ("wal",)


@pytest.mark.parametrize("point", ["before_rotation", "before_marker", "marker_synced"])
def test_failed_publication_does_not_advance_checkpoint(tmp_path, catalog, point):
    import errno
    from oeis_learn import state

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    base = tmp_path/"state"
    with CurrentArchive(root, base) as session:
        points = session.points
        for _ in range(2):
            session.publish({}, {}, lambda: 0)
        def fail(phase):
            if phase == point:
                raise OSError(errno.ENOSPC, "scratch full")

        points.checkpoint_fault = fail
        with pytest.raises(OSError, match="scratch full"):
            session.publish({}, {}, lambda: 0)
    points = state.RecoveryPoints(base)
    assert points.record()[0]["generation"] == 2
    assert points.record(1)[0]["generation"] == 1
    assert points.cleanup_report(apply=True)["status"] == "complete" and reclaimed_bytes(points) == 0


@pytest.mark.parametrize("loss", ["rename", "delete", "migration", "all"])
def test_lost_only_commit_does_not_restart_training(catalog, tmp_path, loss):
    from shutil import rmtree
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "missing"
    with CurrentArchive(root, directory) as session:
        session.publish({"prior": 1}, {}, lambda: 0)
        marker, = session.points._records()
    if loss == "rename":
        marker.rename(marker.with_suffix(".typo"))
    elif loss == "delete":
        marker.unlink()
    else:
        rmtree(directory / "recovery")
        if loss == "migration":
            # A malformed layout would be refused before recovery sees the missing markers.
            (directory / "migration.json").write_text(json.dumps({"storage": {"layout": "parquet"}}))
    tail = directory / "current.sqlite"
    before = tail.read_bytes()
    with pytest.raises(ValueError, match="repair"):
        CurrentArchive(root, directory)
    assert tail.read_bytes() == before
    assert not list(directory.glob("uncommitted-*"))


def test_interrupted_first_save_can_retry(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "fresh"
    with CurrentArchive(root, directory) as session:
        replace = os.replace

        def fail(src, dst):
            if dst.suffix == ".commit":
                raise InterruptedError
            return replace(src, dst)

        with monkeypatch.context() as patch:
            patch.setattr(state, "publish_marker", fail)
            with pytest.raises(InterruptedError):
                session.publish({"first": False}, {}, lambda: 0)
    with CurrentArchive(root, directory) as retry:
        assert retry.generation == 0
        retry.publish({"first": True}, {}, lambda: 0)
    with CurrentArchive(root, directory) as resumed:
        assert resumed.saved["bundle"] == {"first": True}


def test_lost_first_commit_after_rename_cannot_reset(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "first-published"
    with CurrentArchive(root, directory) as session:
        def crash(number):
            assert number == 1
            raise InterruptedError("after rename")

        monkeypatch.setattr(session.points, "_remember", crash)
        with pytest.raises(InterruptedError):
            session.publish({}, {}, lambda: 0)
        marker, = session.points._records()
    marker.unlink()
    with pytest.raises(ValueError, match="repair"):
        CurrentArchive(root, directory)


@pytest.mark.parametrize("previous", [0, 1, 2])
@pytest.mark.parametrize("damage", ["roots", "learner"])
def test_save_validates_each_pair_before_commit(catalog, tmp_path, monkeypatch, previous, damage):
    import torch
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "invalid-pair"
    with CurrentArchive(root, path) as session:
        points = session.points
        for i in range(previous):
            session.publish({"iteration": i}, {}, lambda: 0)
        markers = points._records()
        head = points.head
        with monkeypatch.context() as patch:
            if damage == "roots":
                roots = session.publisher.roots

                def damaged_roots(**options):
                    return dict(roots(**options), evidence="0"*64)

                patch.setattr(session.publisher, "roots", damaged_roots)
            else:
                save = torch.save
                patch.setattr(torch, "save", lambda bundle, path: save({"bundle": 7}, path))
            with pytest.raises(ValueError):
                session.publish({"iteration": previous}, {}, lambda: 0)
        assert points._records() == markers and points.head == head
        for generation in range(1, previous+1):
            assert points.record(generation)[0]["generation"] == generation


def test_completed_private_verification_dies_with_its_owner(catalog, tmp_path):
    """Even a finished worker cannot publish while the owner is absent."""
    import subprocess
    import sys
    from oeis_learn import state

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    dest = tmp_path/"pending"
    code = """
import os, sys
from oeis_learn.evaluation import CurrentArchive
with CurrentArchive(*sys.argv[1:]) as session:
    session.publish({}, {}, lambda: 0)
    session.publish({}, {}, lambda: 0)
    session.publish({}, {}, lambda: 0, background=True)
    session.points.pending.future.result(timeout=30)
    os._exit(21)
"""
    result = subprocess.run([sys.executable, "-c", code, root, dest])
    assert result.returncode == 21
    with CurrentArchive(root, dest) as restarted:
        assert restarted.generation == 2 and not restarted.rejected
        assert len(restarted.points._records()) == 2
        restarted.publish({}, {}, lambda: 0)
    assert state.RecoveryPoints(dest).record()[0]["generation"] == 3


def test_new_freeze_cannot_prepare_two_markers(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    with CurrentArchive(root, tmp_path/"one") as session:
        row = session.save({})
        staging = session.points.root/"staging"
        staging.mkdir()
        token = session.db.freeze(2, None)
        try:
            raw = json.dumps(dict(row, generation=2)).encode()
            session.db.prepare_marker(token, staging/"first", raw)
            with pytest.raises(RuntimeError, match="already prepared"):
                session.db.prepare_marker(token, staging/"second", raw)
        finally:
            session.db.thaw(token)


@pytest.mark.parametrize("periodic", [False, True])
def test_unexpected_generation_before_capture_needs_recovery(catalog, tmp_path, periodic):
    source, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        live.publish({}, {}, lambda: 1)
        points = live.points
        other = points.root / ("0000000000000002-" + "0"*64 + ".commit")
        other.write_bytes(b"unverified")
        with pytest.raises(ValueError, match="changed generation"):
            live.publish({}, {}, lambda: 2, background=periodic)
        assert points.head["generation"] == 1 and other.read_bytes() == b"unverified"
