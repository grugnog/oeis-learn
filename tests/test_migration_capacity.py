"""Capacity controls use disposable stopped fixtures, never a running store."""

import json
import sqlite3
from contextlib import closing

import pytest

from oeis_learn import migration, migration_capacity as capacity
from oeis_learn.cli import main


def test_cli_estimate_stays_read_only(stopped_publication, tmp_path, monkeypatch, capsys):
    old = stopped_publication
    scratch = tmp_path / "absent"

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in old.state.rglob("*") if p.is_file()}

    before = snapshot()
    for name in ("_pending", "_prepare", "CurrentArchive"):
        monkeypatch.setattr(migration, name, lambda *a, **kw: pytest.fail("started migration"))
    args = ["migrate", "--state", str(old.state), "--catalog", str(old.catalog),
            "--destination", str(scratch / "new"), "--stage", str(scratch / "stage"), "--estimate"]
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert "digest" not in report and not scratch.exists() and before == snapshot()
    assert report["sample"]["events"] == report["sample"]["sampled"] == 5
    assert report["sample"]["distinct_layouts"] >= 2
    assert report["training"]["status"] == "unknown"
    assert report["conversion"] in {"fit", "insufficient", "unknown"}
    assert report["volumes"] and report["next_save"] in {"fit", "insufficient", "unknown"}
    with pytest.raises(SystemExit):
        main([*args, "--preview"])


def test_sample_skips_holes_and_includes_skew():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE clean_events(generation, entry, result, extra, representative)")
        db.executemany("INSERT INTO clean_events(rowid,generation,extra) VALUES(?,?,?)",
                       ((i*100, i//100, "x" * (5000 if i == 999 else 1)) for i in range(1000)))
        ids = capacity.window_ids(db, "clean_events", 10)
        assert {0, 99900}.issubset(ids) and len(ids) <= 30
        assert any(48000 <= i <= 52000 for i in ids)


def test_coexistence_and_growth():
    plan = capacity.coexist({"stage": 1, "work": 1, "temp": 2},
                            {"prepare": {"stage": 10, "temp": 12}, "restore": {"stage": 10, "work": 42}})
    assert plan == {1: {"prepare": 10, "restore": 52}, 2: {"prepare": 12}}
    assert capacity.verdict(10, 20, 9) == "insufficient"
    assert capacity.verdict(10, 20, 15) == capacity.verdict(10, None, 15) == "unknown"
    assert capacity.verdict(10, 20, 20) == "fit"
    assert capacity.horizon(100, 10, None)["status"] == "unknown"
    assert capacity.horizon(100, 110, None)["status"] == "insufficient"
    assert capacity.horizon(100, 10, 0)["status"] == "unknown"
    assert capacity.horizon(100, 10, 5, hours=24)["crossing_hours"] == 18


@pytest.mark.parametrize("phase", ["audit_indexes", "review_indexes", "restore_stage", "fresh_restore",
                                   "rollback_copy", "publish", "seal"])
def test_step_cannot_spend_starting_reserve(tmp_path, monkeypatch, phase):
    monkeypatch.setattr(capacity, "available", lambda path: 10_000)
    guard = capacity.Guard({"work": tmp_path}, outstanding=100)
    guard.check(phase, {"work": 500})
    monkeypatch.setattr(capacity, "available", lambda path: 1_200)
    with pytest.raises(ValueError, match=phase):
        guard.check(phase, {"work": 201})
    assert not list(tmp_path.iterdir())


def test_pressure_and_cancellation(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    dest, stage = tmp_path / "new", tmp_path / "stage"
    with monkeypatch.context() as patch:
        patch.setattr(capacity, "available", lambda path: 1)
        patch.setattr(migration, "_rebuild", lambda *a, **kw: pytest.fail("started rebuild"))
        with pytest.raises(ValueError, match="space"):
            migration.migrate(old.state, old.catalog, dest, stage=stage)
    def cancel(*args, **kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr(migration, "_history_indexes", cancel)
    with pytest.raises(KeyboardInterrupt):
        migration.migrate(old.state, old.catalog, dest, stage=stage)
    assert not dest.exists() and not stage.exists()
    with migration._read(old.state) as saved:
        assert saved.receipt["generation"] == 2


@pytest.mark.parametrize("length", [32, 5000])
def test_held_out_peak_and_following_save(tmp_path, length):
    from scripts.profile_storage import capacity_control
    result = capacity_control(tmp_path, length)
    assert result["stage"] < result["installed"] <= result["peak"] <= result["upper"]
    assert result["next_peak"] >= result["peak"]
    assert result["next_peak"] <= result["next_upper"]
    assert result["forecast"]["sample"]["dry_sidecar_bytes"] > 0


def test_late_pressure_preserves_approved_stage(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    args = old.state, old.catalog, tmp_path / "installed"
    stage = tmp_path / "sealed"
    preview = migration.migrate(*args, stage=stage)
    marker = (stage / "preview.json").read_bytes()
    check = capacity.Guard.check

    def stop(self, phase, needs):
        if phase == "fresh_restore":
            raise ValueError("insufficient space for fresh_restore")
        return check(self, phase, needs)

    with monkeypatch.context() as patch:
        patch.setattr(capacity.Guard, "check", stop)
        with pytest.raises(ValueError, match="fresh_restore"):
            migration.migrate(*args, preview["digest"], stage=stage)
    assert not args[-1].exists() and (stage / "preview.json").read_bytes() == marker
    result = migration.migrate(*args, preview["digest"], stage=stage)
    assert result["reconciled"] == preview["expected"]
