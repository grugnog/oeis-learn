from assessment.trial_fitting import bounds_pass, decide, partition


def cases():
    return [
        dict(
            group=i // 5,
            stratum="normal",
            weight=1,
            reference=i < 812,
            candidate=i < 800 or 812 <= i < 824,
            r_ns=100,
            c_ns=99 + i % 3,
            stress=False,
        )
        for i in range(1000)
    ]


def test_identical_means_do_not_authorize_switch():
    rows = cases()
    rows.append(dict(rows[0], candidate=True, reference=False, stress=True))
    assert decide(rows)["status"] == "unscored"
    result = decide(rows, fixture=True, replicates=300)
    assert result == decide(rows, fixture=True, replicates=300)
    assert result["n"] == 1000 and result["rates"] == [0.812, 0.812]
    assert result["lower"] < -0.005 and not result["eligible"]
    assert not bounds_pass(-0.005, 0.95) and not bounds_pass(0.01, 1.05)
    assert bounds_pass(-0.004, 1.049)


def test_insufficient_or_unstable_groups_do_not_pass():
    rows = cases()
    for key, value in (("group", 0), ("r_ns", 0), ("candidate", False)):
        result = decide([dict(r, **{key: value}) for r in rows], fixture=True, replicates=50)
        assert not result["eligible"]
    rows[-1]["c_ns"] = 10**10
    assert not decide(rows, fixture=True, replicates=250)["eligible"]


def test_related_entries_or_identical_problems_never_leak():
    ids = partition([("a", "x"), ("b", "x"), ("b", "y"), ("c", "z")])
    assert ids[0] == ids[1] == ids[2] and ids[3] != ids[0]
