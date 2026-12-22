"""Dedicated SQLite writer safety and load controls. No live cache is opened."""

import itertools
import os
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from multiprocessing import get_context

import pytest

from assessment.short import cache, writer
from oeis_learn.tested import TestedStore as Store
from oeis_learn.tested import encode


class _Peer:
    """Check the transaction at reply time."""

    def __init__(self, owner):
        self.owner = owner
        self.receipts = []

    def send(self, request):
        class Receipt:
            def send(_, result):
                assert not self.owner.db.in_transaction
                self.receipts.append(result)

        cache._commit(self.owner.db, [(Receipt(), request)], strict=False)

    def recv(self):
        return self.receipts.pop()


@pytest.mark.parametrize("dedicated", [False, True])
def test_conflict_collision_corruption_and_late_rejection(tmp_path, dedicated):
    path = tmp_path / "private"

    def collision(_):
        return bytes(16)

    with (
        closing(Store(path, fingerprint=collision, entries=0)) as owner,
        closing(Store(path, fingerprint=collision)) as client,
    ):
        if dedicated:
            client.db = cache._DirectReader(client.db, _Peer(owner))
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                client.db.db.execute("DELETE FROM completed")
        stage = "qualification"
        key = ["revision", -3, 17]
        value = {"checked": ["-3", "17"]}
        other = {"checked": []}
        client.put(stage, key, value)
        assert owner.get(stage, key) == value
        assert client.get(stage, list(reversed(key))) is None
        assert client.get("comparison", key) is None
        client.put("comparison", key, other)
        assert client.put(stage, key, value) == value
        assert client.get(stage, key) == value
        assert client.put(stage, key, other) == other
        assert owner.get(stage, key) is None
        assert client.get(stage, key) is None
        assert client.get("comparison", key) == other
        owner.put(stage, key, value)
        assert client.get(stage, key) == value
        owner.db.execute(
            "UPDATE completed SET value=x'01' WHERE identity=?",
            (encode(["tested/v2", stage, key]),),
        )
        assert client.get(stage, key) is None
        client.put(stage, key, value)
        owner.reject(stage, key, value)
        owner.put(stage, key, other)
        client.reject(stage, key, value)
        assert client.get(stage, key) == other
        client.reject(stage, key, other)
        assert owner.get(stage, key) is None
        assert client.stats[stage + ".conflicts"] == 2
    with closing(Store(path, fingerprint=collision)) as reopened:
        assert reopened.get("comparison", key) == other
        assert reopened.get(stage, key) is None


def _duplicate(pipe, settings, rank, workers):
    path, row = settings
    with closing(Store(path)) as client:
        client.db = cache._DirectReader(client.db, pipe)
        pipe.send(client.put(*row))
        assert pipe.recv() is None


def test_concurrent_exact_duplicate_acknowledgements(tmp_path):
    path = tmp_path / "private"
    row = ("qualification", ["shared"], {"count": 4})
    with (
        closing(Store(path, entries=0)) as owner,
        cache._clients((path, row), 3, target=_duplicate) as peers,
    ):
        assert all(p.poll(10) for p in peers)
        batch = [(peer, peer.recv()) for peer in peers]
        cache._commit(owner.db, batch, strict=False)
        assert all(p.poll(10) and p.recv() == row[2] for p in peers)
        assert owner.db.total_changes == 1
    cache._verify(path, [row])


def _die(path, pipe, before_commit):
    with pipe, closing(Store(path)) as store:

        class LostReply:
            def send(self, result):
                os._exit(22)

        def trace(sql):
            if before_commit and sql == "COMMIT":
                os._exit(21)

        store.db.set_trace_callback(trace)
        cache._commit(store.db, [(LostReply(), pipe.recv())], strict=False)


@pytest.mark.parametrize("before_commit", [True, False])
def test_abrupt_writer_exit_and_replay_on_new_connection(tmp_path, before_commit):
    path = tmp_path / "private"
    first = ("qualification", ["a"], {"count": 10})
    last = ("comparison", ["b"], {"count": 20})
    with closing(Store(path)) as owner, closing(Store(path)) as client:
        client.db = cache._DirectReader(client.db, _Peer(owner))
        client.put(*first)

    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_die, args=(path, child, before_commit))
    with child:
        process.start()
    try:
        with parent, closing(Store(path)) as client:
            client.db = cache._DirectReader(client.db, parent)
            with pytest.raises(EOFError):
                client.put(*last)
            assert not client.hot
        process.join(5)
        assert process.exitcode == (21 if before_commit else 22)
    finally:
        if process.is_alive():
            process.kill()
        process.join()
    cache._verify(path, [first] if before_commit else [first, last])
    with closing(Store(path)) as owner, closing(Store(path)) as client:
        client.db = cache._DirectReader(client.db, _Peer(owner))
        assert client.put(*last) == last[2]
        assert client.get(*first[:2]) == first[2]
    cache._verify(path, [first, last])


def test_failed_batch_leaves_no_ack_or_partial_change(tmp_path):
    with closing(Store(tmp_path / "private")) as store:

        class Peer:
            def send(self, _):
                pytest.fail("acknowledged rolled-back batch")

        query = "INSERT INTO completed VALUES(?,?,?)"
        with pytest.raises(sqlite3.IntegrityError):
            cache._commit(
                store.db,
                [(Peer(), (query, (b"", b"a", value))) for value in (b"ok", None)],
                strict=False,
            )
        assert store.db.execute("SELECT count(*) FROM completed").fetchone() == (0,)


def test_order_ignores_temporary_file_stamp_only_for_scheduling():
    for stage, index in (("qualification", 1), ("extension", 3)):
        key = [None] * index + [{"entry": "A000001"}, "file-stamp"]
        other = [None] * index + [{"entry": "A000001"}, "new-file-stamp"]
        assert writer._order((stage, key, {})) == writer._order((stage, other, {}))
        assert key != other


def test_mixed_arrivals_match_sparse_and_burst_work():
    rows = [(s, [i], {"i": i}) for s in writer.MIX for i in range(100)]
    seed, work = writer._workload(rows)
    assert len({(s, *k) for s, k, _ in seed}) == len(seed)
    assert len(work) == 312
    assert Counter(row[0] for write, row in work if write) == {
        "comparison": 75,
        "qualification": 33,
        "extension": 7,
        "loop_witness": 5,
    }
    assert Counter(row[0] for write, row in work if not write) == {
        "comparison": 52,
        "qualification": 128,
        "extension": 9,
        "loop_witness": 3,
    }
    assert all((row in seed) != write for write, row in work)
    assert writer._workload(rows) == (seed, work)
    sparse, mixed, burst = (writer._arrivals(name, len(work)) for name in writer.LOADS)
    assert sparse[-1] == pytest.approx(3.12e9, rel=0.01)
    assert all(b - a > 9_000_000 for a, b in itertools.pairwise(sparse))
    assert mixed == sorted(mixed) and mixed != sparse
    assert 3e9 < mixed[-1] < 3.2e9
    assert burst == [0] * len(work)


def test_opposite_orders_use_real_processes_and_equal_work(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    rows = [("comparison", [i], {"i": i}) for i in range(24)]
    seed = rows[:8]
    work = [(row not in seed, row) for row in rows]
    arms = writer._panel(seed, work, workers=4, repeats=2)
    assert len(arms) == 12
    order = [(r["load"], r["dedicated"]) for r in arms]
    assert order[:6] == list(reversed(order[6:]))
    for row in arms:
        assert row["synchronous"] == 2
        assert row["read"][0] == row["completion_ns"][0] == len(work)
        assert row["hot_hits"] + row["durable_hits"] == 8
        assert row["write"][0] == 16
        assert 1 <= row["transactions"] <= 16
        if not row["dedicated"]:
            assert row["transactions"] == 16
        assert 0 < row["owner_cpu_ns"] < row["cpu_ns"]
        assert 0 < row["service_ns"] and 0 < row["ns"]
        assert row["setup_ns"] > 0 and row["shutdown_ns"] > 0
    assert not list(tmp_path.iterdir())


def test_screen_rejects_weaker_durability_and_short_workloads(tmp_path):
    with closing(Store(tmp_path / "private")) as owner:
        owner.db.execute("PRAGMA synchronous=NORMAL")
        with pytest.raises(ValueError, match="FULL"):
            writer._check(owner.db)
    with pytest.raises(ValueError, match="insufficient"):
        writer._workload([])


def test_cpu_counters_track_guest_steal_and_quota_without_counting_guest_twice(
    tmp_path, monkeypatch
):
    # The last two /proc/stat fields are already included in user and nice.
    monkeypatch.setattr(
        writer,
        "capacity",
        lambda device: {
            "cgroup_nr_throttled": 5,
            "cgroup_usage_usec": 40,
            "memory.current": 900,
        },
    )
    (tmp_path / "stat").write_text("cpu  100 20 1 200 3 4 5 7 8 9\ncpu0  50 10 0 100 1 2 3 4 4 4\n")
    for pid in [2, 3]:
        (tmp_path / str(pid)).mkdir()
        (tmp_path / str(pid) / "schedstat").write_text(f"10 {pid} 2\n")
    before = writer._cpu_sample([2, 3], proc=tmp_path)
    assert before == dict(
        total_ticks=340,
        steal_ticks=7,
        iowait_ticks=3,
        runnable_ns=5,
        cgroup_nr_throttled=5,
        cgroup_usage_usec=40,
    )
    # On a restricted host, omit unavailable measurements rather than reporting zero.
    assert writer._cpu_sample([1, 2], proc=tmp_path / "missing") == {
        "cgroup_nr_throttled": 5,
        "cgroup_usage_usec": 40,
    }
