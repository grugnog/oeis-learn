"""Private cache experiments must reopen cleanly in the reference."""

import hashlib
import multiprocessing
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from assessment.cache_trial import Client, service
from oeis_learn import _native
from oeis_learn.tested import TestedStore as Store

pytestmark = pytest.mark.skipif(
    not hasattr(_native, "CacheBatch"), reason="requires the cache-trial extension"
)


def test_collision_repair_and_reopen(tmp_path):
    path = tmp_path / "tested-v2.sqlite"

    def collision(_):
        return b"x" * 16

    with closing(Store(path, fingerprint=collision)) as old:
        old.put("comparison", ["x"], {"answer": 1})
    with (
        service(path) as config,
        closing(Client(path, config, fingerprint=collision)) as a,
        closing(Client(path, config, fingerprint=collision)) as b,
    ):
        for _ in range(2):
            assert a.get("comparison", ["x"]) == {"answer": 1}
        assert a.stats["comparison.hot_hits"] == 1
        assert b.get("comparison", ["y"]) is None
        b.put("comparison", ["y"], {"answer": 2})
        assert a.get("comparison", ["x"]) == {"answer": 1}
        a.reject("comparison", ["x"], {"answer": 1})
        b.put("comparison", ["x"], {"answer": 3})
        a.reject("comparison", ["x"], {"answer": 1})
        assert a.get("comparison", ["x"]) == {"answer": 3}
        b.put("comparison", ["y"], {"answer": 4})
        assert b.stats["comparison.conflicts"] == 1
        assert a.get("comparison", ["y"]) is None
    with closing(Store(path, fingerprint=collision)) as old:
        assert old.get("comparison", ["x"]) == {"answer": 3}
        assert old.get("comparison", ["y"]) is None
        assert old.db.execute("pragma integrity_check").fetchone() == ("ok",)


def _crash(path, config, ready):
    client = Client(path, config)
    assert client.get("qualification", 1) is None
    ready.send(True)
    os._exit(23)


def test_duplicate_miss_and_dead_producer(tmp_path):
    path = tmp_path / "tested-v2.sqlite"
    ctx = multiprocessing.get_context("spawn")
    with (
        service(path) as config,
        closing(Client(path, config)) as a,
        closing(Client(path, config)) as b,
    ):
        rx, tx = ctx.Pipe(False)
        p = ctx.Process(target=_crash, args=(path, config, tx))
        p.start()
        tx.close()
        assert rx.poll(10) and rx.recv()
        p.join(10)
        assert p.exitcode == 23
        assert a.get("qualification", 1) is None
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(b.get, "qualification", 1)
            time.sleep(0.05)
            assert not result.done()
            a.put("qualification", 1, {"matched": 42})
            assert result.result(5) == {"matched": 42}
            assert b.stats["qualification.waited"] == 1
            assert a.get("qualification", 2) is None
            follower = pool.submit(b.get, "qualification", 2)
            a.release()
            assert follower.result(5) is None


@pytest.mark.parametrize("size", [0, 65536])
def test_eviction_and_durable_validation(tmp_path, size, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    path = tmp_path / "tested-v2.sqlite"
    with closing(Store(path)) as old:
        old.put("qualification", -1, 0)
        old.db.execute("update completed set value=?", (b"damaged",))
    with service(path, map_bytes=size) as config, closing(Client(path, config)) as a:
        assert a.get("qualification", -1) is None
        assert a.stats["qualification.conflicts"] == 1
        a.release()
        for i in range(20):
            a.put("qualification", i, "z" * 8192)
        assert a.get("qualification", 0) == "z" * 8192
        assert a.observed["qualification.write_calls"] == 20
        assert a.observed["read_ns"] > 0
        assert a.stats["qualification.durable_hits"] == 1
    with closing(Store(path)) as old:
        assert old.db.execute("select count(*) from completed").fetchone() == (20,)
        for fp, key, packed in old.db.execute("select * from completed"):
            assert old.fingerprint(key) == fp
            assert hashlib.sha256(key + packed[32:]).digest() == packed[:32]


def test_service_failure_does_not_serve_old_mirror(tmp_path):
    path = tmp_path / "tested-v2.sqlite"
    with (
        pytest.raises(RuntimeError, match="writer"),
        service(path) as config,
        closing(Client(path, config)) as a,
    ):
        a.put("comparison", 1, 42)
        assert a.get("comparison", 1) == 42
        os.kill(config.pid, 9)
        for _ in range(200):
            if a.disconnected():
                break
            time.sleep(0.01)
        with pytest.raises((OSError, EOFError)):
            a.get("comparison", 1)
    with service(path) as config, closing(Client(path, config)) as a:
        assert a.get("comparison", 1) == 42
        assert a.stats["comparison.durable_hits"] == 1


def test_cache_trial_both_managers(trial_source, tmp_path, monkeypatch):
    import torch

    from assessment.cache_trial.pool import pool
    from assessment.trial_device import Work, audit_trial
    from assessment.trial_replay import capture
    from assessment.trial_workstation import schedule
    from oeis_learn.native_workers import NativeWorkers
    from oeis_learn.timing import CoordinatorTiming
    from oeis_learn.workers import Workers

    source = trial_source
    cases = tmp_path / "cases.json"
    plan = dict(
        schedule("screen"),
        capture_pages=6,
        split=[1, 1, 2],
        waves=[12, 20],
        warm_jobs=16,
        audit_count=2,
    )
    capture(source.catalog, source.clone("opening"), "cpu", cases, plan)
    work = Work(source.state, cases, torch.device("cpu"))
    jobs = [(s, dict(j, _trial=i)) for i, (s, j, *_) in enumerate(work.jobs)]
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    signatures = set()
    for manager in (Workers, NativeWorkers):
        database = tmp_path / (manager.__name__ + ".sqlite")
        with (
            service(database) as config,
            pool(
                manager,
                source.catalog,
                database,
                config=config,
                indexed=(32, True),
                fast_workers=1,
                solver_workers=1,
                check_workers=2,
                timing=CoordinatorTiming(True),
            ) as active,
        ):
            for _ in range(2):
                result = audit_trial(active, jobs, 2, 2)
                assert not result["errors"] and len(result["checks"]) == 4
                signatures.add(result["signature"])
            assert sum(
                v for k, v in active.tested_metrics.items() if k.endswith(".hot_hits")
            )
            assert active.flow["cache.read_ns"] > 0
        with closing(Store(database)) as store:
            assert store.db.execute("pragma integrity_check").fetchone() == ("ok",)
    assert len(signatures) == 1


def test_slow_producer_can_be_bypassed_without_invalidating_repair(tmp_path):
    path = tmp_path / "tested-v2.sqlite"
    with (
        service(path) as cfg,
        closing(Client(path, cfg)) as owner,
        closing(Client(path, cfg)) as other,
    ):
        assert owner.get("comparison", "slow") is None
        other.connection.settimeout(3)
        # Treat extended overlap as a duplicate computation. Both workers
        # retain their own independent obligation to validate the answer.
        assert other.get("comparison", "slow") is None
        assert other.stats["comparison.bypassed"] == 1
        assert other.put("comparison", "slow", 7) == 7
        assert owner.put("comparison", "slow", 7) == 7
        assert other.get("comparison", "slow") == 7
        assert owner.stats["comparison.conflicts"] == 0


def test_explicit_identity_and_partial_disconnect(tmp_path):
    from socket import AF_UNIX, SOCK_STREAM, socket

    from assessment.cache_trial.client import Prepared
    from assessment.cache_trial.owner import PUT, REQUEST

    path = tmp_path / "tested-v2.sqlite"
    with service(path) as config, closing(Client(path, config)) as a:
        with socket(AF_UNIX, SOCK_STREAM) as peer:
            peer.connect(str(config.directory / "owner.sock"))
            peer.sendall(REQUEST.pack(PUT, b"x" * 16, 10, 4) + b"cut")
        identity = ["x"]
        key = Prepared.freeze("comparison", identity)
        identity.append("changed")
        a.put("comparison", key, {"items": [1]})
        observed = a.get("comparison", ["x"])
        observed["items"].append(2)
        assert a.get("comparison", key) == {"items": [1]}
        assert a.get("comparison", identity) is None
        with pytest.raises(ValueError, match="stage"):
            a.get("qualification", key)
    with closing(Store(path)) as old:
        assert old.db.execute("select count(*) from completed").fetchone() == (1,)


def test_late_commit_reply_never_reused(tmp_path):
    from assessment.cache_trial.owner import REPLY

    path = tmp_path / "tested-v2.sqlite"
    with service(path) as config, closing(Client(path, config)) as a:
        # Simulate receiving only part of an acknowledgement. Never let a
        # later request reuse this socket after losing the transaction result.
        original = a._read

        def interrupted(n):
            assert n == REPLY.size
            original(n - 1)
            raise TimeoutError("interrupted")

        a._read = interrupted
        with pytest.raises(TimeoutError):
            a.put("comparison", 1, 2)
        with pytest.raises(OSError):
            a.get("comparison", 1)
        with closing(Client(path, config)) as peer:
            assert peer.get("comparison", 1) == 2


def test_pooling_requires_the_trial_policy_and_keeps_guest_boundaries():
    import json

    def replay():
        left = _native.frozen_package("(program (return $index))", [])
        right = _native.frozen_package("(program (return (add $index (int 0))))", [])

        def compare(guest):
            result = _native.compare_frozen(
                left, right, guest, ["-1", "0", str(2**300)]
            )
            return json.loads(result)

        guest = _native.guest_bytes()
        _native.configure_indexed(32, True)
        expected = compare(guest)
        assert expected["disposition"] == "agreement"
        with pytest.raises(ValueError, match="pooling requires"):
            _native.configure_indexed(4, False, pooled=True)
        _native.configure_indexed(32, True, pooled=True)
        assert compare(guest) == expected
        assert _native.indexed_work() == (0, 6)
        # Same request, but this valid module has no arithmetic ABI.
        assert compare(b"\0asm\1\0\0\0")["stop_reason"] == "worker_failure"
        assert compare(guest) == expected
        assert _native.indexed_work() == (0, 6)

    # Releasing this thread also discards the trial engine and its policy.
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(replay).result()
