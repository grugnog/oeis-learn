from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

from oeis_learn.tested import TestedStore as Store


def test_collision_concurrency_eviction_and_restart(tmp_path):
    path = tmp_path / "tested.sqlite"

    def open_store():
        return Store(path, fingerprint=lambda key: b"x" * 16, entries=1, budget=256)

    simultaneous = Barrier(4)

    def insert(i):
        simultaneous.wait(timeout=10)
        with closing(open_store()) as cache:
            return cache.put("fit", ["same"], {"winner": 7})

    with ThreadPoolExecutor(max_workers=4) as pool:
        winners = list(pool.map(insert, range(8)))
    assert winners == [{"winner": 7}] * 8
    with closing(open_store()) as cache:
        cache.put("fit", ["other"], False)
        assert cache.get("fit", ["other"]) is False
        assert cache.get("fit", ["same"]) == winners[0]
        cache.put("fit", ["same"], {"winner": 9})
        assert cache.get("fit", ["same"]) is None
        assert cache.get("fit", ["other"]) is False
        cache.put("fit", ["large"], "a" * 512)
        assert cache.get("fit", ["large"]) is None
        assert any(
            "SEARCH" in row[3]
            for row in cache.db.execute(
                "EXPLAIN QUERY PLAN SELECT identity,value FROM completed WHERE fingerprint=?", (b"x" * 16,)
            )
        )


def test_fit_key_covers_full_visible_context_and_chosen_positions():
    from oeis_learn import _native
    from oeis_learn.workers import native_stage
    import json
    source = "(program (return (param.get p0)))"
    _native.clear_tested()
    for n in ("8", "8", "9"):
        job = dict(structure=source, prompt={"terms": [["-1", "7"], ["1", n]]}, subset=[0])
        assert native_stage(None, "fast", [job])[0]["assignment"] == ["7"]
    stats = json.loads(_native.tested_stats())["fit"]
    assert stats["misses"] == 2 and stats["hits"] == 1


def test_late_rejection_never_deletes_concurrent_repair(tmp_path):
    opts = dict(fingerprint=lambda _: b"same", entries=1)
    path = tmp_path/"store"
    with closing(Store(path, **opts)) as a, closing(Store(path, **opts)) as b:
        stale = a.put("recipient", "one", {"matched":-1})
        b.reject("recipient", "one", stale)
        b.put("recipient", "one", {"matched":4})
        a.reject("recipient", "one", stale)
        assert a.get("recipient", "one") == {"matched":4}


def test_full_comparison_separates_every_dependency(catalog, tmp_path):
    import copy
    import json

    from fixtures.admission import fitted, indexed, proposal
    from oeis_learn import _native, rewrite

    root = catalog({"A000001": [(n, n) for n in range(40)]})
    index, snapshot = indexed(root, tmp_path / "visible")
    group = fitted(index, snapshot, proposal(structure="(program (return (add $index (int 0))))"))
    delta = group.advance(20)
    path = tmp_path / "cache.sqlite"
    reader = _native.CatalogReader(str(root))
    with closing(Store(path, fingerprint=lambda _: b"collision")) as store:
        answer = rewrite.advance_comparison(reader, group, delta, None, 100, cache=store)
        assert answer["complete"] and answer["accepted"]
        raw, = store.hot
        _, stage, key = json.loads(raw)
        assert stage == rewrite.FULL_COMPARISON
    with closing(Store(path, fingerprint=lambda _: b"collision")) as store:
        assert store.get(stage, key) is not None
        for route, replacement in [
            ((0,), "other-pair"), ((1, "source_id"), "b"), ((1, "count"), 41),
            ((2,), "other-snapshot"), ((3,), "other-policy"), ((4,), "other-version"),
            ((5,), key[5][::-1]), ((6,), "another-guest"), ((9,), key[9][::-1]),
            ((7, "assignment"), ["5"]), ((8, "assignment"), ["7"]),
            ((7, "structure"), "z"), ((8, "structure"), "x"),
            ((7, "executable", "rules", "fuel"), 100),
        ]:
            other = copy.deepcopy(key)
            item = other
            for step in route[:-1]:
                item = item[step]
            item[route[-1]] = replacement
            assert store.get(stage, other) is None


def test_structural_cache_orders_fits_interruption_and_policy(catalog, tmp_path):
    from fixtures.admission import fitted, indexed, proposal
    from oeis_learn import _native, rewrite

    root = catalog({"A000001": [(i, i) for i in range(25)]})
    index, snapshot = indexed(root, tmp_path / "visible")
    reader = _native.CatalogReader(str(root))
    source = "(program (return (add (param.get p0) (sub $index (param.get p0)))))"
    path = tmp_path / "combined"
    # Replay the guarded v5 inventory before and after one revocation.
    structural_rules = [name for name in _native.DISCOVERY_REWRITE_RULES
                        if name not in ("control-literal", "strict-cost")
                        and rewrite.rule_version([name]) != "typed-rewrite/v6"]
    reduced = [name for name in structural_rules if name != "copy-leaf"]
    requests = [(value, rules) for value in ["-4", "2147483648"] for rules in [structural_rules, reduced]]

    def start(value, rules):
        group = fitted(index, snapshot, proposal(1, source, [value]), rules=rules)
        assert group.binding["structure"] == "(program (return $index))"
        return group, group.advance(20)

    with closing(Store(path)) as store:
        group, delta = start(*requests[0])
        partial = rewrite.advance_comparison(reader, group, delta, None, 12, cache=store)
        assert not partial["complete"] and not partial["accepted"] and not store.hot
    prior = {}
    for mode, batch in [("fresh", requests), ("reused", reversed(requests))]:
        with closing(Store(path)) as store:
            for value, rules in batch:
                group, delta = start(value, rules)
                answer = rewrite.advance_comparison(reader, group, delta, None, 25, cache=store)
                assert answer["accepted"] and answer["positions"] == (25 if mode == "fresh" else 0)
                attempt, = answer["comparisons"]
                assert attempt["status"] == mode and attempt["evidence"]["published"] == 25
                key = value, tuple(rules)
                assert attempt["evidence"] == prior.setdefault(key, attempt["evidence"])
    with closing(Store(path)) as store:
        group, delta = start(*requests[0])
        answer = rewrite.advance_comparison(reader, group, delta, partial["checkpoint"], 13, cache=store)
        assert answer["accepted"] and answer["positions"] == 13 and not answer["reused"]
        assert answer["comparisons"][0]["evidence"] == prior[requests[0][0], tuple(requests[0][1])]


def test_profile_store_costs(tmp_path, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    with closing(Store(tmp_path/"cache", entries=1)) as cache:
        for key in (1, 2):
            cache.put("fit", key, [1])
        assert cache.get("fit", 1) == [1]
        assert cache.get("fit", 1) == [1]
        assert cache.observed["evictions"] >= 1
        for key in ("init_lock_ns", "read_ns", "write_ns", "validation_ns"):
            assert cache.observed[key] > 0


def test_namespace_costs_are_diagnostic_only(tmp_path, monkeypatch):
    for detailed in ("0", "1"):
        monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
        monkeypatch.setenv("OEIS_HANDOFF_METRICS", detailed)
        path = tmp_path / detailed
        with closing(Store(path, entries=0)) as cache:
            for stage in ("recipient", "comparison"):
                cache.put(stage, "private", [1])
                assert cache.get(stage, "private") == [1]
                for field in ("write_bytes", "read_bytes", "validation_cpu_ns", "write_wall_ns"):
                    assert (cache.observed[stage+"."+field] > 0) == (detailed == "1")
            assert "private" not in str(cache.observed)


def test_sql_timing_follows_profile_level(tmp_path, monkeypatch):
    monkeypatch.delenv("OEIS_PHASE_TIMING", raising=False)
    monkeypatch.delenv("OEIS_HANDOFF_METRICS", raising=False)
    path = tmp_path / "store"
    with closing(Store(path)) as cache:
        cache.put("recipient", "a", 1)
        assert cache.observed is None

    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    with closing(Store(path)) as cache:
        assert cache.get("recipient", "a") == 1
        assert "read_ns" in cache.observed
        assert "recipient.read_cpu_ns" not in cache.observed

    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    with closing(Store(path)) as cache:
        cache.put("recipient", "b", 2)
        assert cache.observed["recipient.write_calls"] == 1
        assert cache.observed["recipient.write_bytes"] > 0
        assert "recipient.write_cpu_ns" in cache.observed
        assert cache.observed["write_offcpu_ns"] == max(
            0, cache.observed["write_ns"] - cache.observed["recipient.write_cpu_ns"]
        )
        assert "write_offcpu_ns" in cache.observed

def test_lowering_durable_budget_reclaims_only_cache_and_counts_recomputation(tmp_path, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    path = tmp_path / "disposable.sqlite"
    with closing(Store(path, entries=0)) as writer:
        for n in range(80):
            writer.put("survivors", [n], {"complete": True, "hits": ["A000001"]})
    with closing(Store(path, entries=0, durable_bytes=256)) as reader:
        size, = reader.db.execute("SELECT bytes FROM cache_size").fetchone()
        count, actual = reader.db.execute("""SELECT count(*), coalesce(sum(
              length(fingerprint)+length(identity)+length(value)),0) FROM completed""").fetchone()
        assert actual == size <= 256
        assert reader.observed["durable_evictions"] == 80 - count
        for n in range(80):
            if reader.get("survivors", [n]) is None:
                continue
            assert reader.get("survivors", [n]) == {"complete": True, "hits": ["A000001"]}
        assert reader.stats["survivors.misses"] == 80 - count
