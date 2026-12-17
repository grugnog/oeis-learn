"""Check the local comparison independently of noisy timing measurements."""

from copy import deepcopy

import pytest

from assessment.worker_scale import compare, fixed


def comparison():
    row = dict(split=[2, 2, 2], pending=0, worker_failures=0, source_errors=0,
               proposals_s=100, updates_s=20, resources=dict(peak_rss=1000),
               replay=dict(evidence="same", proposals_s=200, updates_s=10,
                           peak_rss=1000, direct_p95_ms=20))
    auto = dict(row, scaling=dict(settled=True, error=None, split=row["split"]))
    return [dict(fixed=deepcopy(row), auto=deepcopy(auto)) for _ in range(3)]


def test_local_reference_scales_with_worker_budget():
    assert fixed(4) == [2, 1, 1] and fixed(6) == [2, 2, 2] and fixed(30) == [2, 16, 12]
    assert all(sum(fixed(n)) == n and max(fixed(n)) <= 16 for n in range(4, 31))


def test_settled_rates_are_paired_and_separate_from_startup():
    pairs = comparison()
    for pair, fixed_rate, auto_rate in zip(pairs, (10, 100, 90), (2, 95, 100)):
        pair["fixed"]["proposals_s"] = fixed_rate
        pair["auto"].update(warm_s=90., proposals_s=auto_rate, updates_s=19.)
        pair["auto"]["replay"]["direct_p95_ms"] = 21.
    report = compare(pairs, 6)
    assert report["passed"] and report["rates"]["proposals_s"]["median"] == .95
    with pytest.raises(ValueError, match="complete pairs"):
        compare(pairs[:2], 6)


@pytest.mark.parametrize("change,check", [
    (dict(updates_s=18.9), "updates_s"), (dict(proposals_s=94), "proposals_s"),
    (dict(worker_failures=1), "failures"), (dict(pending=1), "failures"),
    (dict(split=[2, 3, 2]), "budget"), (dict(resources={"peak_rss": 1100}), "training_peak_rss"),
    (dict(scaling=dict(settled=False)), "settled"),
    (dict(replay={"direct_p95_ms": 21.01}), "direct_p95_ms"),
    (dict(replay={"peak_rss": 1051}), "peak_rss"),
    (dict(replay={"updates_s": 9.4}), "replay_updates_s"),
    (dict(replay={"evidence": "changed"}), "outcomes"),
])
def test_no_throughput_gain_waives_a_guard(change, check):
    pairs = comparison()
    for pair in pairs:
        if "replay" in change:
            pair["auto"]["replay"].update(change["replay"])
        else:
            pair["auto"].update(change)
    report = compare(pairs, 6)
    assert not report["passed"] and not report["checks"][check]


def test_switch_only_idle_workers_and_never_oversubscribe(catalog, tmp_path, monkeypatch):
    from assessment.worker_scale import set_split
    from oeis_learn.run import Run
    from contextlib import closing

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    with closing(Run(root, tmp_path / "state", "cpu", fast_workers=2, solver_workers=1, check_workers=2)) as run:
        pool = run.workers
        add = pool.add_worker
        fast = [s for s in pool.slots if s.lane == "fast"]

        def grow(lane):
            assert len(pool.slots) < 5
            add(lane)

        monkeypatch.setattr(pool, "add_worker", grow)
        run.submit(run.page()[0], "(program (return $index))")
        with pytest.raises(ValueError, match="drain"):
            set_split(run, [2, 2, 1], 5)
        run.drain()
        with pytest.raises(ValueError, match="budget"):
            set_split(run, [2, 2, 2], 5)
        for split in ([2, 2, 1], [2, 1, 2]):
            set_split(run, split, 5)
            assert [s for s in pool.slots if s.lane == "fast"] == fast
            assert [run.fast_workers, run.solver_workers, run.check_workers] == split
            run.submit(run.page()[0], "(program (return $index))")
            run.drain()
            assert not pool.depth() and not run.worker_failures


def test_missing_comparative_samples_cannot_pass_or_lose_other_checks():
    pairs = comparison()
    pairs[1]["fixed"]["updates_s"] = 0
    pairs[1]["auto"]["resources"]["peak_rss"] = None
    report = compare(pairs, 6)
    assert not report["passed"]
    assert not report["checks"]["training_peak_rss"] and not report["checks"]["updates_s"]
    assert report["checks"]["outcomes"] and report["rates"]["updates_s"]["ratios"][1] is None


def test_condensed_replay_checks_identical_jobs_and_fences_each_stream(tmp_path):
    from assessment.worker_scale import replay
    from assessment.storage_study import fixture
    from contextlib import closing
    from oeis_learn.run import Run
    from unittest.mock import patch, Mock
    import os
    import shutil

    root, pin = tmp_path / "catalog", tmp_path / "pin"
    fixture(root, pin, 32)
    rows = []
    for i, (solver, check) in enumerate(((1, 2), (2, 1))):
        state = shutil.copytree(pin, tmp_path / f"arm-{i}")
        fence = Mock()
        with patch.dict(os.environ, OEIS_PHASE_TIMING="1", OEIS_HANDOFF_METRICS="1"):
            with closing(Run(root, state, "cpu", solver_workers=solver, check_workers=check, fast_workers=2,
                             training_batch_size=32, cross_target_matching=True, archive_transfer=True)) as run:
                rows.append(replay(run, proposals=96, synchronize=fence))
        assert fence.call_count == 5
        assert rows[-1]["optimizer_steps"] == 3 and rows[-1]["direct_samples"] > 0
        assert all(s["proposals"] == s["completed"] == 96 and s["cap"] == 8 for s in rows[-1]["streams"])
        # Preserve enough detail to locate a disagreement in the single return.
        assert len(rows[-1]["warmup_waves"]) == 1
        assert all({"fits", "visible", "admissions", "probes", "learning_rng"} <= s["waves"][0].keys()
                   for s in rows[-1]["streams"])
    assert rows[0]["evidence"] == rows[1]["evidence"]
