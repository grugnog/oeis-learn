from assessment.trial_fitting import bounds_pass, decide, partition


def cases():
    def result(win, cost):
        return (
            dict(status="verified", binding=["2"], cost=cost)
            if win
            else dict(status="timeout", cost=cost)
        )

    return [
        dict(
            id=i,
            entry=str(i // 5),
            structure="(program (return (param.get p0)))",
            terms=[[str(i // 5), "2"]],
            subset=[0],
            family="linear",
            stratum="normal",
            weight=1,
            reference=result(i < 812, 100),
            candidate=result(i < 800 or 812 <= i < 824, 99 + i % 3),
            stress=False,
        )
        for i in range(1000)
    ]


def test_identical_means_do_not_authorize_switch():
    rows = cases()
    rows.append(dict(rows[0], id=1000, stress=True))
    assert decide(rows)["status"] == "unscored"
    result = decide(rows, fixture=True, replicates=300)
    assert result == decide(rows, fixture=True, replicates=300)
    assert result["n"] == 1000 and result["rates"] == [0.812, 0.812]
    assert result["lower"] < -0.005 and not result["eligible"]
    assert not bounds_pass(-0.005, 0.95) and not bounds_pass(0.01, 1.05)
    assert bounds_pass(-0.004, 1.049)


def test_insufficient_or_unstable_groups_do_not_pass():
    rows = cases()
    for key, value in (
        ("entry", "same"),
        ("candidate", dict(status="verified", cost=0)),
        ("candidate", dict(status="timeout", cost=100)),
    ):
        result = decide([dict(r, **{key: value}) for r in rows], fixture=True, replicates=50)
        assert not result["eligible"]
    rows[-1]["candidate"]["cost"] = 10**10
    result = decide(rows, fixture=True, replicates=250)
    assert not result["eligible"] and result["status"] == "inconclusive"


def test_related_entries_or_identical_problems_never_leak():
    ids = partition([("a", "x"), ("b", "x"), ("b", "y"), ("c", "z")])
    assert ids[0] == ids[1] == ids[2] and ids[3] != ids[0]


def test_labels_never_override_independent_verification():
    for candidate in (
        dict(status="verified", cost=1),
        dict(status="verified", binding=["9"], cost=1),
        dict(status="inconsistent", cost=1),
        dict(status="infrastructure", cost=1),
    ):
        rows = cases()
        rows[0]["candidate"] = candidate
        assert not decide(rows, fixture=True, replicates=50)["eligible"]
    rows = cases()
    for row in rows[::2]:
        row["stratum"] = "alternate"
    result = decide(rows, fixture=True, replicates=50)
    assert result["clusters"] == 200 and result["families"]["linear"]["wins"] == 12
