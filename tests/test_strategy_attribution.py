import json

from fixtures.learner import sample_tokens
from fixtures.parents import parent_choices, position_parents
from oeis_learn import _native
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status

IDENTITY = "(program (return $index))"
ZERO = "(program (return (int 0)))"
ONE = "(program (return (int 1)))"


def test_history_at_decode_parent_handoff_and_duplicate_coverage(catalog, tmp_path, monkeypatch):
    terms = [(i, i) for i in range(100)]
    root = catalog({"A000001": terms, "A000002": terms})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", seed=3) as run:
        a, b = run.page()
        run.submit(a, ZERO, source="independent")
        run.submit(b, ZERO, source="independent")
        run.drain(learn=False)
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
        run.drain(learn=False)
        assert run.tags.milestones[a["entry"]]["expression_mutation"]["milestone"] == "new_position"
        assert set(run.decoded_history[a["entry"]]) == {"independent"}
        run.submit(a, ONE, source="model")
        run.drain(learn=False)
        assert "model" not in run.tags.milestones[a["entry"]]
        # A producer that consumes a selected prefix has an actual parent.
        parent = position_parents(run.parents[b["entry"]])[1]
        produced = parent["structure"].split("(int 1)")[0] + "$index))"
        run.submit(b, produced, source="model", tags=run.child_origin("model", b["entry"], parent))
        run.drain(learn=False)
        run.batch()
        run.drain(learn=False)
        donor_key = b["entry"], next(iter(run.archive.examples[b["entry"]]))
        donor = run.archive.donor_parent(*donor_key)
    first = saved_status(dest, a["entry"])["first_solution"]
    assert first["operation"] == "model" and first["parents"] == [] and first["parent"] is None
    assert set(first["earlier"]) == {"independent"}
    inherited = saved_status(dest, b["entry"])["first_solution"]
    assert inherited["parents"] == ["expression_mutation", "independent"]
    assert set(inherited["earlier"]) == set(inherited["parents"])
    assert inherited["parent"]["entry"] == b["entry"]
    with Run(root, dest, "cpu") as run:
        assert run.archive.donor_parent(*donor_key) == donor
        assert donor["reference"] == inherited["reference"]
        assert donor["origin"]["earlier"] == inherited["earlier"]
        run.submit(b, IDENTITY, source="independent")
        run.submit(b, "(program (return (add $index (int 0))))", source="independent")
        run.drain()
        counts = run.progress()["strategy_metrics"]["by_strategy"]
        assert counts["model"]["first_full"] == 2
        assert counts["expression_mutation"]["parent_full"] == 1
        assert counts["independent"]["contributed_full"] == 1
        assert counts["independent"]["earlier_full"] == 2
        assert counts["independent"]["full_coverage"] >= 1
        assert counts["model"]["hits_20"] >= 2
    assert saved_status(dest, b["entry"])["first_solution"] == inherited
    receipts = replay(root, dest, b["entry"])
    assert all(row["outcome"] == "pass" for row in receipts if row.get("eligible"))
    assert any(row.get("eligible") for row in receipts)


def test_first_event_survives_restart_and_requalification(catalog, tmp_path):
    from oeis_learn.attribution import DiscoveryEvents, origin

    events = DiscoveryEvents()
    tags = dict(origin("model"), route="cross_target")
    events.record("A000001", "20-99", tags, "model")
    events.record("A000001", "100-999", tags, "model")
    events.record("A000001", "100-999", tags, "model", retry=True)
    counts = events.summary()
    assert counts["first_ids"] == 1
    assert counts["first_by_band"] == {"20-99": 1}
    assert counts["first_by_route"] == {"cross_target": 1}
    assert counts["first_by_source"] == {"model": 1}
    assert counts["promotions"] == counts["retries"] == 1

    root = catalog({"A000001": [(i, i) for i in range(30)]})
    state = tmp_path / "state"
    for visit in range(2):
        with Run(root, state, "cpu", seed=3) as run:
            run.submit(run.page()[0], IDENTITY, source="model")
            run.drain(learn=False)
            current = run.progress()["discovery_events"]
            assert current["first_ids"] == 1
            assert current["repeats"] == visit
    assert saved_status(state)["discovery_events"] == current


def test_current_routes_one_first_and_indirect_credit(catalog, tmp_path):
    import sqlite3
    from contextlib import closing

    from fixtures.publication import SHORT, LONG, evaluated
    from oeis_learn import attribution, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(sqlite3.connect(":memory:")) as db:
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
