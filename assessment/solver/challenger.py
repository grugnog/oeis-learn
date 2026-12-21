"""Optional cvc5 engine. Consume the incumbent Rust presolver's exact problem."""

import json
from time import monotonic

CVC5_VERSION = "1.4.0"
# Resource units are internal to each engine. They are not interchangeable.
RESOURCE_LIMIT = 1_000_000


def solve(problem, seconds, *, units=RESOURCE_LIMIT):
    import cvc5
    from cvc5 import Kind

    if cvc5.__version__ != CVC5_VERSION:
        raise ValueError("unexpected cvc5 version")
    if seconds <= 0:
        return dict(outcome="timeout", engine_calls=0, assignment=[])
    deadline = monotonic() + seconds
    solver = cvc5.Solver()
    rows = problem["affine_rows"]
    solver.setLogic("QF_LIA" if rows is not None else "QF_NIA")
    solver.setOption("produce-models", "true")
    solver.setOption("rlimit-per", str(units))
    xs = [solver.mkConst(solver.getIntegerSort(), f"p{i}") for i in range(problem["parameters"])]
    term, integer = solver.mkTerm, solver.mkInteger

    def equation(value, target):
        solver.assertFormula(term(Kind.EQUAL, value, integer(target)))

    if rows is not None:
        for row in rows:
            lhs = integer(0)
            for coeff, var in zip(row[:-1], xs, strict=True):
                lhs = term(Kind.ADD, lhs, term(Kind.MULT, integer(coeff), var))
            equation(lhs, row[-1])
    else:
        nodes = []
        operators = {"add": Kind.ADD, "sub": Kind.SUB, "mul": Kind.MULT}
        for op, *args in problem["nodes"]:
            if op == "constant":
                value = integer(args[0])
            elif op == "parameter":
                value = xs[args[0]]
            else:
                a, b = args
                value = term(operators[op], nodes[a], nodes[b])
            nodes.append(value)
        for node, target in zip(problem["outputs"], problem["expected"], strict=True):
            equation(nodes[node], target)

    milliseconds = int((deadline - monotonic()) * 1000)
    if milliseconds <= 0:
        return dict(outcome="timeout", engine_calls=0, assignment=[])
    solver.setOption("tlimit-per", str(milliseconds))
    result = solver.checkSat()
    if result.isSat():
        assignment = [str(solver.getValue(x).getIntegerValue()) for x in xs]
        return dict(outcome="fitted", assignment=assignment, engine_calls=1)
    if result.isUnsat():
        outcome = "inconsistent"
    else:
        outcome = {
            cvc5.UnknownExplanation.RESOURCEOUT: "resource_exhausted",
            cvc5.UnknownExplanation.TIMEOUT: "timeout",
        }.get(result.getUnknownExplanation(), "indeterminate")
    return dict(outcome=outcome, assignment=[], engine_calls=1)


def fit(structure, selected, terms, subset, seconds):
    return fit_selected(structure, selected, seconds)


def fit_selected(structure, selected, seconds, *, units=RESOURCE_LIMIT):
    from oeis_learn import _native

    start = monotonic()
    result = json.loads(_native.trial_fit(structure, selected, "problem"))
    if result["outcome"] != "needs_solver":
        return result
    answer = solve(result["problem"], seconds - (monotonic() - start), units=units)
    if answer["outcome"] == "fitted":
        # Both native fitters pay for grounding before reporting a solution.
        # Independent execution remains outside the timed solver for every arm.
        answer["ground"] = _native.validate_assignment(structure, answer["assignment"])
    return answer
