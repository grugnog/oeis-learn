"""Offline comparisons must preserve the recorded work even when decisions diverge."""

import json

import pytest

from assessment.solver import downstream
from assessment.trial_records import digest

SCALE = "(program (return (mul (param.get p0) $index)))"
SQUARE = "(program (return (mul (param.get p0) (param.get p0))))"


def case(i, *, full=False, square=False):
    terms = [["0", "0"], ["2", "6"], ["-1", "-3"]]
    if square:
        terms = [["-1", "4"], ["3", "4"]]
    return {
        "id": f"private-{i}",
        "entry": f"group-{i}",
        "terms": terms,
        "assigned": True,
        "structure": SQUARE if square else SCALE,
        "retry": not full,
        "subset": list(range(len(terms))) if full else [0],
    }


def receipt(i, status, *binding, full=False):
    return {"id": f"private-{i}", "status": status, "binding": list(binding) or None, "full": full}


def test_checked_scores_admission_and_edits_keep_private_data_out():
    cases = [case(0), case(1, full=True, square=True), case(2)]
    left = [
        receipt(0, "verified", "4"),
        receipt(1, "verified", "2", full=True),
        receipt(2, "resource_exhausted"),
    ]
    right = [
        receipt(0, "verified", "3", full=True),
        receipt(1, "verified", "-2", full=True),
        receipt(2, "verified", "1"),
    ]
    result = downstream.decisions(cases, left, right)
    assert result == downstream.decisions(cases, left, right)
    assert result["verified"] == [2, 3]
    assert result["alternate"] == 2 and result["exact_more"] == result["error_better"] == 1
    assert result["admit"] == [1, 2] and result["admit_changed"] == 1
    assert result["admit_binding_changed"] == 1
    assert result["edit_entries"] == [2, 3] and result["common_edits"] == 2
    assert result["winner_changed"] == result["edit_parent_changed"] == 2
    text = json.dumps(result)
    assert "private-" not in text and "group-" not in text and "param.get" not in text


@pytest.mark.parametrize(
    "bad",
    [
        receipt(0, "verified", "5", full=True),
        receipt(0, "verified", "2"),
        receipt(0, "verified"),
        receipt(1, "verified", "2", full=True),
        receipt(0, "inconsistent", "3"),
        receipt(0, "oracle"),
    ],
)
def test_unpaired_unchecked_or_inaccurate_answer_is_rejected(bad):
    cases = [case(0, full=True, square=True)]
    with pytest.raises(ValueError):
        downstream.decisions(cases, [receipt(0, "verified", "2", full=True)], [bad])


def test_retry_eligibility_changes_rng_even_when_counts_match():
    cases = [case(i, full=True) for i in range(3)] + [case(3)]
    ref = [
        receipt(i, s)
        for i, s in enumerate(("inconsistent", "resource_exhausted", "timeout", "inconsistent"))
    ]
    alt = [
        receipt(i, s)
        for i, s in enumerate(
            ("timeout", "resource_exhausted", "invalid_operation", "inconsistent")
        )
    ]
    result = downstream.decisions(cases, ref, alt)
    assert result["retries"] == [2, 2]
    assert result["retry_added"] == result["retry_removed"] == 1
    assert result["rng_different_after"] == 2 and result["retry_rng_equal_at_end"]
    assert result["retry_subset_changed"] == 1
    assert result["n"] == 4  # Never splice generated subsets into the observed cohort.
    assert downstream.decisions(cases, ref, ref)["rng_different_after"] == 0


def test_fifo_counts_replacement_once_on_failed_seat_even_if_next_row_was_not_assigned():
    cases = [case(i) for i in range(5)]
    cases[1]["assigned"] = False
    rows = [
        {"service_ns": s, "retirement_ns": 0, "setup_ns": 0, "status": "inconsistent"}
        for s in (10, 500, 20, 7, 3)
    ]
    rows[0].update(status="timeout", retirement_ns=2, setup_ns=40)
    rows[1].update(setup_ns=3)
    rows[-1].update(status="timeout", retirement_ns=8)  # Last process close.
    q = downstream.queue(cases, rows, gap_ns=0, seats=2)
    assert q["n"] == 4 and q["timeouts"] == 2 and q["replacements"] == 1
    assert q["service_ns"] == 40 and q["replacement_ns"] == 5
    assert q["wait_ns"]["max"] == 20 and q["drain_ns"] == 23
    paced = downstream.queue(cases, rows, gap_ns=10, seats=2)
    assert paced["wait_ns"]["max"] == 0 and paced["drain_ns"] == 33
    clipped = downstream.queue(cases, rows, gap_ns=0, seats=2, exclude={0})
    assert clipped["service_ns"] == 30 and clipped["replacement_ns"] == 0


def test_complete_ordered_and_sealed_receipts_are_required(tmp_path):
    cases = [case(0), case(1)]
    arm = "reference"
    directory = tmp_path / arm
    directory.mkdir()
    path = directory / "000000.json"
    rows = [receipt(i, "timeout") for i in range(2)]
    key = ("pin", arm, 0)

    def write(batch):
        path.write_text(json.dumps({"rows": batch, "seal": digest((key, batch))}))

    write(rows)
    assert downstream.receipts(cases, tmp_path, arm, "pin") == rows
    with pytest.raises(ValueError):
        downstream.receipts(cases, tmp_path, arm, "wrong")
    for broken in (rows[:1], rows[::-1], rows * 2):
        write(broken)
        with pytest.raises(ValueError):
            downstream.receipts(cases, tmp_path, arm, "pin")


def test_page_burst_and_replacement_guards():
    cases = [case(i) for i in range(4)]
    rows = [
        {"service_ns": 5, "retirement_ns": 0, "setup_ns": 0, "status": "inconsistent"}
        for _ in cases
    ]
    q = downstream.queue(cases, rows, gap_ns=10, seats=1, group=2)
    assert q["wait_ns"]["max"] == 5 and q["drain_ns"] == 30
    rows[0].update(retirement_ns=1)
    with pytest.raises(ValueError, match="retirement"):
        downstream.queue(cases, rows, gap_ns=10)
    rows[0].update(retirement_ns=0, service_ns=-1)
    with pytest.raises(ValueError, match="service"):
        downstream.queue(cases, rows, gap_ns=10)


def test_two_pass_study_binds_input_order_policy_and_totals(tmp_path):
    from zipfile import ZipFile

    from assessment.sampler_files import file_digest
    from assessment.solver import compare, policies
    from scripts import profile_capture

    visible = tmp_path / "visible.zip"
    example = {
        "id": "a" * 64,
        "group": 1,
        "structure": SQUARE,
        "terms": [["1", "4"]],
        "subset": [0],
    }
    request = dict(example, id="b" * 64, assigned=True, retry=False, skipped=False)
    population = {
        "incoming": 2,
        "sampled": 2,
        "without_parameters": 0,
        "capacity_skips": 1,
        "distinct_templates": 1,
    }
    bundle = {
        "format": "visible-007-v1",
        "population": population,
        "archive": [example],
        "extra": [],
        "requests": [request, dict(request, id="c" * 64, assigned=False, skipped=True)],
    }
    with ZipFile(visible, "w") as z:
        z.writestr("visible.json", json.dumps(bundle))
    cases = compare.load(visible)["requests"]
    manifest = profile_capture.manifest({"visible": file_digest(visible), "orders": 2})
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    plans = {name: list(plan) for name, plan in policies.plans().items()}
    prior = {
        "orders": 2,
        "source": manifest["id"],
        "plans": plans,
        "population": population,
        "requests": [],
        "engine_versions": {"z3-solver": "5.4.1.0", "cvc5": "1.4.0"},
    }
    for order in ("0", "1"):
        arms = {}
        for name in downstream.ARMS:
            stages = [
                {"mode": "fast", "outcome": "needs_solver", "calls": 0, "ns": 1},
                {
                    "mode": "z3" if name == "reference" else "policy",
                    "outcome": "fitted",
                    "calls": 0,
                    "ns": 2,
                },
            ]
            rows = [
                {
                    "id": c["id"],
                    "family": c["family"],
                    "status": "verified",
                    "stages": stages,
                    "full": True,
                    "binding": ["2"],
                    "cold": False,
                    "service_ns": 10,
                    "retirement_ns": 0,
                    "setup_ns": 0,
                    "elapsed_ns": 9,
                    "total_ns": 12,
                    "cpu_ns": 6,
                    "fit_cpu_ns": 4,
                    "oracle_ns": 1,
                    "queue_ns": 1,
                }
                for c in cases
            ]
            arms[name] = rows
            folder = tmp_path / "requests" / order / name
            folder.mkdir(parents=True)
            pin = digest([manifest["id"], "requests", order, plans, name])
            batch = {"rows": rows, "seal": digest(((pin, name, 0), rows))}
            (folder / "000000.json").write_text(json.dumps(batch))
        prior["requests"].append(compare.summary(cases, arms))
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(prior))
    report = downstream.run(visible, tmp_path)
    assert len(report["orders"]) == 2 and report["skipped"] == 1
    assert report["orders"][0]["assigned"]["verified"] == [1, 1]
    assert report["orders"][1]["routed"]["n"] == 1
    for order in report["orders"]:
        for name in downstream.ARMS:
            # Exclude the hypothetical answer on a capacity skip from both clocks.
            assert order["assigned_cost"][name] == {"total_ns": 12, "cpu_ns": 6}
    prior["requests"][1]["arms"]["reference"]["n"] += 1
    summary.write_text(json.dumps(prior))
    with pytest.raises(ValueError, match="summary"):
        downstream.run(visible, tmp_path)
    prior["plans"]["cv100_z3"][1]["ms"] = 250
    summary.write_text(json.dumps(prior))
    with pytest.raises(ValueError, match="incompatible"):
        downstream.run(visible, tmp_path)
    visible.write_bytes(b"changed visible export")
    with pytest.raises(ValueError, match="incompatible"):
        downstream.run(visible, tmp_path)
