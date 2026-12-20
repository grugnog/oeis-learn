import pytest

from assessment.trial_fitting import outcomes, verify


def test_both_roots_and_wrong_subset():
    structure = "(program (return (mul (param.get p0) (param.get p0))))"
    case = dict(structure=structure, terms=[["-3", "81"], ["3", "80"]], subset=[0])
    for x in ("9", "-9"):
        assert verify(case, [x]) == dict(status="verified", full=False)
    for wrong in ([], ["8"], ["no"], ["9", "0"]):
        assert verify(case, wrong)["status"] == "invalid"
    with pytest.raises(ValueError):
        verify(dict(case, subset=[2]), ["9"])


def test_oracle_failure_is_unknown(monkeypatch):
    from oeis_learn import _native

    def fail(*args):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(_native, "execute", fail)
    row = dict(structure="(program (return (param.get p0)))", terms=[["0", "2"]], subset=[0])
    assert verify(row, ["2"])["status"] == "oracle"


def test_missing_assignment_and_contradicted_proof():
    case = dict(
        structure="(program (return (mul (param.get p0) (param.get p0))))",
        terms=[["0", "81"]],
        subset=[0],
    )
    solved = dict(status="verified", cost=100, binding=["9"])
    unknown = dict(status="timeout", cost=300)
    candidate = dict(solved, binding=["-9"])
    result = outcomes({1: case, 2: case}, {1: solved, 2: unknown}, {1: candidate, 2: solved})
    assert result["alternatives"] == [1] and result["wins"] == [2]
    assert not outcomes({1: case}, {1: solved}, {1: dict(unknown, status="inconsistent")})["safe"]
    for cohort in ([1, 2], [1, 1]):
        with pytest.raises(ValueError):
            outcomes(cohort, {1: solved}, {1: candidate})
