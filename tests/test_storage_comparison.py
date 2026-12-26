"""Controlled changes qualify the estimator independently of workstation timing."""

import math
from pathlib import Path
import runpy

import pytest

from scripts.compare_storage import paired


def trials(factor=1.0, *, count=12, reference=1.0, tail=False):
    for pair in range(count):
        for arm in range(2):
            ratio = factor(pair) if callable(factor) else factor
            value = reference * (ratio if arm else 1)
            yield dict(pair=pair, arm=arm, position=arm ^ (pair % 2), stratum="mature/burst",
                       build="control", value=[value]*10 if tail else value)


@pytest.mark.parametrize(("factor", "decision"), [
    (1, "within margin"), (.97, "improved"), (1.03, "within margin"), (1.06, "regression"),
    (lambda p: .90 if p % 2 else 1.1, "inconclusive"),
    (lambda p: 1.15 if p % 3 else .85, "inconclusive"),
])
def test_wall(factor, decision):
    assert paired(list(trials(factor)), "wall")["decision"] == decision


def test_probe():
    probe = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                               "specs/010-reduce-discovery-storage/timing_probe.py"))
    rows = list(trials(lambda p: .97 + p * .005))
    logs = [[math.log(r["value"]) for r in rows if r["arm"] and r["pair"] % 2 == i] for i in range(2)]
    result = paired(rows, "wall")
    assert (result["ratio"], *result["orders"], result["upper"]) == pytest.approx(probe["estimate"](logs))


def test_rate_direction_and_zero():
    assert paired(list(trials(1.01)), "checks_hour")["decision"] == "improved"
    assert paired(list(trials(.93)), "steps_hour")["decision"] == "regression"
    assert paired(list(trials(0)), "steps_hour")["decision"] == "regression"
    assert paired(list(trials(reference=0)), "steps_hour")["decision"] == "inconclusive"
    assert paired(list(trials(0)), "cpu")["decision"] == "inconclusive"


def test_tail_samples_and_blocks():
    rows = list(trials(1.06, tail=True))
    assert paired(rows, "restore")["decision"] == "regression"
    for row in rows:
        row["value"] = [1]*9 + [20 if row["arm"] else 10]
    result = paired(rows, "save")
    assert result["ratio"] == result["lower"] == 2 and result["samples_per_arm"] == 120
    rows[-1]["value"].pop()
    assert paired(rows, "save")["decision"] == "inconclusive"
    assert paired(list(trials()), "point_cold")["decision"] == "inconclusive"


def test_invalid_and_unbalanced():
    rows = list(trials())
    for invalid in (rows[1:], rows + rows[:1], rows[:-4], [*rows[:-1], dict(rows[-1], build="other")],
                    [dict(rows[0], stratum="fresh"), *rows[1:]], [dict(rows[0], value=math.nan), *rows[1:]],
                    [dict(rows[0], position=1), *rows[1:]]):
        assert paired(invalid, "wall")["decision"] == "inconclusive"
    assert paired(list(trials(1.06, count=6)), "wall", calibration=True)["decision"] == "inconclusive"
    assert paired(list(trials(.93, count=6)), "wall", calibration=True)["decision"] == "inconclusive"
    assert paired(list(trials(count=6)), "wall", calibration=True)["decision"] == "within margin"


def test_strata_cannot_mask_a_mature_regression():
    mature = list(trials(1.06))
    fresh = [dict(row, stratum="fresh/burst") for row in trials(.8)]
    assert paired(mature, "wall")["decision"] == "regression"
    assert paired(fresh + mature, "wall")["decision"] == "inconclusive"


def observation(position, pair, *, timed):
    thirds = [dict(seconds=1., checks=1, steps=1) for _ in range(3)]
    return dict(pair=pair, arm=position ^ (pair % 2), position=position, block=0,
                stratum="burst/1/time" if timed else "burst/1/work", build="control",
                start="pinned", schedule="pinned", device=1, mode="burst", final_steps=2, clock_resolution=1e-9,
                duration=3. if timed else None, demand_exhausted=False,
                demand=[1, 2], offered_ids=[1, 2], work_added=2, work_removed=2,
                pending=0, parked=0, pending_visible=0, failed=0, checked=4, reused=1,
                resolved=3, steps=3, backlog=0, save_ids=[32, 99], saves=[.1, .2], routine=.1,
                verdicts="v", roots={"membership": "m", "learning": str(position)},
                replay={"membership": "m", "learning": str(position)}, wall=4., cpu=.5,
                children=.1, process=.8, tree_cpu=.9, cleanup=.2, restore=.2, maint_done=True,
                thirds=thirds)


def test_trial_rate_window_and_own_order_replay():
    from scripts.compare_storage import reduce_stratum

    rows = [observation(i, pair, timed=True) for pair in range(6) for i in range(2)]
    spec = dict(mode="burst", duration=3., reads=False)
    def assess():
        return reduce_stratum(rows, spec, count=12, repeat=1, calibration=True)
    assert assess()["pass"]
    rows[-1]["thirds"][-1]["steps"] = 0
    assert not assess()["pass"]
    rows[-1]["demand_exhausted"] = True
    assert "demand" in assess()["reason"]
    rows[-1]["demand_exhausted"] = False
    rows[-1]["replay"]["learning"] = "other"
    assert "replay" in assess()["reason"]


def test_incomplete_tails_block_good_scalars():
    from scripts.compare_storage import reduce_stratum
    rows = [observation(i, pair, timed=False) for pair in range(12) for i in range(2)]
    spec = dict(mode="burst", duration=None, reads=False)
    result = reduce_stratum(rows, spec, count=12, repeat=1, calibration=False)
    assert result["metrics"]["wall"]["decision"] == "within margin"
    assert not result["pass"] and "100" in result["metrics"]["save"]["reason"]


def test_tails_resample_whole_blocks_and_preserve_order():
    # Each order contains one slow block. Drawing neither slow block
    # happens much more than 5% of the time, even with 120 operations.
    rows = list(trials(lambda p: 2 if p < 2 else 1, tail=True))
    result = paired(rows, "donor_warm")
    assert result["ratio"] == 2 and result["lower"] == 1 and result["decision"] == "inconclusive"
    assert paired(list(trials(1, count=6, tail=True)), "restore", calibration=True)["decision"] == "inconclusive"


def test_missed_pilot_requires_resolution_and_a_new_design_is_independent():
    failed = list(trials(1.06, count=6))
    fixed = list(trials(1, count=6))
    observed = [paired(rows, "wall", calibration=True)["decision"] for rows in (failed, fixed, failed)]
    assert observed == ["inconclusive", "within margin", "inconclusive"]


@pytest.mark.serial
@pytest.mark.parametrize(("depth", "mode", "duration"), [(0, "paced", None), (10, "burst", 5.)])
def test_end_to_end_cpu_control(tmp_path, depth, mode, duration):
    import os
    import sys
    from scripts.profile_storage import observe, THREADS

    tests = str(Path(__file__).resolve().parent)
    pythonpath = os.pathsep.join(filter(None, (tests, os.environ.get("PYTHONPATH"))))
    env = dict(os.environ, **dict.fromkeys(THREADS, "1"), PYTHONHASHSEED="0", PYTHONPATH=pythonpath)
    row = observe(sys.executable, tmp_path, dict(depth=depth, mode=mode, duration=duration, reads=bool(depth)), env)
    assert row["resolved"] == 1098 and row["reused"] == 2004 and row["eligible"] == 823
    assert row["roots"] == row["replay"]
    assert row["roots"]["membership"] == "3ef8d989e9255060986927aec382ac6522a4b044b4c516c4fdb8461b2c704720"
    assert row["steps"] == 3 and row["final_steps"] > 0
    assert row["work_added"] == row["work_removed"] == 99
    assert row["save_ids"][1] > row["save_ids"][0]
    assert row["maint_done"] and row["cleanup"] > 0
    assert row["retained_saves"] == int(bool(depth))
    assert row["tree_cpu"] > row["cpu"] > 0
    if duration:
        assert sum(t["seconds"] for t in row["thirds"]) == pytest.approx(duration)
    else:
        assert sum(t["checks"] for t in row["thirds"]) == 1098
        assert sum(t["steps"] for t in row["thirds"]) == 3
    for read in row["reads"].values():
        assert read["cold"] > 0 and len(read["warm"]) == 8 and min(read["warm"]) > 0
