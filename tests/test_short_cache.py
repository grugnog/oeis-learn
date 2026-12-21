"""Bounded SQLite comparisons use only fresh disposable databases."""

import json
import sqlite3
from contextlib import closing

import pytest

from assessment.short import cache
from oeis_learn import _native
from oeis_learn.tested import TestedStore as Store


def test_writer_commits_every_request_before_any_reply(tmp_path):
    path = tmp_path / "test.sqlite"
    with (
        closing(sqlite3.connect(path, isolation_level=None)) as db,
        closing(sqlite3.connect(path)) as reader,
    ):
        db.execute("CREATE TABLE records(k INTEGER PRIMARY KEY)")
        replies = []

        class Peer:
            def send(self, reply):
                assert reader.execute("SELECT k FROM records ORDER BY k").fetchall() == [(1,), (2,)]
                replies.append(reply)

        def batch(*keys):
            return [(Peer(), ("INSERT INTO records VALUES(?)", (k,))) for k in keys]

        with pytest.raises(sqlite3.IntegrityError):
            cache._commit(db, batch(1, 1))
        assert replies == [] and not db.in_transaction
        cache._commit(db, batch(1, 2))
        assert replies == [True, True]


def test_no_local_hit_without_commit_acknowledgement(tmp_path):
    class Peer:
        def send(self, request):
            assert request[0].startswith("INSERT")

        def recv(self):
            return False

    with closing(Store(tmp_path / "test.sqlite")) as store:
        store.db = cache._DirectReader(store.db, Peer())
        with pytest.raises(ValueError, match="unacknowledged"):
            store.put("qualification", ["a"], {"count": 1})
        assert store.get("qualification", ["a"]) is None and not store.hot


def test_reopen_rejects_different_valid_evidence(tmp_path):
    path = tmp_path / "test.sqlite"
    with closing(Store(path)) as db:
        db.put("qualification", ["a"], {"count": 1})
    with pytest.raises(ValueError, match="evidence"):
        cache._verify(path, [("qualification", ["a"], {"count": 2})])


def test_cache_screen_rejects_unsafe_location(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="scratch"):
        cache.run({}, tmp_path, 1, catalog=None)
    with pytest.raises(ValueError, match="dimensions"):
        cache.run({}, tmp_path, 0, catalog=None)
    assert not list(tmp_path.iterdir())


def test_short_screen_uses_local_hits_and_real_records(tmp_path, catalog, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = catalog({f"A{i:06}": [(n, n) for n in range(-5, 28)] for i in range(1, 7)})
    reader = _native.CatalogReader(str(root))
    structure = "(program (return (add $index (int 0))))"
    jobs = []
    for i in range(1, 7):
        job = {
            "prompt": json.loads(reader.prompt(f"A{i:06}")),
            "fit": {"structure": structure, "assignment": []},
            "executable": json.loads(_native.frozen_package(structure, [])),
            "cursor": i,
        }
        jobs.append(("admit" if i % 2 else "cross_admit", job))
    state = tmp_path / "stopped"
    state.mkdir()
    cases = {"revision": reader.revision, "jobs": jobs + jobs}
    result = cache.run(cases, state, 2, catalog=root, repeats=2)
    assert not list(state.iterdir())
    assert {p.name for p in tmp_path.iterdir()} == {"stopped", "catalog"}
    assert "A000001" not in json.dumps(result)
    n = result["records"]
    assert n >= 6 and result["stages"]["qualification"] == 6
    order = [(arm["dedicated"], arm["entries"]) for arm in result["arms"]]
    assert len(set(order)) == 6 and order[:6] == list(reversed(order[6:]))
    for row in result["arms"]:
        mixed, warm = row["mixed"], row["warm"]
        assert mixed["write"][0] == n and 0 < mixed["transactions"] <= n
        assert mixed["read"][0] == 3 * n
        assert warm["read"][0] == 3 * 2 * n and warm["write"][0] == 0
        if row["entries"]:
            assert warm["hot_hits"] >= 2 * n and warm["hot_bytes"] > 0
        else:
            assert warm["hot_hits"] == warm["hot_bytes"] == 0
        assert warm["hot_hits"] + warm["durable_hits"] == warm["read"][0]
