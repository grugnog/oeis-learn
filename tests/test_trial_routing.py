from copy import deepcopy

import pytest

from assessment.trial_fitting import account, cohort, selection


def events():
    return [
        dict(
            id=0,
            parent=None,
            entry="a",
            structure="x",
            subset=[0, 1],
            result="fitted",
            calls=0,
            assigned=False,
            replaced=0,
            cost=1,
        ),
        dict(
            id=1,
            parent=None,
            entry="b",
            structure="y",
            subset=[0, 1],
            result="inconsistent",
            calls=0,
            assigned=True,
            replaced=1,
            cost=4,
        ),
        dict(
            id=2,
            parent=1,
            entry="b",
            structure="y",
            subset=[0],
            result="timeout",
            calls=1,
            assigned=True,
            replaced=0,
            cost=6,
        ),
        dict(
            id=3,
            parent=None,
            entry="c",
            structure="z",
            subset=[0],
            result="skipped",
            calls=0,
            assigned=False,
            replaced=0,
            cost=1,
        ),
    ]


def test_capacity_and_replacement_preserve_initial_denominators():
    before = events()
    after = deepcopy(before)
    after[1].update(assigned=False, cost=1)
    after[-1].update(assigned=True, result="fitted", calls=1)
    assert cohort(before) == [1, 2] and cohort(after) == [2, 3]
    assert account(before) == dict(
        total=4, assigned=2, calls=1, skipped=1, reassigned=1, retries=1, cost=12
    )
    assert not selection(before, after, matched=False)
    assert not selection(before, after, matched=True)
    assert selection(before, before, matched=True)


@pytest.mark.parametrize(
    "mutate",
    [
        {"id": 1},
        {"parent": 0},
        {"subset": [1, 0]},
        {"assigned": False},
        {"result": "miss"},
        {"cost": 0},
        {"parent": 2},
    ],
)
def test_unsettled_request_cannot_disappear(mutate):
    rows = events()
    rows[2].update(mutate)
    with pytest.raises(ValueError):
        account(rows)


def test_same_cursor_solver_only_retry_has_own_id():
    from assessment.trial_fitting import population

    job = dict(cursor=123, prompt=dict(entry="abc", terms=[["-1", "8"], ["1", "2"]]), structure="x")
    jobs = [
        (stage, dict(job, subset=subset), 3, 4)
        for stage, subset in (("fast", [0, 1]), ("solver", [0, 1]), ("solver", [0]))
    ]
    answers = [
        (stage, 123, j["subset"], dict(outcome=result), None)
        for (stage, j, *_), result in zip(jobs, ("needs_solver", "inconsistent", "fitted"))
    ]
    report = population(jobs, answers)
    first, second = report["requests"]
    assert (
        report["assignment_ids"] == [0, 1]
        and second["parent"] == 0
        and first["group"] == second["group"]
    )
    with pytest.raises(ValueError):
        population(jobs, answers[:-1])
