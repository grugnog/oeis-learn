"""Prospective round029 spending decisions over paired, family-weighted evidence."""

import pytest

from oeis_learn.generalization.progressive.velocity_metrics import spending_decision


def arm(method="04", *, oeis=0, structural=0, bounds=None, leave=None, crossing=False,
        cases=(), comparator="00", cost_axes=("useful_tokens",)):
    return dict(method=method, comparator=comparator, oeis_pp=oeis, structural_pp=structural,
                bounds=list(bounds or (oeis, oeis)), leave_one_out=list(leave or (oeis, oeis)),
                crossing=crossing, cases=list(cases), cost_axes=list(cost_axes))


def measure(name, low, high, cost=10):
    return dict(family=name, lower_delta=low, upper_delta=high, marginal_us=cost)


def decide(*arms, quotes=None, available=100, holdback=10, diagnostics=(), allowed=()):
    return spending_decision(arms, quotes=quotes or {}, diagnostics=diagnostics,
                             remaining_us=available, holdback_us=holdback,
                             allowed=allowed, verdict="inconclusive")


@pytest.mark.parametrize(("candidate", "action"), [
    (arm(oeis=4), "confirmation"),
    (arm(structural=4), "oeis_measurement"),
    (arm(oeis=None, structural=4), "oeis_measurement"),
    (arm(crossing=True), "paired_extension"),
    (arm(oeis=3, leave=(0, 5)), "matched_family_repeat"),
])
def test_scientific_signal_selects_a_branch_without_issuing_a_child(candidate, action):
    decision = decide(candidate, quotes={("04", action): 25})
    choice = decision["preferred"]
    assert (choice["action"], choice["comparator"]) == (action, "00")
    assert decision["dispatch"] is None
    assert decision["scientific_verdict"] == "inconclusive"
    assert decision["alternative"] == "retain_D"
    assert decision["holdback_us"] == 10


def test_smallest_preordered_prefix_that_can_reverse_the_choice_and_its_price():
    candidate = arm(oeis=3, bounds=(-1, 5), cases=[
        measure("a", -1, 1), measure("b", -3, 0, 20), measure("c", 0, 1, 35)])
    decision = decide(candidate, allowed={"resolve_missing"})
    assert decision["dispatch"]["families"] == ["a", "b"]
    assert decision["dispatch"]["marginal_us"] == 30
    assert decision["dispatch"]["marginal_hours"] == pytest.approx(30 / 3_600_000_000)
    short = decide(candidate, available=39, allowed={"resolve_missing"})
    assert short["dispatch"] is None and short["preferred"]["funding"] == "insufficient"
    assert decide(candidate)["preferred"]["funding"] == "separate_grant_required"


def test_unknown_or_exhausted_work_cannot_turn_a_quote_into_a_dispatch():
    candidate = arm(oeis=0, bounds=(-2, 3), cases=[measure("a", -2, 0),
                                                    measure("b", 0, 3, None)])
    decision = decide(candidate, allowed={"resolve_missing"})
    assert decision["dispatch"] is None and decision["preferred"]["marginal_us"] is None
    skipped = decide(arm(oeis=3, bounds=(0, 4), cases=[measure("a", -1, 0)]))
    assert skipped["preferred"]["families"] == []
    assert decide(arm())["spending_action"] == "retain_D"


def test_rank_affordable_informative_branches_by_direct_gain_cost_and_frozen_id():
    q = {(m, "confirmation"): c for m, c in (("04", 15), ("05", 12), ("06", 12))}
    arms = [arm("06", oeis=2), arm("05", oeis=2), arm("04", oeis=3)]
    assert decide(*arms, quotes=q)["preferred"]["method"] == "04"
    q["04", "confirmation"] = 95
    assert decide(*arms, quotes=q)["preferred"]["method"] == "05"
    assert decide(arm(oeis=7, cost_axes=()), quotes=q)["spending_action"] == "retain_D"


def test_rank_reversal_between_two_positive_learners_uses_paired_evidence():
    a = arm("04", oeis=8)
    b = arm("05", oeis=7)
    b["rivals"] = [dict(comparator="04", observed_pp=-1, bounds=[-3, 2],
                        leave_one_out=[-1, -1], cases=[measure("a", -2, 3)])]
    result = decide(a, b, allowed={"resolve_missing"})
    assert (result["dispatch"]["method"], result["dispatch"]["comparator"]) == ("05", "04")


def test_fault_bank_and_ordering_routes_require_their_specific_evidence():
    def diagnostic(**evidence):
        return dict(method="fixed", comparator="D", marginal_us=15, **evidence)
    bank = diagnostic(bank_complete=True, passed_over=1, proposal_failures=1)
    credit = diagnostic(fixed_gain_pp=5, guided_gain_pp=5, shuffled_gain_pp=5)
    allowed = {"same_bank_selection", "structure_search", "repair"}
    both = decide(diagnostics=[bank, credit], allowed=allowed)
    assert {r["action"] for r in both["options"]} == {"same_bank_selection", "structure_search"}
    assert "ordering_prior" in both["credits"]
    assert decide(diagnostics=[diagnostic(bank_complete=False, passed_over=1)])["preferred"] is None
    assert decide(diagnostics=[diagnostic(bank_complete=True, passed_over=0)])["preferred"] is None
    assert decide(diagnostics=[diagnostic(fixed_gain_pp=5, guided_gain_pp=0,
                                           shuffled_gain_pp=0)])["credits"] == ["fixed_search"]
    result = decide(arm(oeis=5), diagnostics=[bank, diagnostic(reproduced_fault=True)], allowed=allowed)
    assert result["preferred"]["action"] == "repair"
    assert result["dispatch"] is None   # Repair needs its own qualification.
