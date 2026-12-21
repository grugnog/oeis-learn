"""Development replay keeps failed fits and checks visible answers independently."""

import json
import time
from threading import current_thread

import pytest

from assessment.solver import replay

SQUARE = "(program (return (mul (param.get p0) (param.get p0))))"


def _case(n):
    return {
        "id": f"private-{n}",
        "entry": "A000001",
        "family": "single",
        "structure": SQUARE,
        "prompt": {"terms": [["-1", "80" if n == 81 else str(n)], ["3", str(n)]]},
        "subset": [1],
    }


def _prepare(_arm):
    return _fit


def _fit(mode, source, selected, terms, subset, seconds):
    assert source == SQUARE and subset == [1] and selected == [terms[1]]
    y = int(selected[0][1])
    calls = int(mode in ("z3", "cvc5") and y != 16)
    if y == 121 and mode in ("fast", "bounded"):
        time.sleep(0.05)
    if y == 121 and mode == "z3":
        assert seconds < 0.47
        time.sleep(5)
    if y == 144 and mode == "z3":
        raise RuntimeError("failed engine")
    solves = {"fast": (49, 64), "bounded": (81, 25, 64), "presolve": (16,)}
    if mode in solves and y not in solves[mode]:
        outcome = "needs_solver"
    elif mode == "z3" and y == 49:
        outcome = "inconsistent"
    elif mode in ("z3", "cvc5") and y == 25:
        outcome = "indeterminate"
    else:
        root = {("bounded", 81): -9, ("cvc5", 16): 5}.get((mode, y), int(y**0.5))
        return {"outcome": "fitted", "assignment": [str(root)], "engine_calls": calls}
    return {"outcome": outcome, "engine_calls": calls}


def test_matched_coverage_visible_oracle_and_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "_prepare", _prepare)
    cases = list(map(_case, (81, 49, 25, 16, 36, 64)))
    verify = replay.trial_fitting.verify
    contexts = set()

    def record_oracle(case, answer):
        contexts.add(current_thread())
        return verify(case, answer)

    monkeypatch.setattr(replay.trial_fitting, "verify", record_oracle)

    # Interrupt at a real atomic checkpoint, then retain the original timings.
    def stop_after_reference(note):
        if "reference | 6/6" in note:
            raise InterruptedError

    with monkeypatch.context() as controller:
        controller.setattr(replay, "milestone", stop_after_reference)
        with pytest.raises(InterruptedError):
            replay.run(cases, tmp_path)
    receipt = next((tmp_path / "reference").glob("*.json"))
    original = receipt.read_bytes()
    result = replay.run(cases, tmp_path)
    assert receipt.read_bytes() == original
    assert len(contexts) == len(replay.PLANS) and current_thread() not in contexts
    assert "private-" not in json.dumps(result) and "A000001" not in json.dumps(result)
    assert result["first_pass"]["shared"] == 1
    assert result["first_pass"]["fast_only"] == 1
    assert result["first_pass"]["bounded_only"] == 2
    assert result["first_pass"]["z3_wins"]["bounded"] == 1
    assert result["first_pass"]["z3_wins"]["fast"] == 0
    arms = result["arms"]
    ref, other = arms["reference"], arms["replace"]
    assert ref["verified"] == 5 and ref["full_visible"] == 4
    assert ref["engine_calls"] == 3 and ref["fallback"] == 4
    assert other["verified"] == 5 and other["disputed"] == 1
    assert other["wins"] == other["losses"] == other["alternate"] == 1
    assert other["reference_wins"]["coverage"] == 4 / 5
    assert other["z3_wins"]["matched"] == other["z3_wins"]["n"] == 2
    assert other["z3_wins"]["shared_service_ns"]["candidate"]["n"] == 2
    assert other["z3_wins"]["shared_cpu_ns"]["reference"]["n"] == 2
    assert other["total_ns"] >= other["service_ns"]["mean"] * 6
    assert other["ns_per_solve"] == other["total_ns"] / 5
    assert arms["supplement"]["z3_avoided"] == 2
    assert arms["no_z3"]["verified"] == 5 and arms["no_z3"]["engine_calls"] == 0
    assert arms["no_z3"]["status"]["needs_solver"] == 1
    assert arms["challenger"]["status"]["invalid"] == 1
    assert not arms["challenger"]["safe"] and not other["safe"]

    monkeypatch.setattr(replay, "_prepare", None)
    assert replay.run(cases, tmp_path) == result
    with pytest.raises(ValueError, match="incompatible"):
        replay.run(cases, tmp_path, seconds=3)
    with pytest.raises(ValueError, match="incompatible"):
        replay.run(cases[::-1], tmp_path)
    data = json.loads(receipt.read_text())
    data["rows"][0]["status"] = "timeout"
    receipt.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="receipt"):
        replay.run(cases, tmp_path)


def test_timeout_and_failure_retire_worker_keep_denominator(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "_prepare", _prepare)
    monkeypatch.setattr(
        replay, "PLANS", {"reference": ("fast", "z3"), "replace": ("bounded", "z3")}
    )
    result = replay.run(list(map(_case, (121, 144, 64))), tmp_path, seconds=0.5)
    for row in result["arms"].values():
        assert row["n"] == 3 and row["verified"] == 1
        assert row["status"]["timeout"] == row["status"]["infrastructure"] == 1
        assert row["calls_unknown"] == 2 and row["engine_calls"] == 0
        assert row["starts"] == 3 and row["retirement_ns"] > 0
        assert row["service_ns"]["max"] >= 500_000_000
        assert row["ns_per_solve"] == row["total_ns"]


def test_bad_cohort_is_rejected_before_execution(tmp_path):
    case = _case(25)
    for cases in (
        [],
        [case, case],
        [dict(case, subset=[1, 0])],
        [dict(case, subset=[2])],
        [dict(case, structure="(program (return $index))")],
    ):
        with pytest.raises(ValueError):
            replay.run(cases, tmp_path)


def test_native_solver_panel_end_to_end(tmp_path):
    from oeis_learn import _native

    if not hasattr(_native, "trial_fit"):
        pytest.skip("requires trial wheel")
    pytest.importorskip("cvc5")
    unique = dict(
        _case(16),
        structure="(program (return (mul (add (param.get p0) $index) (add (param.get p0) $index))))",
        prompt={"terms": [["-3", "9"], ["0", "36"], ["1", "49"]]},
        subset=[0, 1, 2],
    )
    arms = replay.run([_case(81), unique, _case(2)], tmp_path)["arms"]
    assert arms["reference"]["engine_calls"] == 2
    assert arms["reference"]["verified"] == 2
    assert arms["no_z3"]["verified"] == 1
    assert arms["challenger"]["verified"] == 2
    assert arms["replace"]["z3_avoided"] == 1
    for arm in arms.values():
        assert arm["safe"] and arm["status"]["inconsistent"] == 1


def test_archived_witness_blocks_false_rejections_even_on_unanimous_loss(monkeypatch, tmp_path):
    monkeypatch.setattr(replay, "_prepare", _prepare)
    monkeypatch.setattr(
        replay, "PLANS", {"reference": ("bounded", "z3"), "replace": ("bounded", "z3")}
    )
    case = dict(_case(49), known=True, assignment=["7"])
    result = replay.run([case], tmp_path)
    assert result["known"] == result["known_templates"] == 1
    for row in result["arms"].values():
        assert row["known_coverage"] == row["known_templates_solved"] == 0
        assert row["verified"] == 0 and row["contradicted_proofs"] == 1
        assert not row["safe"]
        assert row["ns_per_solve"] is None and row["z3_wins"]["coverage"] is None
