from copy import deepcopy

import pytest

from assessment.trial_fitting import account, cohort, population, selection


def events():
    return [
        dict(
            id=0,
            parent=None,
            entry="a",
            structure="x",
            subset=[0, 1],
            result="fitted",
            calls=0,
            assigned=False,
            replaced=0,
            cost=1,
        ),
        dict(
            id=1,
            parent=None,
            entry="b",
            structure="y",
            subset=[0, 1],
            result="inconsistent",
            calls=0,
            assigned=True,
            replaced=1,
            cost=4,
        ),
        dict(
            id=2,
            parent=1,
            entry="b",
            structure="y",
            subset=[0],
            result="timeout",
            calls=1,
            assigned=True,
            replaced=0,
            cost=6,
        ),
        dict(
            id=3,
            parent=None,
            entry="c",
            structure="z",
            subset=[0],
            result="skipped",
            calls=0,
            assigned=False,
            replaced=0,
            cost=1,
        ),
    ]


def test_capacity_and_replacement_preserve_initial_denominators():
    before = events()
    after = deepcopy(before)
    after[1].update(assigned=False, cost=1)
    after[-1].update(assigned=True, result="fitted", calls=1)
    assert cohort(before) == [1, 2] and cohort(after) == [2, 3]
    assert account(before) == dict(
        total=4, assigned=2, calls=1, skipped=1, reassigned=1, retries=1, cost=12
    )
    assert not selection(before, after, matched=False)
    assert not selection(before, after, matched=True)
    assert selection(before, before, matched=True)


@pytest.mark.parametrize(
    "mutate",
    [
        {"id": 1},
        {"parent": 0},
        {"subset": [1, 0]},
        {"assigned": False},
        {"result": "miss"},
        {"cost": 0},
        {"parent": 2},
    ],
)
def test_unsettled_request_cannot_disappear(mutate):
    rows = events()
    rows[2].update(mutate)
    with pytest.raises(ValueError):
        account(rows)


def test_same_cursor_solver_only_retry_has_own_id():
    job = dict(
        cursor=123,
        prompt=dict(entry="abc", revision="pin", terms=[["-1", "8"], ["1", "2"]]),
        structure="x",
    )
    jobs = [
        (stage, dict(job, subset=subset), 3, 4)
        for stage, subset in (("fast", [0, 1]), ("solver", [0, 1]), ("solver", [0]))
    ]
    answers = [
        (stage, 123, j["subset"], dict(outcome=result), None)
        for (stage, j, *_), result in zip(jobs, ("needs_solver", "inconsistent", "fitted"))
    ]
    with pytest.raises(ValueError, match="unassigned"):
        population(jobs, answers, {0: 1, 1: 1})
    report = population(jobs, answers, {0: 1, 1: 2, 2: 1})
    assert report["dispatches"] == 3 and len(report["assignment_ids"]) == 2
    first, second = report["requests"]
    assert (
        report["assignment_ids"] == [0, 1]
        and second["parent"] == 0
        and first["group"] == second["group"]
    )
    with pytest.raises(ValueError):
        population(jobs, answers[:-1])


@pytest.mark.parametrize("placement", ["current", "early", "inside"])
def test_real_routing_preserves_deadline_and_prices_misses(placement, monkeypatch):
    from collections import Counter

    from assessment.trial_fitting import route_fixture
    from oeis_learn.run import FIT_BACKLOG_LIMIT, Run

    # Independent observation of the exact results and depths seen by the owner.
    accept = Run.accept_results
    observations = []

    def observed(run, results):
        for stage, job, value, error in results:
            if stage == "fast" and job["cursor"] <= 4:
                observations.append(
                    (
                        job.get("fast_only", False),
                        run.workers.depth("fast", "solver"),
                        run.workers.depth("solver"),
                        value["outcome"],
                    )
                )
        return accept(run, results)

    monkeypatch.setattr(Run, "accept_results", observed)
    row = route_fixture(placement)
    early = placement == "early"
    limit = FIT_BACKLOG_LIMIT
    assert observations == [
        (True, limit, 0, "needs_solver"),
        (True, limit + 1, 1, "fitted" if early else "needs_solver"),
        (False, limit + 1, 1, "needs_solver"),
        (True, limit - 1, 2, "needs_solver"),
    ]
    assert row["requests"] == limit + 9 and row["retries"] == 1
    assert row["recoveries"] == 1 and row["skips"] == int(not early)
    assert row["restart"] and row["replacements"] == 1 and row["pending"] == 0
    assert row["calls"] is None and row["assignments"] == (7 if early else 8)
    assert row["noncalls"] == {"current": 0, "inside": 1, "early": 2}[placement]
    assert (row["miss_ns"] > 0) == (placement != "current")
    assert (row["miss_cpu_ns"] > 0) == (placement != "current")
    assert row["verified"] == row["terminal"]["fitted"]
    assert row["misses"] == {"current": 0, "inside": 6, "early": limit + 6}[placement]
    assert row["timeouts"] == row["failures"] == 1 and row["deadline"] == 2
    assert row["timeout"]["cause"] == "solver_wall_timeout"
    assert row["timeout"]["elapsed_seconds"] >= row["deadline"]
    assert row["terminal"] == dict(fitted=6 + int(early), inconsistent=limit + 1, timeout=1) | (
        {} if early else {"skipped": 1}
    )
    assert sum(row["terminal"].values()) == row["requests"]

    # One unstarted batch sibling was reassigned, interrupted during the
    # replacement's dispatch, then completed exactly once after a real save.
    solver = [e for e in row["events"] if e["stage"] == "solver"]
    assert len(solver) == row["dispatches"] == row["assignments"] + 2
    assert len({e["worker"] for e in solver[-3:]}) == 3
    assert len({e["id"] for e in solver[-3:]}) == 1
    assert Counter(e["id"] for e in solver).most_common(1) == [(solver[-1]["id"], 3)]
    assert solver[-4]["worker"] == row["timeout"]["attempt"]["worker"] == solver[-3]["worker"]
    for field in ("batch", "member", "cursor"):
        assert solver[-4][field] == row["timeout"]["attempt"][field]
    assert row["tail"]["n"] == row["requests"]
    assert row["stages"]["fast"]["n"] == row["requests"] - 1
    assert row["stages"]["solver"]["n"] == row["assignments"]
    assert row["elapsed_ns"] >= row["tail"]["max"] >= row["deadline"] * 10**9
    assert row["elapsed_ns"] > row["recovery_ns"] + row["restart_ns"]
    assert min(row["recovery_ns"], row["restart_ns"]) > 0
    assert row["cpu_ns"] == row["owner_cpu_ns"] + row["children_cpu_ns"]
    assert row["children_cpu_ns"] >= row["handler_cpu_ns"] >= row["fallback_cpu_ns"] > 0


def test_population_requires_failed_parent_with_same_structure():
    job = dict(
        cursor=4, structure="a", prompt=dict(entry="e", revision="pin", terms=[["0", "1"], ["1", "2"]])
    )
    jobs = [("fast", dict(job, subset=[0, 1]), 0, 0), ("fast", dict(job, subset=[1]), 0, 1)]
    done = [(s, 4, j["subset"], dict(outcome="fitted"), None) for s, j, *_ in jobs]
    with pytest.raises(ValueError):
        population(jobs, done)
    done[0][3]["outcome"] = "inconsistent"
    jobs[1][1]["structure"] = "b"
    with pytest.raises(ValueError):
        population(jobs, done)


def fit_tape(*attempts, cursor=4):
    jobs, done = [], []
    for stage, subset, outcome in attempts:
        prompt = dict(entry="A000001", revision="pin", terms=[["-3", "-81"], ["0", "4"], ["8", "2"]])
        job = dict(cursor=cursor, structure="x", prompt=prompt, subset=subset)
        jobs.append((stage, job, 7, 8))
        done.append((stage, cursor, subset, dict(outcome=outcome), None))
    return jobs, done


@pytest.mark.parametrize(
    "field", ["index", "value", "order", "selected", "entry", "revision", "structure", "fast_only"]
)
@pytest.mark.parametrize("retry", [False, True])
def test_fit_identity_includes_unselected_terms_and_revision(field, retry):
    jobs, done = fit_tape(
        ("fast", [0, 1, 2] if retry else [0], "inconsistent" if retry else "needs_solver"),
        ("fast" if retry else "solver", [0], "fitted"),
    )
    job = jobs[-1][1]
    prompt = job["prompt"]
    if field in ("index", "value"):
        prompt["terms"][-1][int(field == "value")] = "123"
    elif field == "selected":
        prompt["terms"][0][1] = "81"
    elif field == "order":
        prompt["terms"].reverse()
    elif field in ("structure", "fast_only"):
        job[field] = True if field == "fast_only" else "other"
    else:
        prompt[field] = "other"
    with pytest.raises(ValueError):
        population(jobs, done)


@pytest.mark.parametrize("subset", [[], [1, 1], [1, 0], [False], [1.0], [-1], [3]])
def test_fit_subset_is_ordered_unique_and_in_range(subset):
    with pytest.raises(ValueError):
        population(*fit_tape(("fast", subset, "fitted")))


@pytest.mark.parametrize(
    "attempts",
    [
        [("solver", [0], "fitted")],
        [("fast", [0], "fitted"), ("solver", [0], "fitted")],
        [("fast", [0], "needs_solver"), ("solver", [0], "needs_solver")],
        [("fast", [0], "needs_solver")],  # an ordinary proposal cannot be capacity skipped
        [("fast", [0, 1], "inconsistent"), ("fast", [0], "fitted")],
        [("fast", [0, 1, 2], "inconsistent"), ("solver", [0], "fitted")],
        [
            ("fast", [0, 1, 2], "inconsistent"),
            ("fast", [1, 2], "invalid_operation"),
            ("fast", [2], "fitted"),
        ],
        [("fast", [0, 1, 2], "resource_exhausted")],  # lost retry
    ],
)
def test_fit_tape_rejects_impossible_routes(attempts):
    with pytest.raises(ValueError):
        population(*fit_tape(*attempts))


def test_fit_tape_requires_deferral_before_solver_and_honors_retry_position():
    jobs, done = fit_tape(("fast", [0], "needs_solver"), ("solver", [0], "fitted"))
    with pytest.raises(ValueError):
        population(jobs, done[::-1])
    with pytest.raises(ValueError, match="revision"):
        population(jobs, done, revision="wrong")
    jobs, done = fit_tape(("fast", [0, 1, 2], "inconsistent"), ("fast", [1], "needs_solver"))
    for _, job, *_ in jobs:
        job.update(retry_position=2, fast_only=True)
    with pytest.raises(ValueError):
        population(jobs, done)
    for _, job, *_ in jobs:
        job.update(retry_position=1)
    assert population(jobs, done)["skips"] == 1


def test_solver_population_follows_dispatches_and_retains_replacements():
    jobs, done = fit_tape(("fast", [0], "needs_solver"), ("solver", [0], "fitted"))
    jobs2, done2 = fit_tape(("fast", [1], "needs_solver"), ("solver", [1], "fitted"), cursor=5)
    jobs = [jobs[0], jobs2[0], jobs2[1], jobs[1]]
    done = [done2[0], done[0], done[1], done2[1]]
    sent = [
        dict(job=i, worker=str(batch), batch=batch, member=0) for batch, i in enumerate([0, 1, 2, 3, 2])
    ]
    report = population(jobs, done, sent, revision="pin")
    assert report["assignment_ids"] == [1, 0]
    assert report["dispatches"] == 3 and report["dispatch_order"] == sent
    assert report["requests"][1]["dispatched"] == {"fast": 1, "solver": 2}
    assert report["requests"][1]["terms"] == jobs[1][1]["prompt"]["terms"]
    assert report["requests"][1]["revision"] == "pin"
    for corrupted in (
        sent + [sent[-1]],
        sent + [dict(sent[-1], job=10)],
        sent[:-2],
        [sent[2], sent[0], sent[1], *sent[3:]],
    ):
        with pytest.raises(ValueError):
            population(jobs, done, corrupted)


def test_capture_retains_ordered_private_fit_assignments(trial_source, tmp_path):
    import json

    from assessment.trial_replay import capture
    from assessment.trial_workstation import schedule

    cases = tmp_path / "cases.json"
    plan = dict(schedule("screen"), capture_pages=2, split=[1, 1, 1], waves=[4, 4])
    result = capture(trial_source.catalog, trial_source.clone("capture"), "cpu", cases, plan)
    tape = json.loads(cases.read_bytes())
    dispatched = tape["fitting"]["dispatch_order"]
    assert dispatched and tape["revision"] == "pinned-fixture"
    assert {d["job"] for d in dispatched} == {
        i for i, (s, *_) in enumerate(tape["jobs"]) if s in ("fast", "solver")
    }
    checked = population(tape["jobs"], tape["completed"], dispatched, revision=tape["revision"])
    assert checked == tape["fitting"]
    assert result["metrics"]["assignments"] == len(checked["assignment_ids"])
    assert result["metrics"]["requests"] == len(checked["requests"])
    assert all(r["engine_calls"] is None for r in checked["requests"])
    # A valid job sent after its terminal cannot become another observation.
    dispatched[0]["sent_after"] = len(tape["completed"])
    with pytest.raises(ValueError, match="out-of-order"):
        population(tape["jobs"], tape["completed"], dispatched, revision=tape["revision"])


@pytest.mark.parametrize(
    "terms",
    [
        [["1", "1.5"]],
        [["1", "-2", "3"]],
        [[0, "2"]],
        [["-2", True]],
        [[str(i), "1"] for i in range(21)],
    ],
)
def test_population_requires_visible_signed_integer_pairs(terms):
    jobs, done = fit_tape(("fast", [0], "fitted"))
    jobs[0][1]["prompt"]["terms"] = terms
    with pytest.raises(ValueError):
        population(jobs, done)


def test_fit_timeout_must_identify_the_final_solver_dispatch():
    jobs, done = fit_tape(("fast", [0], "needs_solver"), ("solver", [0], "fitted"))
    sent = [dict(job=i, worker=w, batch=1, member=0) for i, w in [(0, "f"), (1, "s"), (1, "s2")]]
    attempt = dict(
        worker="s2", batch=1, member=0, cursor=4, entry="A000001", catalog_revision="pin", subset=[0]
    )
    timeout = dict(cause="solver_wall_timeout", attempt=attempt)
    done[1] = ("solver", 4, [0], None, timeout)
    assert population(jobs, done, sent)["requests"][0]["outcomes"]["solver"] == "timeout"
    attempt["worker"] = "s"
    with pytest.raises(ValueError):
        population(jobs, done, sent)
