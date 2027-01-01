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
    assert report["sample"]["reporting"]["method"] == "exact"
    assert report["sample"]["reporting"]["estimator_bytes"] == 0
    assert report["conversion"] in {"fit", "insufficient", "unknown"}
    assert report["volumes"] and report["next_save"] in {"fit", "insufficient", "unknown"}
    with pytest.raises(SystemExit):
        main([*args, "--preview"])


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_compact_estimate_prices_requested_stage_without_building_it(stopped_publication, tmp_path, monkeypatch,
                                                                   capsys, layout):
    old = stopped_publication
    target = tmp_path/"absent"
    snapshot = {p: p.read_bytes() for p in old.state.rglob("*") if p.is_file()}
    monkeypatch.setattr(migration, "_prepare", lambda *a, **kw: pytest.fail("ran preview"))
    monkeypatch.setattr(migration, "create_history", lambda *a, **kw: pytest.fail("priced expanded history"))
    args = ["migrate", "--state", str(old.state), "--catalog", str(old.catalog),
            "--destination", str(target/"new"), "--stage", str(target/"stage"), "--layout", layout,
            "--reserve-bytes", str(20*capacity.MIB), "--estimate"]
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["layout"] == layout and "digest" not in report
    assert not target.exists() and snapshot == {p: p.read_bytes() for p in old.state.rglob("*") if p.is_file()}
    assert report["sample"]["sampled_results"] == 5
    case = report["scenarios"]["central"]
    sizes = case["bytes"]
    assert sizes["learner"] == (old.state/"generation-00000002.pt").stat().st_size
    assert sizes["rollback"] == sum((old.state/name).stat().st_size for name in report["assets"])
    assert sizes["image"] == report["image_bytes"]["central"]
    assert case["events"] == case["results"] == case["last_group_rows"] == 5
    assert case["shards"] == int(layout == "parquet")
    assert report["uncertainty"] and report["conversion"] == report["next_save"] == "unknown"
    volume = report["volumes"][str(tmp_path.stat().st_dev)]
    assert volume["reserve"] >= 20*capacity.MIB and volume["upper_bound_bytes"] is None
    for kind in ("central", "upper"):
        peak = max(volume["conversion_bytes"][kind], volume["next_save_bytes"][kind])
        assert peak == volume["through_save_bytes"][kind]
        assert volume["through_save_margin_bytes"][kind] == volume["available_after_reserve"] - peak
    assert volume["phases"]["central"]["rollback_copy"] == sizes["after_install"]


def test_compact_estimate_charges_reuse_and_partial_groups_independently():
    # Keep the earlier 3bea6980 image as a check outside the new fit.
    inputs = dict(events=1724, results=689, templates=2003, rollback=14_884_864,
                  learner=3_526_656, prompts=729_088, shard_groups=2)
    sqlite = capacity.compact_scenario("sqlite", **inputs)
    hybrid = capacity.compact_scenario("parquet", **inputs)
    for case, image, indexes in ((sqlite, 5_738_496, 983_040), (hybrid, 2_789_376, 811_008)):
        sizes = case["bytes"]
        assert sizes["image"] == pytest.approx(image, rel=.10)
        assert sizes["indexes"] == pytest.approx(indexes, rel=.10)
        assert case["groups"] == 14 and case["last_group_rows"] == 60
        assert sizes["stage"] > sizes["image"] + sizes["segments"] + inputs["learner"]
        assert sizes["after_install"] == sizes["stage"] + sizes["installed"]
        assert sizes["after_save"] > sizes["after_install"] + sizes["recovery"]
        assert sizes["both_recoveries"] >= 2*sizes["recovery"]
        assert sizes["working"] == sizes["image"] + 98_304
        assert case["phases"]["seal"] == dict(preview=sizes["image"]+sizes["segments"]+sizes["manifest"],
                                                  stage=sizes["stage"])
        assert sum(case["phases"]["next_save"].values()) == sizes["after_save"] + sizes["journal"]
        stress = capacity.compact_scenario(case["layout"], low_sharing=True, **inputs)
        assert stress["results"] == 1724 and stress["bytes"]["image"] > sizes["image"]
    assert sqlite["shards"] == sqlite["bytes"]["segments"] == 0
    assert hybrid["shards"] == 7 and hybrid["bytes"]["segments"] >= 552_927
    partial = capacity.compact_scenario("parquet", group_rows=64, **dict(inputs, shard_groups=8))
    assert partial["groups"] == 27 and partial["last_group_rows"] == 60
    assert partial["shards"] == 4 and partial["last_shard_groups"] == 3
    assert partial["bytes"]["segments"] > hybrid["bytes"]["segments"]
    assert all(v["status"] == "unknown" for v in (sqlite, hybrid, partial))


@pytest.mark.parametrize("layout,events,tables,indexes,discovery,retained,peak", [
    ("sqlite",  9_061,  5_826, 1_227, 30_724_096, 206_917_632, 206_639_104),
    ("parquet", 9_061,  2_918, 1_006, 19_709_952, 159_764_480, 159_764_480),
    ("sqlite", 18_122, 11_135, 1_891, 57_057_280, 376_307_712, 376_029_184),
    ("parquet", 18_122, 4_047, 1_434, 30_535_680, 263_184_384, 262_905_856),
])
def test_compact_projection_against_nested_workstation_cuts(layout, events, tables, indexes,
                                                            discovery, retained, peak):
    # Allocated bytes from 5d47f928. The installed table inventory includes
    # its secondary indexes, the migration receipt lists each shard twice.
    templates, rollback, prompts = ((10_525, 66_306_048, 3_284_992) if events == 9_061 else
                                    (21_048, 126_615_552, 5_156_864))
    case = capacity.compact_scenario(layout, events=events, results=5_077, templates=templates,
                                     rollback=rollback, learner=3_526_656, prompts=prompts, shard_groups=2)
    sizes = case["bytes"]
    assert sizes["tables"] == 4096*tables and sizes["indexes"] == 4096*indexes
    assert sizes["template_keys"] == 4096*(121 if events == 9_061 else 239)
    manifest = 0 if layout == "sqlite" else (8192 if events == 9_061 else 16384)
    assert sizes["stage"] == sizes["recovery"] + prompts + manifest
    assert sizes["other"] == 81_920 + manifest
    assert sizes["image"] + sizes["segments"] + sizes["marker"] == pytest.approx(discovery, rel=.025)
    assert sizes["after_save"] == pytest.approx(retained, rel=.01)
    through = max(sum(v.values()) for k, v in case["phases"].items() if k not in ("rotation", "maintenance"))
    assert through >= peak and case["status"] == "unknown"
    assert not case["reuse_extrapolated"]


def test_workstation_census_preserves_uncertainty_across_geometry_and_skew():
    population = dict(events=29_970_545, results=3_540_593, templates=34_837_741, rollback=70_439_096_438,
                      learner=1_666_435_641, prompts=2_130_874_368)
    comparison = capacity.compact_scenario("parquet", **population, shard_groups=2)
    operator = capacity.compact_scenario("parquet", **population, shard_groups=8)
    stress = capacity.compact_scenario("parquet", **population, shard_groups=8, low_sharing=True)
    assert operator["groups"] == comparison["groups"] == 234_145
    assert operator["shards"] == 29_269 and comparison["shards"] == 117_073
    assert operator["last_group_rows"] == 113 and operator["last_shard_groups"] == 1
    for field in ("inventory", "after_save"):
        assert operator["bytes"][field] < comparison["bytes"][field]
    assert operator["bytes"]["segments"] <= comparison["bytes"]["segments"]
    margin = 439_933_403_136 - 43_993_340_314
    assert sum(operator["phases"]["restore"].values()) < margin < sum(stress["phases"]["restore"].values())
    assert operator["reuse_extrapolated"] and operator["status"] == stress["status"] == "unknown"
    many_keys = capacity.compact_scenario("parquet", **dict(population, templates=2*population["templates"]),
                                          shard_groups=8)
    assert many_keys["bytes"]["tables"] == operator["bytes"]["tables"]
    assert many_keys["bytes"]["template_keys"] > operator["bytes"]["template_keys"]


@pytest.mark.parametrize("rows,shard_groups,counts", [(2, 2, (3, 2)), (128, 8, (1, 1))])
def test_compact_estimate_routes_scratch_and_only_fails_on_definite_shortage(
        stopped_publication, tmp_path, rows, shard_groups, counts):
    old = stopped_publication
    with migration._read(old.state) as source:
        guard = capacity.guard_for(old.state, old.catalog, tmp_path/"new", tmp_path/"stage")
        disk = guard.devices["work"]
        for role in ("temp", "python_temp"):
            guard.devices[role] = role
            guard.volumes[role] = dict(guard.volumes[disk], roles=[role])
            guard.paths[role] = tmp_path
        guard.volumes[disk]["initial_free"] = guard.volumes[disk]["reserve"] + 1
        report = capacity.assess(source, old.catalog, guard, staged=True, layout="parquet",
                                 rows=rows, shard_groups=shard_groups)
    assert report["conversion"] == report["next_save"] == "insufficient"
    assert report["volumes"]["temp"]["conversion"] == "unknown"
    case = report["scenarios"]["central"]
    assert (case["groups"], case["shards"]) == counts
    assert report["volumes"]["python_temp"]["phases"]["central"]["restore"] == case["bytes"]["image"]
    assert report["volumes"]["temp"]["phases"]["central"]["index"] >= case["bytes"]["indexes"]


def test_compact_estimate_uses_global_result_count_and_reports_group_occupancy(catalog, tmp_path):
    from fixtures.format6 import stopped

    old = stopped(catalog, tmp_path, shared=130)
    report = migration.migrate(old.state, old.catalog, tmp_path/"new", stage=tmp_path/"stage",
                               layout="parquet", rows=1024, shard_groups=2, estimate=True)
    sample = report["sample"]
    assert sample["unseen"] and sample["max_result_fanout"] > 1
    assert sample["result_rows"] == 64
    central, stress = (report["scenarios"][k] for k in ("central", "upper"))
    assert central["results"] == 64 and stress["results"] == central["events"] == 130
    assert stress["group_rows"] <= central["group_rows"] < 1024
    assert central["group_occupancy"] == 130 / (1024*central["groups"])
    assert central["shard_occupancy"] == central["groups"] / (2*central["shards"])
    assert stress["bytes"]["after_save"] > central["bytes"]["after_save"]


def test_compact_scenario_never_infers_sharing_from_an_unknown_population():
    inputs = dict(templates=0, rollback=55, prompts=13, learner=16)
    for n in (0, 10):
        case = capacity.compact_scenario("parquet", events=n, results=None, **inputs)
        assert case["status"] == "unknown" and case["results"] == n
        assert case["groups"] == case["shards"] == int(bool(n))
        assert bool(case["bytes"]["segments"]) == bool(n)
    for bad in (dict(results=-1), dict(results=2), dict(rows=0), dict(shard_groups=True), dict(group_rows=129)):
        with pytest.raises(ValueError):
            capacity.compact_scenario("sqlite", **dict(inputs, events=1, results=1) | bad)


def test_estimated_reporting_keeps_old_keys_and_adds_registers(catalog, tmp_path):
    from fixtures.format6 import stopped

    old = stopped(catalog, tmp_path, optional=True)
    args = old.state, old.catalog, tmp_path/"new"
    options = dict(stage=tmp_path/"stage", estimate=True)
    exact = migration.migrate(*args, **options)
    estimated = migration.migrate(*args, **options, template_count="estimated")
    method = estimated["sample"]["reporting"]
    assert method["method"] == "hll-v1" and method["estimator_bytes"] > 0
    assert method["historical_key_bytes"] == exact["sample"]["template_bytes"] > 0
    device = str(tmp_path.stat().st_dev)
    before, after = (report["volumes"][device] for report in (exact, estimated))
    extra = method["estimator_bytes"] + method["transition_bytes"]
    assert after["next_save_bytes"]["central"] - before["next_save_bytes"]["central"] == 3 * extra
    assert after["source_pinned_bytes"] == sum((old.state/name).stat().st_blocks*512 for name in exact["assets"])
    assert after["maintenance_bytes"]["central"] > after["next_save_bytes"]["central"]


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
    monkeypatch.setattr(migration, "_index_history", cancel)
    with pytest.raises(KeyboardInterrupt):
        migration.migrate(old.state, old.catalog, dest, stage=stage)
    assert not dest.exists() and not stage.exists()
    with migration._read(old.state) as saved:
        assert saved.receipt["generation"] == 2


@pytest.mark.parametrize("length", [32, 5000])
@pytest.mark.parametrize("layout", [None, "parquet"])
def test_held_out_peak_and_following_save(catalog, tmp_path, length, layout):
    """Compare the device forecast to a real installation and its next save."""
    from concurrent.futures import ThreadPoolExecutor
    import shutil
    from threading import Event
    from fixtures.format6 import stopped
    from oeis_learn.run import Run
    from oeis_learn.state import RecoveryPoints
    from scripts.profile_report import storage_cut

    source = stopped(catalog, tmp_path, length=length)
    work = tmp_path / "volume"
    work.mkdir()
    args = source.state, source.catalog, work / "new"
    stage = work / "preview"
    settings = dict(stage=stage)
    if layout:
        pytest.importorskip("pyarrow.parquet")
        settings.update(layout=layout, rows=128, shard_groups=8)
    forecast = migration.migrate(*args, **settings, estimate=True)
    observations, free, boundaries = [], [], []
    stop = Event()

    def observe(phase=None):
        cut = storage_cut({"work": work})
        available = shutil.disk_usage(work).free
        observations.append(cut["allocated"])
        free.append(available)
        if phase:
            boundaries.append(dict(phase=phase, logical=cut["logical"], allocated=cut["allocated"],
                                   free=available, vanished=cut["vanished"]))
        return cut["allocated"]

    def sample():
        while not stop.wait(.01):
            observe()

    observe("before")
    pool = ThreadPoolExecutor(max_workers=1)
    reader = pool.submit(sample)
    try:
        preview = migration.migrate(*args, **settings, workers=1)
        stage_bytes = observe("sealed")
        applied = migration.migrate(*args, preview["digest"], stage=stage)
        assert applied["reconciled"] == preview["expected"]
        installed = observe("verified_install")
        peak = max(observations)
        with Run(source.catalog, args[-1], "cpu", fast_workers=1, solver_workers=1, check_workers=1) as run:
            version = run.writer.version
            run.update_learner(8, 8)
            assert run.writer.version == version + 1
            first_save_sample = len(observations)
            observe("trained")
        record = RecoveryPoints(args[-1]).record()[0]
        assert record["generation"] == 2 and record["summary"]["model_version"] == version + 1
        observe("retired")
    finally:
        stop.set()
        pool.shutdown()
        reader.result()

    volume = forecast["volumes"][str(work.stat().st_dev)]
    assert stage_bytes < installed <= peak <= volume["conversion_bytes"]["upper"]
    assert peak <= max(observations) <= volume["next_save_bytes"]["upper"]
    extra_save_bytes = max(observations[first_save_sample:]) - boundaries[-2]["allocated"]
    assert 0 <= extra_save_bytes <= volume["next_save_bytes"]["upper"]
    assert forecast["layout"] == (layout or "sqlite")
    assert bool(list(stage.rglob("*.parquet"))) == (layout == "parquet")
    assert forecast["scenarios"]["upper"]["bytes"]["journal"] > 0
    assert [cut["phase"] for cut in boundaries] == [
        "before", "sealed", "verified_install", "trained", "retired"]
    # Free space also reflects unrelated writes to the same device.
    assert min(free) <= min(cut["free"] for cut in boundaries)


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
    with migration._read(old.state) as source:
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
        with migration._read(old.state) as source:
            assert source.assets == original
    assert calls["seal"]["preview"] >= (old.state / "generation-00000002.pt").stat().st_size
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


def test_large_template_transfer_and_encodings(stopped_publication):
    from oeis_learn.migration_io import Progress
    old = stopped_publication
    with migration._read(old.state) as source, closing(sqlite3.connect(":memory:")) as db:
        target = closing(sqlite3.connect(":memory:"))
        db.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        db.execute("INSERT INTO proposal_templates VALUES(1,?,1)", ("λ"*3_000_000,))
        source.db = db
        progress = Progress()
        def stop(phase, size, **kw):
            assert phase == "proposal_templates"
            assert size >= 12_000_000
            raise ValueError("before template write")
        progress.check = stop
        with target as out:
            out.execute("CREATE TABLE proposal_templates(period,digest,generation)")
            with pytest.raises(ValueError, match="before template write"):
                migration._templates(source, out, progress)
            assert not out.execute("SELECT * FROM proposal_templates").fetchall()


def test_indexed_sample_counts_templates_layouts_and_history(stopped_publication, tmp_path):
    old = stopped_publication
    with migration._read(old.state) as source:
        sample = capacity._sample(source)
        assert sample["distinct_layouts"] == 2
        assert sample["expanded_history_bytes"] > 0 and sample["origin_bytes"] > 0
        db = source.db
        with closing(sqlite3.connect(":memory:")) as copy:
            db.backup(copy)
            source.db = copy
            copy.execute("INSERT INTO proposal_templates VALUES(1,zeroblob(5000000),1)")
            guard = capacity.guard_for(old.state, old.catalog, tmp_path / "new", None)
            result = capacity.assess(source, old.catalog, guard, staged=False)
            assert result["conversion"] == "unknown" and result["sample"]["template_bytes"] >= 5000000
            assert result["image_bytes"]["central"] > 10000000


def test_device_ceiling_includes_simultaneous_images_on_each_device():
    devices = dict(stage="main", work="main", preview="main", temp="sort", python_temp="scratch")
    budgets = capacity.event_budgets(devices, dict(main=6100, sort=1000, scratch=1100), 10, 100, 0, 0, True)
    assert budgets["main"]["next_save"] == dict(fixed_bytes=100, copies=6, bytes_per_event=100)
    # A compact preview retains the resumable database while independently
    # rebuilding and indexing a copy. Sealing renames the copy into the stage.
    assert budgets["main"]["index"]["copies"] == 4
    assert budgets["main"]["seal"]["copies"] == 2
    assert budgets["sort"]["index"]["bytes_per_event"] == 50
    assert budgets["scratch"]["restore"]["bytes_per_event"] == 110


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


def test_installed_sizing_includes_small_files_and_both_commit_markers(tmp_path):
    from scripts.evidence_pilot import _checkpoint_bytes

    recovery = tmp_path / "recovery"
    recovery.mkdir()
    with closing(sqlite3.connect(recovery/"head")) as db:
        db.execute("CREATE TABLE evidence_objects(kind,payload)")
    for name in ("one.commit", "two.commit", "first.parquet", "second.parquet", "learner"):
        (recovery/name).write_bytes(b"x")
    data = _checkpoint_bytes(tmp_path, tmp_path/"stage", dict(work="head"))
    assert data["segment_count"] == data["segments"] == 2
    for kind, pattern in (("image", "head"), ("segments", "*.parquet"), ("commits", "*.commit")):
        assert data["allocated"][kind] == sum(p.stat().st_blocks*512 for p in recovery.glob(pattern))
    assert data["recovery"]["allocated"] == sum(data["allocated"].values()) + (recovery/"learner").stat().st_blocks*512


def test_peak_keeps_readable_siblings_when_proc_access_is_denied(tmp_path, monkeypatch):
    from pathlib import Path
    from scripts import storage_peak

    if not Path("/proc/self/fd").is_dir():
        pytest.skip("Linux scratch observer")
    root, proc = tmp_path/"trial", tmp_path/"proc"
    root.mkdir()
    (root/"image").write_bytes(b"image")
    for pid in ("1", "2", "3"):
        task = proc/pid/"task"/pid
        task.mkdir(parents=True)
        (task/"children").write_text("2 3" if pid == "1" else "")
    (proc/"2/fd").symlink_to("/proc/self/fd")
    (proc/"thread-self").symlink_to(proc/"1/task/1")
    monkeypatch.setattr(storage_peak, "_PROC", proc)
    real_iterdir = Path.iterdir

    def restricted(path):
        if path in (proc/"3/fd", proc/"3/task"):
            raise PermissionError(13, "Permission denied", str(path))
        return real_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", restricted)
    with (root/"journal").open("wb") as scratch:
        scratch.write(b"scratch")
        scratch.flush()
        (root/"journal").unlink()
        row = storage_peak.capture({"trial": root}, 1)[str(root.stat().st_dev)]
        assert row["proc_gaps"] == ["children_denied", "fd_denied"]
        assert row["files"] == 2 and row["logical"] == len(b"image") + len(b"scratch")
    (proc/"thread-self").unlink()
    row = storage_peak.capture({"trial": root}, 1)[str(root.stat().st_dev)]
    assert row["proc_gaps"] == ["children_unavailable"] and row["files"] == 1


def test_peak_charges_open_scratch_once_and_keeps_simultaneous_totals(tmp_path):
    import os
    from scripts.storage_peak import capture, observe

    if not os.path.isdir("/proc/self/fd"):
        pytest.skip("Linux scratch observer")
    key = str(tmp_path.stat().st_dev)
    old, scratch = tmp_path/"source", tmp_path/"scratch"
    old.mkdir()
    scratch.mkdir()
    image = old/"archive.sqlite"
    image.write_bytes(b"a" * 16384)
    alias = old/"second"
    alias.hardlink_to(image)
    cost = image.stat().st_blocks * 512
    root = dict(source=old, scratch=scratch)
    with (scratch/"journal").open("wb") as fd:
        fd.seek(131072)
        fd.write(b"x")
        fd.flush()
        allocated = os.fstat(fd.fileno()).st_blocks * 512
        before = capture(root, os.getpid())[key]
        assert before["allocated"] == cost + allocated
        assert before["logical"] == 16384 + 131073
        (scratch/"journal").unlink()
        with os.fdopen(os.dup(fd.fileno()), "wb"):
            removed = capture(root, os.getpid())[key]
            assert removed["deleted"] == allocated
            assert removed["categories"]["open_deleted"]["allocated"] == allocated
            assert sum(group["allocated"] for group in removed["categories"].values()) == removed["allocated"]
            assert removed["allocated"] == before["allocated"]
            assert removed["logical"] == before["logical"]
    assert capture(root, os.getpid())[key]["deleted"] == 0
    with observe(root) as (mark, result):
        mark("copy")
        current = scratch/"partial"
        current.write_bytes(b"b" * 16384)
        mark("restore")
        current.unlink()
    assert result["copy"][key]["peak"]["allocated"] == cost*2
    assert result["restore"][key]["additional"] == 0
    assert result["restore"][key]["last"]["allocated"] == cost


def test_split_checkpoint_inventory_charges_repeated_ranges_and_two_slots(catalog, tmp_path, monkeypatch):
    from oeis_learn.evaluation import CurrentArchive
    from scripts.evidence_pilot import _checkpoint_bytes

    root = catalog({"A000001": [(i, i) for i in range(30)]})
    base, stage = tmp_path/"state", tmp_path/"stage"
    stage.mkdir()
    (stage/"sealed").write_bytes(b"stage")
    with CurrentArchive(root, base) as session:
        points = session.points
        points.split = True
        session.db.execute("CREATE TABLE measurements(value BLOB)")
        session.db.execute("CREATE INDEX measured ON measurements(value)")
        session.db.execute("INSERT INTO measurements VALUES(zeroblob(360000))")
        for _ in range(3):
            session.publish({}, {}, lambda: 0)
        original = type(points).work_paths
        def repeated(instance, row):
            paths = original(instance, row)
            return [*paths, paths[-1]]
        monkeypatch.setattr(type(points), "work_paths", repeated)
        image = _checkpoint_bytes(base, stage, points.head)
        assert image["image"] >= 720000
        if image["indexes"] is not None:
            assert image["indexes"]["measured"] >= 360000
        assert image["stage"]["allocated"] == (stage/"sealed").stat().st_blocks*512
        paths = points.work_paths(points.head)
        assert len(paths) > len(set(paths))
        assert image["allocated"]["image"] == sum(p.stat().st_blocks*512 for p in set(paths))
        assert [row["generation"] for row in image["copies"]] == [3, 2, 1]
        assert image["copies"][0]["discovery"] == image["discovery_bytes"]
        assert image["copies"][0]["slot"] != image["copies"][1]["slot"]
        assert image["copies"][2]["shared"] > 0
        assert sum(row["additional"] for row in image["copies"]) == image["recovery"]["allocated"]
        fallback = points.learner_path(points.history()[-2][1])
        saved = fallback.rename(tmp_path/"original")
        fallback.hardlink_to(points.learner_path(points.head))
        with pytest.raises(ValueError, match="dependent recovery pair"):
            _checkpoint_bytes(base, stage, points.head)
        saved.replace(fallback)
        paths[-1].unlink()
        with pytest.raises(ValueError, match="range"):
            _checkpoint_bytes(base, stage, points.head)


def test_capacity_keeps_both_copies_during_maintenance_and_rotation():
    from scripts.profile_report import growth_forecast

    data = capacity._phases(100, 20, 4, 5, True, journal=10)
    # Stage, live file, two recovery images and the in-progress replacement
    # coexist until verification. Keep the prior learner images as well.
    assert data["rotation"]["stage"] == 109
    assert data["rotation"]["work"] >= 4*100 + 20 + 3*4 + 5 + 10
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
