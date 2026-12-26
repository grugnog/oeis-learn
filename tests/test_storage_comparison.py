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


def test_read_blocks_cannot_mix_sizes_or_pool_warm_and_cold():
    from scripts.compare_storage import reduce_stratum
    spec = {"extra": 100}
    rows = [dict(pair=pair, position=pos, arm=pos ^ (pair % 2), block=0, stratum="read/100",
                 extra=100, start="same", build="same", clock_resolution=1e-9,
                 reads={key: dict(keys="k", result=key, cold=500, restore=400, fanout=164, warm=[100]*8)
                        for key in ("point", "donor")}) for pair in range(6) for pos in range(2)]
    def reduce():
        return reduce_stratum(rows, spec, count=12, repeat=1, calibration=True)
    result = reduce()
    assert not result["pass"]
    assert result["metrics"]["point_cold"]["samples_per_arm"] == 6
    assert result["metrics"]["donor_warm"]["samples_per_arm"] == 48
    read = rows[-1]["reads"]["donor"]
    for key, change in (("warm", [0]*8), ("fanout", 163), ("cold", math.nan), ("restore", 501)):
        before = read[key]
        read[key] = change
        assert reduce()["decision"] == "inconclusive"
        read[key] = before
    read["result"] = "different"
    assert reduce()["decision"] == "regression"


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
               first_update=.4, resolved=3, checked=4)
    result = throughput_result(row, 2)
    assert result["diagnostic"] and "pass" not in result and not result["issues"]
    assert result["checks_hour"] == result["late_steps_hour"] == 3600
    assert result["save_samples"] == 2 and result["remaining_at_cutoff"] == 1
    assert throughput_result(dict(row, demand_exhausted=True), 2)["issues"]
    assert throughput_result(dict(row, pending=1), 2)["issues"]
    row["thirds"][0]["steps"] = 0
    row["thirds"][1]["steps"] += 1
    assert throughput_result(row, 2)["issues"] == ["empty reference window"]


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
                   reused=0, first_update=.6, steps=n, learning="l", rng="r", pid=3, independent_restore=4,
                   flow=[[i, .125*i if paced else 0., .4*i, .4*i+.25] for i in ids],
                   routine_windows=[[.4*k-.14, .4*k-.04] for k in (n//3, 2*n//3)],
                   cutoff=dict(due=n, entered=8, completed=7, owned=1, waiting=n-8, future=0),
                   wall=n*.4+1, drain=n*.4-2, drain_steps=n-7, drain_checks=(n-7)*16,
                   thirds=[dict(seconds=1, checks=16*k, steps=k) for k in (2, 3, 2)],
                   saves=[.1, .1, .2], save_ids=[1, 2, 3], final=.2, stop=.2, exit_cpu=.1,
                   independent_cpu=1., startup_cpu=.1, after_cpu=.2, helper_start_ns=10, helper_stop_ns=20,
                   coordination=dict(charged_cpu_ns=500000010, process_cpu_ns=500000000, shifted_cpu_ns=10),
                   start_counts=dict(new_verdicts=spec["depth"]*128), retained_saves=int(bool(spec["depth"])))
        if broken and spec["depth"] == 10:
            row["demand_exhausted"] = True
        return row

    calls = []
    out = tmp_path / "rates"
    build = dict.fromkeys(("guest", "python", "torch", "z3", "sqlite", "options", "hardware", "revision"), "control")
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
    raw.write_text("\n".join(rows[:-1]))
    assert not assess_rates(out, design)["rates_stable"]
    (out / "preflight" / "raw.jsonl").write_text("")
    assert "preflight" in assess_rates(out, design)["reason"]


@pytest.mark.serial
def test_sustained_control_reopens_genuine_history_and_reconciles_the_tail(tmp_path):
    import sys
    from scripts.profile_storage import live_env, observe
    from scripts.profile_workload import storage_work_errors
    from scripts.compare_storage import _valid_flow

    spec = dict(mode="burst", waves=6, duration=.001, depth=1, reads=False)
    row = observe(sys.executable, tmp_path, spec, live_env())
    assert row["start_counts"]["new_verdicts"] == 8 * 16
    assert row["resolved"] == 6 * 16 and row["steps"] >= 6
    assert row["cutoff"]["completed"] < 6 and _valid_flow(row, 6)
    assert not _valid_flow(dict(row, routine_windows=row["routine_windows"][::-1]), 6)
    assert row["roots"] == row["replay"] and len(row["save_ids"]) == 3
    assert row["coordination"]["charged_cpu_ns"] > row["cpu"] * 1e9
    assert not storage_work_errors(row)


@pytest.mark.serial
def test_cold_readers_reopen_the_same_entry_and_its_real_checkpoint(tmp_path):
    import sys
    from scripts.profile_storage import live_env, reader_cut, reader_observation

    env = live_env()
    reader_cut(sys.executable, tmp_path, 1, env)
    sample = reader_observation(sys.executable, tmp_path, 1, env)
    for record in sample["reads"].values():
        assert record["fanout"] == 65
        assert record["restore"] > 0 and record["cold"] > record["restore"]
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
    assert result["ratio"] == 2 and result["lower"] == 1 and result["decision"] == "inconclusive"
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
    rng = Random(455)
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
    for variant in ("original", "combined-parallel"):
        root = tmp_path / variant
        root.mkdir()
        row = measure(sys.executable, root, "live", env=live_env(),
                      settings=dict(variant=variant, repeats=1, updates=1))
        if reference is None:
            reference = row
        result = summarize_live(reference, row)
        assert result["steps_hour"] > 0 and result["checks_hour"] > 0
        assert row["training"]["attempts"] == 80 and row["training"]["steps"] >= 5
        assert row["recovery_bytes"] >= row["image_bytes"] * 2
        assert all(x > 0 for x in row["save_ns"])
        assert len(row["checkpoint_phases"]) == 5
        assert all("verify_ranges" in phases for phases in row["checkpoint_phases"][2:])
        assert sum(row["outside_save_ns"].values()) + sum(row["save_ns"]) == round(row["wall"] * 1e9)
        assert row["space"]["allocated"]["images"] > 0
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
    rows[-1]["mode"] = "paced"
    assert report()["decision"] == "inconclusive"


@pytest.mark.parametrize("case", ["reuse", "build", "stale", "failure", "latency", "live", "hip", "hip-calibrate",
                                  "invalid", "extra"])
def test_podman_cpu_pilot(tmp_path, case):
    import os
    import subprocess

    repo = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    env = dict(os.environ, PATH=str(tmp_path)+os.pathsep+os.environ["PATH"], HOME=str(tmp_path),
               OEIS_HIP_IMAGE="pinned" if case == "stale" else "", CASE=case, REVISION=revision)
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
if [[ "$2" == scripts.profile_storage ]]; then
    echo "running pilot"
    if [[ "$CASE" == failure ]]; then exit 23; fi
else
    echo '{"summary":true}'
fi
""")
    for tool in (python, podman):
        tool.chmod(0o755)
    args = {"latency": ["--latency"], "live": ["--live"], "hip": ["--hip-throughput"],
            "hip-calibrate": ["--hip-calibrate"], "invalid": ["--typo"],
            "extra": ["--latency", "extra"]}.get(case, [])
    proc = subprocess.run(["bash", str(repo / "scripts/pilot-storage.sh"), *args], cwd=tmp_path,
                          capture_output=True, text=True, env=env, timeout=15)
    if case in ("invalid", "extra"):
        assert proc.returncode == 2 and "Usage" in proc.stderr and not (tmp_path / "calls").exists()
        return
    calls = (tmp_path / "calls").read_text()
    if case == "stale":
        assert proc.returncode and "does not match" in proc.stderr and "run --rm" not in calls
        return
    assert ("build --build-arg OEIS_CODE_REVISION=" + revision in calls) == (case == "build")
    assert "--userns=keep-id" in calls and "dst=/state" not in calls
    assert ("--device" in calls) == case.startswith("hip")
    for name in ("scripts", "tests"):
        assert f"src={repo}/{name},dst=/opt/oeis-learn/{name},readonly" in calls
    assert "PYTHONPATH=/opt/oeis-learn/tests" in calls
    if case.startswith("hip"):
        assert proc.returncode == 0, proc.stderr
        assert "--runtime=crun run" in calls and "--device /dev/kfd" in calls and "--group-add=keep-groups" in calls
        work, = tmp_path.glob(f"oeis-storage-{case}.*")
        flags = ("--throughput --accelerator hip" if case == "hip" else
                 "--rate-calibration --accelerator hip --seconds 36 --waves 336 --burst-waves 576")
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
