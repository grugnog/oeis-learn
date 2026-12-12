from copy import deepcopy

from oeis_learn.proposal_report import compare

START = dict(generation=3, checkpoint_digest="test-checkpoint", catalog_revision="pinned")


def arm(policy):
    return dict(
        policy=policy,
        start=START.copy(),
        settings=dict(requested_seconds=3600, device="cuda", random_proposal_policy=policy, solver_workers=2),
        version="random-novelty/v1",
        size_budget={"max": 128},
        max_redraws=3,
        active_seconds=3600.0,
        native_fit_calls=20, aborted_fits={}, started_fits={"fast": 30, "solver": 10},
        completed_fits={"fast": 30, "solver": 10},
        distinct_canonical_submissions=10,
        raw_draws=20,
        exact_repeats=4,
        redraws=0,
        cap_fallbacks=0,
        newly_verified_by_band={"20-99": 4},
        output_affecting_loops=1,
        verified_structures=5,
    )


def test_same_unfinished_work_in_both_arms_is_incomparable():
    arms = [arm(policy) for policy in ("observe", "redraw")]
    for sample in arms:
        sample["started_fits"]["solver"] = 2
        sample["completed_fits"]["solver"] = 1
    result = compare(*arms)
    assert not result["comparable"]
    assert sum("unreconciled" in r for r in result["reasons"]) == 2


def test_match_and_report_rates():
    result = compare(arm("observe"), arm("redraw"))
    assert result["comparable"]
    assert result["arms"]["observe"]["entries_per_active_hour"] == {"20-99": 4.0}
    assert result["arms"]["redraw"]["canonical_submissions_per_fit"] == 0.25


def test_compare_reports_mismatched_checkpoints_or_fitting_work():
    observe, redraw = arm("observe"), arm("redraw")
    for field, value, reason in [
        ("start", dict(START, checkpoint_digest="different"), "checkpoint"),
        ("completed_fits", {"fast": 30, "solver": 9}, "fitting workload"),
        ("aborted_fits", {"solver.solver_wall_timeout": 1}, "fitting workload"),
        ("active_seconds", 3100.0, "active time"),
    ]:
        altered = deepcopy(redraw)
        altered[field] = value
        report = compare(observe, altered)
        assert not report["comparable"]
        assert any(reason in item for item in report["reasons"])


def test_reads_publication_and_flags_the_wrong_start(tmp_path):
    import json
    import sqlite3

    from oeis_learn.proposal_report import read_arm
    from oeis_learn.state import ARCHIVE_FORMAT, FORMAT

    checkpoint = {
        "generation": 1,
        "checkpoint_digest": "1" * 64,
        "catalog_revision": "pinned",
        "run_id": "fixture",
        "source_revision": None,
        "model_version": 0,
    }
    with sqlite3.connect(tmp_path / "archive.sqlite") as db:
        db.executescript(
            f"PRAGMA user_version={ARCHIVE_FORMAT}; CREATE TABLE info(key,value);"
            "CREATE TABLE generations(id,format,bundle,digest,summary);"
            "INSERT INTO info VALUES ('head',2),('revision','pinned');"
        )
        for number in (1, 2):
            before = dict(
                save_generation=number,
                catalog_revision="pinned",
                run_id="fixture",
                model_version=number - 1,
                verified_structures=number - 1,
                sequences_solved=number - 1,
            )
            if number == 2:
                before["random_proposals"] = dict(arm("observe"), start=checkpoint)
            db.execute(
                "INSERT INTO generations VALUES(?,?,?,?,?)",
                (number, FORMAT, f"generation-{number:08d}.pt", str(number) * 64, json.dumps(before)),
            )
    metrics = read_arm(tmp_path, 1)
    assert metrics["start"] == checkpoint and metrics["model_steps"] == 1
    assert read_arm(tmp_path, 2)["start"] is None
