"""Offline development policies. Nothing in the learner imports this module."""

import json
from time import monotonic_ns

from . import challenger

UNITS = (10_000, 50_000, 200_000)
RULES = ("plain", "control", "one_slot", "multiple_slots", "few_products", "many_products")
DEFAULT_UNITS = 50_000
DEFAULT_RULE = "plain"


def route(rule, source):
    """Use only syntax available before fitting, never the stored binding or a prior result."""
    if rule in ("plain", "control"):
        positive = any(op in source for op in ("(local ", "(loop ", "(if "))
        target = "control"
    elif rule in ("one_slot", "multiple_slots"):
        positive = "(param.get p1)" in source
        target = "multiple_slots"
    elif rule in ("few_products", "many_products"):
        positive = source.count("(mul ") >= 2
        target = "many_products"
    else:
        raise ValueError("unknown routing rule")
    return "cvc5" if positive == (rule == target) else "z3"


def _plan(first, ms, *, then=None, units=challenger.RESOURCE_LIMIT, rule=None):
    return ("fast", dict(first=first, then=then, ms=ms, units=units, rule=rule))


def pilot_plans():
    return {"reference": ("fast", "z3"), **{f"cv{n}": _plan("cvc5", 250, units=n) for n in UNITS}}


def plans(units=DEFAULT_UNITS, rule=DEFAULT_RULE):
    return {
        "reference": ("fast", "z3"),
        "cv100_z3": _plan("cvc5", 100, then="z3"),
        "cv250_z3": _plan("cvc5", 250, then="z3"),
        "z3_cv100": _plan("z3", 100, then="cvc5"),
        "calibrated": _plan("cvc5", 250, units=units),
        "structural": _plan("route", 250, units=units, rule=rule),
    }


def pilot(archive, requests, extra):
    seen = {row["group"] for row in archive + requests}
    templates = {row["structure"] for row in archive + requests}
    return [r for r in extra if r["group"] not in seen and r["structure"] not in templates][:512]


def calibrate(cases, arms):
    """Select against disjoint development cases, before either comparison."""

    def rank(rows):
        return -sum(r["status"] == "verified" for r in rows), sum(r["service_ns"] for r in rows)

    reference = arms.get("reference", [])
    used = [i for i, row in enumerate(reference) if row["stages"][-1]["calls"] == 1]
    if not used:
        return dict(units=DEFAULT_UNITS, rule=DEFAULT_RULE, default=True, calls=0)
    units = min(UNITS, key=lambda n: rank(arms[f"cv{n}"]))
    cv = arms[f"cv{units}"]
    scores = {}
    for rule in RULES:
        choices = [route(rule, c["structure"]) for c in cases]
        if len({choices[i] for i in used}) == 2:
            scores[rule] = rank(
                [cv[i] if name == "cvc5" else reference[i] for i, name in enumerate(choices)]
            )
    best = min(scores, key=scores.get) if scores else DEFAULT_RULE
    return dict(units=units, rule=best, default=not scores, calls=len(used))


def _attempt(engine, source, selected, remaining, config):
    from oeis_learn import _native

    if engine == "z3":
        return json.loads(_native.trial_fit(source, selected, "z3"))
    if engine != "cvc5":
        raise ValueError("unknown solver")
    return challenger.fit_selected(source, selected, remaining, units=config["units"])


def fit(config, source, selected, seconds):
    """Charge both attempts under a single outer worker deadline."""
    end = monotonic_ns() + int(seconds * 1e9)
    first = config["first"]
    if first == "route":
        first = route(config["rule"], source)
    attempts = []
    for engine in (first, config["then"]):
        start = monotonic_ns()
        left = end - start
        if left <= 0:
            answer = dict(outcome="timeout")
            break
        limit = min(left, config["ms"] * 1_000_000) if engine == "cvc5" else left
        answer = _attempt(engine, source, selected, limit / 1e9, config)
        elapsed = monotonic_ns() - start
        status = answer["outcome"]
        calls = answer["engine_calls"]
        if type(calls) is not int or calls not in (0, 1):
            raise ValueError("invalid engine accounting")
        attempts.append(
            dict(
                engine=engine,
                outcome=status,
                calls=calls,
                ns=elapsed,
                limit_ns=limit,
                overrun_ns=max(0, elapsed - limit),
            )
        )
        # The engine timer is cooperative. Discard a late model and charge the
        # actual elapsed time, including any overrun before starting fallback.
        if elapsed > limit:
            answer = dict(outcome="timeout")
        if engine != first or not config["then"] or status == "inconsistent":
            break
        if engine == "z3":
            if not calls or status != "resource_exhausted":
                break
        elif answer["outcome"] not in {"resource_exhausted", "indeterminate", "timeout"}:
            break
    return dict(answer, attempts=attempts, engine_calls=sum(a["calls"] for a in attempts))
