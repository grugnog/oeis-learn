"""Fault injection on small local observations. No historical inputs or timing assertions."""
import json
import signal

import pytest

import replay
from replay import Result, Unit, run

RECEIPTS = dict(catalog="fixture-v1", code="control-v1", panel="two", split="fixed",
                guest=None, model=None, features=None)
SETTINGS = dict(qualification="full", workers=1)
UNITS = [Unit("cold", 8, ("a", "b")), Unit("warm", 19, ("b", "a"))]


def quiet():
    return {"cgroup_usage_usec": 0, "cgroup_nr_throttled": 0}


@pytest.fixture(autouse=True)
def local(monkeypatch, tmp_path):
    # Keep correctness tests independent of other processes and real clocks.
    monkeypatch.setattr(replay, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(replay, "snapshot", quiet)
    monkeypatch.setattr(replay.time, "sleep", lambda seconds: None)


def zero(unit, arm):
    return Result({"submitted": 8}, {"first": 0}, missing={"fuel": "not instrumented"})


def compare(tmp_path, execute=zero, **kw):
    return run(tmp_path / "study", RECEIPTS, SETTINGS, UNITS, execute, **kw)


def test_overrun_missing_counter_and_zero_yield_are_evidence(tmp_path, capsys):
    summary = compare(tmp_path, estimate_s=0)
    assert summary["status"] == "completed" and not summary["pending"]
    assert summary["completed"] == 2 and len(summary["timing_pairs"]) == 2
    assert "estimate" in str(summary["warnings"])
    for pair in summary["pairs"].values():
        for arm in pair["observations"]:
            assert arm["validity"] == "valid" and arm["completeness"] == "partial"
            assert arm["missing"]["fuel"] and arm["outcomes"]["first"] == 0
            assert arm["selection"] == "inconclusive"
    progress = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert progress["elapsed_s"] >= 0 and progress["last_completion_ns"]
    assert progress["resources"]["process_s"] >= 0 and progress["stop_cause"]


@pytest.mark.parametrize("clean", [False, True])
def test_resume_only_missing_pairs(tmp_path, clean):
    seen = []

    def stop(unit, arm):
        if clean and unit.name == "cold" and arm == "b":
            signal.raise_signal(signal.SIGINT)
        elif unit.name == "warm":
            raise KeyboardInterrupt
        return zero(unit, arm)

    before = compare(tmp_path, stop)
    assert before["status"] == ("paused" if clean else "interrupted")
    assert before["completed"] == len(before["pending"]) == 1
    saved = next(iter(before["pairs"].values()))

    def record(unit, arm):
        seen.append((unit.name, arm))
        return zero(unit, arm)

    after = compare(tmp_path, record)
    assert seen == [("warm", "b"), ("warm", "a")]
    assert saved in after["pairs"].values() and not after["pending"]
    assert compare(tmp_path, lambda *_: pytest.fail("unexpected repeat"))["completed"] == 2


def test_changed_receipt_or_configuration_refuses_mixed_resume(tmp_path):
    compare(tmp_path)
    for receipts, settings in [(dict(RECEIPTS, catalog="changed"), SETTINGS),
                               (RECEIPTS, dict(SETTINGS, workers=4))]:
        with pytest.raises(ValueError, match="incompatible"):
            run(tmp_path / "study", receipts, settings, UNITS, zero)
    assert compare(tmp_path, lambda *_: pytest.fail("lost earlier pairs"))["completed"] == 2


def test_corrupt_unit_only_is_quarantined(tmp_path):
    before = compare(tmp_path)
    bad, good = before["pairs"]
    path, = (tmp_path / "study" / "units" / bad).glob("*.json")
    path.write_text('{"broken":1}')
    seen = []

    def record(unit, arm):
        seen.append(unit.name)
        return zero(unit, arm)

    after = compare(tmp_path, record)
    assert after["quarantined"] and path.read_text() == '{"broken":1}'
    assert after["pairs"][good] == before["pairs"][good]
    assert seen == [before["pairs"][bad]["unit"]["name"]] * 2


def test_one_wrong_result_excludes_the_arm_even_after_restart(tmp_path):
    def wrong(unit, arm):
        ids = [1, 3] if arm == "b" and unit.name == "warm" else [1, 2]
        return Result({"lookups": 2}, {"ids": ids}, expected={"ids": [1, 2]})

    first = compare(tmp_path, wrong)
    for summary in (first, compare(tmp_path)):
        assert summary["unsafe"] == ["b"] and summary["eligible"] == ["a"]
        assert summary["completed"] == 2


def test_exclusive_across_destinations(tmp_path):
    def overlap(unit, arm):
        with pytest.raises(BlockingIOError):
            compare(tmp_path / "other")
        return zero(unit, arm)

    assert compare(tmp_path, overlap)["completed"] == 2


@pytest.mark.parametrize("sample", [1, 5])  # preflight or second arm of first pair
def test_competition_keeps_raw_evidence_and_repeats_only_affected_pair(tmp_path, monkeypatch, sample):
    snapshots = iter(range(100))
    monkeypatch.setattr(replay, "snapshot",
                        lambda: {**quiet(), "cgroup_usage_usec": 1_000_000 * (next(snapshots) >= sample)})
    seen = []

    def record(unit, arm):
        seen.append(unit.name)
        return zero(unit, arm)

    summary = compare(tmp_path, record)
    assert seen.count("cold") == 4 and seen.count("warm") == 2
    assert len(summary["timing_pairs"]) == 2
    attempts = [json.loads(p.read_text()) for p in (tmp_path / "study/units").glob("*/*.json")]
    noisy, = [pair for pair in attempts if pair["contaminated"]]
    assert all(arm["validity"] == "valid" for arm in noisy["observations"])


def test_discovery_windows_keep_counter_checks(tmp_path):
    endpoint = dict(run_id="fixture", proposal_sources={}, save_generation=1,
                    training_metrics={"optimizer_steps": 0}, elapsed_seconds=0,
                    discovery_clock=dict(from_generation=1, scope="active", active_seconds=0,
                                         save_stalls=0),
                    discovery_events=dict(first_ids=0, first_by_band={}, first_by_route={},
                                          first_by_source={}))

    def measured(unit, arm):
        return Result({}, {}, interval=(endpoint, endpoint))

    row = next(iter(compare(tmp_path, measured)["pairs"].values()))["observations"][0]
    assert row["work"]["interval"]["first_ids"] == 0
    assert row["work"]["interval"]["undefined"]["per_active_hour"] == "zero denominator"


def test_observed_order_and_duplicates_take_precedence():
    from workloads import Arrival, slices
    first = Arrival(10, "A000001", "(program (return $index))")
    events = (first, first, Arrival(11, "A000002", first.program))
    cold, warm = slices(observed=events)
    assert (cold.cache, warm.cache) == ("cold", "warm")
    assert cold.arrivals == warm.arrivals == events and cold.source == "observed"
    with pytest.raises(ValueError, match="order"):
        list(slices(observed=events[::-1]))


def test_synthetic_controls_and_order():
    from workloads import LOOP, controls, paired, slices
    catalog = controls()
    assert sum(all(i == v for i, v in pairs) for pairs in catalog.values()) >= 1000
    assert any(pairs[-1][0] - pairs[-2][0] > 10_001 for pairs in catalog.values())
    loads = {s.name: s for s in slices() if s.cache == "cold"}
    assert all(s.source.startswith("synthetic") for s in loads.values())
    typical = loads["591/s"].arrivals
    assert len(typical) == 591 and typical[-1].ns < 10**9
    assert loads["lighter"].arrivals[-1].ns > typical[-1].ns > loads["heavier"].arrivals[-1].ns
    assert loads["burst"].arrivals[0].ns == loads["burst"].arrivals[1].ns
    assert any(a.program == LOOP and catalog[a.origin][0][0] > 1_000_000 for a in typical)
    assert len({(a.origin, a.program) for a in typical}) < len(typical)
    assert all([(a.origin, a.program) for a in s.arrivals] ==
               [(a.origin, a.program) for a in typical] for s in loads.values())
    ab, ba = paired(["cold"], ("a", "b"), seeds=[8, 19])
    assert ab.order == ba.order[::-1] and ab.seed == 8 and ba.seed == 19


def test_persistent_interference_defers_only_timings(tmp_path, monkeypatch):
    samples = iter(range(100))
    monkeypatch.setattr(replay, "snapshot", lambda: {**quiet(), "cgroup_usage_usec": next(samples) * 10**6})
    noisy = compare(tmp_path)
    assert noisy["completed"] == 2 and not noisy["timing_pairs"]
    assert len(noisy["retry_timing"]) == 2
    assert len(list((tmp_path / "study/units").glob("*/*.json"))) == 4
    monkeypatch.setattr(replay, "snapshot", quiet)
    clean = compare(tmp_path)
    assert len(clean["timing_pairs"]) == 2 and not clean["retry_timing"]


def test_each_arm_has_independent_setup_and_frozen_observations(tmp_path):
    buffer = []

    def setup(unit, arm):
        buffer[:] = [arm]

    def execute(unit, arm):
        return Result({}, {"answer": buffer}, expected={"answer": [arm]})

    summary = compare(tmp_path, execute, setup=setup)
    for pair in summary["pairs"].values():
        assert [r["outcomes"]["answer"][0] for r in pair["observations"]] == pair["unit"]["order"]


def test_throttled_pair_is_annotated_and_rechecked(tmp_path, monkeypatch):
    samples = iter(range(100))
    monkeypatch.setattr(replay, "snapshot",
                        lambda: {**quiet(), "cgroup_nr_throttled": int(next(samples) >= 3)})
    summary = compare(tmp_path)
    assert "throttl" in str(summary["warnings"])
    attempts = [json.loads(p.read_text()) for p in (tmp_path / "study/units").glob("*/*.json")]
    assert len(attempts) == 3 and len(summary["timing_pairs"]) == 2
    noisy, = [pair for pair in attempts if pair["contaminated"]]
    assert noisy["observations"][0]["cost"]["cgroup_nr_throttled"] == 1


def test_parallel_driver_process_cannot_start_second_clock(tmp_path):
    """A second invocation has its own Python state and output directory."""
    import subprocess
    import sys

    script = """
import fcntl
import sys
with open(sys.argv[1], "r+") as f:
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("blocked")
    else:
        print("acquired")
"""

    def start():
        return subprocess.check_output(
            [sys.executable, "-c", script, str(replay.LOCK)], text=True).strip()

    with replay.exclusive():
        assert start() == "blocked"
    assert start() == "acquired"


@pytest.mark.parametrize("drop", ["cgroup_usage_usec", "cgroup_nr_throttled"])
@pytest.mark.parametrize("sample", [1, 3, 5])
def test_missing_isolation_counters_do_not_qualify_timing(tmp_path, monkeypatch, drop, sample):
    samples = iter(range(100))

    def clipped():
        counters = quiet()
        if next(samples) == sample:
            del counters[drop]
        return counters

    monkeypatch.setattr(replay, "snapshot", clipped)
    first = compare(tmp_path)
    resumed = compare(tmp_path, lambda *_: pytest.fail("unexpected repeat of completed work"))
    for summary in (first, resumed):
        assert summary["completed"] == 2 and not summary["pending"]
        assert summary["eligible"] == ["a", "b"] and "unavailable" in str(summary["warnings"])
        assert not summary["retry_timing"]
        key, = summary["unverified_timing"]
        assert summary["pairs"][key]["unit"]["name"] == "cold"
        assert set(summary["timing_pairs"]) == summary["pairs"].keys() - {key}


def test_unaligned_process_and_group_accounting_does_not_qualify_timing(tmp_path, monkeypatch):
    times = iter(range(100))
    monkeypatch.setattr(replay, "resources", lambda: dict(
        process_s=next(times), children_s=0, peak_process_rss_bytes=0))
    summary = compare(tmp_path)
    assert not summary["timing_pairs"] and len(summary["unverified_timing"]) == 2
    assert len(list((tmp_path / "study/units").glob("*/*.json"))) == 2


def test_real_evaluation_retains_work_through_pressure_and_refuses_bad_arm(tmp_path, local):
    from pathlib import Path
    import sys
    from oeis_learn import attribution, evaluation
    from oeis_learn.obligations import WorkPressure
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests"))
    from fixtures.catalog import fixture_catalog
    catalog = fixture_catalog(tmp_path)({"A000001": [(n, n) for n in range(30)]})
    proposal = dict(run="fault", cursor=1, entry="A000001", solver="fast", model_version=5,
                    policy="fixed", origin=attribution.origin("model"), rng_ref="seed",
                    structure="(program (return $index))", assignment=[])

    def execute(unit, arm):
        root = tmp_path / f"{unit.name}-{arm}"
        with evaluation.FittedReplay(catalog, root, slice_limit=10, max_pending=1) as run:
            run.enqueue([proposal])
            assert run.step()
            old = run.claim()
            with pytest.raises(WorkPressure):
                run.enqueue([dict(proposal, cursor=2)])
            run.save({"seed": unit.seed})
            frames = run.execute(old)
        with evaluation.FittedReplay(catalog, root, restore=True, slice_limit=10, max_pending=1) as run:
            with pytest.raises(ValueError):
                run.receive(old, frames)
            run.drain()
            program = run.publisher.training().entry_ids
            if arm == "b":
                # Suppress one actual recipient to check candidate exclusion.
                program.pop()
            return Result(dict(calls=run.stats()["guest_calls"]), dict(entries=program),
                          expected=dict(entries=["A000001"]), missing={"memory": "absent"})

    results = compare(tmp_path, execute=execute, estimate_s=0)
    assert results["unsafe"] == ["b"] and results["eligible"] == ["a"]
    assert compare(tmp_path, execute=pytest.fail, estimate_s=0)["completed"] == 2
    with pytest.raises(ValueError):
        run(tmp_path / "study", dict(RECEIPTS, catalog="different"), SETTINGS, UNITS, pytest.fail)


def test_unsafe_candidate_never_sets_a_paid_budget_or_gain(tmp_path):
    from allocation import matched, sensitivity
    from fits import summarize

    def measured(unit, arm):
        doomed = arm == "wrong"
        size = 1 if doomed else 8
        block = dict(attempts=size, elapsed_ns=size * 10, entries=["new"], rediscoveries=["parent"])
        return Result(dict(attempts=size, allocation=dict(counts=dict(model_opportunities=1))),
                      dict(invalid=int(doomed), decisions=[], eligible=["new", "parent"],
                           unseeded=["new"], rediscoveries=["parent"], first_current=2,
                           families={"fresh": 1}, blocks=[block], by_strategy={}, by_route={},
                           indirect={}, behaviors=1, improvement=0), expected=dict(invalid=0))

    plan = [Unit("mature", 8, ("control", "wrong", "valid"))]
    summary = run(tmp_path / "study", RECEIPTS, SETTINGS, plan, measured)
    assert summary["completed"] == 1 and summary["unsafe"] == ["wrong"]
    assert not summary["timing_pairs"] and summary["unsafe_pairs"]
    for result in (summary, run(tmp_path / "study", RECEIPTS, SETTINGS, plan, pytest.fail)):
        # The two valid observations survive an unsafe partner. The shorter
        # unsafe block cannot set the matched cutoff or supply a comparison.
        assert len(next(iter(result["pairs"].values()))["observations"]) == 3
        rows = matched(result)
        assert [row["arm"] for row in rows] == ["control", "valid"]
        assert [row["arm"] for row in summarize(result)] == ["control", "valid"]
        assert all(row["common_fits"] == 8 and row["completed"] == row["fit_matched"] == 1
                   and row["rediscoveries"] == 1 and row["time_matched"] is None for row in rows)
        assert [r["arm"] for r in sensitivity(rows, ["fresh"])] == ["valid"]
        result["unsafe"].append("control")
        assert [row["arm"] for row in summarize(result)] == ["valid"]
        assert not sensitivity(matched(result), ["fresh"])


def test_changed_evaluator_implementation_cannot_resume(tmp_path, monkeypatch):
    from pathlib import Path
    from oeis_learn import qualification

    compare(tmp_path)
    before = replay.capture.file_digest
    changed = Path(qualification.__file__).resolve()
    monkeypatch.setattr(replay.capture, "file_digest",
                        lambda path: "different" if Path(path).resolve() == changed else before(path))
    with pytest.raises(ValueError, match="incompatible"):
        compare(tmp_path)


def test_unseeded_control_has_no_solved_parents_and_matching_opportunities(tmp_path):
    import allocation
    from fixtures.catalog import fixture_catalog
    from oeis_learn.learning import Learner

    # Six visible control prompts. Only the zeroth and fourth bootstraps
    # can qualify as donors. The remaining four targets have no primed parent.
    catalog = fixture_catalog(tmp_path)({f"A{i+1:06}": [(j, i) for j in range(24)] for i in range(6)})
    program = "(program (return (param.get p0)))"
    rows = [dict(entry=f"A{i+1:06}", structure=program, assignment=[str(i)], family=i,
                 prompt=[[str(j), str(i)] for j in range(12)]) for i in range(6)]
    units = [u for u in allocation.schedule() if u.name == "unseeded"]
    assert units
    unit = units[0]
    data = dict(rows=rows, requests={str(unit.seed): [dict(model=program)]*len(rows)})
    learner = Learner("cpu")
    records = []
    for arm in ("control", "release-related"):
        policy = allocation.policies()[arm]
        trial = allocation.Trial(catalog, tmp_path / arm, "cpu", current=True, archive_transfer=True,
                                 seed=unit.seed, allocation_policy=policy)
        try:
            trial.prime(data, learner, unit)
            assert not trial.parents and len(trial.initial) == 2
            result = trial.execute(True)
            assert result.outcomes["rediscoveries"] == [] and len(result.outcomes["unseeded"]) == 4
            assert not result.outcomes["pending"] and not result.outcomes["invalid"]
            records.append(dict(arm=arm, work=result.work, outcomes=result.outcomes, cost=dict(elapsed_s=1)))
        finally:
            trial.close()
    # Exercise both matching boundaries. Synthetic time verifies arithmetic only.
    for row in records:
        for b in row["outcomes"]["blocks"]:
            b["elapsed_ns"] = b["attempts"] * 10
    summary = dict(timing_pairs=["one"], unsafe=[], pairs={"one": dict(
        unit=dict(name="unseeded", seed=unit.seed), observations=records)})
    matched = allocation.matched(summary)
    assert len(matched) == 2 and all(row["common_fits"] == 12 and row["common_ns"] == 120 for row in matched)
    assert all(row["fit_matched"] == row["time_matched"] == 4 for row in matched)
