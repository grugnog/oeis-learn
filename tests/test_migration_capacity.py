"""Capacity controls use disposable stopped fixtures, never a running store."""

import json
import sqlite3
from contextlib import closing

import pytest

from oeis_learn import migration, migration_capacity as capacity
from oeis_learn import migration_source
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
    assert report["sample"]["events"] == 5
    assert report["sample"]["sampled"] == 1
    assert report["requested_storage"]["layout"] == "parquet"
    for scenario in report["scenarios"].values():
        assert scenario["shards"] == 1 and scenario["bytes"]["segments"] > 0
    assert report["training"]["status"] == "unknown"
    assert report["sample"]["reporting"]["method"] == "exact"
    assert report["sample"]["reporting"]["estimator_bytes"] == 0
    assert report["conversion"] in {"fit", "insufficient", "unknown"}
    assert report["volumes"] and report["next_save"] in {"fit", "insufficient", "unknown"}
    with pytest.raises(SystemExit):
        main([*args, "--preview"])


def test_sample_skips_holes_and_includes_skew():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE recipient_verdicts(generation, entry, result, extra, representative)")
        db.executemany("INSERT INTO recipient_verdicts(rowid,generation,extra) VALUES(?,?,?)",
                       ((i*100, i//100, "x" * (5000 if i == 999 else 1)) for i in range(1000)))
        ids = capacity.window_ids(db, "recipient_verdicts", 10)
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
        patch.setattr(migration, "_build_stage", lambda *a, **kw: pytest.fail("started rebuild"))
        with pytest.raises(ValueError, match="space"):
            migration.migrate(old.state, old.catalog, dest, stage=stage)
    def cancel(*args, **kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr(migration, "_index_history", cancel)
    with pytest.raises(KeyboardInterrupt):
        migration.migrate(old.state, old.catalog, dest, stage=stage)
    assert not dest.exists() and not stage.exists()
    with migration_source.read(old.state) as saved:
        assert saved.receipt["generation"] == 1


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


def test_scratch_and_preallocation_at_real_write_boundaries(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    args = old.state, old.catalog, tmp_path / "installed"
    stage = tmp_path / "stage"
    sort = tmp_path / "sort"
    sort.mkdir()
    monkeypatch.setenv("SQLITE_TMPDIR", str(sort))
    with migration_source.read(old.state) as source:
        original = source.assets
    check = capacity.Guard.check
    calls = {}

    def interrupt(self, phase, needs):
        calls[phase] = needs
        if phase == stop:
            raise ValueError("pressure during " + phase)
        return check(self, phase, needs)

    monkeypatch.setattr(capacity.Guard, "check", interrupt)
    for stop in ("catalog_projection", "selection", "audit_rows", "proposal_templates", "seal"):
        stage = tmp_path / ("interrupted-" + stop)
        with pytest.raises(ValueError, match="pressure during " + stop):
            migration.migrate(*args, stage=stage)
        assert not stage.exists() and not args[-1].exists()
        with migration_source.read(old.state) as source:
            assert source.assets == original
    assert calls["seal"]["preview"] >= capacity.learner_size(source)
    stop = None
    stage = tmp_path / "stage"
    preview = migration.migrate(*args, stage=stage)
    migration.migrate(*args, preview["digest"], stage=stage)
    assert {"python_temp", "temp", "work"} <= calls["fresh_restore"].keys()
    stop = "current_restore"
    with pytest.raises(ValueError, match=stop):
        migration.migrate(args[-1], old.catalog, tmp_path / "next", estimate=True)
    assert calls[stop]["temp"] > 0 and "python_temp" in calls[stop]
    monkeypatch.setenv("SQLITE_TMPDIR", str(old.state))
    with pytest.raises(ValueError, match="scratch"):
        migration.migrate(*args, estimate=True)


def test_migration_forecast_charges_late_work_fixed_phases_and_real_peaks():
    from scripts.profile_report import migration_forecast
    from oeis_learn.migration_io import Progress

    phases = {name: dict(seconds=[10, 12]) for name in capacity.IMPORT_PHASES}
    phases["publication"] = dict(total=1000, completed=100, early=[10, 9], late=[1, 2])
    obs = dict(phases=phases, spent=80, resumed=True, excluded_operator_wait=120)
    volumes = {"disk": dict(free=500, reserve=50, conversion=400, next_save=460)}
    report = migration_forecast(obs, volumes)
    assert report["next_save"] == "insufficient" and report["conversion"] == "fit"
    assert report["upper_hours"] == pytest.approx((80+900+12*(len(phases)-1))/3600)
    assert report["remaining_upper_s"] < report["upper_hours"]*3600
    assert report["review"] and report["resumed"]
    volumes["disk"]["next_save"] = 430
    assert not migration_forecast(obs, volumes)["review"]
    phases["publication"]["total"] = 300000
    assert migration_forecast(obs, volumes)["review"]
    del phases["cold_restore"]
    assert migration_forecast(obs, volumes)["upper_hours"] is None
    phases["cold_restore"] = dict(seconds=[1])
    for bad in ([], [0], [float("nan")], [-1], [True]):
        phases["publication"]["late"] = bad
        assert migration_forecast(obs, volumes)["review"]
    # Estimates are diagnostics. They cannot abort an otherwise good chunk.
    assert Progress().forecast_fields(42) == {}
    progress = Progress()
    progress.forecast = report
    assert progress.forecast_fields(9999)["estimate_overrun_s"] > 0


def test_capacity_keeps_both_copies_during_maintenance_and_rotation():
    from scripts.profile_report import growth_forecast

    projection = capacity.compact_scenario(events=1025, templates=10, rollback=20, learner=4, prompts=5)
    sizes, data = projection["bytes"], projection["phases"]
    assert projection["groups"] == 9 and projection["shards"] == 2
    assert data["rotation"]["stage"] == sizes["stage"]
    assert data["rotation"]["work"] >= 4*sizes["image"] + 20 + 3*4 + 5 + 2*sizes["segments"]
    assert data["maintenance"]["work"] >= data["rotation"]["work"]
    rows = []
    for i in range(2):
        row = dict(growth=4, transient=6, per_unit={"active_hours": None}, free=100,
                   residual=0, categories={"stage": 4})
        rows.append(dict(run="r", build="b", policy="p", catalog="c", layout="sqlite", mix="m",
                         start=i, end=i+1, volumes={"d": row}))
    assert growth_forecast(rows, {"d": 0})["status"] == "unknown"
    assert growth_forecast(rows, {"d": 91})["status"] == "insufficient"


def test_progress_bounds_filesystem_work_and_rechecks_large_rows(tmp_path, monkeypatch, capsys):
    from pathlib import Path
    from oeis_learn import migration_io

    now = [10.]
    monkeypatch.setattr(migration_io.time, "monotonic", lambda: now[0])
    free = [1 << 30]
    reads = []

    def available(path):
        reads.append(path)
        return free[0]

    monkeypatch.setattr(capacity, "available", available)
    progress = migration_io.Progress()
    progress.guard = capacity.Guard({"work": tmp_path})
    for _ in range(1000):
        progress.debit("selection", 128)
        progress.debit("audit_rows", 128)
    progress.update(1000, 1000, final=True)
    assert not capsys.readouterr().err
    assert 2 < len(reads) < 40
    before = len(reads)
    now[0] += 2
    progress.debit("selection", 128)
    assert len(reads) == before + 1
    progress.debit("audit_rows", 1 << 20)
    assert progress.credit >= 0
    free[0] = 1
    with pytest.raises(ValueError, match="insufficient space"):
        progress.debit("audit_rows", 1 << 20)

    progress.root = tmp_path
    progress.scratch = tmp_path / "scratch"
    progress.scratch.mkdir()
    (progress.scratch / "work.sqlite").write_bytes(b"abc")
    progress.scratch_shards = 1100
    progress.shard_bytes = 2100
    progress.enabled = True
    scan = migration_io.os.scandir

    def bounded_scan(path):
        assert Path(path) != progress.scratch
        return scan(path)

    with monkeypatch.context() as m:
        m.setattr(migration_io.os, "scandir", bounded_scan)
        progress.begin("copy", events=2)
    row = json.loads(capsys.readouterr().err)
    assert row["scratch_bytes"] == 1103 and row["shard_bytes"] == 2100
    assert row["bytes_per_event"] == 1601.5


def test_cardinality_uses_admission_table_and_only_reuses_the_same_cut(monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import _native

    calls = []
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE audit_events(id INTEGER PRIMARY KEY);
            CREATE TABLE audit_profiles(id INTEGER PRIMARY KEY);
            CREATE VIEW historical_audits AS SELECT e.id,p.id FROM audit_events e LEFT JOIN audit_profiles p USING(id);
            INSERT INTO audit_events VALUES(1),(2);
        """)
        db.set_trace_callback(calls.append)
        assert capacity.audit_count(db) == 2
        assert [q for q in calls if "count(" in q] == ["SELECT count(*) FROM audit_events"]
        assert any(q[1] == "Count" for q in db.execute("EXPLAIN " + calls[-1]))
        source = SimpleNamespace(db=db, receipt={"generation": 1})
        visits = []

        def live(db):
            visits.append(db)
            return capacity.audit_count(db)

        monkeypatch.setattr(_native, "live_occurrences", live)
        assert capacity.live_count(source) == capacity.live_count(source) == 2
        assert visits == [db]
        db.execute("INSERT INTO audit_events VALUES(3)")
        assert capacity.live_count(source) == 3 and visits == [db, db]
        db.executescript("DROP VIEW historical_audits; ALTER TABLE audit_events RENAME TO historical_audits;")
        assert capacity.audit_count(db) == 3
