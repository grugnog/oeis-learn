"""Exercise the approved T234 boundary using only temporary installations."""
import fcntl
import hashlib
import json
import os
import sqlite3
import subprocess
import zipfile
import zlib
from contextlib import closing
from pathlib import Path

import pytest

from scripts import maintain_004 as maintenance, retire_004 as cleanup, review_004 as review
from scripts import switch_004 as switch, switch_004_check as checks
from test_review_004 import fingerprint, stopped_publication
from test_switch_004 import installation


def item(path):
    members = []
    row = maintenance.inspect_item(path, [], members=members, exclusive=True)
    return dict(row, members=members)


def test_before_and_after_quarantine_checks(tmp_path, monkeypatch):
    path = tmp_path / "old"
    path.mkdir()
    (path / "writer.lock").touch()
    data = path / "archive.sqlite"
    data.write_bytes(b"database")
    pin = item(path)
    with (path / "writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        with pytest.raises((ValueError, BlockingIOError)):
            maintenance.retire_tree(path, pin)
    os.link(data, tmp_path / "live")
    with pytest.raises(ValueError):
        maintenance.retire_tree(path, item(path))
    (tmp_path / "live").unlink()
    data.write_bytes(b"replaced")
    with pytest.raises(ValueError):
        maintenance.retire_tree(path, pin)
    path.rename(tmp_path / "saved")
    path.symlink_to(tmp_path / "saved")
    with pytest.raises(ValueError):
        maintenance.retire_tree(path, pin)
    assert data.read_bytes() == b"replaced"
    path.unlink()
    (tmp_path / "saved").rename(path)

    rename = Path.rename
    def changed(directory, dest):
        moved = rename(directory, dest)
        (moved / "new").write_bytes(b"keep")
        return moved
    monkeypatch.setattr(Path, "rename", changed)
    with pytest.raises(RuntimeError, match="quarantine"):
        maintenance.retire_tree(path, item(path))
    assert next(tmp_path.rglob("new")).read_bytes() == b"keep"
    assert next(tmp_path.rglob("archive.sqlite")).read_bytes() == b"replaced"


def test_database_backup_header_and_content(tmp_path):
    source, backup = tmp_path / "source", tmp_path / "backup"
    with closing(sqlite3.connect(source)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            db.execute("CREATE TABLE examples(v TEXT)")
            db.execute("INSERT INTO examples VALUES ('retain')")
        with closing(sqlite3.connect(backup)) as dest:
            db.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
    encoded = backup.read_bytes()
    key = hashlib.sha256(encoded).hexdigest()
    (tmp_path / (key + ".z")).write_bytes(zlib.compress(encoded))
    assert source.read_bytes() != encoded
    cleanup.compare_file(source, [key], tmp_path, sqlite_backup=True)
    with pytest.raises(ValueError):
        cleanup.compare_file(source, [key], tmp_path)
    changed = bytearray(source.read_bytes())
    for offset in [-1, 68]:
        changed[offset] ^= 1
        source.write_bytes(changed)
        with pytest.raises(ValueError):
            cleanup.compare_file(source, [key], tmp_path, sqlite_backup=True)
        changed[offset] ^= 1


def test_worktree_removal_is_only_clean_detached_and_reviewed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()
    git("init", "-q")
    (tmp_path / "code").write_text("fixture")
    git("add", "code")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
    rev = git("rev-parse", "HEAD")
    path = tmp_path / ("oeis-004-code-" + rev[:12])
    git("worktree", "add", "-q", "--detach", str(path), rev)
    (path / "code").write_text("updated")
    with pytest.raises(ValueError):
        cleanup.remove_worktree(path, item(path), rev)
    (path / "code").write_text("fixture")
    with pytest.raises(ValueError):
        cleanup.remove_worktree(path, item(path), "b" * 40)
    cleanup.remove_worktree(path, item(path), rev)
    assert not path.exists() and (tmp_path / "code").is_file()
    assert str(path) not in git("worktree", "list")


def test_image_rechecks_exact_podman_id_and_dependencies(monkeypatch):
    pin = "sha256:" + "a" * 64
    image = dict(id=cleanup.IMAGE, names=[cleanup.TAG], propose=True, used=False, pinned=False)
    calls = []
    def run(args, **kw):
        calls.append(args)
        runtime["images"].clear()
    monkeypatch.setattr(subprocess, "run", run)
    for altered in (dict(used=True), dict(names=[cleanup.TAG, "hip"]), dict(pinned=True),
                    dict(id=pin), dict(propose=False)):
        runtime = dict(images=[dict(image, **altered)], containers=[])
        monkeypatch.setattr(review, "resources", lambda _: runtime)
        with pytest.raises(ValueError):
            cleanup.remove_image(pin)
    assert not calls
    runtime = dict(images=[image], containers=[])
    cleanup.remove_image(pin)
    assert calls == [["podman", "image", "rm", "--no-prune", cleanup.IMAGE[7:]]]


def test_cleanup_after_disposable_review(installation, monkeypatch):
    state, work, approval = installation
    home = state.parent
    switch.switch(work, approval)
    g84 = state / "rollback/g84"
    with closing(switch.open_reader(g84, immutable=True)) as db:
        audit, = db.execute("""SELECT id FROM clean_events WHERE generation=2
            AND json_extract(extra, '$.rewrite.disposition')='rejected'""").fetchone()
    monkeypatch.setattr(review, "FAILURE", audit)
    monkeypatch.setattr(switch, "REVIEW", approval)
    monkeypatch.setattr(review, "RECEIPT", review.digest(state / "records/switch.json"))
    monkeypatch.setattr(review, "resources", lambda _: dict(images=[], containers=[]))
    monkeypatch.setenv("OEIS_004_REVISION", cleanup.OPERATOR)
    log = g84 / "progress/run.jsonl"
    log.parent.mkdir()
    log.write_bytes(b"important\n")
    untouched = home / "oeis-state-backup-7-12-2026.tar.gz"
    untouched.write_bytes(b"separate")
    output = work / "retirement"
    output.mkdir()
    review.review(state, output, approval, review.RECEIPT)
    approved_zip = output / "review.zip"
    pin = review.digest(approved_zip)
    monkeypatch.setattr(cleanup, "APPROVED", pin)
    monkeypatch.setattr(cleanup, "WORKTREES", {})
    monkeypatch.setattr(cleanup, "DATA", {"oeis-state/rollback/g84": cleanup.DATA["oeis-state/rollback/g84"]})
    monkeypatch.setattr(cleanup, "remove_image", lambda _: None)
    before = fingerprint(state)
    phases = []
    def invoke(phase, paths, report):
        phases.append(phase)
        assert not (paths["candidate"] / "rollback").exists() and state not in paths.values()
        assert g84.exists() == (phase == "retained")
        return checks.run(phase, paths, report, device="cpu")
    monkeypatch.setattr(switch, "invoke", invoke)
    with (state / "writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            cleanup.execute(state, work)
    saved = approved_zip.read_bytes()
    approved_zip.write_bytes(saved + b"x")
    with pytest.raises(ValueError, match="approval"):
        cleanup.execute(state, work)
    approved_zip.write_bytes(saved)
    with monkeypatch.context() as patch:
        patch.setattr(switch, "invoke", lambda *a: {})
        with pytest.raises(ValueError, match="verification"):
            cleanup.execute(state, work)
    assert log.is_file() and before == fingerprint(state)
    summary = cleanup.execute(state, work)
    assert phases == ["retained", "reopen"]
    assert summary["stage"] == "verified" and summary["reopen"]["publication"] == switch.head(state)
    assert not g84.exists() and untouched.read_bytes() == b"separate"
    assert (state / "records/retired-004/oeis-state/rollback/g84/progress/run.jsonl").read_bytes() == b"important\n"
    assert review.digest(approved_zip) == pin
    assert (home / "oeis-state.history").is_symlink()
    assert all(fingerprint(state)[k] == v for k,v in before.items() if not k.startswith("rollback/g84/"))
    with zipfile.ZipFile(work / "cleanup/cleanup.zip") as archive:
        assert archive.testzip() is None
        assert json.loads(archive.read("summary.json")) == summary
        assert not any(name.endswith((".sqlite", ".pt")) for name in archive.namelist())
    assert cleanup.execute(state, work) == summary
    assert phases == ["retained", "reopen"]


def test_interrupted_cleanup_preserves_journal_and_refuses_retry(tmp_path, monkeypatch):
    work, state = tmp_path / "maintenance", tmp_path / "state"
    work.mkdir(mode=0o700)
    state.mkdir()
    journal = work / "cleanup/actions.json"

    def interrupted(state, work, out, run, result, stack):
        result.update(stage="partial", actions=[dict(path=cleanup.G84, status="started")])
        switch.write(journal, result)
        raise KeyboardInterrupt

    monkeypatch.setattr(cleanup, "operate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        cleanup.execute(state, work)
    prior = journal.read_bytes()
    with zipfile.ZipFile(work / "cleanup/cleanup.zip") as archive:
        assert json.loads(archive.read("summary.json")) == json.loads(prior)
    with pytest.raises(RuntimeError, match="cleanup already started"):
        cleanup.execute(state, work)
    assert journal.read_bytes() == prior


def test_alias_retarget_and_missing_destinations(tmp_path):
    old = tmp_path / "target"
    old.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(old)
    before = cleanup.check_alias(link, old)
    with pytest.raises(ValueError):
        cleanup.retire_alias(link, old, before)
    old.rmdir()
    link.unlink()
    keep = tmp_path / "live"
    keep.mkdir()
    link.symlink_to(keep)
    with pytest.raises(ValueError):
        cleanup.retire_alias(link, old, before)
    assert link.resolve() == keep
    link.unlink()
    link.symlink_to(old)
    cleanup.retire_alias(link, old, cleanup.check_alias(link, old))
    assert not os.path.lexists(link) and keep.exists()


def test_packaging_conflicts_and_mounts_preserve_sources(tmp_path, monkeypatch):
    records = tmp_path / "records"
    records.mkdir()
    path = tmp_path / "test"
    path.mkdir()
    (path / "a.log").write_text("original")
    row = item(path)
    cleanup.preserve(tmp_path, records, path.name, row)
    (records / "test/a.log").write_bytes(b"changed!")
    with pytest.raises(ValueError):
        cleanup.preserve(tmp_path, records, path.name, row)
    assert (path / "a.log").read_text() == "original"
    for mounted in (path, tmp_path, path / "a.log"):
        monkeypatch.setattr(review, "resources",
                            lambda _: dict(containers=[dict(id="busy", mounts=[str(mounted)])]))
        with pytest.raises(ValueError, match="container"):
            cleanup.idle(path, "pin")


def test_only_exact_conditional_copies_may_be_released(tmp_path, monkeypatch):
    name = next(iter(cleanup.REHEARSALS))
    path = tmp_path / name
    path.mkdir()
    (path / "review.zip").write_bytes(b"file")
    model = path / "model.pt"
    model.write_bytes(b"model")
    monkeypatch.setattr(cleanup, "REHEARSALS", {name: review.digest(path / "review.zip")})
    def verify():
        cleanup.verify_data(path, name, item(path), tmp_path, {"copies": []}, {})
    with pytest.raises(ValueError):
        verify()
    monkeypatch.setattr(cleanup, "MODEL", review.digest(model))
    verify()
    (path / "unrecognized.pt").write_bytes(b"possibly a lost generation")
    with pytest.raises(ValueError, match="no verified preserved model"):
        verify()
    assert model.exists()
