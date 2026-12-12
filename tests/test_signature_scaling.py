import json
import time
from contextlib import closing

import pytest

from oeis_learn import _native
from oeis_learn.tested import TestedStore as Store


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
    for _ in range(3):
        _native.visible_batch([("(program (return (add $index (int 1))))", terms) for terms in stream])
    visible = json.loads(_native.tested_stats())["visible"]
    assert (visible["completed_calls"], visible["avoided_calls"]) == (4, 8)
    root = catalog({"A000001": [(i, i) for i in range(30)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    from oeis_learn.rewrite import review
    from oeis_learn.run import Run
    from oeis_learn.tested import encode
    calls = []
    probes = []

    class Reader:
        def __getattr__(self, name):
            return getattr(reader, name)

        def qualify(self, *args, **kwargs):
            result = reader.qualify(*args, **kwargs)
            calls.append(json.loads(result)["executed"])
            return result

        def probe_extension(self, *args):
            probes.append(args[0])
            return reader.probe_extension(*args)

    structures = ["(program (return $index))", "(program (return (int 0)))"]
    wrapped = Reader()
    def audit(cache, structure):
        return review(wrapped, prompt, structure, [], json.loads(_native.frozen_package(structure, [])),
                      _native.guest_bytes(), cache=cache)

    rates = {}
    with Run(root, tmp_path / "state", "cpu", check_workers=1, solver_workers=1) as run:
        with closing(Store(path)) as cache:
            for s in structures:
                run.verified(audit(cache, s))
            keys = [json.loads(k)[2] for k in cache.hot if json.loads(k)[1] == "qualification"]
        assert len(keys) == 2 and calls == [30, 2]
        keys.append(["absent"])
        for label, hot_entries in (("reopened", 0), ("warm", 256)):
            with closing(Store(path, entries=hot_entries)) as cache:
                if hot_entries:
                    for k in keys:
                        cache.get("qualification", k)
                start = time.monotonic()
                for _ in range(200):
                    for i, k in enumerate(keys):
                        assert (cache.get("qualification", k) is None) == (i == 2)
                rates[label] = 600 / (time.monotonic() - start)
                for s in structures:
                    run.verified(audit(cache, s))
        assert calls == [30, 2] and probes == ["A000001"]
        duplicate_examples = len(run.archive.training_rows["A000001"]) - 1
        assert duplicate_examples == 0
    with closing(Store(path, entries=0)) as cache:
        observed = []
        cache.db.create_function("observe_row", 2, lambda fp, key: observed.append(fp) or key)
        cache.db.execute("""CREATE TEMP VIEW completed AS SELECT fingerprint,
            observe_row(fingerprint,identity) AS identity,value FROM main.completed""")
        unrelated = 0
        for k in keys:
            observed.clear()
            cache.get("qualification", k)
            expected = cache.fingerprint(encode(["tested/v1", "qualification", k]))
            unrelated += sum(fp != expected for fp in observed)
        assert cache.stats["qualification.rows_examined"] == 2 and unrelated == 0
    with capsys.disabled():
        print(f"history={history} reopened/s={rates['reopened']:.0f} warm/s={rates['warm']:.0f} "
              f"fit_calls={fit['completed_calls']} fits_avoided={fit['avoided_calls']} "
              f"visible_calls={visible['completed_calls']} visible_calls_avoided={visible['avoided_calls']} "
              f"qualification_executions={sum(calls)} "
              f"repeat_executions={sum(calls[2:])} duplicate_examples={duplicate_examples} unrelated_rows={unrelated}")
