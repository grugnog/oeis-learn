"""A diagnosis uses private inputs locally and never changes an acceptance outcome."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from fixtures.profile import live, published


def replays():
    for pair in range(6):
        for position in range(2):
            for block in range(17):
                # The second position has slower saves, regardless of arm.
                yield dict(pair=pair, position=position, arm=position ^ (pair % 2), repeat=17,
                           block=block, calibration=True, revision="private", driver="private", device=1,
                           mode="paced", schedule="private", options={}, offered_ids=[1], work_removed=1,
                           verdicts="private", roots={"membership": "private"}, version=3,
                           resolved=1098, reused=2004, pending=0, eligible=823, wall=10., cpu=2.,
                           routine=.1 + .1*position, final=.5, restore=.3 if pair else .6)


def test_pilot_separates_slots_from_arms_and_shutdown():
    from scripts.diagnose_storage import pilot_stats

    result = pilot_stats(list(replays()))
    assert result["runs"] == 204
    assert result["routine_pct"] == pytest.approx(1.5)
    assert result["shutdown_pct"] == pytest.approx(5)
    assert result["save"]["positions"] == [(100., 100.), (200., 200.)]
    assert result["restore"]["positions"] == [(300., 600.)]*2
    assert result["save"]["arms"] == (200., 200.)
    # Ties at the arm's p95 all count. Preserve both orders in chronological order.
    assert result["save"]["counts"] == [(0, 17)]*6
    assert result["restore"]["counts"] == [(17, 17)] + [(0, 0)]*5
    assert "private" not in str(result)


@pytest.mark.parametrize("bad", [None, {"block": 0}, {"revision": "other"}, {"final": 15.},
                                 {"wall": float("nan")}, {"routine": -1.}])
def test_no_diagnostic_from_broken_pilot(bad):
    from scripts.diagnose_storage import pilot_stats

    rows = list(replays())
    if bad:
        rows[-1].update(bad)
    else:
        rows.pop()
    with pytest.raises(ValueError):
        pilot_stats(rows)


def progress():
    for i in range(7):
        row = published(i * 600, i)
        row["verification"]["new_verdicts"] = 3000 + i*20
        row["training_metrics"]["optimizer_steps"] = 100 + min(i, 4)*10
        row["discovery_clock"]["save_stalls"] = 130 + 36*int(i >= 5)
        row["save_generation"] = 30 + int(i >= 5)
        yield row


def test_throughput_includes_stalls_and_never_credits_shutdown():
    from scripts.diagnose_storage import progress_stats

    rows = list(progress())
    # Final saved summaries omit live queue observations.
    final = published(4000, 8)
    del final["queued_by_stage"], final["worker_occupancy"]
    report = progress_stats([*rows, final])
    whole, late = report["whole"], report["late"]
    assert (whole["seconds"], whole["verdicts_h"], whole["steps_h"]) == (3600, 120, 40)
    assert (whole["saves"], whole["stalls"], whole["stall_pct"]) == (1, 36, 1)
    assert whole["stall_per_save"] == 36
    assert (late["seconds"], late["verdicts_h"], late["steps_h"]) == (1200, 120, 0)
    assert late["stall_pct"] == 3
    assert "private" not in str(report).lower()


def test_legacy_progress_cannot_substitute_reuses_or_checked_totals():
    from scripts.diagnose_storage import progress_stats

    rows = [live(i*20, i) for i in range(4)]
    report = progress_stats(rows)
    assert report["whole"]["steps_h"] == 180 and report["whole"]["verdicts_h"] is None
    assert report["whole"]["saves"] == 0
    assert report["whole"]["stall_per_save"] is None
    rows = list(progress())
    for row in rows:
        del row["verification"]["new_verdicts"]
    assert progress_stats(rows)["whole"]["verdicts_h"] is None


def test_disjoint_rate_windows_preserve_save_cost_in_primary_rate():
    from scripts.diagnose_storage import progress_stats

    # Nonzero initial counters and a save precisely at the boundary.
    rows = [live(t, steps, generation) for t, steps, generation in
            [(0, 10, 7), (3600, 110, 8), (7200, 210, 9), (10800, 300, 10)]]
    for row, stalls in zip(rows, (20, 80, 140, 500)):
        row["discovery_clock"]["save_stalls"] = stalls
    report = progress_stats(rows)
    first, late = report["earlier"], report["late"]
    assert first["steps_h"] == 100 and late["steps_h"] == 90
    assert first["saves"] == 2 and late["saves"] == 1
    assert first["stalls"] + late["stalls"] == report["whole"]["stalls"] == 480
    assert report["whole"]["steps_h"] == pytest.approx(290/3)
    assert late["steps_h_ex_stalls"] == 100
    assert first["steps_h_ex_stalls"] == pytest.approx(200*3600/(7200-120))
    assert progress_stats(rows[:2])["earlier"] is None
    rows[-1]["discovery_clock"]["save_stalls"] = 3740
    assert progress_stats(rows)["late"]["steps_h_ex_stalls"] is None


@pytest.mark.parametrize("change", ["settings", "clock", "reset", "session", "verification"])
def test_training_windows_do_not_cross_incompatible_reports(change):
    from scripts.diagnose_storage import progress_stats

    rows = list(progress())
    if change == "settings":
        rows[-1]["training_batch_size"] = 32
    elif change == "clock":
        rows[-1]["discovery_clock"]["scope"] = "other"
    elif change == "session":
        rows[-1]["worker_occupancy"]["session_start_ns"] = 30
    elif change == "reset":
        rows[-1]["training_metrics"]["optimizer_steps"] = 0
    else:
        rows[-1]["verification"]["new_verdicts"] = 5
    result = progress_stats(rows)
    assert result["segments"] == 2
    assert result["whole"]["seconds"] == 3000


def test_rate_window_uses_elapsed_time_and_longest_compatible_segment():
    from scripts.diagnose_storage import progress_stats

    rows = [live(t, n) for n, t in enumerate((0, 1, 2, 3, 30, 65, 72, 90))]
    rows[0]["run_id"] = "different"
    report = progress_stats(rows)
    assert report["segments"] == 2
    assert report["whole"]["seconds"] == 89
    assert report["late"]["seconds"] == 25
    assert report["late"]["steps_h"] == 2*3600/25
    assert progress_stats(rows[-2:])["late"] is None


def test_no_false_rate_from_missing_or_impossible_clock():
    from scripts.diagnose_storage import progress_stats

    for field, value in [("active_seconds", float("inf")), ("active_seconds", 0), ("save_stalls", 99999)]:
        rows = list(progress())[:2]
        rows[1]["discovery_clock"][field] = value
        with pytest.raises(ValueError):
            progress_stats(rows)


def test_read_only_cli_without_training_package(tmp_path):
    from fixtures.profile import inventory

    work = tmp_path / "oeis-storage-pilot.private"
    (work / "paced").mkdir(parents=True)
    (work / "paced/raw.jsonl").write_text("".join(json.dumps(r)+"\n" for r in replays()))
    (work / "summary.json").write_text(json.dumps({"save": {"samples_per_arm": 102}}))
    log = tmp_path / "progress"
    log.mkdir()
    sample = log / "private.jsonl"
    sample.write_text("".join(json.dumps(r)+"\n" for r in progress()))
    before = inventory(tmp_path)

    def run():
        return subprocess.run([sys.executable, "-BS", "-m", "scripts.diagnose_storage", "--latest-pilot",
                               "--progress", str(log)], cwd=Path(__file__).resolve().parents[1], capture_output=True,
                              text=True, env=dict(os.environ, HOME=str(tmp_path), PYTHONPATH=""), timeout=20)

    result = run()
    assert result.returncode == 0, result.stderr
    assert "204" in result.stdout and "Optimizer steps/h" in result.stdout and "1.50%" in result.stdout
    assert "Save stalls %" in result.stdout and "Stall s/save" in result.stdout
    assert "A/B p95" in result.stdout
    assert "private" not in (result.stdout+result.stderr).lower()
    assert inventory(tmp_path) == before
    sample.write_text("private invalid line\n")
    result = run()
    assert "204" in result.stdout and "unavailable" in result.stdout
    assert "private" not in (result.stdout+result.stderr).lower()
