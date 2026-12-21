import pytest

from assessment.solver.challenger import solve

pytest.importorskip("cvc5")


def problem(rows=None, nodes=None, outputs=None, expected=None):
    return dict(parameters=2, affine_rows=rows, nodes=nodes, outputs=outputs, expected=expected)


def test_arbitrary_precision_and_unconstrained_variable():
    wide = -(10**70)
    r = solve(problem([["-3", "0", str(wide * -3)]]), 3)
    assert r["engine_calls"] == 1 and r["outcome"] == "fitted"
    assert int(r["assignment"][0]) == wide and len(r["assignment"]) == 2
    assert solve(problem([["2", "4", "3"]]), 3)["outcome"] == "inconsistent"


def test_polynomial_nodes_and_unsatisfiability():
    nodes = [["parameter", 0], ["constant", "-1"], ["add", 0, 1], ["mul", 2, 2], ["sub", 3, 1]]
    data = problem(nodes=nodes, outputs=[4], expected=["10"])
    x, _ = solve(data, 3)["assignment"]
    assert (int(x) - 1) ** 2 + 1 == 10
    assert solve(dict(data, expected=["0"]), 3)["outcome"] == "inconsistent"
    with pytest.raises(ValueError):
        solve(dict(data, expected=[]), 3)
    assert solve(data, 0)["outcome"] == "timeout"


def test_challenger_charges_substitution_and_produces_executable_ground():
    from assessment.solver.challenger import fit
    from oeis_learn import _native

    if not hasattr(_native, "trial_fit"):
        pytest.skip("requires trial wheel")
    source = "(program (return (mul (param.get p0) (param.get p0))))"
    terms = [["0", "121"]]
    result = fit(source, terms, terms, [0], 30)
    assert result["engine_calls"] == 1
    assert result["ground"] == _native.validate_assignment(source, result["assignment"])
