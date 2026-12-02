import json
import subprocess
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize(("change", "diagnostic"), [
    ({}, None),
    ({"elapsed_seconds": 159.5}, "before the requested"),
    ({"proposal_batch_size": 32}, "saved settings differ"),
    ({"solver_workers": 2}, "saved settings differ"),
    ({"save_generation": 1}, "later completed checkpoint"),
    ({"solved_full": 2}, "counters went backwards"),
])
def test_timed_comparison_accepts_only_a_matching_completed_interval(change, diagnostic):
    before = dict(save_generation=1, elapsed_seconds=100, solved_full=3)
    after = dict(save_generation=2, elapsed_seconds=160, solved_full=4, decoded_tokens=100,
                 decoder_steps=25, proposal_batch_size=16, solver_workers=8)
    after.update(change)
    args = ["jq", "-ces", "--arg", "seconds", "60", "--arg", "width", "16", "--arg", "workers", "8",
            "-f", str(SCRIPTS / "compare-status.jq")]
    result = subprocess.run(args, input=json.dumps(before) + "\n" + json.dumps(after),
                            text=True, capture_output=True)
    if diagnostic:
        assert result.returncode and diagnostic in result.stderr and not result.stdout
    else:
        assert result.returncode == 0, result.stderr
        row = json.loads(result.stdout)
        assert (row["full_per_hour"], row["mean_active_rows"]) == (60, 4)
        assert row["updates_per_1000_model_proposals"] is None


def test_proposal_deferral_interval_including_legacy_and_zero():
    before = dict(save_generation=4, elapsed_seconds=100, solved_full=3,
                  proposal_deferrals_from_generation=2, proposal_deferrals=6, proposal_deferral_seconds=7)
    after = dict(before, save_generation=5, elapsed_seconds=160, proposal_deferrals=9, proposal_deferral_seconds=22)

    def compare(left, right):
        return subprocess.run(["jq", "-cesf", str(SCRIPTS / "compare-status.jq")],
                              input="\n".join(map(json.dumps, (left, right))), text=True, capture_output=True)

    row = json.loads(compare(before, after).stdout)
    fields = ("proposal_deferrals", "proposal_deferral_seconds", "proposal_deferral_fraction")
    assert [row[k] for k in fields] == [3, 15, .25]
    idle = dict(after, proposal_deferrals=6, proposal_deferral_seconds=7)
    row = json.loads(compare(before, idle).stdout)
    assert [row[k] for k in fields] == [0, 0, 0]
    legacy = {k: v for k, v in before.items() if not k.startswith("proposal_deferral")}
    for left in (legacy, dict(before, proposal_deferrals_from_generation=1)):
        row = json.loads(compare(left, after).stdout)
        assert all(row[k] is None for k in fields) and row["seconds"] == 60
    assert "went backwards" in compare(before, dict(after, proposal_deferral_seconds=5)).stderr


def test_draw_readout_uses_interval_counts_and_checks_realized_rate():
    before = dict(save_generation=6, elapsed_seconds=200, solved_full=9, solved_short=2,
                  sequences_solved=11, verified_structures=16, model_version=8)
    after = dict(save_generation=7, elapsed_seconds=260, solved_full=12, solved_short=4,
                 sequences_solved=16, verified_structures=24, model_version=10,
                 proposal_batch_size=64, solver_workers=8, solver_capacity_skips=80,
                 independent_draw_rate=0.5, proposal_sources={
                     "model": {"submitted": 400, "first_full_solves": 2},
                     "independent": {"submitted": 200, "first_full_solves": 0},
                     "edit": {"submitted": 200, "first_full_solves": 1},
                     "unattributed": {"submitted": 9000, "first_full_solves": 9},
                 })
    def compare(rate):
        args = ["jq", "-ces", "--arg", "seconds", "60", "--arg", "width", "64", "--arg", "workers", "8",
                "--arg", "rate", str(rate), "-f", str(SCRIPTS / "compare-status.jq")]
        return subprocess.run(args, input=json.dumps(before) + "\n" + json.dumps(after), text=True, capture_output=True)

    row = json.loads(compare(0.5).stdout)
    assert (row["start_generation"], row["end_generation"], row["new_short"], row["new_full"]) == (6, 7, 2, 3)
    assert (row["new_structures"], row["additional_structures"], row["independent_per_model"]) == (8, 3, 0.5)
    assert (row["skips_per_1000_submissions"], row["updates_per_1000_model_proposals"]) == (100, 5)
    assert row["proposal_sources"]["unattributed"] == {"submitted": 0, "first_full_solves": 0}
    assert "saved independent draw rate differs" in compare(1).stderr
    after["proposal_sources"]["independent"]["submitted"] = 399
    assert "binomial" in compare(0.5).stderr
    after["independent_draw_rate"] = 1
    assert "one independent draw" in compare(1).stderr


@pytest.mark.parametrize(("counts", "seconds", "rate", "reason"), [
    ([10, 11, 11, 10], [60]*4, 0.5, "two_wins_and_pooled_gain"),  # Exact 10% boundary.
    ([0, 1, 2, 0], [60]*4, 0.5, "two_wins_and_pooled_gain"),
    ([0, 0, 0, 0], [60]*4, 1, "half_did_not_win_both_pairs"),
    ([10, 30, 10, 11], [60]*4, 1, "half_did_not_win_both_pairs"),
    ([20, 21, 22, 20], [60]*4, 1, "pooled_gain_below_10_percent"),
    ([1, 15, 11, 100], [60, 600, 60, 600], 1, "pooled_gain_below_10_percent"),
])
def test_draw_rate_selection_pools_elapsed_time(counts, seconds, rate, reason):
    settings = [("A", 1, 6), ("A", 0.5, 6), ("B", 0.5, 8), ("B", 1, 8)]
    rows = [dict(pair=p, independent_draw_rate=r, start_generation=g, new_full=n, seconds=s, outcome="completed")
            for (p, r, g), n, s in zip(settings, counts, seconds, strict=True)]
    raw = "\n".join(map(json.dumps, rows))
    result = subprocess.run(["jq", "-cesf", str(SCRIPTS / "select-draw-rate.jq")],
                            input=raw, text=True, capture_output=True, check=True)
    decision = json.loads(result.stdout)
    assert (decision["independent_draw_rate"], decision["reason"]) == (rate, reason)
    assert decision["half_rate"]["new_full"] == counts[1] + counts[2]


def test_live_strategy_interval_uses_distinct_ids_and_real_exposure(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    entries = {"A000001": [(n, n + 1) for n in range(100)], "A000002": [(n, n) for n in range(100)]}
    root, dest = catalog(entries), tmp_path / "state"
    with Run(root, dest, "cpu"):
        pass
    before = saved_status(dest)
    with Run(root, dest, "cpu", cross_target_matching=True) as run:
        a, b = run.page()
        run.submit(a, "(program (return $index))", source="independent")
        run.drain()
        run.submit(b, "(program (return $index))", source="model")
        run.drain()
    after = saved_status(dest)

    def compare(left, right):
        raw = "\n".join(map(json.dumps, (left, right)))
        return subprocess.run(["jq", "-cesf", str(SCRIPTS / "compare-status.jq")],
                              input=raw, text=True, capture_output=True)

    row = json.loads(compare(before, after).stdout)
    independent = row["strategies"]["independent"]
    assert independent["first_full_cross_target"] == independent["submitted_20"] == 1
    assert independent["first_full_per_million_submissions"] == 1_000_000
    assert independent["original_20_per_completed_score"] == 0
    assert row["strategies"]["model"]["original_20_per_submission"] == 1
    assert row["strategies"]["model"]["first_full"] == 0
    assert row["strategies"]["model"]["full_coverage"] == 1
    assert row["strategies"]["transfer_refit"]["original_20_per_submission"] is None
    assert row["matching"]["indexed_id_coverage"] == row["matching"]["first_full_per_completed_audit"] == 1
    assert row["matching"]["checks_completed_per_second"] == 1 / row["seconds"]
    assert sum(op["first_full"] for op in row["strategies"].values()) == row["new_full"] == 1
    assert row["strategies"]["cross_target"]["contributed_full"] == 1
    assert row["settings"][0]["settings"]["cross_target_matching"] and not row["mixed_settings"]
    with Run(root, dest, "cpu"):
        pass
    assert json.loads(compare(before, saved_status(dest)).stdout)["mixed_settings"]
    assert "revisions differ" in compare(dict(before, catalog_revision="different"), after).stderr
