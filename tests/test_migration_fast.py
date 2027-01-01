"""Proof, ordering and interruption checks at the activation boundary."""

import fcntl
import hashlib
import json
import os
from contextlib import closing
from types import SimpleNamespace

import pytest

from oeis_learn import (
    _native, evidence, migration, migration_checks, migration_install, migration_io, migration_source,
    migration_stage, qualification, review,
)
from oeis_learn.cli import main
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.migration_io import Progress
from oeis_learn.tested import encode


def _files(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("indices", [
    [], ["-"+"9"*5000, "-10", "-9", "0", "2", "9"*5000], ["-2", "-10"],
    ["0", "0"], ["1", "3", "2"], ["-0"], ["+1"], ["01"], ["١"], ["1", True], [None],
])
def test_indexed_receipt_preserves_position_order(indices):
    try:
        ordered = qualification.increasing_indices(indices)
    except ValueError:
        with pytest.raises(ValueError, match="invalid qualification integer"):
            _native.migration_indices_increase(indices)
    else:
        assert _native.migration_indices_increase(indices) is ordered


def test_binding_cache_is_exact_and_scoped(monkeypatch):
    from fixtures.publication import IDENTITY

    native = _native.binding_identity
    calls = []
    def checked(*args):
        calls.append(args[:2])
        return native(*args)
    monkeypatch.setattr(_native, "binding_identity", checked)
    valid = json.loads(_native.frozen_package(IDENTITY, []))
    guest = _native.guest_bytes()
    with evidence.binding_cache():
        key = evidence.binding_identity(IDENTITY, [], valid, guest)
        assert evidence.binding_identity(IDENTITY, [], valid, guest) == key
        assert len(calls) == 1
        for _ in range(2):
            with pytest.raises(ValueError):
                evidence.binding_identity(IDENTITY, [], dict(valid, wasm=[0]), guest)
        assert len(calls) == 3
    assert evidence.binding_identity(IDENTITY, [], valid, guest) == key
    assert len(calls) == 4
    with evidence.binding_cache():
        for spaces in range(129):
            # Distinct encodings consume separate slots even with equal native identities.
            assert evidence.binding_identity(IDENTITY, [], json.dumps(valid) + " "*spaces, guest) == key
        assert evidence.binding_identity(IDENTITY, [], valid, guest) == key
        assert len(calls) == 4 + 130


@pytest.mark.parametrize("fault", ["order", "stale", "exit"])
def test_worker_failure_cancels_queued_batches(fault, monkeypatch):
    from concurrent.futures import Future
    from concurrent.futures.process import BrokenProcessPool

    def tasks():
        for i in range(8):
            yield (str(i), 1, "A000001", 0), {}, None

    batches = migration_checks._batches
    monkeypatch.setattr(migration_checks, "_batches", lambda stream: batches(stream, limit=1))
    waiting = []
    reader = SimpleNamespace(revision="old", reuse_identity=lambda *a: reader.revision)

    def submit(fn, batch):
        future = Future()
        waiting.append(future)
        if len(waiting) == 4:
            # A later response is ready before the first worker finishes.
            future.set_result(([(batch[0][0], {}, None)], {}))
            if fault == "exit":
                waiting[0].set_exception(BrokenProcessPool("worker exited"))
            else:
                if fault == "stale":
                    reader.revision = "changed"
                waiting[0].set_result(([(batch[0][0], {}, None)], {}))
        return future

    ordered = migration_checks._ordered(SimpleNamespace(submit=submit), tasks(), 2, Progress(), [reader])
    with pytest.raises(BrokenProcessPool if fault == "exit" else ValueError,
                       match={"exit": "worker exited", "order": "out-of-order", "stale": "changed"}[fault]):
        next(ordered)
    assert len(waiting) == 4 and waiting[1].cancelled() and waiting[2].cancelled()


def test_progress_eta_requires_stable_samples(monkeypatch, capsys):
    now = 0
    monkeypatch.setattr(migration_io, "time", SimpleNamespace(monotonic=lambda: now))
    progress = Progress(True, interval=10)
    progress.begin("rebuild")
    for now, count in [(1, 5), (10, 100), (20, 200), (30, 300), (40, 301)]:
        progress.update(count, 1000)
    progress.begin("unknown")
    progress.update(5, None, final=True)
    rows = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert [row.get("events") for row in rows] == [None, 100, 200, 300, 301, None, 5]
    assert [row["phase_eta_s"] for row in rows if "phase_eta_s" in row] == [70]


def test_progress_is_outside_approval_and_workers_are_ordered(stopped_publication, tmp_path, capsys):
    old = stopped_publication
    args = ["migrate", "--state", str(old.state), "--catalog", str(old.catalog),
            "--destination", str(tmp_path / "new"), "--preview", "--stage", str(tmp_path/"stage")]
    assert main([*args, "--no-progress", "--workers", "1"]) == 0
    quiet = capsys.readouterr()
    assert not quiet.err
    (tmp_path/"stage").rename(tmp_path/"quiet")
    assert main([*args, "--workers", "2"]) == 0
    loud = capsys.readouterr()
    first, second = json.loads(quiet.out), json.loads(loud.out)
    for field in ("expected", "historical", "current", "impact", "pending", "target"):
        assert first[field] == second[field]
    events = [json.loads(line) for line in loud.err.splitlines()]
    assert any(e["phase"] == "validate_references" for e in events)
    final = next(e for e in events if e.get("events") == 5 and "reusable" in e)
    assert (final["total_events"], final["reusable"], final.get("pending", 0)) == (5, 5, 0)
    assert events[-1]["phase"] == "preview_complete"
    with pytest.raises(SystemExit):
        main([*args, "--workers", "0"])


def test_contended_parent_cannot_publish_stage_or_destination(stopped_publication, tmp_path):
    old = stopped_publication
    stage, dest = tmp_path / "sealed", tmp_path / "new"
    before = _files(old.state)
    args = old.state, old.catalog, dest
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            migration.migrate(*args, stage=stage)
    finally:
        os.close(directory)
    assert not stage.exists() and not dest.exists() and not (tmp_path / ".new.migrating").exists()
    assert _files(old.state) == before


def test_approved_stage_retry_never_rebuilds(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    stage, dest = tmp_path / "sealed", tmp_path / "new"
    before = _files(old.state)
    args = old.state, old.catalog, dest
    report = migration.migrate(*args, stage=stage)
    assert not dest.exists() and not (stage / "recovery").exists()
    assert (stage / "preview.json").read_bytes() == encode(report)
    manifest = _files(stage)
    approved = report["digest"]
    monkeypatch.setattr(migration, "_build_stage", lambda *a, **kw: pytest.fail("unexpected rebuild"))
    def interrupt(*args):
        raise InterruptedError("before rename")
    with monkeypatch.context() as ctx:
        ctx.setattr(migration_install, "_verify", interrupt)
        with pytest.raises(InterruptedError):
            migration.migrate(*args, approved, stage=stage)
    assert not dest.exists() and (tmp_path / ".new.migrating").is_dir()
    assert (tmp_path / ".new.migrating" / "migration.json").read_bytes() == encode(report)
    monkeypatch.setattr(migration_stage, "restore", lambda *a: pytest.fail("unexpected work copy"))
    for _ in range(2):
        applied = migration.migrate(*args, approved, stage=stage)
        assert applied == dict(report, reconciled=report["expected"])
    assert _files(old.state) == before and _files(stage) == manifest
    with CurrentArchive(old.catalog, dest) as target:
        assert target.publisher.verify() == report["expected"]["roots"]
        assert migration_stage.continuation(target.saved["bundle"]) == report["expected"]["continuation"]
        for verdict, in target.db.execute("SELECT verdict FROM current_support"):
            assert qualification.read_extension(target.db, verdict) == {"index": "32", "value": "32"}


def test_stage_rejects_changed_inputs_before_restore(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    stage, dest = tmp_path / "sealed", tmp_path / "new"
    args = old.state, old.catalog, dest
    preview = migration.migrate(*args, stage=stage)
    digest = preview["digest"]
    monkeypatch.setattr(migration_stage, "restore", lambda *a: pytest.fail("unapproved stage opened"))
    for path in (old.state / "stage", old.catalog / "stage", dest, dest / "stage", tmp_path / ".new.migrating"):
        with pytest.raises(ValueError, match="overlap"):
            migration.migrate(*args, stage=path)
    with pytest.raises(ValueError, match="already exists"):
        migration.migrate(*args, stage=stage)
    with pytest.raises(ValueError, match="digest"):
        migration.migrate(*args, "0"*64, stage=stage)
    with monkeypatch.context() as ctx:
        ctx.setattr(migration_source, "read", lambda *a, **kw: pytest.fail("opened stale source"))
        for i in range(3):
            bad = list(args)
            bad[i] = tmp_path / "other"
            with pytest.raises(ValueError, match="stale"):
                migration.migrate(*bad, digest, stage=stage)
        with pytest.raises(ValueError, match="stale"):
            migration.migrate(*args, digest, stage=stage, archive_transfer=not preview["target"]["archive_transfer"])
    for name in ("preview.json", "bundle.pt", "work.sqlite", "summary.json", "prompts/projection.json"):
        path = stage / name
        data = path.read_bytes()
        path.write_bytes(data + b" ")
        with pytest.raises(ValueError):
            migration.migrate(*args, digest, stage=stage)
        path.write_bytes(data)
    (stage / "extra").touch()
    with pytest.raises(ValueError, match="unexpected"):
        migration.migrate(*args, digest, stage=stage)
    (stage / "extra").unlink()
    file = stage / "summary.json"
    file.rename(tmp_path / "moved")
    file.symlink_to(tmp_path / "moved")
    with pytest.raises(ValueError, match="indirect"):
        migration.migrate(*args, digest, stage=stage)
    file.unlink()
    (tmp_path / "moved").rename(file)
    obj = next((old.catalog / "git-bfiles").iterdir())
    obj.write_bytes(obj.read_bytes() + b"32 32\n")
    with pytest.raises(ValueError, match="stale"):
        migration.migrate(*args, digest, stage=stage)
    assert not dest.exists()


def test_unsealed_preview_is_discarded_on_low_space(stopped_publication, tmp_path, monkeypatch):
    import errno

    old = stopped_publication
    stage, dest = tmp_path / "sealed", tmp_path / "new"
    before = _files(old.state)

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "stage full")

    with monkeypatch.context() as ctx:
        ctx.setattr(migration_stage, "_manifest", full)
        with pytest.raises(OSError, match="stage full"):
            migration.migrate(old.state, old.catalog, dest, stage=stage)
    assert not stage.exists() and not dest.exists() and _files(old.state) == before
    with pytest.raises(ValueError, match="missing .*migration stage"):
        migration.migrate(old.state, old.catalog, dest, "0"*64, stage=stage)


def test_staged_activation_rechecks_control_inbox_and_blockers(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    current = tmp_path / "current"
    first = tmp_path / "first"
    prior = migration.migrate(old.state, old.catalog, current, stage=first)
    migration.migrate(old.state, old.catalog, current, prior["digest"], stage=first)
    stage = tmp_path / "stage"
    args = current, old.catalog, tmp_path / "next"
    preview = migration.migrate(*args, stage=stage, workers=2)
    assert preview["operation"] == "activate"
    assert (prior["target"]["epoch"], preview["target"]["epoch"]) == (2, 3)
    applied = migration.migrate(*args, preview["digest"], stage=stage)
    assert applied["reconciled"] == preview["expected"]
    with closing(review.controls(current)) as inbox:
        review.request(inbox, "late", old.catalog, prior["target"]["snapshot"], "both", "once", 1, 4096)
    with pytest.raises(ValueError, match="blocked migration: .*drain_or_cancel_requests"):
        migration.migrate(*args, preview["digest"], stage=stage)
    blocked = tmp_path / "blocked"
    monkeypatch.setattr(migration, "_prepare", lambda *a, **kw: pytest.fail("rebuilt blocked source"))
    monkeypatch.setattr(migration, "_pending", lambda *a, **kw: pytest.fail("transferred blocked work"))
    forecast = migration.migrate(current, old.catalog, blocked, stage=tmp_path / "pending", estimate=True)
    check = migration.migrate(current, old.catalog, blocked, stage=tmp_path / "pending")
    assert check["status"] == "blocked" and "digest" not in check
    assert check["pending"]["blockers"] == forecast["blockers"] == {"drain_or_cancel_requests": 1}
    assert not (tmp_path / "pending").exists()
    assert not blocked.exists()


def _block_checker(path):
    import signal
    from pathlib import Path

    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    with path.open("w") as out:
        fcntl.flock(out, fcntl.LOCK_EX)
        print(os.getpid(), file=out, flush=True)
        while not Path(str(path)+".release").exists():
            signal.pause()


def _stalled_supervisor(path, ordered_error):
    import signal

    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with migration_checks.checker_pool(2, migration_checks.follow_parent, (os.getpid(),)) as pool:
            stuck = pool.submit(_block_checker, path)
            if ordered_error:
                import time
                while not path.exists() or not path.stat().st_size:
                    time.sleep(.01)
                pool.submit(int, "bad").result()
            stuck.result()
    except (KeyboardInterrupt, ValueError) as error:
        path.with_suffix(".error").write_text(type(error).__name__)


@pytest.mark.serial
@pytest.mark.parametrize("stop", ["error", "terminate", "dead"])
def test_stalled_checker_releases_pins_on_cancellation(tmp_path, stop):
    import multiprocessing
    import sys
    import time

    if stop == "dead" and sys.platform != "linux":
        pytest.skip("requires Linux parent-death signal")
    ctx = multiprocessing.get_context("spawn")
    path = tmp_path/"mapped"
    owner = ctx.Process(target=_stalled_supervisor, args=(path, stop == "error"))
    owner.start()
    try:
        deadline = time.monotonic() + 40
        while not path.exists() or not path.stat().st_size:
            assert owner.is_alive() and time.monotonic() < deadline
            time.sleep(.05)
        if stop == "terminate":
            owner.terminate()
        if stop == "dead":
            owner.kill()
        owner.join(15)
        assert not owner.is_alive()
        if stop != "dead":
            assert owner.exitcode == 0
            assert path.with_suffix(".error").read_text() == ("KeyboardInterrupt" if stop == "terminate" else "ValueError")
        deadline = time.monotonic() + 5
        with path.open() as pin:
            while True:
                try:
                    fcntl.flock(pin, fcntl.LOCK_NB | fcntl.LOCK_EX)
                    break
                except BlockingIOError:
                    assert time.monotonic() < deadline
                    time.sleep(.05)
    finally:
        if owner.is_alive():
            owner.kill()
        owner.join()
