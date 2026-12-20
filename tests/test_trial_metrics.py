import pytest

from assessment.trial_metrics import choose, paired, tails


def pairs(*values, unit="cost", count=400):
    return [
        dict(order="cr" if i % 2 else "rc", reference=r, candidate=c, work=[count, count], unit=unit)
        for i, (r, c) in enumerate(values)
    ]


def test_paired_directions_and_strict_thresholds():
    for r, c, unit in [(100, 97, "cost"), (100, 103, "rate"), (100, 104, "cost")]:
        assert paired(pairs(*[(r, c)] * 3, unit=unit))["status"] == "rejected"
    # Work normalization and chaining through a slower base can both
    # round an exact threshold win upwards.
    from assessment.trial_metrics import combined_cost

    boundary = paired(pairs(*[(100 / 1936, 97 / 1936)] * 3))
    assert boundary["status"] == "rejected"
    base = paired([dict(p, guard=True) for p in pairs(*[(100, 104)] * 3)])
    extension = paired([dict(p, guard=True) for p in pairs(*[(104, 97)] * 3)])
    assert combined_cost(base, extension)["status"] == "rejected"
    noisy = pairs((80, 70), (100, 90), (120, 110))
    assert paired(noisy)["status"] == "inconclusive"
    slower = paired(pairs(*[(100, 104)] * 3))
    combo = paired(pairs(*[(100, 85)] * 3))
    assert slower["gain"] == -0.04 and combo["gain"] == 0.15
    assert choose(combo, slower) and not choose(combo, paired(pairs(*[(100, 84)] * 3)))
    assert paired(pairs(*[(100, 105)] * 3, unit="rate"))["status"] == "supported"


@pytest.mark.parametrize(
    "change",
    [
        dict(reference=0),
        dict(order="cr"),
        dict(work=[2, 1]),
        dict(disrupted=True),
        dict(candidate=float("inf")),
        dict(unit="rate"),
    ],
)
def test_incomplete_pairs(change):
    rows = pairs(*[(100, 80)] * 3)
    rows[0].update(change)
    assert paired(rows)["status"] == "inconclusive"
    assert paired(rows[1:])["status"] == "inconclusive"


def test_tail_guard_includes_noise_and_sparse_routes():
    assert tails([10] * 3, [10] * 3, [200] * 6) == "pass"
    assert tails([10] * 3, [11] * 3, [200] * 6) == "failed"
    assert tails([10] * 3, [9, 11, 10], [200] * 6) == "uncertain"
    assert tails([10] * 3, [9] * 3, [3] * 6) == "uncertain"
    assert tails([10] * 3, [[9, 11]] * 3, [200] * 6) == "uncertain"
    assert tails([100] * 3, [105] * 3, [200] * 6, 0.05) == "pass"


def test_charging_transfer_and_eviction_can_erase_local_win():
    from assessment.trial_metrics import charged

    r = dict(use=80, maintenance=10, copy=10)
    c = dict(use=55, maintenance=25, copy=30)
    assert paired(pairs(*[(r["use"], c["use"])] * 3))["status"] == "supported"
    assert paired(pairs(*[(charged(r), charged(c))] * 3))["status"] == "rejected"
