"""One bounded request can reach two engines only in this offline experiment."""

import json

import pytest

from assessment.solver import policies as p


@pytest.mark.parametrize("status", ["timeout", "resource_exhausted", "indeterminate"])
def test_fallback_retains_both_attempts_and_a_single_deadline(monkeypatch, status):
    events = []

    def attempt(engine, source, selected, remaining, config):
        events.append((engine, remaining))
        if engine == "cvc5":
            return dict(outcome=status, engine_calls=1)
        return dict(outcome="fitted", engine_calls=1, assignment=["3"])

    monkeypatch.setattr(p, "_attempt", attempt)
    clock = iter([0, 0, 90_000_000, 93_000_000, 99_000_000])
    monkeypatch.setattr(p, "monotonic_ns", lambda: next(clock))
    result = p.fit(p.plans()["cv100_z3"][1], "x", [], 0.15)
    assert events[0] == ("cvc5", 0.1)
    assert events[1][0] == "z3" and events[1][1] == pytest.approx(0.057)
    assert result["outcome"] == "fitted" and result["engine_calls"] == 2
    assert [s["outcome"] for s in result["attempts"]] == [status, "fitted"]


@pytest.mark.parametrize(
    "policy,initial,calls,expected",
    [
        ("z3_cv100", "resource_exhausted", 1, ["z3", "cvc5"]),
        ("z3_cv100", "resource_exhausted", 0, ["z3"]),
        ("z3_cv100", "indeterminate", 1, ["z3"]),
        ("cv250_z3", "inconsistent", 1, ["cvc5"]),
        ("cv250_z3", "unsupported", 0, ["cvc5"]),
        ("cv250_z3", "fitted", 1, ["cvc5"]),
        ("calibrated", "timeout", 1, ["cvc5"]),
    ],
)
def test_only_the_intended_failures_fall_back(monkeypatch, policy, initial, calls, expected):
    def attempt(engine, *args):
        return dict(outcome=initial, engine_calls=calls)

    monkeypatch.setattr(p, "_attempt", attempt)
    result = p.fit(p.plans()[policy][1], "x", [], 30)
    assert [s["engine"] for s in result["attempts"]] == expected


def test_late_answer_is_charged_and_cannot_extend_deadline(monkeypatch):
    clock = iter([0, 0, 180_000_000, 180_000_001])
    monkeypatch.setattr(p, "monotonic_ns", lambda: next(clock))
    monkeypatch.setattr(
        p, "_attempt", lambda *a: dict(outcome="fitted", engine_calls=1, assignment=["3"])
    )
    result = p.fit(p.plans()["cv100_z3"][1], "x", [], 0.15)
    assert result["outcome"] == "timeout" and not result.get("assignment")
    assert result["engine_calls"] == 1 and result["attempts"][0]["overrun_ns"] == 80_000_000


def test_routing_and_resource_selection_are_frozen_from_pilot():
    def row(solved, ns):
        return dict(
            status="verified" if solved else "resource_exhausted",
            service_ns=ns,
            stages=[dict(calls=1)],
        )

    cases = [dict(structure="(program (loop x))"), dict(structure="(program (return x))")]
    arms = {
        "reference": [row(True, 1), row(True, 20)],
        "cv10000": [row(False, 1), row(True, 1)],
        "cv50000": [row(True, 10), row(True, 5)],
        "cv200000": [row(True, 20), row(True, 6)],
    }
    config = p.calibrate(cases, arms)
    assert config["units"] == 50000 and config["rule"] == "plain"
    assert [p.route(config["rule"], x["structure"]) for x in cases] == ["z3", "cvc5"]
    assert p.calibrate([], {})["default"]
    assert len(p.plans(**{k: config[k] for k in ("units", "rule")})) == 6


def test_pilot_excludes_both_entry_and_template_overlap():
    archive = [dict(group=1, structure="A")]
    requests = [dict(group=2, structure="B")]
    extra = [
        dict(group=k, structure=s) for k, s in [(1, "C"), (2, "D"), (3, "A"), (4, "B"), (5, "E")]
    ]
    assert p.pilot(archive, requests, extra) == [extra[-1]]


def test_private_plans_run_through_guarded_worker(tmp_path):
    pytest.importorskip("cvc5")
    from assessment.solver import replay
    from oeis_learn import _native

    if not hasattr(_native, "trial_fit"):
        pytest.skip("trial extension required")
    case = dict(
        id="one",
        entry="example",
        family="single",
        known=True,
        structure="(program (return (mul (param.get p0) (param.get p0))))",
        prompt={"terms": [["5", "9"]]},
        subset=[0],
    )
    for name, plan in p.plans().items():
        (row,) = replay._arm(replay._inputs([case]), name, tmp_path, "test", 30, plan=plan)
        assert row["status"] == "verified"
        assert row["stages"][-1]["calls"] == 1
        if name != "reference":
            assert row["stages"][-1]["attempts"][0]["engine"] in {"cvc5", "z3"}
        assert "terms" not in json.dumps(row)


def test_real_cvc5_exhaustion_preserves_attempt_and_verified_fallback():
    pytest.importorskip("cvc5")
    from assessment.trial_fitting import verify
    from oeis_learn import _native

    if not hasattr(_native, "trial_fit"):
        pytest.skip("trial extension required")
    source = "(program (return (mul (param.get p0) (param.get p0))))"
    terms = [["0", "9"]]
    result = p.fit(dict(p.plans()["cv250_z3"][1], units=1), source, terms, 30)
    assert result["engine_calls"] == 2
    assert [a["outcome"] for a in result["attempts"]] == ["resource_exhausted", "fitted"]
    assert (
        verify(dict(structure=source, terms=terms, subset=[0]), result["assignment"])["status"]
        == "verified"
    )


def test_do_not_retry_a_late_proof_or_hide_infeasibility(monkeypatch):
    clock = iter([0, 0, 105_000_000])
    monkeypatch.setattr(p, "monotonic_ns", lambda: next(clock))
    monkeypatch.setattr(p, "_attempt", lambda *a: dict(outcome="inconsistent", engine_calls=1))
    result = p.fit(p.plans()["cv100_z3"][1], "x", [], 30)
    assert result["outcome"] == "timeout"
    assert result["engine_calls"] == 1
    assert result["attempts"][0]["outcome"] == "inconsistent"
