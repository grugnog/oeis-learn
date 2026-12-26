"""Cache lookup cost in rows and avoided executions, independent of machine speed."""

import json
from contextlib import closing

import pytest

from fixtures.admission import fitted, indexed, proposal
from oeis_learn import _native, publication, qualification
from oeis_learn.tested import TestedStore as Store, encode
from oeis_learn.workers import fit_inputs


def test_completed_fits_reuse_only_the_same_visible_request():
    source = "(program (return (add $index (param.get p0))))"
    jobs = [dict(structure=source, prompt={"terms": [["0", "2"], ["1", n]]}, subset=[0, 1])
            for n in ["3", "4"]]
    _native.clear_tested()
    requests = fit_inputs(jobs)
    results = json.loads(_native.fit_batch(requests, False))
    assert [r["outcome"] for r in results] == ["fitted", "inconsistent"]
    assert results[0]["assignment"] == ["2"]
    for _ in range(4):
        assert json.loads(_native.fit_batch(requests, False)) == results
    fit = json.loads(_native.tested_stats())["fit"]
    assert (fit["completed_calls"], fit["avoided_calls"]) == (2, 8)

    # Identical selected pairs from different prompts must miss independently.
    subset = fit_inputs([dict(job, subset=[0]) for job in jobs])
    assert subset[0][1] == subset[1][1]
    partial = json.loads(_native.fit_batch(subset, False))
    assert [r["assignment"] for r in partial] == [["2"], ["2"]]
    fit = json.loads(_native.tested_stats())["fit"]
    assert (fit["completed_calls"], fit["avoided_calls"]) == (4, 8)


@pytest.mark.parametrize("history", [10000, 100000])
def test_recipient_lookups_read_only_the_requested_rows(tmp_path, history, catalog):
    path = tmp_path / "cache.sqlite"
    with closing(Store(path)) as cache:
        cache.db.execute("BEGIN")
        for i in range(history):
            cache.put("history", i, i)
        cache.db.commit()
    rows = [(i, i) for i in range(30)]
    root = catalog({"A000001": rows, "A000002": rows[:-1] + [(29, 0)]})
    index, snapshot = indexed(root, tmp_path / "projection")
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)

        def verify(cache, cursor):
            group = fitted(index, snapshot, proposal(cursor), rules=[])
            assert group.advance(100)["complete"]
            verifier = qualification.OriginalVerifier(root, snapshot, cache)
            result = verifier.start(group).advance(100)
            assert not result["pending"]
            assert result["new_calls"] == (15 if cursor == 1 else 0)
            assert set(result["reused"]) == (set() if cursor == 1 else {"A000001", "A000002"})
            publisher.publish(publication.prepare(group, result["checks"]))

        with closing(Store(path)) as cache:
            verify(cache, 1)
            keys = [json.loads(k)[2] for k in cache.hot if json.loads(k)[1] == "recipient"]
        assert len(keys) == 2
        with closing(Store(path)) as cache:
            verify(cache, 2)  # Reopened from disk.
            assert cache.stats["recipient.durable_hits"] == 2
            assert cache.stats["recipient.hot_hits"] == 0
            verify(cache, 3)  # Both identities remain resident.
            assert cache.stats["recipient.hot_hits"] == 2
            assert cache.stats["recipient.rows_examined"] == 2
            assert cache.get("recipient", ["absent"]) is None
        training = publisher.training()
        assert training.entry_ids == ["A000001"]
        assert len(training.examples["A000001"]) == 1

    with closing(Store(path, entries=0)) as cache:
        observed = []
        cache.db.create_function("observe_row", 2, lambda fp, key: observed.append(fp) or key)
        cache.db.execute("""CREATE TEMP VIEW completed AS SELECT fingerprint,
            observe_row(fingerprint,identity) AS identity,value FROM main.completed""")
        for key in keys:
            observed.clear()
            assert cache.get("recipient", key) is not None
            assert observed == [cache.fingerprint(encode(["tested/v2", "recipient", key]))]
        observed.clear()
        assert cache.get("recipient", ["absent"]) is None
        assert not observed and cache.stats["recipient.rows_examined"] == 2
