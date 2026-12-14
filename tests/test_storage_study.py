import os

from assessment.storage_study import account, budgets


def test_allocated_high_water_includes_wal_temp_and_rollback(tmp_path):
    root = tmp_path / "active"
    root.mkdir()
    for name in ("archive.sqlite", "archive.sqlite-wal", "checkpoint.pt.pending"):
        (root / name).write_bytes(b"x")
    old = tmp_path / "rollback"
    old.mkdir()
    (old / "prior").write_bytes(b"y")
    os.link(root / "archive.sqlite", old / "same")
    used = account([root, old])
    assert used[str(root.stat().st_dev)] == 4 * (old / "prior").stat().st_blocks * 512


def test_catchup_bounds_require_arrival_and_service_in_same_units():
    rows = [dict(size=100, arm="selective", workers=4, seconds=seconds, peak_bytes=1024,
                 stages={"sealing": 1, "verifying": 1}) for seconds in (2, 3, 4)]
    result = budgets(rows, 1000, 20, 10, 5, 5)
    assert result["can_catch_up"] and result["service_floor"] == 25
    assert result["bulk_seconds"] >= 40 and result["disk_bytes"] >= 10240
    assert result["pause_seconds"] >= 12
    assert not budgets(rows, 1000, 25, 10, 5, 5)["can_catch_up"]
    assert budgets(rows, 1000, None, 10, 5, 5)["can_catch_up"] is None


def test_interval_upper_bound_uses_admissions_including_failures():
    from assessment.storage_study import arrivals
    saved = [dict(save_generation=n, run_id="same", elapsed_seconds=2*n,
                  qualification_stop_reasons=dict(cap=n, mismatch=n**2)) for n in range(1, 4)]
    rate = arrivals(saved)
    assert rate["maximum"] == 3 and rate["intervals"] == 2
    assert rate["originals"] == 12


def test_held_out_and_maintenance_can_widen_budgets():
    rows = [dict(size=n, arm="selective", workers=4, seconds=t, stages={}, peak_bytes=2)
            for n, t in [(1000, 5), (1200, 12)]]
    result = budgets(rows, 1000, 110, 0, None, None,
                     maintenance=[dict(peak=400, clone=1, rollback=2, pause=10)])
    assert result["held_out_checked"] and not result["can_catch_up"]
    assert result["service_floor"] == 100 and result["disk_bytes"] == 500
    assert result["pause_seconds"] == 15
