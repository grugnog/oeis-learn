import json
import sqlite3
import time
from contextlib import closing

import pytest

from oeis_learn import _native, attribution, matching, publication, qualification
from oeis_learn.tested import TestedStore as Store, encode


@pytest.mark.parametrize("history", [10000, 100000])
def test_fixed_probe_stream(tmp_path, history, capsys, catalog):
    path = tmp_path / "cache.sqlite"
    with closing(Store(path)) as cache:
        cache.db.execute("BEGIN")
        for i in range(history):
            cache.put("history", i, i)
        cache.db.commit()
    key = "(program (return (add $index (param.get p0))))"
    stream = [[["0", "2"], ["1", "3"]], [["0", "2"], ["1", "4"]]]
    _native.clear_tested()
    with closing(Store(path)) as cache:
        for i, terms in enumerate(stream):
            assert cache.get("fit", terms) is None
            (outcome,) = json.loads(_native.fit_batch([(key, terms)], False))
            cache.put("fit", terms, outcome)
            assert (outcome["outcome"] == "fitted") == (i == 0)
        for _ in range(4):
            json.loads(_native.fit_batch([(key, t) for t in stream], False))
    fit = json.loads(_native.tested_stats())["fit"]
    assert (fit["completed_calls"], fit["avoided_calls"]) == (2, 8)
    rows = [(i, i) for i in range(30)]
    root = catalog({"A000001": rows, "A000002": rows[:-1] + [(29, 0)]})
    directory = tmp_path / "projection"
    snapshot = matching.project_catalog(root, directory)
    receipt = matching.build_ranges(directory, snapshot)
    with matching.open_ranges(directory, receipt) as mapping:
        index = _native.CatalogIndex(mapping, receipt["digest"])
    calls, rates = [], {}
    with closing(sqlite3.connect(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)

        def verify(cache, cursor):
            batch = matching.FittedBatch(index, snapshot, rules=[])
            batch.register(run="probes", cursor=cursor, entry="A000001", origin=attribution.origin("model"),
                           model_version=0, solver="fast", policy="fixed", rng_ref="seed",
                           structure="(program (return $index))", assignment=[])
            group, = batch.start()
            assert group.advance(100)["complete"]
            verifier = qualification.OriginalVerifier(root, snapshot, cache)
            result = verifier.start(group).advance(100)
            assert not result["pending"]
            calls.append(result["new_calls"])
            assert set(result["reused"]) == (set() if cursor == 1 else {"A000001", "A000002"})
            publisher.publish(publication.prepare(group, result["checks"]))

        with closing(Store(path)) as cache:
            verify(cache, 1)
            keys = [json.loads(k)[2] for k in cache.hot if json.loads(k)[1] == "recipient"]
        assert len(keys) == 2 and calls == [15]
        keys.append(["absent"])
        for cursor, (label, hot_entries) in enumerate((("reopened", 0), ("warm", 256)), 2):
            with closing(Store(path, entries=hot_entries)) as cache:
                if hot_entries:
                    for k in keys:
                        cache.get("recipient", k)
                start = time.monotonic()
                for _ in range(200):
                    for i, k in enumerate(keys):
                        assert (cache.get("recipient", k) is None) == (i == 2)
                rates[label] = 600 / (time.monotonic() - start)
                verify(cache, cursor)
        assert calls == [15, 0, 0]
        training = publisher.training()
        assert training.entry_ids == ["A000001"]
        duplicate_examples = len(training.examples["A000001"]) - 1
        assert duplicate_examples == 0
    with closing(Store(path, entries=0)) as cache:
        observed = []
        cache.db.create_function("observe_row", 2, lambda fp, key: observed.append(fp) or key)
        cache.db.execute("""CREATE TEMP VIEW completed AS SELECT fingerprint,
            observe_row(fingerprint,identity) AS identity,value FROM main.completed""")
        unrelated = 0
        for k in keys:
            observed.clear()
            cache.get("recipient", k)
            expected = cache.fingerprint(encode(["tested/v2", "recipient", k]))
            unrelated += sum(fp != expected for fp in observed)
        assert cache.stats["recipient.rows_examined"] == 2 and unrelated == 0
    with capsys.disabled():
        print(f"history={history} reopened/s={rates['reopened']:.0f} warm/s={rates['warm']:.0f} "
              f"fit_calls={fit['completed_calls']} fits_avoided={fit['avoided_calls']} "
              f"qualification_executions={sum(calls)} "
              f"repeat_executions={sum(calls[1:])} duplicate_examples={duplicate_examples} unrelated_rows={unrelated}")
