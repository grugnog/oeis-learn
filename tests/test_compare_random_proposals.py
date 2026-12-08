from copy import deepcopy

from oeis_learn.proposal_report import compare

START = dict(generation=3, checkpoint_digest="test-checkpoint", catalog_revision="pinned")


def arm(policy):
    return dict(
        policy=policy,
        start=START.copy(),
        settings=dict(requested_seconds=3600, device="cuda", random_proposal_policy=policy, solver_workers=2),
        version="random-novelty/v1",
        size_budget={"max": 128},
        max_redraws=3,
        active_seconds=3600.0,
        completed_fits={"fast": 30, "solver": 10},
        distinct_canonical_submissions=10,
        raw_draws=20,
        exact_repeats=4,
        redraws=0,
        cap_fallbacks=0,
        newly_verified_by_band={"20-99": 4},
        output_affecting_loops=1,
        verified_structures=5,
    )


def test_match_and_report_rates():
    result = compare(arm("observe"), arm("redraw"))
    assert result["comparable"]
    assert result["arms"]["observe"]["entries_per_active_hour"] == {"20-99": 4.0}
    assert result["arms"]["redraw"]["canonical_submissions_per_fit"] == 0.25


def test_compare_reports_mismatched_checkpoints_or_fitting_work():
    observe, redraw = arm("observe"), arm("redraw")
    for field, value, reason in [
        ("start", dict(START, checkpoint_digest="different"), "checkpoint"),
        ("completed_fits", {"fast": 30, "solver": 9}, "fitting workload"),
        ("active_seconds", 3100.0, "active time"),
    ]:
        altered = deepcopy(redraw)
        altered[field] = value
        report = compare(observe, altered)
        assert not report["comparable"]
        assert any(reason in item for item in report["reasons"])
