import json

from fixtures.drivers import drain_run, next_page
from fixtures.learner import sample_tokens
from fixtures.parents import parent_choices, position_parents
from oeis_learn import _native
from oeis_learn.attribution import reference
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status

IDENTITY = "(program (return $index))"
ZERO = "(program (return (int 0)))"
ONE = "(program (return (int 1)))"


def test_history_at_decode_parent_handoff_and_duplicate_coverage(catalog, tmp_path, monkeypatch):
    terms = [(i, i) for i in range(100)]
    root = catalog({"A000001": terms, "A000002": [(i, i + int(i > 1)) for i, _ in terms]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", seed=3) as run:
        a, b = next_page(run)
        run.submit(a, ZERO, source="independent")
        run.submit(b, ZERO, source="independent")
        drain_run(run, learn=False)
        sample = run.writer.sample
        def known_program(memory, padding, budgets):
            labels = [json.loads(_native.tokens(IDENTITY))] * len(budgets)
            return sample_tokens(sample, memory, padding, [16] * len(budgets), labels)
        monkeypatch.setattr(run.writer, "sample", known_program)
        monkeypatch.setattr(_native, "draws", lambda requests: [ZERO] * len(requests))
        monkeypatch.setattr(_native, "edits", lambda requests: [None] * len(requests))
        run.decode_pages()
        for prompt in (a, b):
            parent = parent_choices(run.parents[prompt["entry"]])[0]
            run.submit(prompt, ONE, source="edit",
                       tags=run.child_origin("expression_mutation", prompt["entry"], parent))
        drain_run(run, learn=False)
        assert run.tags.milestones[a["entry"]]["expression_mutation"]["milestone"] == "new_position"
        assert set(run.decoded_history[a["entry"]]) == {"independent"}
        run.submit(a, ONE, source="model")
        drain_run(run, learn=False)
        assert "model" not in run.tags.milestones[a["entry"]]
        # A producer that consumes a selected prefix has an actual parent.
        parent = position_parents(run.parents[b["entry"]])[1]
        produced = "(program (return (select (le $index (int 1)) $index (add $index (int 1)))))"
        run.submit(b, produced, source="model", tags=run.child_origin("model", b["entry"], parent))
        drain_run(run, learn=False)
        run.batch()
        drain_run(run, learn=False)
        donor_key = b["entry"], next(iter(run.archive.examples[b["entry"]]))
        donor = run.archive.donor_parent(*donor_key)
    first = saved_status(dest, a["entry"])["first_solution"]["origin"]
    assert first["operation"] == "model" and first["parents"] == [] and first["parent"] is None
    assert set(first["earlier"]) == {"independent"}
    solution = saved_status(dest, b["entry"])["first_solution"]
    inherited = solution["origin"]
    assert inherited["parents"] == ["expression_mutation", "independent"]
    assert set(inherited["earlier"]) == set(inherited["parents"])
    assert inherited["parent"]["entry"] == b["entry"]
    with Run(root, dest, "cpu") as run:
        assert run.archive.donor_parent(*donor_key) == donor
        assert donor["reference"] == reference(*donor_key, solution["assignment"])
        assert donor["origin"]["earlier"] == inherited["earlier"]
        run.submit(b, IDENTITY, source="independent")
        run.submit(b, "(program (return (add $index (int 0))))", source="independent")
        drain_run(run)
        report = run.progress()
        counts = report["current_discovery"]
        assert counts["by_strategy"] == {"model": 2}
        assert counts["indirect"] == {"expression_mutation": 1, "independent": 1}
        assert counts["earlier"]["independent"] == 2
        assert counts["repeat"] >= 1
        assert report["strategy_metrics"]["by_strategy"]["model"]["hits_20"] >= 2
    assert saved_status(dest, b["entry"])["first_solution"]["origin"] == inherited
    receipts = replay(root, dest, b["entry"])
    assert all(row["outcome"] == "pass" for row in receipts if row["recorded"]["eligible"])
    assert any(row["recorded"]["eligible"] for row in receipts)


def test_first_event_survives_restart_and_requalification(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(30)]})
    state = tmp_path / "state"
    for visit in range(2):
        with Run(root, state, "cpu", seed=3) as run:
            run.submit(next_page(run)[0], IDENTITY, source="model")
            drain_run(run, learn=False)
            current = run.progress()["current_discovery"]
            assert current["first_current"] == 1
            assert current["by_band"] == {"20-99": 1}
            assert current["by_route"] == {"original": 1}
            assert current["by_strategy"] == {"model": 1}
            assert current["repeat"] == visit
    assert saved_status(state)["current_discovery"] == current


def test_current_routes_one_first_and_indirect_credit(catalog, tmp_path):
    from contextlib import closing

    from fixtures.publication import SHORT, LONG, evaluated
    from oeis_learn import attribution, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        counters = attribution.CurrentDiscovery(db)
        group, checks = evaluate(1, origin=SHORT)
        tags = group.proposals[0]["origin"]
        tags.update(parents=["expression_mutation", "independent"], retry=True)
        batch = publication.prepare(group, checks)
        first = publisher.publish(batch)
        assert publisher.publish(batch) == first
        publisher.publish(publication.prepare(*evaluate(2, assignment=["40", "3"])))
        a = counters.report()
        assert a["first_current"] == 2
        assert a["by_route"] == {"original": 1, "cross_target": 1}
        assert a["by_strategy"] == {"model": 2}
        assert a["indirect"] == {"expression_mutation": 2, "independent": 2}
        assert a["retried"] == 2
        assert a["alternative"] + a["improvement"] == 2
        assert counters.report() == a
        publisher.publish(withdraw=[first[LONG]])
        assert counters.report()["first_current"] == 2
        assert attribution.CurrentDiscovery(db).report() == counters.report()


def test_trial_policy_survives_partial_release_and_disallows_a_silent_arm_change(catalog, tmp_path):
    from contextlib import closing
    from unittest.mock import patch
    import pytest

    root = catalog({f"A{i:06}": [(n, n + (i == 2)) for n in range(32)] for i in range(1, 18)})
    state = tmp_path / "trial"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1, seed=511)
    with closing(Run(root, state, "cpu", allocation_study="maturity", **options)) as run:
        for _ in range(512):
            run.allocation.model(True)
        first, second, *_ = next_page(run)
        run.submit(second, IDENTITY, source="independent")
        run.submit(first, IDENTITY, source="model")
        drain_run(run, learn=False)
        counts = run.progress()["current_discovery"]
        assert counts["first_current"] == 16 and sum(counts["by_route"].values()) == 16
        assert counts["by_route"]["cross_target"] >= 15
        run.decode_pages()
        with patch.object(run, "propose") as submit:
            run.release_page()
            assert run.decoded_pages
            run.save()
            submit.reset_mock()
            run.release_page()
            expected = submit.call_args_list, run.allocation.snapshot(), run.rng.getstate()
    with closing(Run(root, state, "cpu", **options)) as resumed:
        with patch.object(resumed, "propose") as submit:
            resumed.release_page()
            assert (submit.call_args_list, resumed.allocation.snapshot(), resumed.rng.getstate()) == expected
        assert resumed.progress()["current_discovery"] == counts
    with pytest.raises(ValueError, match="allocation"):
        Run(root, state, "cpu", allocation_study="double", **options)
