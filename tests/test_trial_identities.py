"""Admission receipts must identify the captured job, even when both arms agree."""

import json
from contextlib import closing
from copy import deepcopy

import pytest

from assessment.trial_review import comparable, read, reduce_rows, verify_checks, write_archive


@pytest.fixture(scope="module")
def checked_screen(tmp_path_factory):
    from test_trial_screen import measured_screen, simulated_builds

    root = tmp_path_factory.mktemp("admission")
    plan, rows = measured_screen(root)
    for row in rows:
        if row["role"] == "c":
            m = row["metrics"]
            m["checks"][0][2] = "reused"
            m["audits"]["burst"]["checks"].reverse()
            m["audits"]["burst"]["checks"][0][2] = "reused"
    write_archive(root, plan, rows, True, "b" * 64, builds=simulated_builds(plan))
    assert read(root / "review.zip")["comparisons"]["K"]["status"] == "supported"
    return plan, rows


@pytest.mark.parametrize("load", ["mixed", "sparse", "burst"])
@pytest.mark.parametrize("change", ["position", "job", "route", "missing", "duplicate"])
def test_matching_arms_cannot_replace_captured_attempts(checked_screen, load, change):
    plan, original = checked_screen
    altered = original.copy()
    altered[2:4] = deepcopy(original[2:4])
    for row in altered[2:4]:
        m = row["metrics"]
        rows = (m if load == "mixed" else m["audits"][load])["checks"]
        rows.sort()
        if change == "position":
            rows[0][0] = 1_000_000
        elif change == "job":
            rows[0][-1], rows[2][-1] = rows[2][-1], rows[0][-1]
        elif change == "route":
            rows[0][1], rows[1][1] = rows[1][1], rows[0][1]
        elif change == "missing":
            rows.pop()
        else:
            rows[0] = rows[1]
    with pytest.raises(ValueError):
        reduce_rows(plan, altered, True)


def test_admission_selection_precedes_reordering_and_keeps_private_inputs():
    from assessment.trial_replay import attempt_id, coverage, expected_attempts
    from assessment.trial_review import check_expected

    plan = dict(waves=[4], warm_jobs=1, audit_count=2)
    job = dict(cursor=27, prompt=dict(entry="A999999", terms=[("-9", "272727")]), fit=[b"secret"])
    jobs = [(s, dict(job, reserved=False)) for s in ("admit", "fast", "admit", "cross_admit")] * 4
    expected = expected_attempts(jobs, plan)
    m = dict(identities=expected, coverage=coverage(jobs, plan))
    check_expected(m, len(jobs), plan)
    assert [r[0] for r in expected["mixed"]] == [0, 2, 3]
    assert [r[0] for r in expected["suffix"]] == [6, 7, 8, 11]
    assert len({r[2] for r in expected["mixed"] + expected["suffix"]}) == 7
    assert "A999999" not in json.dumps(expected) and "secret" not in json.dumps(expected)
    replayed = dict(jobs[0][1], prompt=dict(entry="A999999", terms=[["-9", "272727"]]))
    token = expected["mixed"][0][2]
    assert attempt_id(0, "admit", dict(replayed, _arrived=100, _trial=0)) == token
    assert attempt_id(0, "cross_admit", replayed) != token
    replayed["prompt"]["terms"][0][1] = "0"
    assert attempt_id(0, "admit", replayed) != token
    for part, invalid in (("mixed", 4), ("suffix", 4), ("suffix", len(jobs))):
        altered = deepcopy(m)
        altered["identities"][part][0][0] = invalid
        with pytest.raises(ValueError):
            check_expected(altered, len(jobs), plan)


def test_real_receipt_binds_the_actual_job_and_independent_qualification(catalog, tmp_path):
    from assessment.trial_checks import audit_check
    from assessment.trial_replay import expected_attempts
    from oeis_learn import _native
    from oeis_learn.tested import TestedStore
    from oeis_learn.workers import audit_job

    root = catalog({"A000001": [(i, i) for i in range(-3, 24)]})
    reader = _native.CatalogReader(str(root))
    structure = "(program (return (add $index (int 0))))"
    job = dict(
        cursor=77,
        prompt=json.loads(reader.prompt("A000001")),
        executable=json.loads(_native.frozen_package(structure, [])),
        fit=dict(structure=structure, assignment=[]),
    )
    jobs = [("admit", job), ("admit", dict(job, proposal_source="independent"))]
    expected = expected_attempts(jobs, dict(waves=[2], warm_jobs=0, audit_count=1))["mixed"]
    results = []
    with closing(TestedStore(tmp_path / "tested")) as cache:
        for i, (stage, item) in enumerate(jobs):
            evidence, _ = audit_job(reader, item, cache=cache)
            row, _ = audit_check(reader, stage, i, dict(item, _trial=i), evidence)
            results.append(row)
    assert [r[2] for r in results] == ["fresh", "reused"]
    verify_checks(results, expected)
    assert comparable(results) == comparable(results[::-1])
    wrong, _ = audit_check(reader, stage, 0, dict(jobs[1][1], _trial=0), evidence)
    with pytest.raises(ValueError):
        verify_checks([wrong, results[1]], expected)
    evidence["qualification"]["matched"] -= 1
    with pytest.raises(ValueError):
        audit_check(reader, stage, 1, jobs[1][1], evidence)
