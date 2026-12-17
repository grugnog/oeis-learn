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
