"""Controlled changes qualify the estimator independently of workstation timing."""

import math
from pathlib import Path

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


def test_paired_bounds_preserve_both_orders():
    # One order has three ratios of 1 and three of 4. The other is constant.
    # The number of 4s drawn with replacement is Binomial(6, 1/2), with
    # 5th and 95th percentiles of 1 and 5. Each 4 multiplies the overall
    # geometric mean by 4**(1/12).
    rows = list(trials(lambda pair: (1, .25, 4, .25)[pair % 4]))
    result = paired(rows, "wall")
    assert result["orders"] == pytest.approx([2, .25])
    assert result["ratio"] == pytest.approx(2**(-1/2))
    assert result["lower"] == pytest.approx(2**(-5/6))
    assert result["upper"] == pytest.approx(2**(-1/6))
    assert result["decision"] == "inconclusive"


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
    thirds = [dict(seconds=1. if timed else 4/3, checks=1, steps=1) for _ in range(3)]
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


def test_process_accounting_and_real_save_samples():
    from scripts.compare_storage import _metrics
    from scripts.profile_workload import storage_work_errors

    row = dict(observation(0, 0, timed=False), independent_cpu=1.1, exit_cpu=.2, startup_cpu=.1,
               after_cpu=.2, stop=.25, independent_restore=99, save_ids=[1, 2, 3],
               saves=[.1, .08, .12], cleanup=.25, final=.12)
    assert not storage_work_errors(row)
    charge = dict(process_cpu_ns=500000000, shifted_cpu_ns=10000000, charged_cpu_ns=510000000)
    measured = dict(row, coordination=charge, helper_start_ns=1200, helper_stop_ns=10001200)
    assert not storage_work_errors(measured)
    for key in charge:
        assert storage_work_errors(dict(measured, coordination=dict(charge, **{key: charge[key]+10})))
    assert _metrics(dict(duration=None, reads=False), [row])["save"] == [.1, .08]
    for change in (dict(cpu=.6), dict(tree_cpu=1.), dict(independent_cpu=.89), dict(after_cpu=None),
                   dict(children=math.nan), dict(exit_cpu=-.01), dict(final=.25), dict(stop=.1),
                   dict(saves=[.1, .08, math.inf]), dict(independent_restore=None)):
        assert storage_work_errors(dict(row, **change)), change


def test_same_entry_probe_uses_a_fixed_page_and_distinct_distractors():
    from fixtures.storage_replay import donor_program
    programs = [donor_program(i) for i in range(10064)]
    assert len(set(programs)) == 10064
    for extra in (1, 100, 10000):
        assert [donor_program(i) for i in range(64 + extra)][:64] == programs[:64]


def read_rows(pairs, repeat, extra=100):
    for pair in range(pairs):
        for pos in range(2):
            arm = pos ^ (pair % 2)
            # A large change and a reversal across orders. Keep all blocks.
            scale = (2 if pair % 2 == 0 else .5) if arm else 1
            for block in range(repeat):
                yield dict(pair=pair, position=pos, arm=arm, block=block, stratum=f"read/{extra}",
                           extra=extra, start="a"*64, build="same", clock_resolution=1e-9,
                           reads={key: dict(keys="b"*64, result=digit*64, fanout=64+extra,
                                            cold=int(500*scale), restore=int(400*scale), first=int(100*scale),
                                            warm=[int(100*scale)]*8,
                                            loads=[dict(metadata=0, payload=1, queries=2) for _ in range(9)])
                                  for key, digit in (("point", "c"), ("donor", "d"))})


@pytest.fixture(scope="module")
def read_evidence():
    from scripts.compare_storage import reduce_stratum

    review = dict(training={k: dict(point=0, donor=16, submissions=376) for k in ("reference", "candidate")},
                  review="Private read cost investigation")
    for phase, pairs in (("calibration", 6), ("comparison", 12)):
        review[phase] = {}
        for extra in (1, 100, 10000):
            rows = list(read_rows(pairs, 17, extra))
            review[phase][f"read/{extra}"] = reduce_stratum(
                rows, {"extra": extra}, count=12, repeat=17, calibration=phase == "calibration")
    return review


@pytest.mark.parametrize(("calibration", "pairs"), [(True, 6), (False, 12)])
def test_read_tails_are_diagnostic_in_both_study_phases(calibration, pairs, read_evidence):
    result = read_evidence["calibration" if calibration else "comparison"]["read/100"]
    assert result["pass"]
    assert set(result["metrics"]) == {"point_cold", "point_warm", "donor_cold", "donor_warm"}
    for name, metric in result["metrics"].items():
        cold = name.endswith("_cold")
        assert metric["decision"] == "diagnostic only" and metric["unit"] == "ns"
        assert metric["samples_per_arm"] == pairs*17*(1 if cold else 8)
        assert metric["reference"] == (500 if cold else 100)
        assert metric["observed"] == 2*metric["reference"]
        assert metric["ratio"] == metric["lower"] == metric["upper"] == 2
        assert metric["orders"] == [2, .5]

    # A diagnostic result cannot turn a failed SC-005 check into a pass.
    for name in ("save", "restore"):
        values = [dict(row, value=row["value"]*2) for row in trials(1.06, count=pairs, tail=True)]
        decision = paired(values, name, calibration=calibration)["decision"]
        assert decision == ("inconclusive" if calibration else "regression")


def test_read_blocks_cannot_mix_sizes_or_pool_warm_and_cold():
    from scripts.compare_storage import reduce_stratum
    spec = {"extra": 100}
    rows = list(read_rows(6, 1))
    def reduce():
        return reduce_stratum(rows, spec, count=12, repeat=1, calibration=True)
    result = reduce()
    assert not result["pass"]
    assert result["metrics"]["point_cold"]["samples_per_arm"] == 6
    assert result["metrics"]["donor_warm"]["samples_per_arm"] == 48
    for metric in result["metrics"].values():
        assert metric["decision"] == "inconclusive" and metric["required_samples_per_arm"] == 100
        assert metric["ratio"] == metric["observed"]/metric["reference"] == 2
        assert metric["lower"] == metric["upper"] == 2
    read = rows[-1]["reads"]["donor"]
    for key, change in (("warm", [0]*8), ("fanout", 163), ("cold", math.nan), ("restore", 501),
                        ("first", 101), ("loads", read["loads"][:-1]), ("warm", [20]*8)):
        before = read[key]
        read[key] = change
        assert reduce()["decision"] == "inconclusive"
        read[key] = before
    read["loads"][0].update(payload=65, queries=65)
    assert reduce()["decision"] == "regression"
    read["loads"][0].update(payload=1, queries=2)
    for key in ("keys", "result"):
        before = read[key]
        read[key] = "e"*64
        assert reduce()["decision"] == "regression"
        read[key] = before
    rows.pop()
    assert reduce()["decision"] == "inconclusive"


def test_sustained_deadline_splits_work_and_keeps_the_drain():
    from fixtures.storage_replay import cutoff, windows
    from scripts.compare_storage import _valid_flow
    flow = [[0, 0., .1, .8], [1, 0., .8, 1.9], [2, 0., 1.9, 3.9], [3, 0., 3.9, 5.]]
    points = [(100.6, 2, 1), (101.9, 4, 2), (102.2, 5, 2), (103.8, 6, 3), (105., 8, 4)]
    row = dict(flow=flow, wall=6., duration=3., offered_ids=list(range(4)), mode="burst",
               thirds=windows(points, 100., 6., 3.), cutoff=cutoff(flow, 3.), demand_exhausted=False,
               resolved=8, steps=4, drain_checks=3, drain_steps=2, drain=3.)
    assert row["cutoff"] == dict(due=4, entered=3, completed=2, owned=1, waiting=1, future=0)
    assert [p["checks"] for p in row["thirds"]] == [2, 2, 1]
    assert _valid_flow(row, 4)
    for change in (dict(drain_checks=4), dict(drain_steps=-1), dict(drain=.1),
                   dict(cutoff=dict(row["cutoff"], owned=0)), dict(mode="paced"),
                   dict(flow=flow[:-1]), dict(flow=flow[:2] + flow[1:3])):
        assert not _valid_flow(dict(row, **change), 4)
    assert cutoff(flow, 6.)["completed"] == 4
    assert cutoff(flow, .8)["entered"] == 1
    assert sum(t["checks"] for t in windows(points, 100., 6., None)) == 8


def test_missing_matrix_arms_and_ages_never_calibrate(tmp_path):
    from scripts.profile_storage import workloads
    from scripts.compare_storage import assess_matrix
    complete = workloads(3., 20, stopped=True)
    assert len(complete) == 19
    for key in ("burst/0/time", "paced/1/work", "burst/10/time", "read/10000", "paced/stopped/time"):
        short = complete.copy()
        del short[key]
        result = assess_matrix(tmp_path, dict(version=3, strata=short, seconds=3., waves=20,
                                             repeat=17, stopped="pin", pairs=12), calibration=True)
        assert not result["pass"] and "strata" in result["reason"]
    assert not assess_matrix(tmp_path, dict(version=1, strata={"old": {}}), calibration=True)["pass"]


def test_stopped_fixture_pin_covers_catalog_workload_and_recovery(tmp_path):
    from scripts.profile_storage import stopped_pin, copy_stopped
    origin, trial = tmp_path / "original", tmp_path / "trial"
    for name in ("catalog", "state"):
        (origin / name).mkdir(parents=True)
        (origin / name / "file").write_bytes(b"durable")
    trial.mkdir()
    (origin / "fits.json").write_text("[]")
    pin = stopped_pin(origin)
    copy_stopped(origin, trial, pin)
    (trial / "state/file").write_bytes(b"altered")
    assert stopped_pin(origin) == pin
    for name in ("catalog/file", "state/file", "fits.json"):
        path = origin / name
        saved = path.read_bytes()
        path.write_bytes(b"changed")
        assert stopped_pin(origin) != pin
        path.write_bytes(saved)


def test_throughput_scout_never_passes_a_gate():
    from scripts.profile_storage import throughput_result
    row = dict(observation(0, 0, timed=True), duration=3., mode="paced", depth=0,
               flow=[[1, 0, 0., 1.1], [2, .125, 1.2, 3.3]], drain_checks=0, drain_steps=0,
               cutoff=dict(due=2, entered=2, completed=1, owned=1, waiting=0, future=0),
               saves=[.1, .1, .2], save_ids=[1, 2, 3], drain=1., accelerator="hip",
               first_update=.4, resolved=3, checked=4, completions=[[400000000+i*10**9, 1, 1] for i in range(3)])
    result = throughput_result(row, 2)
    assert result["diagnostic"] and "pass" not in result
    # This two-offer example has no independent durable evidence.
    assert "invalid roots" in result["issues"]
    assert result["checks_hour"] == result["late_steps_hour"] == 3600
    assert result["save_samples"] == 2 and result["remaining_at_cutoff"] == 1
    assert throughput_result(dict(row, demand_exhausted=True), 2)["issues"]
    assert throughput_result(dict(row, pending=1), 2)["issues"]
    row["thirds"][0]["steps"] = 0
    row["thirds"][1]["steps"] += 1
    assert "empty reference window" in throughput_result(row, 2)["issues"]


def test_reference_rates_preflight_pairs_and_reduction(tmp_path):
    import json
    from unittest.mock import patch
    from scripts import profile_storage as profile
    from scripts.compare_storage import assess_rates, assess_matrix

    def record(python, path, spec, env):
        n = spec["waves"]
        calls.append((spec["mode"], spec["depth"], n))
        ids = list(range(n))
        paced = spec["mode"] == "paced"
        row = dict(observation(0, 0, timed=True), mode=spec["mode"], depth=spec["depth"],
                   device=tmp_path.stat().st_dev, revision="control", accelerator="hip", held_out=False,
                   demand=ids, offered_ids=ids, work_added=n, work_removed=n, resolved=16*n, checked=16*n,
                   reused=0, first_update=.25, steps=n,
                   completions=[[400000000*i+250000000, 16, 1] for i in ids], learning="l", rng="r", pid=3, independent_restore=4,
                   flow=[[i, .125*i if paced else 0., .4*i, .4*i+.25] for i in ids],
                   routine_windows=[[.4*k-.14, .4*k-.04] for k in (n//3, 2*n//3)],
                   cutoff=dict(due=n, entered=8, completed=7, owned=1, waiting=n-8, future=0),
                   wall=n*.4+1, drain=n*.4-2, drain_steps=n-7, drain_checks=(n-7)*16,
                   thirds=[dict(seconds=1, checks=16*k, steps=k) for k in (2, 3, 2)],
                   saves=[.1, .1, .2], save_ids=[1, 2, 3], final=.2, stop=.2, exit_cpu=.1,
                   independent_cpu=1., startup_cpu=.1, after_cpu=.2, helper_start_ns=10, helper_stop_ns=20,
                   coordination=dict(charged_cpu_ns=500000000, process_cpu_ns=500000000, shifted_cpu_ns=0,
                                     worker_cpu_ns=10, inclusive_cpu_ns=500000010),
                   start_counts=dict(new_verdicts=spec["depth"]*128), retained_saves=int(bool(spec["depth"])))
        from scripts.profile_workload import LEARNER_DIGESTS, work_cut
        row.update(ownership=[[400000000*i+j, i, kind] for i in ids
                              for j, kind in enumerate(("fresh", "visible", "release"))],
                   queue=[1]*n, training_queue=[[0, [], False]], pending_training=[], learn_due=False,
                   closing_work=dict.fromkeys(("ready", "leased", "parked", "pending_checks", "pending_layouts",
                   "pending_visible", "pending_audits", "pending_repairs", "oldest_age", "inflight", "ready_fits"), 0))
        row.update(save_ns=[100000000, 100000000, 200000000], restore_ns=200000000,
                   final_steps=n-2*n//3, eligible=16, pairs=384*n, programs=n, positions=n*24,
                   fuel=500*n, resident_hits=0, limits="d"*64, execution_target=1024, guest_calls=24*n,
                   restored="c"*64, final_cut="c"*64)
        row["start_counts"].update(generation=0, version=0, learning_step=0)
        row["roots"] = row["replay"] = dict(generation=n, membership="a"*64, evidence="b"*64, learning="c"*64)
        row["owned_cut"] = work_cut(row)
        proof = dict(dict.fromkeys(LEARNER_DIGESTS, "a"*64), version=n)
        observed = profile.observed_install(build, path, env)
        row.update(proof, learner_replay=proof.copy(), delivery_order="b"*64, observed=observed,
                   restored_install=observed, revision=build["revision"], reads={})
        if broken and spec["depth"] == 10:
            row["demand_exhausted"] = True
        return row

    calls = []
    out = tmp_path / "rates"
    build = fake_install("a"*40, "hip")
    with patch.object(profile, "build", return_value=build), patch.object(profile, "observe", record):
        broken = True
        stopped = profile.probe_rates(tmp_path / "bad", 3., 9, "hip", 12, paired=True)
        assert len(calls) == 6 and stopped["reason"] == "incomplete preflight"
        assert not (tmp_path / "bad" / "raw.jsonl").exists()
        calls.clear()
        broken = False
        report = profile.probe_rates(out, 3., 9, "hip", 12, paired=True)
    assert calls[:6] == [(mode, d, n) for mode, n in (("paced", 9), ("burst", 12)) for d in (0, 1, 10)]
    assert calls[6:] == [case for case in calls[:6] for _ in range(12)]
    assert report["diagnostic"] and report["rates_stable"] and "pass" not in report
    assert len(report["strata"]) == 6 and len(report["preflight"]) == 6
    for result in report["preflight"]:
        assert math.isclose(result["routine_in_window"], .2 if result["mode"] == "paced" else .1)
    assert all(m["pairs"] == 6 and m["orders"] == [1., 1.]
               for case in report["strata"].values() for m in case["metrics"].values())
    design = json.loads((out / "design.json").read_text())
    assert not assess_matrix(out, design, calibration=True)["pass"]
    assert assess_rates(out, design) == report
    assert not assess_rates(out, dict(design, burst_waves=9))["rates_stable"]
    raw = out / "raw.jsonl"
    rows = raw.read_text().splitlines()
    def fake_drain(line):
        row = json.loads(line)
        row["thirds"] = [dict(seconds=1, checks=1, steps=1) for _ in range(3)]
        return json.dumps(dict(row, drain_checks=row["resolved"]-3, drain_steps=row["steps"]-3))

    bad = json.loads(rows[1])
    bad["restored_install"] = {"private": "value"}
    raw.write_text("\n".join([rows[0], json.dumps(bad), *rows[2:]]))
    unmatched = assess_rates(out, design)
    assert unmatched["where"] == dict(stratum="paced/0/time", pair=0, arm=1, block=0)
    assert "restore" in unmatched["reason"] and "private" not in repr(unmatched)
    raw.write_text("\n".join(map(fake_drain, rows)))
    incorrect = assess_rates(out, design)
    assert not incorrect["rates_stable"]
    assert all("completion mismatch in third" in case["reason"] for case in incorrect["strata"].values())
    preflight = out / "preflight" / "raw.jsonl"
    original = preflight.read_text()
    for name, value in (("learner_replay", None), ("save_ids", [1, 4, 99]), ("ownership", []),
                        ("roots", {}), ("clock_resolution", 0)):
        preflight.write_text("\n".join(json.dumps(dict(json.loads(s), **{name: value}))
                                        for s in original.splitlines()))
        assert not assess_rates(out, design)["rates_stable"], name
    preflight.write_text(original)
    raw.write_text("\n".join(rows[:-1]))
    assert not assess_rates(out, design)["rates_stable"]
    (out / "preflight" / "raw.jsonl").write_text("")
    assert "preflight" in assess_rates(out, design)["reason"]
    from scripts.compare_storage import paired_only
    assert paired_only(out)["decision"] == "inconclusive"
    raw.write_text("\n".join(rows))
    ratios = paired_only(out)
    assert ratios["paired_only"] and not ratios["preflight_verified"] and "pass" not in ratios
    assert ratios["strata"] == {k: v["metrics"] for k,v in report["strata"].items()}


@pytest.mark.serial
@pytest.mark.parametrize("periodic", [False, True])
def test_sustained_control_reopens_genuine_history_and_reconciles_the_tail(tmp_path, periodic):
    import sys
    from scripts.profile_storage import live_env, observe
    from scripts.profile_workload import storage_work_errors
    from scripts.compare_storage import _valid_flow

    spec = dict(mode="burst", waves=6, duration=.001, depth=1, reads=False)
    row = observe(sys.executable, tmp_path, dict(spec, periodic=periodic), live_env())
    assert [bool(w) for w in row["settlement_windows"]] == [periodic, periodic]
    assert row["start_counts"]["new_verdicts"] == 8 * 16
    assert row["resolved"] == 6 * 16 and row["steps"] >= 6
    assert row["cutoff"]["completed"] < 6 and _valid_flow(row, 6)
    if periodic:
        late = row["settlement_windows"][1]
        for bad in (None, late[::-1], [late[0], row["wall"]+1]):
            assert not _valid_flow(dict(row, settlement_windows=[row["settlement_windows"][0], bad]), 6)
    assert not _valid_flow(dict(row, routine_windows=row["routine_windows"][::-1]), 6)
    assert row["roots"] == row["replay"] and len(row["save_ids"]) == 3
    assert row["coordination"]["inclusive_cpu_ns"] > row["cpu"] * 1e9
    assert row["coordination"]["charged_cpu_ns"] == round(row["cpu"] * 1e9)
    assert not storage_work_errors(row)


@pytest.mark.serial
def test_cold_readers_reopen_the_same_entry_and_its_real_checkpoint(tmp_path):
    import sys
    from scripts.compare_storage import _reader_error
    from scripts.profile_storage import live_env, reader_cut, reader_observation

    env = live_env()
    reader_cut(sys.executable, tmp_path, 1, env)
    sample = reader_observation(sys.executable, tmp_path, 1, env)
    sample["stratum"] = "read/1"
    assert _reader_error(sample, sample, 1) is None
    for record in sample["reads"].values():
        assert record["fanout"] == 65
        assert record["restore"] > 0 and record["first"] > 0
        assert record["cold"] == record["restore"] + record["first"]
        assert len(record["loads"]) == 9
        assert len(record["warm"]) == 8 and min(record["warm"]) > 0


def test_incomplete_tails_block_good_scalars():
    from scripts.compare_storage import reduce_stratum
    rows = [observation(i, pair, timed=False) for pair in range(12) for i in range(2)]
    spec = dict(mode="burst", duration=None, reads=False)
    result = reduce_stratum(rows, spec, count=12, repeat=1, calibration=False)
    assert result["metrics"]["wall"]["decision"] == "within margin"
    assert not result["pass"] and "100" in result["metrics"]["save"]["reason"]


@pytest.mark.parametrize("error", ["steps", "checks", "fraction", "unequal", "missing", "clock"])
def test_identical_bad_throughput_windows_cannot_calibrate(error):
    from scripts.compare_storage import reduce_stratum

    timed = error not in ("missing", "clock")
    rows = [observation(i, pair, timed=timed) for pair in range(6) for i in range(2)]
    for row in rows:
        first, _, last = row["thirds"]
        if error in ("steps", "checks"):
            last[error] += 1  # More work before the cutoff than after drain.
        elif error == "fraction":
            last["steps"] = .5
        elif error == "unequal":
            first["seconds"], last["seconds"] = 1.9, .1  # Total still matches.
        elif error == "missing":
            first["checks"] = 0
        else:
            last["seconds"] = 2.
    spec = dict(mode="burst", duration=rows[0]["duration"], reads=False)
    report = reduce_stratum(rows, spec, count=12, repeat=1, calibration=True)
    assert report.get("decision") == "inconclusive" and "thirds" in report["reason"]


def test_tails_resample_whole_blocks_and_preserve_order():
    # Each order contains one slow block. Drawing neither slow block
    # happens much more than 5% of the time, even with 120 operations.
    rows = list(trials(lambda p: 2 if p < 2 else 1, tail=True))
    result = paired(rows, "donor_warm")
    assert result["ratio"] == 2 and result["lower"] == 1 and result["upper"] == 2
    assert result["decision"] == "diagnostic only"
    assert paired(rows, "save")["decision"] == "inconclusive"
    assert paired(list(trials(1, count=6, tail=True)), "restore", calibration=True)["decision"] == "inconclusive"


def test_missed_pilot_requires_resolution_and_a_new_design_is_independent():
    failed = list(trials(1.06, count=6))
    fixed = list(trials(1, count=6))
    observed = [paired(rows, "wall", calibration=True)["decision"] for rows in (failed, fixed, failed)]
    assert observed == ["inconclusive", "within margin", "inconclusive"]


def test_replay_shares_only_consecutive_draws_between_publications(catalog, tmp_path):
    from contextlib import closing
    from random import Random
    from unittest.mock import patch
    from fixtures.publication import SHORT, evaluated
    from fixtures.storage_replay import Trace
    from oeis_learn import _native, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    trace = Trace()
    trace.snapshot = snapshot
    from oeis_learn.learning import Learner
    rng = Random(455)
    trace.pin(Learner("cpu"), rng, 0)
    version = 0
    first, repeat = (publication.prepare(*evaluate(i)) for i in (1, 2))
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = {}
        for page in (first, repeat, None):
            withdraw = (ids[SHORT],) if page is None else ()
            trace.actions.append(("publish", page, withdraw))
            ids = publisher.publish(page, withdraw=withdraw)
            for sizes in ((8,), (1, 1), (2,)):
                trace.actions.append(("learn", rng.getstate(), sizes, version))
                view = publisher.training()  # independent full rebuild on every ticket
                ticket, _ = view.sample_batch(rng, sizes, version)
                assert view.apply(ticket, version, lambda: None)
                version += 1
        expected = publisher.verify()

    original = publication.Publisher.training
    with patch.object(publication.Publisher, "training", autospec=True, side_effect=original) as load:
        assert trace.replay(":memory:") == expected
        assert load.call_count == 3  # even redelivery without a generation change must invalidate


@pytest.mark.parametrize("opening", [0, 1_000_000])
def test_trace_counts_only_new_work_and_uses_the_indexed_counter(opening):
    from contextlib import closing
    from random import Random
    import sqlite3
    from types import SimpleNamespace
    from fixtures.storage_replay import Trace

    with closing(sqlite3.connect(":memory:")) as db:
        # Deliberately no verdict table. An empty archive has no counter row yet.
        db.execute("CREATE TABLE evaluation_counts(key TEXT PRIMARY KEY, n INTEGER NOT NULL)")
        if opening:
            db.execute("INSERT INTO evaluation_counts VALUES('new_verdicts',?)", (opening,))

        def publish(batch, **_):
            db.execute("INSERT INTO evaluation_counts VALUES('new_verdicts',?) "
                       "ON CONFLICT(key) DO UPDATE SET n=n+excluded.n", (batch,))
            return batch

        def learn():
            run.training_metrics["optimizer_steps"] += 1
            run.writer.version += 1

        publisher = SimpleNamespace(snapshot="catalog", publish=publish)
        run = SimpleNamespace(archive=SimpleNamespace(db=db, publisher=publisher),
                              writer=SimpleNamespace(version=87), training_metrics={"optimizer_steps": 33},
                              learning_rng=Random(0), update_learner=learn)
        trace = Trace()
        assert trace.epoch == 1
        trace.attach(run)
        assert publisher.publish(7) == 7
        publisher.publish(0)
        run.update_learner()
        publisher.publish(5)
        assert [p[1:] for p in trace.points] == [(7, 0), (7, 0), (7, 1), (12, 1)]
        assert trace.actions[2][-1] == 87  # Replay still needs the absolute model version.
        db.execute("DELETE FROM evaluation_counts")
        with pytest.raises(ValueError, match="reset"):
            publisher.publish(1)


def test_live_diagnostic_rejects_mismatched_work_and_uses_whole_save_intervals():
    from scripts.profile_storage import summarize_live

    row = dict(wall=10., cpu=7., restore=3., peak_bytes=900, image_bytes=100, recovery_bytes=700,
               training=dict(steps=10, fresh=20, chain="original"), save_ns=[10**9]*5)
    trial = dict(row, wall=8., image_bytes=80, recovery_bytes=560)
    result = summarize_live(row, trial)
    assert result["steps_hour"] == 4500 and result["checks_hour"] == 9000
    assert result["save_seconds"] == 5 and result["image_bytes"] == 80
    for change in (dict(training=dict(row["training"], chain="changed")),
                   dict(training=dict(row["training"], fresh=19)), dict(save_ns=[1]*4)):
        with pytest.raises(ValueError):
            summarize_live(row, dict(trial, **change))


def test_live_space_charges_indexes_and_counts_repeated_assets_once(tmp_path):
    import hashlib
    import json
    import sqlite3
    from contextlib import closing
    from scripts.profile_storage import live_space

    recovery = tmp_path / "recovery"
    pages = recovery / "pages"
    pages.mkdir(parents=True)
    image = recovery / ("a" * 64)
    with closing(sqlite3.connect(image)) as db:
        db.execute("CREATE TABLE proposals_seen(id BLOB PRIMARY KEY, digest BLOB)")
        db.execute("CREATE INDEX by_digest ON proposals_seen(digest)")
        page = db.execute("PRAGMA page_size").fetchone()[0]
    learner = recovery / ("b" * 64)
    learner.write_bytes(b"learner")
    for n in range(1, 6):
        data = json.dumps(dict(generation=n, work=image.name, learner=learner.name)).encode()
        (recovery / f"{n:016}-{hashlib.sha256(data).hexdigest()}.commit").write_bytes(data)
    (recovery / "model-old.pt").write_bytes(b"old model")
    block = pages / "block"
    block.write_bytes(b"compressed")
    (pages / "alias").hardlink_to(block)
    (tmp_path / "current.sqlite").write_bytes(b"work")
    (tmp_path / "cache.sqlite").write_bytes(b"cache")
    result = live_space(tmp_path)
    assert result["allocated"]["ranges"] == block.stat().st_blocks * 512
    assert result["allocated"]["images"] == image.stat().st_blocks * 512
    assert result["allocated"]["learners"] == learner.stat().st_blocks * 512
    assert result["allocated"]["models"] > 0 and result["allocated"]["cache"] > 0
    tables = result["tables"]
    if tables is not None:
        assert tables["proposals_seen"] == {"table": page, "indexes": 2*page}
        assert sum(sum(item.values()) for item in tables.values()) == image.stat().st_size
    assert live_space(tmp_path, fallback=True)["tables"] is None
    (recovery / "alias").symlink_to(image)
    with pytest.raises(ValueError, match="indirect"):
        live_space(tmp_path)


@pytest.mark.serial
def test_live_trial_through_five_real_checkpoints(tmp_path):
    import sys
    from scripts.profile_storage import measure, live_env, summarize_live

    reference = None
    for variant in ("original", "combined-parallel", "split"):
        root = tmp_path / variant
        root.mkdir()
        row = measure(sys.executable, root, "live", env=live_env(),
                      settings=dict(variant=variant, repeats=1, updates=1))
        if reference is None:
            reference = row
        result = summarize_live(reference, row)
        assert result["steps_hour"] > 0 and result["checks_hour"] > 0
        assert row["training"]["attempts"] == 80 and row["training"]["steps"] >= 5
        assert row["recovery_bytes"] > 0 and row["image_bytes"] > 0
        assert all(x > 0 for x in row["save_ns"])
        assert len(row["checkpoint_phases"]) == 5
        assert all("verify_ranges" in phases for phases in row["checkpoint_phases"][2:])
        assert sum(row["outside_save_ns"].values()) + sum(row["save_ns"]) == round(row["wall"] * 1e9)
        allocation = row["space"]["allocated"]
        if variant == "split":
            assert not allocation.get("images")
            assert all("verify_ranges" in phases for phases in row["checkpoint_phases"])
        else:
            # The preceding image can be smaller than the current one.
            import json
            saved = root / "state" / "recovery"
            images = [saved / json.loads(p.read_bytes())["work"] for p in sorted(saved.glob("*.commit"))[-2:]]
            assert images[0] != images[1]
            assert allocation["images"] == sum(p.stat().st_blocks * 512 for p in images)
        assert row["space"]["allocated"]["ranges"] > 0
        assert row["space"]["allocated"]["models"] > 0


@pytest.mark.serial
@pytest.mark.parametrize(("depth", "mode", "duration"), [(0, "paced", None), (10, "burst", 5.)])
def test_end_to_end_cpu_control(tmp_path, depth, mode, duration):
    import os
    import sys
    from scripts.profile_storage import observe, THREADS
    from fixtures.storage_replay import _digest

    tests = str(Path(__file__).resolve().parent)
    pythonpath = os.pathsep.join(filter(None, (tests, os.environ.get("PYTHONPATH"))))
    env = dict(os.environ, **dict.fromkeys(THREADS, "1"), PYTHONHASHSEED="0", PYTHONPATH=pythonpath)
    row = observe(sys.executable, tmp_path, dict(depth=depth, mode=mode, duration=duration, reads=bool(depth)), env)
    assert row["resolved"] == 1098 and row["reused"] == 2004 and row["eligible"] == 823
    assert row["roots"] == row["replay"]
    # The physical inventory is part of the snapshot. SQLite writers can
    # encode identical fixture rows differently. Check the exact recipients
    # and eligible IDs on every host, including the late and sparse cases.
    shifted = [f"A{i+1:06}" for i in range(1, 97)]
    identity = [f"A{i+1000:06}" for i in range(1000)]
    assert row["recipients"] == _digest(shifted + identity + ["A003000", "A003001"])
    eligible = [entry for i, entry in enumerate(shifted, 1) if i % 4]
    eligible.extend(entry for i, entry in enumerate(identity) if i % 4)
    assert row["members"] == _digest(eligible + ["A003001"])
    if row["inventory"] == "f4e44fc0a0a226df03db1d1b1dff174d6b9962c25b7058e0dc587a15d4025395":
        assert row["roots"]["membership"] == "3ef8d989e9255060986927aec382ac6522a4b044b4c516c4fdb8461b2c704720"
    assert row["steps"] == 3 and row["final_steps"] > 0
    assert row["work_added"] == row["work_removed"] == 99
    assert row["save_ids"][1] > row["save_ids"][0]
    assert row["maint_done"] and row["cleanup"] > 0
    assert row["retained_saves"] == int(bool(depth))
    assert row["tree_cpu"] > row["cpu"] > 0
    assert row["independent_restore"] and row["independent_cpu"] >= row["tree_cpu"] - .00001
    assert row["stop"] >= row["final"] > 0
    from scripts.profile_workload import storage_work_errors
    assert not [e for e in storage_work_errors(row) if "demand" not in e]
    if duration:
        assert sum(t["seconds"] for t in row["thirds"]) == pytest.approx(duration)
    else:
        assert sum(t["checks"] for t in row["thirds"]) == 1098
        assert sum(t["steps"] for t in row["thirds"]) == 3
    for read in row["reads"].values():
        assert read["cold"] > 0 and len(read["warm"]) == 8 and min(read["warm"]) > 0


def test_pilot_progress_after_each_durable_block(tmp_path, monkeypatch, capsys):
    import json
    from scripts import profile_storage

    monkeypatch.setattr(profile_storage, "measure", lambda *args: {"wall": 1.23})
    ticks = iter(range(0, 250, 10))
    monkeypatch.setattr(profile_storage.time, "monotonic", lambda: next(ticks))
    output = tmp_path / "pilot"
    profile_storage.pilot(output, "paced", repeat=2)
    rows = [json.loads(line) for line in (output / "raw.jsonl").read_text().splitlines()]
    messages = capsys.readouterr().err.splitlines()
    assert len(rows) == len(messages) == 24
    assert "1/24 " in messages[0] and "24/24 " in messages[-1]
    assert "230s left" in messages[0] and "0s left" in messages[-1]


@pytest.mark.parametrize("repeat", [2, 16, 17])
def test_pilot_operation_counts(tmp_path, monkeypatch, repeat):
    import json
    from scripts import profile_storage, compare_storage

    def measure(*_):
        row = observation(0, 0, timed=False)
        row.update(revision="rev", options={}, version=3, eligible=2, final=.2)
        return row

    monkeypatch.setattr(profile_storage, "measure", measure)
    output = tmp_path / "pilot"
    profile_storage.pilot(output, "burst", repeat=repeat)
    path = output / "raw.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(rows) == 12 * repeat
    report = compare_storage.pilot_report(output)
    assert report["wall"]["samples_per_arm"] == report["cpu"]["samples_per_arm"] == 6
    for metric, value in (("save", .1), ("restore", .2)):
        result = report[metric]
        assert result["samples_per_arm"] == 6 * repeat
        if repeat < 17:
            assert result["decision"] == "inconclusive" and result["required_samples_per_arm"] == 100
            assert "ratio" not in result
        else:
            assert result["decision"] == "within margin"
            assert result["reference"] == result["observed"] == value
    # Losing the last block from every arm still leaves a balanced but incomplete pilot.
    path.write_text("".join(json.dumps(row) + "\n" for row in rows if row["block"] < repeat-1))
    assert compare_storage.pilot_report(output)["decision"] == "inconclusive"


def test_legacy_pilot_requires_same_mode_throughout(tmp_path):
    import json
    from scripts.compare_storage import pilot_report

    rows = [dict(observation(pos, pair, timed=False), calibration=True, driver="driver",
                 revision="rev", options={}, version=3, eligible=2, block=block)
            for pair in range(6) for pos in range(2) for block in range(2)]

    def report():
        (tmp_path / "raw.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        return pilot_report(tmp_path)

    assert report()["save"]["samples_per_arm"] == 12
    last = rows[-1]
    for change in (dict(mode="paced"), dict(revision="private"), dict(roots=dict(membership="")),
                   dict(cpu=True), dict(resolved=-1), dict(wall=None), dict(repeat=2, block=False)):
        rows[-1] = dict(last, **change)
        result = report()
        assert result["decision"] == "inconclusive" and "private" not in repr(result)
        assert result["where"] == dict(stratum="burst", pair=5, arm=0, block=1)


@pytest.mark.parametrize("case", ["reuse", "build", "stale", "failure", "latency", "live", "hip", "hip-calibrate", "hip-trace", "hip-retry",
                                  "hip-combined", "hip-partial", "hip-managed", "storage-only", "storage-failure", "held-out",
                                  "rehearse", "long", "long-failure", "invalid", "extra"])
def test_podman_cpu_pilot(tmp_path, case):
    import json
    import os
    import subprocess
    import sys
    import zipfile

    repo = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    env = dict(os.environ, PATH=str(tmp_path)+os.pathsep+os.environ["PATH"], HOME=str(tmp_path),
               OEIS_HIP_IMAGE="pinned" if case == "stale" else "", CASE=case, REVISION=revision,
               REAL_PYTHON=sys.executable)
    podman = tmp_path / "podman"
    podman.write_text(r"""#!/bin/bash
set -eu
echo "$*" >> "$HOME/calls"
if [[ $1 == --runtime=crun ]]; then shift; fi
case "$1" in
  image)
    if [[ "$4" == '{{.Id}}' ]]; then
      echo sha256:abc
    elif [[ "$CASE" == stale ]]; then
      echo wrong
    elif [[ "$5" == oeis-learn:storage-comparison ]]; then
      exit 1
    elif [[ "$5" == oeis-learn:storage-pilot && ! -f $HOME/built ]]; then
      exit 1
    elif [[ "$CASE" == build && "$5" == oeis-learn:hip ]]; then
      exit 1
    else
      echo "$REVISION"
    fi ;;
  build) touch "$HOME/built" ;;
  run)
    while [[ "$1" != --entrypoint ]]; do
      if [[ "$1" == --mount && "$2" == *,dst=/out ]]; then
        target=${2#type=bind,src=}
        target=${target%,dst=/out}
      fi
      shift
    done
    [[ "$2" == /bin/bash && "$3" == abc && "$4" == -ec ]]
    /bin/bash -ec "${5//\/out/$target}" "${@:6}" ;;
  *) exit 1 ;;
esac
""")
    python = tmp_path / "python3"
    python.write_text(r"""#!/bin/bash
echo "$*" >> "$HOME/calls"
if [[ "$1" == -B ]]; then exec "$REAL_PYTHON" "$@"; fi
if [[ "$2" == scripts.profile_storage ]]; then
    echo "running pilot"
    if [[ "$CASE" == failure ]]; then exit 23; fi
elif [[ "$2" == scripts.storage_workstation && ( "$CASE" == hip-partial || "$CASE" == storage-failure || "$CASE" == long-failure ) ]]; then
    exit 17
else
    echo '{"summary":true}'
fi
""")
    for tool in (python, podman):
        tool.chmod(0o755)
    args = {"latency": ["--latency"], "live": ["--live"], "hip": ["--hip-throughput"],
            "hip-calibrate": ["--hip-calibrate"], "hip-trace": ["--hip-trace"], "invalid": ["--typo"],
            "extra": ["--latency", "extra"]}.get(case, [])
    combined = case in ("hip-combined", "hip-partial", "hip-managed")
    compare = combined or case in ("storage-only", "storage-failure", "held-out", "rehearse")
    synthetic = case in ("long", "long-failure")
    if synthetic:
        args = ["--long-positions", "2048", "401000"]
        env.update(OEIS_RUN="/unused/save", OEIS_CATALOG="/unused/catalog")
        if case == "long":
            (tmp_path/"scratch").mkdir()
            env["OEIS_STORAGE_ROOT"] = str(tmp_path/"scratch")
    if compare:
        args = ["--hip-trace", "--compare-format6"] if combined else ["--compare-format6"]
        if case in ("held-out", "rehearse"):
            args.append("--"+case)
        archive = tmp_path/"oeis-state"
        catalog = tmp_path/("managed catalog" if case == "hip-managed" else "oeis-corpus-001")
        for name, files in (("oeis-state", ["archive.sqlite", "writer.lock"]),
                            (catalog.name, ["inventory.sqlite", "snapshot.json"])):
            folder = tmp_path/name
            folder.mkdir()
            for f in files:
                (folder/f).touch()
        if case == "hip-managed":
            (archive/"launch.json").write_text(json.dumps(dict(
                state=str(archive), history=str(archive/"history"), catalog=str(catalog))))
        env.pop("OEIS_RUN", None)
        env.pop("OEIS_CATALOG", None)
    if case == "hip-retry":
        args = ["--hip-calibrate"]
        for file in ("design.json", "raw.jsonl"):
            (tmp_path/file).touch()
        env["OEIS_STORAGE_RETRY"] = str(tmp_path)
    proc = subprocess.run(["bash", str(repo / "scripts/pilot-storage.sh"), *args], cwd=tmp_path,
                          capture_output=True, text=True, env=env, timeout=15)
    if case in ("invalid", "extra"):
        assert proc.returncode == 2 and "Usage" in proc.stderr and not (tmp_path / "calls").exists()
        return
    calls = (tmp_path / "calls").read_text()
    if case == "stale":
        assert proc.returncode and "does not match" in proc.stderr and "run --rm" not in calls
        return
    assert ("build --build-arg OEIS_CODE_REVISION=" + revision in calls) == (case == "build" or compare or synthetic)
    assert "--userns=keep-id" in calls and "dst=/state" not in calls
    assert ("--device" in calls) == case.startswith("hip")
    for name in ("scripts", "tests"):
        assert f"src={repo}/{name},dst=/opt/oeis-learn/{name},readonly" in calls
    assert "PYTHONPATH=/opt/oeis-learn/tests" in calls
    if synthetic:
        work, = Path(env.get("OEIS_STORAGE_ROOT", tmp_path)).glob("oeis-storage-long-positions.*")
        assert "--target storage-comparison" in calls and "--network=none" in calls
        assert "dst=/source" not in calls and "dst=/catalog" not in calls and "/unused" not in calls
        assert [s for s in calls.splitlines() if s.startswith("-m scripts.")] == [
            f"-m scripts.storage_workstation {work}/comparison --long-positions 2048 401000"]
        expected = 17 if case == "long-failure" else 0
        assert proc.returncode == expected, proc.stderr
        with zipfile.ZipFile(work/"review.zip") as review:
            assert json.loads(review.read("status.json")) == dict(storage_exit=expected, trace_exit=None)
        return
    if compare:
        assert "--target storage-comparison" in calls
        storage, *others = [line for line in calls.splitlines()
                            if line.removeprefix("--runtime=crun ").startswith("run --rm ")]
        assert f"src={tmp_path}/oeis-state,dst=/source,readonly" in storage
        assert f"src={catalog},dst=/catalog,readonly" in storage
        assert "--device" not in storage and "--network=none" in storage
        mode = "hip-trace" if combined else "compare-format6"
        work, = tmp_path.glob(f"oeis-storage-{mode}.*")
        invocations = [line for line in calls.splitlines() if line.startswith("-m scripts.")]
        extra = " --"+case if case in ("held-out", "rehearse") else ""
        assert invocations[0] == f"-m scripts.storage_workstation {work}/comparison --compare /source /catalog"+extra
        if combined:
            trace, = others
            assert "dst=/source" not in trace and "dst=/catalog" not in trace and "--device" in trace
            assert len(invocations) == 2 and "--trace-groups --accelerator hip --waves 240" in invocations[1]
        else:
            assert not others and len(invocations) == 1
        expected = 17 if case in ("hip-partial", "storage-failure") else 0
        assert proc.returncode == expected, proc.stderr
        with zipfile.ZipFile(work/"review.zip") as review:
            assert json.loads(review.read("status.json")) == dict(storage_exit=expected, trace_exit=0 if combined else None)
        return
    assert "dst=/source" not in calls and "dst=/catalog" not in calls
    if case.startswith("hip"):
        assert proc.returncode == 0, proc.stderr
        assert "--runtime=crun run" in calls and "--device /dev/kfd" in calls and "--group-add=keep-groups" in calls
        mode = "hip-calibrate" if case == "hip-retry" else case
        work, = tmp_path.glob(f"oeis-storage-{mode}.*")
        flags = ("--throughput --accelerator hip" if case == "hip" else
                 "--rate-calibration --accelerator hip --seconds 36 --waves 336 --burst-waves 576")
        if case == "hip-retry":
            for file in ("design.json", "raw.jsonl"):
                assert f"src={tmp_path}/{file},dst=/previous/{file},readonly" in calls
            flags += " --continue-from /previous"
        if case == "hip-trace":
            flags = "--trace-groups --accelerator hip --waves 240"
        assert f"-m scripts.profile_storage {work}/trial {flags}" in calls.splitlines()
        return
    if case == "live":
        assert proc.returncode == 0, proc.stderr
        work, = tmp_path.glob("oeis-storage-live.*")
        assert f"-m scripts.profile_storage {work}/trial --live-trial --repeat 2" in calls.splitlines()
        assert not any(line.startswith("-m scripts.compare_storage ") for line in calls.splitlines())
        assert not list(tmp_path.glob("oeis-storage-pilot.*"))
        return
    work, = tmp_path.glob("oeis-storage-pilot.*")
    repeat = 17 if case == "latency" else 2
    assert f"-m scripts.profile_storage {work}/paced --repeat {repeat}" in calls.splitlines()
    assert "running pilot" in (work / "pilot.log").read_text()
    if case == "failure":
        assert proc.returncode == 23 and not (work / "summary.json").exists()
    else:
        assert proc.returncode == 0, proc.stderr
        assert (work / "summary.json").read_text().strip() == '{"summary":true}'


def test_reconstruct_rate_from_completion_receipts():
    from fixtures.storage_replay import completions, windows
    from scripts.compare_storage import completion_error

    points = [(21., 100, 1), (21.5, 100, 2), (22., 200, 3), (23., 300, 4), (24., 301, 5)]
    row = dict(completions=completions(points, 20.), wall=4.5, duration=3.,
               thirds=windows(points, 20., 4.5, 3.), resolved=301, steps=5,
               drain_checks=101, drain_steps=2, first_update=1.)
    assert [(p["checks"], p["steps"]) for p in row["thirds"]] == [(0, 0), (100, 2), (100, 1)]
    assert not completion_error(row)
    # Same totals and a seemingly stable rate for every third.
    diluted = dict(row, thirds=[dict(seconds=1, checks=1, steps=1)]*3, drain_checks=298)
    assert "third" in completion_error(diluted)
    for bad in ([], row["completions"][::-1], [[-1, 301, 5]], [[10, True, 0]], [[5000000000, 301, 5]]):
        assert completion_error(dict(row, completions=bad))
    fixed = dict(row, thirds=windows(points, 20., 4.5, None), duration=None, drain_checks=0, drain_steps=0)
    assert not completion_error(fixed)
    fixed["thirds"][0]["seconds"] += .001
    assert completion_error(fixed)


def test_learner_proof_covers_each_state_and_own_order():
    from scripts.profile_workload import learner_error
    keys = ("learning", "optimizer", "rng", "draws", "next_step", "torch_rng")
    proof = dict.fromkeys(keys, "a"*64)
    proof["version"] = 12
    row = dict(proof, learner_replay=proof, delivery_order="b"*64)
    assert not learner_error(row)
    for field in proof:
        for bad in (None, 13 if field == "version" else "c"*64):
            assert field in learner_error(dict(row, **{field: bad}))
            assert field in learner_error(dict(row, learner_replay=dict(proof, **{field: bad})))
    assert learner_error(dict(row, delivery_order=""))


def test_ownership_reconciles_releases_visibility_and_queue_at_cutoff():
    from scripts.profile_workload import work_cut, ownership_error
    events = [[100, 7, "fresh"], [120, 9, "fresh"], [140, 7, "visible"], [150, 7, "check"],
              [160, 9, "visible"], [170, 9, "release"], [210, 7, "release"]]
    flow = [[7, 0, 0, .1], [9, 0, 0, .1]]
    row = dict(demand=[7, 9], ownership=events, flow=flow, queue=[2], duration=200e-9, wall=.15,
               training_queue=[[0, [], False]], closing_work=dict.fromkeys(
                   ("ready", "leased", "parked", "pending_checks", "pending_layouts", "pending_visible",
                    "pending_audits", "pending_repairs", "oldest_age", "inflight", "ready_fits"), 0),
               pending_training=[], learn_due=False)
    row["owned_cut"] = work_cut(row)
    assert row["owned_cut"]["active"] == [[7, "check", 200]]
    assert row["owned_cut"]["visible"] == []
    assert not ownership_error(row)
    for change in (dict(ownership=events[:-1]+[events[-2]]),
                   dict(ownership=events[:2]+events[3:]), dict(queue=[1]),
                   dict(closing_work=dict(row["closing_work"], pending_repairs=1)),
                   dict(pending_training=[1]), dict(owned_cut={}),
                   dict(training_queue=[[0, [], False], [300, [1], True]], pending_training=[1], learn_due=True)):
        assert ownership_error(dict(row, **change))


def test_durable_observations_require_real_save_boundaries():
    from scripts.profile_workload import durable_error
    row = dict(start_counts=dict(generation=3, version=4, learning_step=4, new_verdicts=48),
               save_ids=[4, 5, 6], saves=[.1, .2, .3], save_ns=[10**8, 2*10**8, 3*10**8],
               routine_windows=[[1., 1.1], [2., 2.2]], wall=4., stop=.3, version=7, steps=3, final_steps=1,
               completions=[[500000000, 16, 1], [1400000000, 16, 1], [3000000000, 16, 1]],
               pairs=1152, eligible=16, guest_calls=72, programs=3, resolved=48, reused=0, depth=1,
               execution_target=1024, limits="c"*64, resident_hits=0, fuel=500, positions=72,
               restore_ns=300000000, restore=.3, restored="d"*64, final_cut="d"*64)
    assert not durable_error(row)
    for key, invalid in (("save_ids", [1, 4, 99]), ("save_ns", [True, 2, 3]),
                         ("routine_windows", None), ("routine_windows", [[1., 1.1], [2., 2.25]]),
                         ("version", 0), ("final_steps", 2), ("eligible", None), ("pairs", 1),
                         ("execution_target", 0), ("restore_ns", True), ("restored", "e"*64)):
        assert durable_error(dict(row, **{key: invalid})), key
    for name in row:
        if name not in ("fuel", "positions"):
            assert durable_error({k:v for k,v in row.items() if k != name}), name


def test_manifest_binds_independent_installed_observations(tmp_path):
    from unittest.mock import patch
    from scripts import profile_storage as p
    from scripts.compare_storage import design_error, observation_error, REFERENCE

    env = p.comparison_env()
    a = fake_install(REFERENCE)
    b = dict(a, revision="b"*40, native="c"*64, record="d"*64)
    with patch.object(p, "build", side_effect=[a, b]):
        design = p.freeze(tmp_path / "control", "a", "b", 5, 17, 12, env=env)
    assert not design_error(design, candidate=True)
    for name in ("storage_cut.py", "storage_study.py", "storage_review.py"):
        assert name in design["driver"]
        assert design_error(dict(design, driver={k:v for k,v in design["driver"].items() if k != name}),
                            candidate=True)
    for bad in (dict(arms=[b,a]), dict(arms=[a,a]), dict(arms=[a, dict(b, modules={})]),
                dict(arms=[a,dict(b, guest="d"*64)]), dict(machine=""), dict(driver={}),
                dict(cpus=[]), dict(thread_settings={}), dict(cache="hot")):
        assert design_error(dict(design, **bad), candidate=True)
    observed = p.observed_install(a, tmp_path, env)
    row = dict(observed=observed, reads={}, restored_install=observed)
    assert not observation_error(row, design, 0)
    assert observation_error(row, design, 1)
    for key in observed:
        assert observation_error(dict(row, observed={k:v for k,v in observed.items() if k != key}), design, 0)


def fake_install(revision, accelerator="cpu"):
    hardware = dict(accelerator=accelerator)
    if accelerator == "hip":
        hardware.update(hip="hip", name="gpu", architecture="test", memory=2048)
    return dict(guest="a"*64, native="b"*64, record="f"*64, python="py", torch="torch", hardware=hardware,
                z3="z3", sqlite="sqlite", options=["one"], revision=revision,
                modules=dict.fromkeys(("__init__.py", "run.py", "learning.py", "state.py", "evaluation.py"), "e"*64))


@pytest.mark.serial
def test_trace_disposable_real_run_and_reject_drift(tmp_path):
    from copy import deepcopy
    from scripts.profile_storage import diagnose_groups, trace_summary
    rows = diagnose_groups(tmp_path / "trace", 12, "cpu", cases=(("burst", 1),), rounds=1)
    assert len(rows) == 2
    control, trace = rows
    assert "diagnostics" not in control
    result = trace_summary(control, trace)
    assert result["diagnostic"] and "pass" not in result
    assert result["groups"] == 3 and result["wall_ratio"] > 0
    groups = trace["diagnostics"]["groups"]
    assert all(g["phases"]["native_projection"][0] > 0 for g in groups)
    assert groups[-1]["supports"] == 20*16
    # Each new structure contributes 16 rows. The existing eight structures
    # and earlier groups must not be read back at the next training draw.
    assert [g["counters"]["refreshed_rows"] for g in groups] == [4*16]*3
    for key in ("replay", "demand", "save_ids", "completions", "learner_replay"):
        with pytest.raises(ValueError):
            trace_summary(control, dict(trace, **{key: None}))
    for key in ("remove", "clock", "lease"):
        changed = deepcopy(trace)
        details = changed["diagnostics"]["groups"]
        if key == "clock":
            details[-1]["phases"]["native_projection"][0] += 1000
        elif key == "lease":
            changed["ownership"].pop()
        else:
            details.pop()
        with pytest.raises(ValueError):
            trace_summary(control, changed)


def test_trace_optional_linux_counters_and_callback_cleanup():
    import gc
    from unittest.mock import patch
    from fixtures.storage_trace import linux_counters, GroupTrace
    from oeis_learn.timing import CoordinatorTiming
    from types import SimpleNamespace

    with patch.object(Path, "read_text", side_effect=OSError):
        assert linux_counters()["runqueue_ns"] is None
    run = SimpleNamespace(timing=CoordinatorTiming("summary"), archive=None)
    original = gc.callbacks.copy()
    with pytest.raises(AttributeError):
        with GroupTrace(run):
            pytest.fail("invalid run should not start")
    assert original == gc.callbacks


def test_reduction_unavailable_is_redacted_and_located(tmp_path):
    from scripts.compare_storage import pilot_report, reduce_stratum, summarize_pilot, paired_only
    for report in (pilot_report(tmp_path / "private"), paired_only(tmp_path / "private"),
                   summarize_pilot([{"private": "value"}]*12)):
        assert report["decision"] == "inconclusive" and "private" not in repr(report)
    rows = [observation(i, pair, timed=True) for pair in range(6) for i in range(2)]
    spec = dict(mode="burst", duration=3., reads=False)
    for field, value in (("clock_resolution", True), ("saves", [None, .2]),
                         ("thirds", [None]*3), ("restore", float("inf")), ("roots", {"membership": ""})):
        changed = rows[:-1] + [dict(rows[-1], **{field: value})]
        report = reduce_stratum(changed, spec, count=12, repeat=1, calibration=True)
        assert report["decision"] == "inconclusive" and report["where"] == dict(
            stratum="burst/1/time", pair=5, arm=0, block=0)
        assert field in report["reason"]
    extreme = list(trials(reference=1e-300))
    for r in extreme:
        if r["arm"]:
            r["value"] = 1e300
    assert paired(extreme, "wall")["decision"] == "inconclusive"
    assert paired(list(trials(reference=1e308)), "wall")["decision"] == "inconclusive"


def test_process_work_and_all_workers_are_separate():
    from scripts.profile_workload import replay_charge
    from scripts.compare_storage import _metrics
    def costs(worker, moved):
        row = observation(0,0,timed=False)
        row["coordination"] = replay_charge(500000000, worker, moved, row["resolved"])
        return _metrics(dict(duration=None, reads=False, waves=2), [row])
    base = costs(100000000, 0)
    slow = costs(300000000, 0)
    shifted = costs(300000000, 150000000)
    assert slow["cpu"] == base["cpu"] < shifted["cpu"]
    assert base["inclusive_cpu"] < slow["inclusive_cpu"] == shifted["inclusive_cpu"]
    assert shifted["cpu_per_attempt"] == 325
    with pytest.raises(ValueError):
        costs(100, 101)


def test_killed_child_preserves_private_context_and_retries_both_positions(tmp_path, monkeypatch):
    import json
    from scripts import profile_storage as p
    worker = tmp_path/"child"
    worker.write_text("#!/bin/sh\necho private-error >&2\nkill -KILL $$\n")
    worker.chmod(0o700)
    output = tmp_path/"first"
    output.mkdir(mode=0o700)
    spec = dict(mode="burst", depth=0, waves=12, duration=3.)
    design = dict(pairs=6, repeat=1, accelerator="cpu", arms=[dict(revision="a")]*2, strata={"burst/0/time":spec})
    (output/"design.json").write_text(json.dumps(design))
    calls = []

    def attempt(python, path, spec, env):
        calls.append(len(calls))
        if len(calls) == 4:
            return p.measure(worker, path, "burst")
        return dict(revision="a", order=len(calls))

    monkeypatch.setattr(p, "observe", attempt)
    with pytest.raises(ValueError):
        p.collect_matrix(output, design, ("a", "a"), {}, None, None)
    assert "private-error" in (output/"failure.log").read_text()
    current = json.loads((output/"attempt.json").read_text())
    assert current["phase"] == "calibration" and current["durable_blocks"] == 3
    assert (current["pair"], current["position"], current["block"]) == (1, 1, 0)
    original = (output/"raw.jsonl").read_bytes()
    assert json.loads(original.splitlines()[-1])["pair"] == 1
    again = tmp_path/"again"
    again.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="changed"):
        p.collect_matrix(again, dict(design, accelerator="hip"), ("a", "a"), {}, None, None, previous=output)
    p.collect_matrix(again, design, ("a", "a"), {}, None, None, previous=output)
    assert (output/"raw.jsonl").read_bytes() == original
    rows = [json.loads(line) for line in (again/"raw.jsonl").read_text().splitlines()]
    assert [r["order"] for r in rows] == [1, 2, *range(5, 15)]
    assert len(rows) == 12 and (again/"retry.json").is_file()
    assert json.loads((again/"attempt.json").read_text())["durable_blocks"] == 12
    with pytest.raises(ValueError, match="completed"):
        (again/"design.json").write_text(json.dumps(design))
        p.reusable_prefix(again, design, None)


@pytest.mark.serial
def test_worker_lifetime_and_transferred_receipt_work_use_production_cpu_charge():
    import json
    import subprocess
    import sys
    import time
    from scripts.profile_workload import coordination, replay_charge
    from fixtures.storage_replay import helper_clock, _digest

    # Move the same ordered receipt digest to a fresh helper. Deliberately
    # leave its unrelated work and interpreter startup outside the charge.
    receipts = [[i, "release", i % 4] for i in range(12000)]
    expected = _digest(receipts)
    script = """
import json, sys, time
from fixtures.storage_replay import _digest
rows = json.load(sys.stdin)
start = time.process_time_ns()
result = _digest(rows)
elapsed = time.process_time_ns() - start
for _ in range(2):
    _digest(rows)
print(json.dumps([result, elapsed]))
"""
    start = helper_clock()
    owner = time.process_time_ns()
    result, moved = json.loads(subprocess.check_output(
        [sys.executable, "-S", "-c", script], input=json.dumps(receipts), text=True,
        cwd=Path(__file__).resolve().parent))
    process = time.process_time_ns() - owner
    workers = helper_clock() - start
    assert result == expected and 0 < moved < workers
    charged = replay_charge(process, workers, moved, len(receipts))
    profile = coordination(dict(coordination=dict(process_cpu_ns=process, shifted_cpu_ns=moved),
                                verification=dict(counters=dict(new_verdicts=len(receipts)))))
    assert charged["charged_cpu_ns"] == profile["charged_cpu_ns"] == process + moved
    assert charged["cpu_seconds_per_1000_resolved"] == profile["cpu_seconds_per_1000_resolved"]
    assert charged["inclusive_cpu_ns"] == process + workers


def retention_evidence(revision):
    from scripts.compare_storage import RETENTION

    return {key: dict(source="0"*64, work="1"*64, revision=revision, settings=settings,
                      cpu_ns=dict.fromkeys(("admit", "retry", "read", "save", "restore", "cleanup", "portable"), 10),
                      elapsed_ns=dict.fromkeys(("admit", "retry", "read", "save", "restore", "cleanup", "portable"), 20),
                      diagnostics=dict(written=captured, expired_visible=0, bytes=100*captured,
                                       policy="terminal-experiment" if settings["terminal"] else
                                       ("binary-control" if key == "binary" else "full"),
                                       portable=True, conflicts=2, omitted=10-captured, allocated=4096*captured,
                                       next_step="9"*64, portable_next_step="9"*64, counters="c"*64,
                                       visible=int(key in ("default", "changed", "full")),
                                       raw_count=1 if settings["terminal"] else 10,
                                       raw_bytes=300 if settings["terminal"] else 3000,
                                       hours=settings["hours"], budget_per_hour=1 << 20,
                                       resumed_hours=settings["hours"] + (7 if key == "changed" else 0),
                                       deferred_cleanup=key == "inaccessible",
                                       cleanup_stable=True, failures=10, deliveries=12))
            for key, settings in RETENTION.items()
            for captured in [int(key in ("default", "changed", "expired", "absent"))]}


def test_retention_evidence_rejects_omissions_changed_work_and_optional_writes():
    from scripts.compare_storage import retention_review

    revision = "a"*40
    for field, value in (("source", "4"*64), ("work", "8"*64), ("revision", "b"*40),
                         ("settings", {}), ("cpu_ns", {}), ("written", 1), ("expired_visible", 1),
                         ("cleanup_stable", False), ("failures", 11), ("deliveries", 13),
                         ("raw_count", 9), ("budget_per_hour", 0), ("bytes", 1), ("resumed_hours", 31),
                         ("visible", 1), ("deferred_cleanup", True), ("policy", "full"),
                         ("portable", False), ("conflicts", 1), ("omitted", 0), ("allocated", -1),
                         ("next_step", "4"*64), ("portable_next_step", "7"*64), ("counters", "5"*64)):
        cases = retention_evidence(revision)
        assert retention_review(cases, revision)
        row = cases["disabled"]
        (row if field in row else row["diagnostics"])[field] = value
        assert not retention_review(cases, revision)
    cases = retention_evidence(revision)
    del cases["expired"]
    assert not retention_review(cases, revision)


def test_enabled_capture_exercises_the_production_receipts():
    from scripts.compare_storage import RETENTION, retention_review

    revision = "b"*40
    for name in ("control", "default", "changed", "full", "expired", "absent", "inaccessible"):
        assert RETENTION[name]["terminal"] is False
        cases = retention_evidence(revision)
        assert retention_review(cases, revision)
        cases[name]["diagnostics"]["policy"] = "terminal-experiment"
        assert not retention_review(cases, revision)


def _release_study(directory, target, builds):
    from scripts import profile_storage as profile
    from scripts.compare_storage import REFERENCE

    observed = profile.environment(directory, profile.comparison_env())
    pins = {name: dict(source=k*64, arms=[k*64,k*64], workload=k*64)
            for name,k in (("control","3"),("held-out","4"))}
    designs = {}
    for component, revision in builds.items():
        a = fake_install(REFERENCE, target)
        b = dict(a, revision=revision, record="7"*64, native="8"*64)
        designs[component] = dict(observed, version=4, accelerator=target, arms=[a,b], stopped=pins,
                                  seconds=5, waves=6, repeat=17, pairs=12, seed=8181,
                                  order="alternating AB BA", draws=10000, workers=[1,1,2],
                                  strata=profile.workloads(5, 6, stopped=True))
    return _proof(directory, designs)


def _accuracy_matrix(directory, build, observer):
    from fixtures.storage_variety import mixes, SIZES, SEEDS
    rows = [dict(seed=seed, count=n, mode=mode, observations=n*copies, estimate=n, bytes=33500)
            for n in SIZES for mode,copies in mixes.items() for seed in SEEDS]
    return _proof(directory, dict(build=build, **observer, rows=rows))


def _timing_cell(name, work, keys, builds, *, calibration=False, improved=False, reads=None):
    from scripts.compare_storage import RATES
    count = 6 if calibration else 12
    samples = []
    for i in range(count):
        for pos in range(2):
            arm = pos ^ (i%2)
            build = builds[0 if calibration else arm]
            values = {}
            for k in keys:
                if reads:
                    scale = (2 if i%2 == 0 else .5) if arm else 1
                    cold = k.endswith("_cold")
                    values[k] = [int((500 if cold else 100)*scale)]*(17 if cold else 136)
                elif k in ("save", "restore"):
                    values[k] = [1]*(34 if k == "save" else 17)
                else:
                    values[k] = .98 if k == "import" and arm and improved else 1
            samples.append(dict(pair=i, position=pos, arm=arm, build=build, stratum=name,
                                work=work, calibration=calibration, values=values))
    if reads:
        bounds = reads["metrics"]
    else:
        bounds = {}
        for k in keys:
            v = .98 if k == "import" and improved else 1
            bounds[k] = dict(metric=k, calibration=calibration, pairs=count,
                             samples_per_arm=count*({"save":34,"restore":17}.get(k,1)),
                             decision="improved" if v < 1 else "within margin",
                             direction="higher" if k in RATES else "lower", reference=1, observed=v, ratio=v,
                             orders=[v,v], lower=v, upper=v, seed=10, draws=10000)
    return dict(work=work, stratum=name, denominator=100, samples=samples, bounds=bounds,
                reference={k:r["reference"] for k,r in bounds.items()},
                candidate={k:r["observed"] for k,r in bounds.items()})


def _review_fixture(directory, read_evidence, *, engine="native", observer=True):
    import json
    from scripts.compare_storage import GATE_RESULTS, REFERENCE, required_gates
    from scripts.profile_storage import fingerprint, workloads

    builds = dict(importer="a"*40, combined="c"*40)
    if observer:
        builds.update(observer="b"*40)
    spec = dict(reference=REFERENCE, builds=builds, native_import=engine == "native",
                targets={t:_release_study(directory,t,builds) for t in ("cpu","hip")})
    approval = direct_release(directory, spec, engine)
    spec["migration"]["evidence"] = _proof(directory, approval)
    if observer:
        spec["observer"] = dict(method="hll-v1", period="trial")
    ledger = dict(version=2, scope=spec, history={}, findings=[])
    cases = workloads(5, 6, stopped=True)
    imports = ["reference"] + (["engine"] if spec["native_import"] else [])
    parent = approval["held_out"][0]
    excluded = json.loads((directory/(parent["evidence"]["provenance"]+".json")).read_bytes())["calibration"]
    subsets = dict(comparison=parent["source"]["inventory"], calibration=fingerprint(excluded))
    accuracy = {}

    def bind(component, target, gate, decision="within margin"):
        work = fingerprint([target,gate])
        revision = builds[component]
        observations, outcomes = [], {}
        def observe(pair, result):
            observations.append(pair)
            outcomes[pair["stratum"]] = result

        if gate in ("cpu","live_rates","save_restore","calibration","mature_reads","install_time"):
            aa = gate == "calibration"
            for name in cases:
                if name.startswith("read/"):
                    if gate != "mature_reads":
                        continue
                    sample = read_evidence["comparison"][name]
                    control = read_evidence["calibration"][name]
                    pair = _timing_cell(name, work, GATE_RESULTS[gate], [REFERENCE, revision], reads=sample)
                    pair["control"] = _timing_cell(name, work, GATE_RESULTS[gate], [REFERENCE]*2,
                                                   calibration=True, reads=control)
                else:
                    timed = name.endswith("/time")
                    if not aa and gate not in (("live_rates",) if timed else ("cpu","save_restore")):
                        continue
                    keys = GATE_RESULTS["live_rates"] if timed else (GATE_RESULTS["cpu"] | GATE_RESULTS["save_restore"])
                    pair = _timing_cell(name, work, keys if aa else GATE_RESULTS[gate], [REFERENCE, revision], calibration=aa)
                observe(pair, {k:v["ratio"] for k,v in pair["bounds"].items()})
            if gate == "install_time" or aa and component in ("importer", "combined"):
                for source in imports:
                    name = "import/"+source+"/"+subsets["calibration" if aa else "comparison"]
                    pair = _timing_cell(name, work, {"import"}, [REFERENCE if source == "reference" else "e"*40, revision],
                                        calibration=aa, improved=decision == "improved")
                    observe(pair, {"import":pair["bounds"]["import"]["ratio"]})
        elif gate == "accuracy":
            if component not in accuracy:
                accuracy[component] = _accuracy_matrix(directory, revision, spec["observer"])
            proof = dict(state="4"*64, duplicate="4"*64, reopened="4"*64, decisions="7"*64)
            observe(dict(work=work, stratum="observer", matrix=accuracy[component], reference={"decisions":"7"*64},
                         candidate=proof), dict(cells=44, seeds=100, largest_bytes=33500))
        else:
            names = {
                "equal_work":[k for k in cases if k.endswith("/work")],
                "parity":[k for k in cases if not k.startswith("read/")],
                "peak":[k for k in cases if not k.startswith("read/")],
                "live_slopes":["repeated","mixed","unique"],
            }.get(gate, [gate])
            for name in names:
                keys = GATE_RESULTS[gate]
                reference = dict.fromkeys(keys, 1)
                if gate in ("parity", "portable_recovery", "rollback", "verified_install", "reporting_approval"):
                    reference = dict.fromkeys(keys, "7"*64)
                if gate == "endurance":
                    reference.update(duration=3600, initial=10, retained=20, growth=10, saves=2, steps_after=1,
                                     final_stop="2"*64)
                if gate == "live_slopes":
                    reference.update(seconds=10, growth=100)
                candidate = dict(reference)
                if gate == "live_slopes":
                    candidate["growth"] = {"repeated":50, "mixed":75, "unique":105}[name]
                results = {k:candidate[k] if isinstance(v,str) else candidate[k]/v for k,v in reference.items()}
                observe(dict(work=work, stratum=name, denominator=65536, reference=reference, candidate=candidate), results)
        raw = _proof(directory, dict(build=revision, study=spec["targets"][target], combined=builds["combined"],
                                     reference=REFERENCE, gate=gate, work=work, observations=observations))
        result = dict(work=work, outcomes=outcomes, raw=[raw], provenance="frozen replay",
                      exclusions=[], limits="frozen contract", uncertainty="reviewed pair bounds", findings=[])
        result["reviewed"] = dict(by="fixture reviewer", work=work, raw=[raw], decision=decision,
                                  rationale="checked observations and coverage")
        if gate == "mature_reads":
            result.update(read_evidence)
        if component == "combined" and gate in ("portable_recovery", "parity"):
            result["retention"] = retention_evidence(revision)
        report = dict(scope=spec, target=target, component=component, gate=gate, decision=decision, measurements=result)
        return dict(report=_proof(directory, report), fix="", response="")

    for target in spec["targets"]:
        for component in builds:
            for gate in required_gates(spec, component):
                key = f"{component}/{target}/{gate}"
                ledger["history"][key] = [bind(component, target, gate)]
    return ledger, bind


def test_release_record_never_promotes_a_partial_matrix_or_native_parity(tmp_path, read_evidence):
    import json
    from scripts.compare_storage import release_record, required_gates

    ledger, bind = _review_fixture(tmp_path, read_evidence)
    spec = ledger["scope"]
    def verdict():
        (tmp_path/"release.json").write_text(json.dumps(ledger))
        return release_record(tmp_path)

    report = verdict()
    assert report["keep_reference"] and report["components"]["observer"]["ready"]
    assert not report["components"]["importer"]["ready"]
    assert "private" not in repr(report)
    for component in ("importer", "combined"):
        for target in spec["targets"]:
            ledger["history"][f"{component}/{target}/install_time"] = [bind(component,target,"install_time","improved")]
    result = verdict()
    assert not result["keep_reference"] and result["review_complete"]
    assert not result["deployment_approved"]
    reads = result["components"]["combined"]["mature_reads"]["hip"]
    assert reads["training"]["candidate"]["point"] == 0
    assert reads["comparison"]["read/100"]["donor_warm"]["orders"] == [2., .5]
    assert "Private read" not in repr(result)
    ledger["version"] = 1
    assert verdict()["keep_reference"]
    ledger["version"] = 2
    direct = tmp_path / (spec["migration"]["evidence"]+".json")
    blob = direct.read_bytes()
    direct.write_bytes(blob+b" ")
    assert verdict()["keep_reference"]
    direct.write_bytes(blob)
    for gate in required_gates(spec, "combined"):
        key = f"combined/hip/{gate}"
        backup = ledger["history"].pop(key)
        assert verdict()["keep_reference"]
        ledger["history"][key] = backup
    entry = ledger["history"]["combined/hip/peak"]
    prior = entry.pop()
    entry.append(bind("combined", "hip", "peak", "inconclusive"))
    assert verdict()["keep_reference"]
    entry.append(prior)
    assert verdict()["keep_reference"]
    entry[-1].update(fix="measured reserve", response="retest permitted")
    assert not verdict()["keep_reference"]
    ledger["findings"] = ["T022 control costs and tails remain unresolved"]
    assert verdict()["keep_reference"]
    ledger["findings"] = []
    (tmp_path / (prior["report"]+".json")).write_text('{"pass":true}')
    assert verdict()["keep_reference"]


def test_release_preserves_engine_parity_and_requires_combined_live_mix(tmp_path, read_evidence):
    import json
    from scripts.compare_storage import release_record
    ledger, _ = _review_fixture(tmp_path, read_evidence, engine="python", observer=False)
    def verdict():
        (tmp_path/"release.json").write_text(json.dumps(ledger))
        return release_record(tmp_path)
    assert not verdict()["keep_reference"]
    ledger["scope"]["observer"] = dict(method="hll-v1", period="trial")
    assert verdict()["keep_reference"]
    ledger["scope"].pop("observer")
    ledger["scope"]["targets"].pop("hip")
    assert verdict()["keep_reference"]
    ledger["scope"]["targets"]["hip"] = _release_study(tmp_path, "hip", ledger["scope"]["builds"])
    assert not verdict()["keep_reference"]
    ledger["history"].pop("combined/hip/live_slopes")
    assert verdict()["keep_reference"]


def test_release_freeze_requires_disjoint_stopped_inputs_and_all_workloads(tmp_path):
    import json
    from scripts.storage_study import study_designs

    builds = dict(importer="1"*40, combined="2"*40)
    freeze = _release_study(tmp_path, "cpu", builds)
    for change in (lambda d: d.update(pairs=6), lambda d: d.update(repeat=16),
                   lambda d: d.update(accelerator="hip"),
                   lambda d: d["strata"].pop("paced/10/work"), lambda d: d["strata"].pop("burst/stopped/time"),
                   lambda d: d["stopped"].update(control=d["stopped"]["held-out"]),
                   lambda d: d["stopped"]["held-out"]["arms"].__setitem__(1, d["stopped"]["control"]["arms"][1])):
        manifest = json.loads((tmp_path/(freeze+".json")).read_bytes())
        change(manifest["combined"])
        scope = dict(builds=builds, targets={"cpu": _proof(tmp_path, manifest)})
        with pytest.raises(ValueError):
            study_designs(tmp_path, scope, "cpu")


def test_release_reconciles_every_bound_workload_and_estimator_cell(tmp_path, read_evidence):
    import json
    from scripts.compare_storage import required_gates
    from scripts.storage_review import gate_evidence

    ledger, bind = _review_fixture(tmp_path, read_evidence)
    spec = ledger["scope"]
    def load(key):
        return json.loads((tmp_path/(key+".json")).read_bytes())
    record = load(spec["migration"]["evidence"])
    design = load(spec["targets"]["hip"])["combined"]
    ledger["history"]["combined/hip/install_time"] = [bind("combined", "hip", "install_time", "improved")]

    def reject(gate, change):
        key = ledger["history"][f"combined/hip/{gate}"][0]["report"]
        report = load(key)
        change(report["measurements"])
        assert not gate_evidence(tmp_path, spec, report, design, record), gate

    for gate in required_gates(spec, "combined"):
        reject(gate, lambda m: (m.clear(), m.update(cut="private-reviewed-evidence")))
    def alter_raw(m, mutation):
        data = load(m["raw"][0])
        mutation(data["observations"])
        m["raw"] = m["reviewed"]["raw"] = [_proof(tmp_path, data)]
    reject("parity", lambda m: alter_raw(m, lambda a: a[0].update(reference=None, candidate=None)))
    reject("parity", lambda m: alter_raw(m, lambda a: a[0]["candidate"].update(candidate="e"*64)))
    reject("cpu", lambda m: alter_raw(m, lambda a: a[0]["candidate"].update(cpu=-1)))
    reject("cpu", lambda m: alter_raw(m, lambda a: a[0]["bounds"]["cpu"].update(upper=1.20)))
    reject("cpu", lambda m: alter_raw(m, lambda a: a[0].update(denominator=0)))
    reject("cpu", lambda m: alter_raw(m, lambda a: a[0]["bounds"].update(cpu=a[0]["bounds"]["wall"])))
    reject("cpu", lambda m: alter_raw(m, lambda a: a[0]["bounds"]["cpu"].update(lower=True)))
    def unresolved(m):
        def rerate(rows):
            pair = next(row for row in rows if row["stratum"] == "burst/stopped/time")
            for sample in pair["samples"]:
                if sample["arm"]:
                    sample["values"]["checks_hour"] = .5
            key = "checks_hour"
            pair["candidate"][key] = .5
            pair["bounds"][key].update(observed=.5, ratio=.5, lower=.5, upper=.5, orders=[.5,.5],
                                        decision="inconclusive")
            m["outcomes"][pair["stratum"]][key] = .5
        alter_raw(m, rerate)
    reject("calibration", unresolved)
    reject("cpu", lambda m: alter_raw(m, lambda a: a.append({"cpu": a[0]["candidate"].pop("cpu")})))
    reject("reporting_approval", lambda m: m.pop("reviewed"))
    reject("portable_recovery", lambda m: m.pop("retention"))
    reject("parity", lambda m: m.pop("retention"))
    reject("equal_work", lambda m: m.update(work="8"*64))
    for gate in ("equal_work","save_restore","live_rates"):
        reject(gate, lambda m: m["outcomes"].pop(next(iter(m["outcomes"]))))
    reject("calibration", lambda m: m.update(findings=["T022 late rate control unresolved"]))
    reject("cpu", lambda m: m.update(raw=[_proof(tmp_path, {"pass": True})]))
    for field in ("limits", "provenance", "exclusions", "uncertainty", "raw"):
        reject("peak", lambda m: m.pop(field))
    for gate in ("cpu", "live_rates", "calibration", "install_time", "save_restore"):
        def stale(rows):
            for sample in rows[0]["samples"]:
                if sample["arm"]:
                    for k, v in sample["values"].items():
                        sample["values"][k] = [2]*len(v) if isinstance(v,list) else .25 if gate=="live_rates" else 2
        reject(gate, lambda m: alter_raw(m, stale))
        reject(gate, lambda m: alter_raw(m, lambda a: a[0]["samples"].reverse()))
        reject(gate, lambda m: alter_raw(m, lambda a: a[0]["samples"][0].update(build="1"*40)))
        reject(gate, lambda m: alter_raw(m, lambda a: a[0]["samples"][0].update(work="1"*64)))
        reject(gate, lambda m: alter_raw(m, lambda a: a[0]["samples"][0]["values"].popitem()))
        reject(gate, lambda m: alter_raw(m, lambda a: a[0].pop("samples")))
        reject(gate, lambda m: alter_raw(m, lambda a: a[0]["bounds"][next(iter(a[0]["bounds"]))].update(orders=[.9,1])))
        def omit(m):
            def trim(rows):
                lost = rows.pop()
                m["outcomes"].pop(lost["stratum"])
            alter_raw(m,trim)
        reject(gate, omit)
    for mutate in (lambda r: r.pop("training"), lambda r: r.update(review=" "),
                   lambda r: r["training"]["reference"].update(donor=None),
                   lambda r: r["training"]["candidate"].update(submissions=0),
                   lambda r: r["comparison"].pop("read/10000"),
                   lambda r: r["comparison"]["read/1"].update(work="b"*64),
                   lambda r: r["comparison"]["read/100"].update({"pass": False}),
                   lambda r: r["comparison"]["read/1"]["metrics"].pop("donor_warm"),
                   lambda r: r["calibration"]["read/1"]["metrics"]["point_cold"].update(samples_per_arm=99),
                   lambda r: r["comparison"]["read/1"]["metrics"]["point_warm"].update(ratio=1),
                   lambda r: r["comparison"]["read/1"]["metrics"]["donor_cold"].update(upper=math.inf)):
        reject("mature_reads", mutate)
    reject("endurance", lambda m: alter_raw(m, lambda a: a[0]["candidate"].update(duration=0)))
    reject("endurance", lambda m: alter_raw(m, lambda a: a[0]["candidate"].pop("growth")))
    reject("live_slopes", lambda m: alter_raw(m, lambda a: a[0]["candidate"].pop("growth")))
    reject("accuracy", lambda m: alter_raw(m, lambda a: a[0]["candidate"].update(reopened="5"*64)))
    reject("accuracy", lambda m: alter_raw(m, lambda a: a[0]["candidate"].update(decisions="5"*64)))
    def matrix(m, mutate):
        def damage(rows):
            data = load(rows[0]["matrix"])
            mutate(data)
            rows[0]["matrix"] = _proof(tmp_path,data)
        alter_raw(m,damage)
    for change in (lambda d:d.update(build="d"*40), lambda d:d.update(period="stale"),
                   lambda d:d["rows"].__delitem__(slice(-100,None)), lambda d:d["rows"].append(d["rows"][0]),
                   lambda d:d["rows"][0].update(bytes=65537), lambda d:d["rows"][0].update(estimate=1),
                   lambda d:[r.update(estimate=1) for r in d["rows"] if r["count"] == 120000 and r["seed"] < 31006],
                   lambda d:[r.update(estimate=1) for r in d["rows"][-6:]]):
        reject("accuracy", lambda m: matrix(m, change))


def test_converted_roots_do_not_stand_in_for_workload_separation(tmp_path):
    import json
    import shutil
    from fixtures.admission import proposal
    from scripts.profile_storage import stopped_manifest, copy_stopped

    for kind in ("control", "held-out"):
        cut = tmp_path / kind
        (cut/"state").mkdir(parents=True)
        (cut/"catalog").mkdir()
        (cut/"fits.json").write_text(json.dumps([proposal(1)]))
        (cut/"state/aux").write_text(kind)
    with pytest.raises(ValueError, match="disjoint"):
        stopped_manifest(tmp_path, 1)
    (tmp_path/"held-out/fits.json").write_text(json.dumps([proposal(2, "(program (return (int 2)))")]))
    converted = tmp_path / "converted/control"
    shutil.copytree(tmp_path/"control", converted)
    (converted/"state/aux").write_text("different physical layout")
    pins = stopped_manifest(tmp_path, 1)
    assert len(set(pins["control"]["arms"])) == 2
    copy_stopped(converted, tmp_path/"work", pins["control"]["arms"][1])
    (converted/"fits.json").write_text("[]")
    with pytest.raises(ValueError, match="differs"):
        stopped_manifest(tmp_path, 1)


@pytest.mark.serial
def test_normal_cpu_arrivals_use_the_decoder_and_standard_update_and_save_schedule(catalog, tmp_path):
    from fixtures.storage_replay import arrival_control
    root = catalog({f"A{i+1:06d}": [(j, j+i) for j in range(24)] for i in range(10)})
    for period in (0, .1):
        base = tmp_path / str(period)
        for opening in (0, 1):
            row = arrival_control(base, root, pages=2, period=period)
            assert row["generation"] == opening and row["restored"] > opening
            assert row["submissions"] and row["pages"] == len(row["depth"]) == 2
            assert row["processing_ns"] + row["pacing_ns"] + row["drain_and_save_ns"] == row["wall_ns"]


def test_state_sampler_excludes_diagnostics_and_accounts_unlinked_files(tmp_path):
    import os
    from scripts.profile_storage import sample_state
    (tmp_path/"oracle.sqlite").write_bytes(b"x"*100000)
    state = tmp_path/"state"
    state.mkdir()
    payload = state/"current.sqlite"
    payload.write_bytes(b"x"*10000)
    expected = payload.stat().st_blocks * 512
    assert sample_state(state, os.getpid(), {})[:3] == (expected, 10000, 0)
    with payload.open("rb"):
        payload.unlink()
        if Path("/proc/self/fd").is_dir():
            assert sample_state(state, os.getpid(), {})[:3] == (expected, 0, expected)


def _proof(directory, record):
    import hashlib
    import json
    raw = json.dumps(record).encode()
    key = hashlib.sha256(raw).hexdigest()
    (directory / f"{key}.json").write_bytes(raw)
    return key


def _bind_cut(directory, case):
    src, dst = case["source"], case["target"]
    n = src["graph"]["events"]
    base = dict(source_inventory=src["inventory"], target_root=dst["target_root"], build=dst["build"],
                geometry=dst["geometry"], catalog=src["catalog"], policy=dst["policy"], engine=dst["engine"])
    shards = []
    for item in dst["files"]:
        if item["role"] == "segment":
            shards.append(dict(sha256=item["sha256"], first=1, records=n, groups=[n]))

    def proof(kind, **data):
        return _proof(directory, dict(kind=kind, **base, **data))

    dst["replicas"] = []
    for slot, files in enumerate(case["copies"]):
        dst["replicas"].append(proof("replica", slot=slot, files=files, verified="verified"))
    refs = {
        "manifest": proof("manifest", files=dst["files"], layout=dst["layout"], shards=shards, replicas=dst["replicas"]),
        "exports": proof("exports", events=n, source=src["graph"]["order"], target=dst["order"],
                         decisions="6"*64),
        "peaks": proof("peaks", devices=case["devices"], replicas=dst["replicas"], included=["installation", "cold_restore", "next_save"]),
    }
    for arm, layout, revision in (("source", "format6", src["producer"]), ("target", dst["layout"], dst["build"])):
        roles, start = (("archive", "lineage"), 6) if arm == "source" else (("active", "manifest"), 8)
        sizes = [case["fixed"][arm]//2, case["fixed"][arm]-case["fixed"][arm]//2]
        files = [dict(role=role, device=0, inode=i, length=size, allocated=size, sha256="9"*64)
                 for i, (role, size) in enumerate(zip(roles, sizes), start)]
        refs[arm] = proof(arm, layout=layout, revision=revision, events=0, files=files)
    if case["facts"]:
        refs["facts"] = proof("facts", facts=case["facts"], decisions="6"*64, method="objects",
                              encoding="7"*64, attribution="8"*64)
    case["evidence"] = refs
    return case


def direct_case(directory, n=401000, layout="sqlite", build="a"*40, *, engine="native",
                producer="02dd7c95", catalog="pinned-fixture"):

    from scripts.profile_storage import fingerprint

    def file(role, size, inode):
        return dict(role=role, device=0, inode=inode, allocated=size, length=size, sha256=str(inode)*64)

    graph = dict(order="1"*64, events=n, unreferenced={}, history=1, results=64, programs=64,
                 missing=4820, representatives=64)
    if producer == "diagnostic":
        graph.update(results=n)
    if producer == "f722d1cf":
        graph.update(results=3540593)
    generation = 2 if producer == "02dd7c95" else 48
    src = dict(format=6, producer=producer, source=fingerprint(n), graph=graph, catalog=catalog,
               publication=dict(archive_format=6, generation=generation, source_revision=producer,
                                checkpoint_digest=fingerprint(["checkpoint", n]), catalog_revision=catalog),
               period="exact", templates=34837741 if producer == "f722d1cf" else 9,
               template_digest="3"*64, training_seal="4"*64,
               files=[file("archive", 9600, 1), file("lineage", 600, 2)])
    src["inventory"] = fingerprint(src)
    dst = dict(format=10, layout=layout, build=build, source=src["source"], source_inventory=src["inventory"],
               geometry=dict(rows=128, shard_groups=8), engine=engine, catalog=catalog,
               route=["format6", "direct", "installed"], order=graph["order"], events=n,
               policy="target", period="exact", templates=src["templates"], template_digest=src["template_digest"],
               files=[file("active", 10500, 3), file("manifest", 100, 4)], indexes=True, direct=True, target_root="5"*64)
    if layout == "parquet":
        dst["files"].append(file("segment", 100, 5))
        dst["files"][0].update(allocated=10400, length=10400)
    installed = [*dst["files"], file("learner", 500, 6)]
    installed[-1].update(inode=10)
    copies = [installed, [dict(row, inode=row["inode"]+10) for row in installed]]
    case = dict(source=src, target=dst, copies=copies, fixed=dict(source=200, target=100),
                review=dict(proofs="verified", attribution="verified", findings=[], uncertainty="block allocation",
                            raw_increase="additional coverage"),
                facts=[dict(kind="coverage", root="5"*64, digest="a"*64, encoded=600, allocated=500)],
                devices=[dict(device=0, free=40000, reserve=5000, indivisible=2500, peak=35000,
                              next_save=34000, scratch=500, save_scratch=400)])
    return _bind_cut(directory, case)


def test_direct_accounting_checks_both_ratios_and_peak_without_a_discount(tmp_path):
    from scripts.compare_storage import direct_storage
    case = direct_case(tmp_path)
    verdict = direct_storage(case, tmp_path)
    assert verdict["decision"] == "within margin"
    assert (verdict["raw"], verdict["adjusted"], verdict["extra"]) == (1.05, 1., 500)
    assert verdict["margins"] == [0]
    case["devices"][0]["next_save"] += 2000
    assert direct_storage(_bind_cut(tmp_path, case), tmp_path)["decision"] == "regression"
    case["devices"][0]["next_save"] -= 2000
    case["facts"][0]["encoded"] = 499
    assert direct_storage(_bind_cut(tmp_path, case), tmp_path)["decision"] == "regression"
    case["facts"] = []
    assert direct_storage(_bind_cut(tmp_path, case), tmp_path)["decision"] == "regression"


def test_duplicated_baseline_and_wrong_cold_restore_are_not_evidence(tmp_path):
    import json
    from scripts.compare_storage import direct_storage, direct_review
    case = direct_case(tmp_path)
    case["facts"] = []
    _bind_cut(tmp_path, case)
    baseline = json.loads((tmp_path / (case["evidence"]["target"] + ".json")).read_bytes())
    baseline["files"] *= 6
    case["fixed"]["target"] *= 6
    case["evidence"]["target"] = _proof(tmp_path, baseline)
    assert direct_storage(case, tmp_path)["decision"] == "inconclusive"

    scope = dict(builds=dict(importer="a"*40, combined="b"*40))
    record = direct_release(tmp_path, scope)
    for kind in record["proofs"]:
        record = direct_release(tmp_path, scope)
        proof = json.loads((tmp_path / (record["proofs"][kind] + ".json")).read_bytes())
        proof["target_root"] = "b"*64
        record["proofs"][kind] = _proof(tmp_path, proof)
        assert not direct_review(scope, record, tmp_path)


def test_direct_accounting_rejects_unmatched_or_unverified_costs(tmp_path):
    from scripts.compare_storage import direct_storage
    for change in (
        lambda r: r["source"].update(format=8),
        lambda r: r["source"]["files"][0].update(allocated=999999),
        lambda r: r["target"].update(route=["format6", "expanded", "installed"]),
        lambda r: r["target"].update(source_inventory="e"*64),
        lambda r: r["target"]["files"].pop(),
        lambda r: r["source"]["graph"].update(unreferenced={"rewrites": 1}),
        lambda r: r["source"]["graph"].update(events=0),
        lambda r: r["target"].update(layout="parquet"),
        lambda r: r["target"].update(source="a"*64),
        lambda r: r["target"].update(events=400999),
        lambda r: r["target"].update(indexes=False),
        lambda r: r["target"].update(direct=False),
        lambda r: r["target"].update(template_digest="b"*64),
        lambda r: r["target"].update(period="changed"),
        lambda r: r["target"].update(order="b"*64),
        lambda r: r["source"]["files"].append(r["source"]["files"][0]),
        lambda r: r["source"]["files"].pop(),
        lambda r: r["facts"].append(r["facts"][0]),
        lambda r: r["facts"][0].update(kind="index"),
        lambda r: r["facts"][0].update(root="0"*64),
        lambda r: r["facts"][0].update(allocated=20000),
        lambda r: r["devices"][0].update(peak=None),
        lambda r: r["devices"].clear(),
        lambda r: r["fixed"].update(source=-5),
        lambda r: r["fixed"].update(target=10**20),
        lambda r: r["review"].update(attribution="unverified"),
        lambda r: r["review"].update(findings=["unexplained shortage"]),
        lambda r: r["review"].pop("raw_increase"),
        lambda r: r["devices"][0].update(peak=0),
        lambda r: r["devices"][0].update(reserve=0),
        lambda r: r["facts"][0].update(encoded=601),
    ):
        case = direct_case(tmp_path)
        change(case)
        assert direct_storage(case, tmp_path)["decision"] == "inconclusive"


def test_direct_receipts_reject_changed_and_placeholder_proofs(tmp_path):
    import json
    from scripts.compare_storage import direct_storage

    case = direct_case(tmp_path)
    case["facts"] = []
    _bind_cut(tmp_path, case)
    assert direct_storage(case, tmp_path)["extra"] == 0
    case["fixed"]["target"] = 600
    assert direct_storage(case, tmp_path)["decision"] == "inconclusive"

    for key in ("source", "target", "manifest", "exports", "peaks", "facts"):
        case = direct_case(tmp_path)
        digest = case["evidence"].pop(key)
        assert direct_storage(case, tmp_path)["decision"] == "inconclusive"
        case["evidence"][key] = _proof(tmp_path, {"pass": True})
        assert direct_storage(case, tmp_path)["decision"] == "inconclusive"
        case["evidence"][key] = digest
        path = tmp_path / (digest + ".json")
        path.write_bytes(path.read_bytes()+b" ")
        assert direct_storage(case, tmp_path)["decision"] == "inconclusive"

    case = direct_case(tmp_path, 128, "parquet")
    assert direct_storage(case, tmp_path)["decision"] == "within margin"
    manifest = json.loads((tmp_path / (case["evidence"]["manifest"]+".json")).read_bytes())
    manifest["shards"][0]["records"] = 127
    case["evidence"]["manifest"] = _proof(tmp_path, manifest)
    assert direct_storage(case, tmp_path)["decision"] == "inconclusive"
    case["target"]["files"][-1].update(length=1, allocated=1)
    assert direct_storage(_bind_cut(tmp_path, case), tmp_path)["decision"] == "inconclusive"


def direct_release(directory, scope, engine="native"):
    from scripts.compare_storage import REFERENCE
    from scripts.profile_storage import fingerprint
    from oeis_learn.migration_capacity import IMPORT_PHASES

    scope.setdefault("reference", REFERENCE)
    scope.setdefault("native_import", engine == "native")
    build = scope["builds"]["importer"]
    catalog = "1"*40
    full = direct_case(directory, 29970545, build=build, producer="f722d1cf", catalog=catalog, engine=engine)
    fixture = direct_case(directory, build=build, engine=engine)
    sample = direct_case(directory, 12, build=build, producer="diagnostic", catalog=catalog, engine=engine)
    parent = full["source"]
    for name, cut, generator in (("fixture", fixture, "scripts.storage_peak.sample"),
                                 ("held_out", sample, "fixtures.format6_cut.capture"),
                                 ("full", full, "scripts.profile_storage.format6_inventory")):
        src = cut["source"]
        provenance = dict(kind=name, publication=src["publication"], inventory=src["inventory"],
                          catalog=src["catalog"], generator=generator, revision="9"*40)
        if name == "held_out":
            selections = {k: [fingerprint([k,i]) for i in range(n)] for k,n in
                          (("rows", 12), ("results", 12), ("templates", 9))}
            excluded = {k: [fingerprint(["earlier", k])] for k in selections}
            provenance.update(parent=parent["inventory"], parent_publication=parent["publication"],
                              selection=selections, calibration=excluded)
        cut["evidence"]["provenance"] = _proof(directory, provenance)
    engine_review = dict(reference=dict(build=REFERENCE, engine="python"),
                         candidate=dict(build=build, engine=engine), layout="sqlite",
                         disposition="replace" if engine == "native" else "retain",
                         by="fixture reviewer", rationale="matched imports",
                         control=dict(build="e"*40, engine="python", layout="sqlite"))
    scope["migration"] = dict(layout="sqlite", policy="target", source=parent["source"], producer=parent["producer"],
                              catalog=catalog, engine=engine, geometry=dict(rows=128, shard_groups=8),
                              inventory=parent["inventory"], engine_review=_proof(directory, engine_review))
    times = {name: 2 for name in IMPORT_PHASES}
    times.update(publication=285)
    duration = dict(machine_seconds=sum(times.values()), first_cold_restore_seconds=2, approval_wait=25,
                    included=list(times), seconds=times)
    target = full["target"]
    binding = dict(source_inventory=full["source"]["inventory"], build=scope["builds"]["importer"],
                   combined=scope["builds"]["combined"], outcome="verified", target_root=target["target_root"],
                   catalog=full["source"]["catalog"], engine=target["engine"], layout=target["layout"],
                   policy=target["policy"], geometry=target["geometry"], replicas=target["replicas"],
                   decisions="6"*64, order=target["order"], cut=fingerprint(full), timing=fingerprint(duration))
    proofs = {kind: _proof(directory, dict(kind=kind, **binding))
              for kind in ("direct", "recovery", "order", "rollback")}
    return dict(version=2, build=scope["builds"]["importer"], combined=scope["builds"]["combined"],
                fixture=fixture, held_out=[sample], full=full, duration=duration, proofs=proofs,
                engine_review=scope["migration"]["engine_review"],
                layout_review=dict(sqlite="selected", parquet="excluded", duckdb="unavailable"))


def test_direct_release_requires_independent_full_cut_and_disposition(tmp_path):
    from scripts.compare_storage import direct_review
    scope = dict(builds=dict(importer="5"*40, combined="f"*40))
    record = direct_release(tmp_path, scope)
    assert direct_review(scope, record, tmp_path)
    for mutate in (lambda r: r.update(version=1), lambda r: r.pop("full"),
                   lambda r: r.update(held_out=[direct_case(tmp_path)]),
                   lambda r: r["full"]["source"].update(source="b"*64),
                   lambda r: r["full"]["target"].update(direct=False),
                   lambda r: r["full"]["target"].update(indexes=False),
                   lambda r: r["full"]["source"].update(format=8),
                   lambda r: r["full"]["source"]["files"][0].update(allocated=99999999),
                   lambda r: r["fixture"]["target"].update(route=["format6", "expanded", "installed"]),
                   lambda r: r["full"]["devices"][0].update(peak=10**15),
                   lambda r: r["fixture"]["facts"][0].update(kind="index"),
                   lambda r: r["duration"].update(first_cold_restore_seconds=0),
                   lambda r: r["duration"].update(machine_seconds=9999),
                   lambda r: r["duration"]["included"].append("installation"),
                   lambda r: r["full"]["target"]["replicas"].reverse(),
                   lambda r: r["full"]["target"]["geometry"].update(rows=32),
                   lambda r: r["duration"]["included"].remove("templates"),
                   lambda r: r["proofs"].pop("rollback"),
                   lambda r: r["layout_review"].update(parquet="selected")):
        bad = direct_release(tmp_path, scope)
        mutate(bad)
        assert not direct_review(scope, bad, tmp_path)


def test_physical_minima_count_every_copy_once_and_allow_read_only_sources(tmp_path):
    from scripts.compare_storage import direct_storage
    from scripts.profile_storage import fingerprint

    def verdict(case):
        return direct_storage(_bind_cut(tmp_path, case), tmp_path)["decision"]

    for mutation in (
        lambda c: c["devices"][0].update(peak=1, next_save=1),
        lambda c: c["devices"][0].update(peak=11599),
        lambda c: c["devices"][0].update(next_save=22599),
        lambda c: c["devices"][0].update(scratch=30000),
        lambda c: c["copies"][1][0].update(inode=c["copies"][0][0]["inode"]),
        lambda c: c["copies"][1].pop(),
        lambda c: c["copies"][1][2].update(sha256="a"*64),
    ):
        case = direct_case(tmp_path, 128, "parquet")
        mutation(case)
        assert verdict(case) == "inconclusive"

    case = direct_case(tmp_path)
    case["devices"][0].update(peak=11600, next_save=22600)
    assert verdict(case) == "within margin"
    for f in case["source"]["files"]:
        f.update(device=1)
    src = case["source"]
    src.pop("inventory")
    src["inventory"] = case["target"]["source_inventory"] = fingerprint(src)
    case["devices"].append(dict(device=1, free=0, reserve=0, indivisible=0, peak=0, next_save=0,
                                scratch=0, save_scratch=0))
    assert verdict(case) == "within margin"
    case["copies"][1][0].update(device=1)
    assert verdict(case) == "inconclusive"


def test_direct_provenance_and_engine_disposition(tmp_path):
    import json
    from scripts.compare_storage import direct_review
    scope = dict(builds=dict(importer="a"*40, combined="c"*40))
    record = direct_release(tmp_path, scope, "python")
    assert direct_review(scope, record, tmp_path)
    scope["native_import"] = True
    assert not direct_review(scope, record, tmp_path)
    record = direct_release(tmp_path, scope)
    assert direct_review(scope, record, tmp_path)
    scope["native_import"] = False
    assert not direct_review(scope, record, tmp_path)
    scope["native_import"] = True
    for mutate in (
        lambda p: p.update(parent=record["fixture"]["source"]["inventory"]),
        lambda p: p.update(parent_publication=record["fixture"]["source"]["publication"]),
        lambda p: p.update(generator="scripts.storage_peak.sample"),
        lambda p: p.update(publication=record["full"]["source"]["publication"]),
        lambda p: p.update(catalog="pinned-fixture"),
        *(lambda p,k=k: p["calibration"].update({k:p["selection"][k]}) for k in ("rows","results","templates")),
    ):
        refs = record["held_out"][0]["evidence"]
        digest = refs["provenance"]
        receipt = json.loads((tmp_path/(digest+".json")).read_bytes())
        mutate(receipt)
        refs["provenance"] = _proof(tmp_path, receipt)
        assert not direct_review(scope, record, tmp_path)
        refs["provenance"] = digest
    for mutate in (lambda r: r["reference"].update(engine="native"), lambda r: r["control"].update(layout="parquet"),
                   lambda r: r["candidate"].update(engine="other"), lambda r: r.update(disposition="retain")):
        digest = record["engine_review"]
        rev = json.loads((tmp_path/(digest+".json")).read_bytes())
        mutate(rev)
        record["engine_review"] = scope["migration"]["engine_review"] = _proof(tmp_path, rev)
        assert not direct_review(scope, record, tmp_path)
        record["engine_review"] = scope["migration"]["engine_review"] = digest


def test_unavailable_scanner_leaves_analytical_result_open(monkeypatch, tmp_path):
    from scripts import evidence_queries

    monkeypatch.setattr(evidence_queries, "find_spec", lambda _: None)
    assert evidence_queries.queries(tmp_path/"unused.sqlite", []) is None


def test_analytical_join_rejects_duplicate_and_missing_occurrences(tmp_path):
    import json
    import sqlite3
    import subprocess
    import sys
    from contextlib import closing

    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    path = tmp_path/"a's.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE evidence_occurrences(ordinal INTEGER,identity BLOB, generation INTEGER,
            entry TEXT,representative INTEGER,status TEXT,matched INTEGER,prefix INTEGER,proposal BLOB,evaluation BLOB)""")
        for n in (1, 2):
            db.execute("INSERT INTO evidence_occurrences VALUES(?,?,1,'A',1,'reusable',?,10,?,?)",
                       (n, bytes([n]), 2**54+n, bytes([n]), b"binding"))

    def run(ordinals, **changes):
        segment = tmp_path/"part.parquet"
        columns = dict(ordinal=ordinals, identity=[bytes([n]) for n in ordinals],
                       generation=[1]*len(ordinals), entry=["A"]*len(ordinals),
                       representative=[1]*len(ordinals), status=["reusable"]*len(ordinals),
                       matched=[2**54+n for n in ordinals], prefix=[10]*len(ordinals))
        pq.write_table(pa.table(columns | changes), segment)
        return subprocess.run([sys.executable, "-m", "scripts.evidence_queries"], capture_output=True,
                              text=True, input=json.dumps(dict(database=str(path), files=[str(segment)])))

    ok = run([1, 2])
    assert ok.returncode == 0, ok.stderr
    if json.loads(ok.stdout) is None:
        pytest.skip("optional DuckDB SQLite scanner unavailable")
    assert json.loads(ok.stdout) == [[1, "reusable", 2, 2**55+3, 20, 2, 1, 1]]
    assert "duplicate evidence" in run([1, 1]).stderr
    assert "unmatched detail" in run([1]).stderr
    # These swaps preserve the aggregate and identities. Validate each
    # projected field before trusting a summary from the external files.
    for changes in (dict(matched=[2**54+2, 2**54+1]), dict(prefix=[9, 11]),
                    dict(status=["pending", "reusable"]), dict(matched=[None, 2**54+2])):
        assert "unmatched detail" in run([1, 2], **changes).stderr


def test_isolated_evidence_pilot_requires_exact_work_and_measures_both_layouts(tmp_path, stopped_publication):
    pytest.importorskip("pyarrow.parquet")
    from scripts import evidence_pilot as pilot
    from oeis_learn import evidence_store as store

    old = stopped_publication
    observations = []
    for arm in ("sqlite", "parquet"):
        directory = tmp_path/arm
        directory.mkdir()
        output = directory/"result"
        seal = store.prepare(old.state, old.catalog, output, layout=arm, rows=2, shard_groups=2)
        result = pilot.probe(output, seal["digest"], 4, points=3, pages=1)
        assert len(result["timing"]["point_warm"]) == len(result["timing"]["point_cold"]) == 3
        assert result["files"]["allocated"] >= result["files"]["length"]
        assert result["files"]["shards"] == (2 if arm == "parquet" else 0)
        assert result["files"]["index"] + result["files"]["segments"] + result["files"]["seal"] == result["files"]["length"]
        observations.append(result)
    first, second = observations
    pilot.match(first, second)
    for key in first["work"]:
        with pytest.raises(ValueError, match="mismatch"):
            pilot.match(first, dict(second, work=dict(second["work"], **{key: "changed"})))
    with pytest.raises(ValueError):
        pilot.run(tmp_path/"invalid", pairs=1)


def test_isolated_evidence_report_rejects_incomplete_or_unmatched_pairs(tmp_path):
    import json
    from scripts.compare_storage import evidence_pilot
    from scripts.profile_storage import fingerprint

    inputs = {str(n): {"ordered": str(n)} for n in (261, 271, 281, 291, 301, 576)}
    plan = dict(scope="CPU evidence diagnostic only", pairs=2, revision="A", inputs=inputs)
    (tmp_path/"design.json").write_text(json.dumps(plan))
    sizes = dict(point_cold=100, point_warm=100, aggregate=100, page=8, save=5, restore=1, replay=1)
    timing = {k: [[100, 80]]*n for k, n in sizes.items()}
    timing["import"] = [[200, 150]]
    rows = []
    for n in (301, 576):
        cuts = [261, 271, 281, 291, 301] if n == 301 else [576]*5
        for pair in range(2):
            for position in range(2):
                arm = ("sqlite", "parquet")[position ^ pair]
                saves = [dict(generation=i+1, events=count, copied=10, reused=2, allocated=16)
                         for i, count in enumerate(cuts)]
                rows.append(dict(pair=pair, position=position, arm=arm, timing=timing, revision="A",
                                 files=dict(length=100, allocated=120, index=60, segments=30, seal=10),
                                 saves=saves, work=dict(events=n, ordered=str(n)), design=fingerprint(plan)))

    def report(data):
        (tmp_path/"raw.jsonl").write_text("".join(json.dumps(r)+"\n" for r in data))
        return evidence_pilot(tmp_path)

    valid = report(rows)
    assert valid["decision"] == "diagnostic only"
    result = valid["cases"]["301"]["sqlite"]
    assert result["metrics"]["point_cold"]["samples"] == 200 and result["copied"] == 50
    for invalid in (rows[:-1], rows+[rows[-1]], [rows[1], rows[0], *rows[2:]],
                    [dict(rows[0], work=dict(rows[0]["work"], points="other")), *rows[1:]],
                    [dict(rows[0], timing=dict(timing, save=[[1, 1]])), *rows[1:]]):
        assert report(invalid)["decision"] == "inconclusive"


def test_isolated_evidence_memory_excludes_launcher_high_water(tmp_path):
    pytest.importorskip("pyarrow.parquet")
    from scripts.evidence_pilot import process_peak_kib

    status = tmp_path/"status"
    assert process_peak_kib(status) is None
    status.write_text("VmRSS: 123 kB\nVmHWM:\t  5678 kB\n")
    assert process_peak_kib(status) == 5678
    status.write_text("VmRSS: 123 kB\n")
    assert process_peak_kib(status) is None


def test_installed_panel_charges_both_segment_copies_and_requires_next_step(tmp_path):
    import json
    from scripts.compare_storage import evidence_pilot
    from scripts.profile_storage import fingerprint

    plan = dict(scope="CPU installed evidence diagnostic", revision="test", pairs=2,
                inputs={str(n): dict(ordered="order", expected=dict(roots="roots"),
                                     historical=dict(classification="checks")) for n in (301, 576)})
    (tmp_path/"design.json").write_text(json.dumps(plan))
    costs = {k: [[12, 8]] for k in ("preview", "install", "restore", "export", "review", "save", "replay")}
    costs.update(point=[[10, 9]]*50, page=[[15, 11]]*8, receipt=[[10, 9]]*50, donor=[[10, 9]]*50)
    sizes = dict(length=1000, allocated=4096)
    rows = []
    for n in (301, 576):
        for pair in range(2):
            for position in range(2):
                arm = ("sqlite", "parquet")[pair ^ position]
                size = 12 if arm == "parquet" else 0
                first = dict(image=800, segments=size, installed=sizes, recovery=sizes, stage=sizes, rollback=sizes)
                work = dict(events=n, ordered="order", roots="roots", classification="checks",
                            learner=dict(next_step="step"), reviews="review", donors="donor", receipts="receipt",
                            replay="replay", replayed=1)
                rows.append(dict(pair=pair, position=position, arm=arm, revision="test", timing=costs, work=work,
                                 first=first, second=dict(first, segments=2*size), design=fingerprint(plan)))

    def result():
        (tmp_path/"raw.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
        return evidence_pilot(tmp_path)

    assert result()["cases"]["576"]["parquet"]["second"]["segments"] == 24
    rows[1]["second"]["segments"] = 12
    assert "cases" not in result()
    rows[1]["second"]["segments"] = 24
    for key in ("receipts", "donors", "replay"):
        old = rows[1]["work"][key]
        rows[1]["work"][key] = "changed"
        assert "cases" not in result()
        rows[1]["work"][key] = old
    rows[1]["work"]["learner"]["next_step"] = "different"
    assert "cases" not in result()
