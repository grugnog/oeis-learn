"""Golden controls independent of migration readers and publication decisions."""

import copy
import json
from collections import Counter

import pytest

from fixtures.evaluation import evaluate
from fixtures.storage import expected, occurrences
from fixtures.storage_oracle import capture, compare, digest
from oeis_learn import migration


def test_reporting_approval_is_scoped_to_the_authenticated_period_and_nothing_else():
    from contextlib import closing
    from types import SimpleNamespace
    from fixtures.storage_oracle import compare_reporting
    from oeis_learn import _native
    from oeis_learn.novelty import Novelty

    exact = Novelty()
    bounded = Novelty.experimental_estimate(exact.period)
    draws = ["(program (return $index))", "invalid", "(program (return (add $index (int 0))))"]
    prompt = {"entry": "A000001", "terms": [["1", "1"]]}
    with closing(_native.Store(":memory:")) as db:
        db.executescript("""
            CREATE TABLE templates(period, digest, PRIMARY KEY(period, digest));
            CREATE TABLE proposal_templates(period, digest, generation, PRIMARY KEY(period, digest));
        """)
        exact.attach(SimpleNamespace(generation=0, db=db))
        for draw in draws:
            for observer in (exact, bounded):
                observer.record(prompt, 32, draw, (5., 1000, False), allocation=SimpleNamespace(identity="v1"))
        keys = [k for k, in db.execute("SELECT digest FROM templates")]

    def projection(observer):
        saved = observer.snapshot()
        return dict(scope=dict(generation=2), observer=saved,
                    continuation=dict(random_proposals=digest(saved), learner="weights", rng="after",
                                      pending_search="pending", allocation="v1"),
                    summary=dict(random_proposals=observer.report(), steps=5), draws=list(draws),
                    fit_inputs=[prompt], retry=dict(key="attempt", result=b"failure"),
                    credit=[("origin", 2)], evidence=["result"], applied=[5])

    approval = dict(period=exact.period, generation=2, method="hll-v1",
                    commitment=exact.snapshot()["template_digest"])
    base, trial = projection(exact), projection(bounded)
    compare_reporting(base, trial, keys, **approval)
    with pytest.raises(AssertionError):
        compare(base, trial)  # No implicit exception for any difference.
    with pytest.raises(AssertionError):
        compare_reporting(base, trial, [keys[0], "b"*64], **approval)
    for field, value in (("period", "elsewhere"), ("generation", 1), ("method", "future"),
                         ("commitment", "unapproved")):
        with pytest.raises(AssertionError):
            compare_reporting(base, trial, keys, **dict(approval, **{field: value}))

    for path in (("observer", "history", 0), ("observer", "template_variety"),
                 ("observer", "counts", "raw_draws"), ("summary", "random_proposals", "exact_repeats"),
                 ("summary", "random_proposals", "estimated_canonical_submissions"), ("summary", "steps"),
                 ("continuation", "rng"), ("continuation", "learner"), ("continuation", "pending_search"),
                 ("continuation", "allocation"), ("continuation", "random_proposals"),
                 ("draws", 0), ("fit_inputs", 0), ("retry", "result"), ("credit", 0),
                 ("evidence", 0), ("applied", 0)):
        other = copy.deepcopy(trial)
        obj = other
        for part in path[:-1]:
            obj = obj[part]
        obj[path[-1]] = "mutated"
        if path[0] == "observer":
            other["continuation"]["random_proposals"] = digest(other["observer"])
        with pytest.raises(AssertionError):
            compare_reporting(base, other, keys, **approval)


@pytest.mark.parametrize("case", ["repeat", "unique", "skewed", "legacy", "mixed"])
def test_generator(case):
    counts = Counter()
    bindings = set()
    for i, item in enumerate(occurrences(case), 1):
        assert item.cursor == i
        counts[item.outcome] += 1
        bindings.add(item.binding)
    assert expected(case) == dict(attempts=i, fitted=i-counts["failed"],
                                  **{k: counts[k] for k in ("eligible", "miss", "failed", "pending")})
    assert len(bindings) == dict(repeat=1, unique=i, mixed=8 + 6 * i // 16 + 1,
                                 legacy=64, skewed=len(bindings))[case]
    if case == "skewed":
        assert item.length == 10001 and 1 < len(bindings) < i // 10


def test_golden(stopped_publication, tmp_path):
    source = stopped_publication
    with migration._read(source.state) as saved:
        before = capture(saved)
        control = list(migration._legacy_events(saved))
        assert [row[0] for row in control] == [event["key"] for event in before["events"]]
        for event, (_, data, guest, _) in zip(before["events"], control, strict=True):
            assert event["binding"] == data["binding"]
            assert event["guest"] == guest
            assert digest(event["payload"]["qualification"]) == digest(data["qualification"])
            assert event["history"] == data["history"]
    assert len(before["events"]) == 5
    failed = before["events"][2]
    assert failed["payload"]["qualification"]["first_failure"]["actual"] == "0"
    for change in ("missing", "failure", "credit", "order", "empty", "guest"):
        other = copy.deepcopy(before)
        events = other["events"]
        match change:
            case "missing":
                events.pop()
            case "failure":
                events[2]["payload"]["qualification"]["first_failure"]["actual"] = "2"
            case "credit":
                other["credit"].append(other["credit"][0])
            case "order":
                events.reverse()
            case "empty":
                events[0]["payload"]["attempt"] = None
            case "guest":
                events[0]["guest"] += b"x"
        with pytest.raises(AssertionError, match="events|credit"):
            compare(before, other)

    independent = evaluate(source.catalog, before["events"][1]["binding"]["executable"])
    assert independent["checks"]["A000001"]["matched"] == 32
    dest = tmp_path / "installed"
    report = migration.migrate(source.state, source.catalog, dest, workers=1)
    migration.migrate(source.state, source.catalog, dest, report["digest"], workers=1)
    with migration._read(dest) as current:
        golden = capture(current)
        assert [e[:4] for e in golden["events"]] == [e["key"] for e in before["events"]]
        assert golden["roots"] == current.publisher.verify()
        compare(golden, capture(current))
        assert golden["continuation"]["learner"] == before["continuation"]["learner"]
        assert json.dumps(golden["roots"])


def test_reversed_arrivals_preserve_verdicts_and_replay_their_own_roots(catalog, tmp_path):
    from contextlib import closing
    from fixtures.publication import evaluated
    from fixtures.storage_replay import Trace
    from oeis_learn import _native, publication

    snapshot, prepare = evaluated(catalog, tmp_path)
    batches = [publication.prepare(*prepare()), publication.prepare(*prepare(2, assignment=["40", "1"]))]
    results = []
    for sequence in (batches, batches[::-1]):
        with closing(_native.Store("")) as db:
            publisher = publication.Publisher(db, snapshot)
            replay = Trace()
            replay.snapshot = publisher.snapshot
            for batch in sequence:
                publisher.publish(batch)
                replay.actions.append(("publish", batch, ()))
            assert replay.replay() == publisher.verify()
            results.append(list(db.execute("SELECT entry,evaluation,digest FROM recipient_verdicts ORDER BY 1,2")))
            replay.actions.pop()
            assert replay.replay() != publisher.verify()
    assert results[0] == results[1] and results[0]
