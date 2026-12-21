"""The native solver boundary is private to the CPU replay wheel."""

import json

import pytest

from assessment.trial_fitting import verify
from oeis_learn import _native

pytestmark = pytest.mark.skipif(
    not hasattr(_native, "CacheBatch"), reason="requires the cache-trial extension"
)

P = "(param.get p0)"
Q = "(param.get p1)"
SQUARE = f"(mul {P} {P})"


def run(expr, terms, mode="bounded"):
    source = f"(program (return {expr}))"
    terms = [[str(i), str(y)] for i, y in terms]
    result = json.loads(_native.trial_fit(source, terms, mode))
    if mode != "z3":
        assert result["engine_calls"] == 0
    if result["outcome"] == "fitted":
        case = dict(structure=source, terms=terms, subset=list(range(len(terms))))
        assert verify(case, result["assignment"])["status"] == "verified"
    else:
        assert result["assignment"] == [] and result["ground"] is None
    return result


def test_trial_matches_uncached_reference_and_counts_only_z3_checks():
    rows = [(0, 16)]
    original_stats = _native.tested_stats()
    assert run(SQUARE, rows, "fast")["outcome"] == "needs_solver"
    presolved = run(SQUARE, rows, "presolve")
    assert presolved["outcome"] == "needs_solver" and presolved["problem"] is None
    for _ in range(2):
        solved = run(SQUARE, rows, "z3")
        assert solved["outcome"] == "fitted" and solved["engine_calls"] == 1

    # An affine integer contradiction that needs a real engine check.
    expr = f"(add (mul (int 2) {P}) (mul (int 4) {Q}))"
    unsat = run(expr, [(0, 3)], "z3")
    assert unsat["outcome"] == "inconsistent" and unsat["engine_calls"] == 1
    assert _native.tested_stats() == original_stats

    for expr, value, outcome in (
        (P, 4, "fitted"),
        (SQUARE, 2, "inconsistent"),  # A residue proves impossibility before Z3.
        (f"(select (lt {P} (int 0)) {P} (int 0))", 3, "unsupported"),
    ):
        for mode in ("problem", "presolve", "z3"):
            got = run(expr, [(0, value)], mode)
            assert got["outcome"] == outcome
            assert got["engine_calls"] == 0 and got["problem"] is None
        source = f"(program (return {expr}))"
        for mode in ("fast", "z3"):
            reference = json.loads(
                _native.fit_batch([(source, [["0", str(value)]])], mode == "z3")
            )[0]
            got = run(expr, [(0, value)], mode)
            assert reference == {k: got[k] for k in reference}
    with pytest.raises(ValueError):
        run(P, rows, "unknown")


def test_export_retains_ordered_unbounded_signed_integers():
    n = 10**90
    expr = f"(sub (add {SQUARE} $index) (int 3))"
    result = run(expr, [(-n, 1 - n), (n, n + 1)], "problem")
    assert result["outcome"] == "needs_solver"
    problem = result["problem"]
    assert problem["affine_rows"] is None and problem["parameters"] == 1
    values = []
    for op, first, *tail in problem["nodes"]:
        if op == "constant":
            values.append(int(first))
        elif op == "parameter":
            assert first == 0
            values.append(-2)
        else:
            a, b = values[first], values[tail[0]]
            values.append({"add": a + b, "sub": a - b, "mul": a * b}[op])
    actual = [str(values[i]) for i in problem["outputs"]]
    assert actual == problem["expected"] == [str(1 - n), str(n + 1)]

    # A single equation for two slots still needs an integer engine.
    affine = run(f"(sub (mul $index {P}) {Q})", [(-7, -n)], "problem")["problem"]
    assert affine["parameters"] == 2 and affine["affine_rows"] == [["-7", "-1", str(-n)]]


@pytest.mark.parametrize("root", [-8, 0, 9])
def test_bounded_unique_roots_elimination_and_slot_order(root):
    xs = [-3, 0, 4]
    shift = f"(add {P} $index)"
    rows = [(x, (x + root) ** 2) for x in xs]
    assert run(f"(mul {shift} {shift})", rows)["assignment"] == [str(root)]
    # Canonical slot order follows first appearance, independently of spelling.
    rows = [(x, root**2 + root * x - 4) for x in xs]
    quadratic = f"(add {SQUARE} (mul $index {P}))"
    assert run(f"(add {quadratic} {Q})", rows)["assignment"] == [str(root), "-4"]
    assert run(f"(add {Q} {quadratic})", rows)["assignment"] == ["-4", str(root)]


def test_bounded_defers_ambiguity_and_limits_without_false_rejection():
    # One root is 1 and the other is -2**27. Dropping the large root would
    # incorrectly make the first one look unique.
    k = (1 << 27) - 1
    large_root = f"(sub (add {SQUARE} (mul (int {k}) {P})) (int {k}))"
    for expr, terms in (
        (large_root, [(0, 1)]),
        (SQUARE, [(0, 4)]),
        (f"(mul {P} {Q})", [(0, 4)]),
        (f"(add {P} (mul (int 0) {Q}))", [(0, 4)]),
        (f"(mul {SQUARE} {P})", [(0, 8)]),
        (f"(add {P} (int {1 << 28}))", [(0, 4)]),
        (P, [(0, 1 << 27)]),
        (P, [(i, i) for i in range(21)]),
        (P, [(1, 1), (1, 2)]),
        (P, [(1, 1), (-1, 2)]),
    ):
        assert run(expr, terms)["outcome"] == "needs_solver"

    for expr, terms in (
        (SQUARE, [(0, -4)]),
        (SQUARE, [(0, 11)]),
        (f"(mul {P} {Q})", [(0, 4), (1, 5)]),
        (f"(mul (int 2) {P})", [(0, 3)]),
    ):
        assert run(expr, terms)["outcome"] == "inconsistent"
