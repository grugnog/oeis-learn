from collections import Counter, deque
from contextlib import closing
import time
from types import SimpleNamespace

import pytest

from fixtures.queues import waiting
from oeis_learn.timing import CoordinatorTiming
from oeis_learn.workers import Slot, Workers
from worker_fixture import handle, run_jobs


@pytest.mark.parametrize("fast_only", [False, True])
def test_dispatch_counts_and_order(fast_only):
    timing = CoordinatorTiming(True)
    with closing(Workers(None, timing=timing, fast_workers=3, solver_workers=1, check_workers=2)) as pool:
        pool._send = lambda *_: None
        pool.ordinary_since_optional = 8
        pool.dispatch(fast_only=fast_only)
        assert timing.counters["lane_count_slots"] == 0
        pool.submit("fast", {"cursor": -1})
        pool.dispatch()
        timing.counters.clear()
        for stage, n in (("fast", 7), ("visible", 6), ("cross_admit", 3)):
            for i in range(n):
                pool.submit(stage, {"cursor": i})
        pool.dispatch(fast_only=fast_only)
        assert [[j["cursor"] for j in s.active] for s in pool.slots] == [
            [-1], [0, 1, 2, 3], [4, 5, 6], [],
            [] if fast_only else [0], [] if fast_only else list(range(6))]
        if not fast_only:
            assert [pool.slots[i].stage for i in (4, 5)] == ["cross_admit", "visible"]
        assert timing.counters["lane_count_slots"] == len(pool.slots) * (1 if fast_only else 2)


def test_worker_handoffs_report_latency_for_each_lane(monkeypatch):
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(Workers(None, fast_workers=1, solver_workers=1, check_workers=1,
                         handler=handle, timing=timing)) as pool:
        stages = ("fast", "solver", "visible")
        for i, stage in enumerate(stages):
            pool.submit(stage, dict(cursor=i, block=False))
        results = run_jobs(pool, timeout=30)
        assert sorted((s, j["cursor"], a, e) for s, j, a, e in results) == sorted(
            (s, i, i, None) for i, s in enumerate(stages))
        report = timing.handoffs.snapshot(pool)
        assert set(r["stage"] for r in report["recent"]) == set(stages)
        for stage in stages:
            assert report["counts"][stage + ".completed"] == 1
            assert report["counts"][stage + ".busy_slot_ns"] > 0
            for metric in ("native_ns", "queue_ns", "delivery_ns", "collection_ns", "ready_refill_ns"):
                assert sum(report["histograms"][stage + "." + metric].values()) == 1


def test_mixed_check_opportunities_skip_busy_slot_and_preserve_direct_priority():
    with closing(Workers(None, check_workers=2)) as pool:
        pool._send = lambda *_: None
        pool.submit("admit", {"cursor": 99})
        pool.dispatch()
        pool.ordinary_since_optional = 6
        for stage, n in (("admit", 4), ("visible", 8), ("cross_admit", 3)):
            for i in range(n):
                pool.submit(stage, {"cursor": i})
        slow, free = pool.slots[-2:]
        observed = []
        for _ in range(6):
            pool.dispatch()
            jobs = [free.active.popleft() for _ in range(len(free.active))]
            observed.append((free.stage, [job["cursor"] for job in jobs]))
            assert list(slow.active) == [{"cursor": 99}]
        assert observed == [
            ("admit", [0, 1]), ("cross_admit", [0]), ("admit", [2, 3]),
            ("visible", list(range(6))), ("cross_admit", [1]), ("visible", [6, 7])]
        assert waiting(pool, "cross_admit") == [{"cursor": 2}]


def test_queue_service_and_busy_slot_clocks_are_distinct(monkeypatch):
    from oeis_learn import handoffs

    now = 0
    monkeypatch.setattr(handoffs, "monotonic_ns", lambda: now)
    metrics = handoffs.Handoffs()
    job = {"cursor": 7}
    slot = SimpleNamespace(stage="visible", lane="check", incarnation=1, metric_batch=0,
                           active=deque(), process=SimpleNamespace(pid=4))
    pool = SimpleNamespace(slots=[slot], queue_depths=dict, next_stage=lambda lane: None)
    metrics.arrival("visible", job)
    now = 5
    slot.active.append(job)
    metrics.dispatched(slot, [job])
    metrics.transition(pool)
    metrics.reply(slot, "received", 9, None)
    metrics.reply(slot, "started", 7, 10)
    now = 34
    metrics.reply(slot, "done", [None], 26)
    slot.active.clear()
    row = metrics.snapshot(pool)
    assert row["counts"]["visible.busy_slot_ns"] == 29
    for name, duration in (("queue", 5), ("delivery", 4), ("native", 16), ("collection", 8)):
        assert row["histograms"][f"visible.{name}_ns"] == {duration.bit_length(): 1}
    assert row["recent"][0]["cursor"] == 7
    check = row["pools"]["check"]
    assert check["busy_worker_s"] == 16 / 1e9
    assert check["assigned_worker_s"] == 29 / 1e9
    assert check["handler_delay_s"] == 8 / 1e9
    assert check["p95_queue_ms"] == 5 / 1e6
    assert check["p95_wait_ms"] >= 10 / 1e6
    assert row["cap"] == 8 and row["split"] == [0, 0, 1]
    now = 60_000_000_000
    metrics.transition(pool)
    assert metrics.snapshot(pool)["windows"][-1]["seconds"] == 60


def fault_handler(reader, stage, jobs):
    import os
    job, = jobs
    if job.get("fault") == "lost":
        os._exit(17)  # Exit just this worker after the started notification.
    if job.get("fault") == "timeout":
        time.sleep(5)
    if job.get("fault") == "handler":
        raise ValueError("injected handler fault")
    return [job["cursor"]]


def test_recovery_accounts_for_timeout_loss_and_handler_fault_without_losing_peers(monkeypatch):
    from oeis_learn.run import Run

    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(Workers(None, fast_workers=1, solver_workers=1, check_workers=1, handler=fault_handler,
                         timing=timing, solver_fit_seconds=.5)) as pool:
        for i, (stage, fault) in enumerate([("solver", "timeout"), ("fast", "lost"), ("visible", "handler")]):
            pool.submit(stage, dict(cursor=i, fault=fault))
            pool.submit(stage, dict(cursor=i+3))
        results = run_jobs(pool, timeout=30)
        assert not pool.pending()
        assert sorted(job["cursor"] for _, job, _, _ in results) == list(range(6))
        assert sorted(answer for _, _, answer, error in results if error is None) == [3, 4, 5]
        failed = [row for row in results if row[-1] is not None]
        timing.solver.complete(2, 100, "fitted")
        owner = SimpleNamespace(workers=pool, timing=timing, current=False, timeout_receipts=[], worker_failure_causes=Counter(),
                                worker_failures=0, execution_failures=Counter())
        Run.accept_results(owner, failed)
        assert not timing.solver.pending
        assert pool.flow["solver.wall_timeouts"] == 1
        assert owner.worker_failure_causes == {"solver_wall_timeout": 1, "worker_loss": 1, "handler_error": 1}
        assert owner.worker_failures == 3 and pool.tested_metrics["fit.transient"] == 2
        assert owner.timeout_receipts[0]["attempt"]["cursor"] == 0
        report = timing.handoffs.snapshot(pool)
        assert report["counts"]["solver.assigned"] == report["counts"]["fast.assigned"] == 3
        assert report["counts"]["visible.assigned"] == 2
        assert report["counts"]["solver.busy_slot_ns"] >= 500_000_000
        assert report["pools"]["solver"]["failures"] == {"solver_wall_timeout": 1}
        assert report["pools"]["fast"]["failures"] == {"worker_loss": 1}
        assert report["pools"]["check"]["failures"] == {"handler_error": 1}
        for lane in report["pools"].values():
            assert lane["pending"] == 0 and lane["busy_worker_s"] > 0
        assert report["resources"]["peak_rss"] > 0


def test_ordinary_slot_time_includes_partial_batches_and_pool_growth(monkeypatch):
    from oeis_learn import workers

    now = 10
    monkeypatch.setattr(workers.time, "monotonic_ns", lambda: now)
    pool = Workers.__new__(Workers)
    pool.timing = None
    pool.handler = handle
    pool.session_start_ns = 0
    pool.retired_time = {"fast": Counter()}
    pool.tested_metrics = Counter()
    slot = Slot("fast", None, active=deque([{"cursor": 1}, {"cursor": 2}]), stage="fast",
                assigned_at=now, opened_ns=0)
    pool.slots = [slot]
    pool.receive(slot, "started", 1, 12)
    now = 20
    first = pool.occupancy()
    assert first["pools"]["fast"] == dict(capacity_ns=20, assigned_ns=10, service_ns=8)
    assert pool.occupancy() == first
    pool.slots.append(Slot("fast", None, opened_ns=now))
    pool.receive(slot, "done", [{}], 18)  # Late reply replaces the provisional interval.
    pool.receive(slot, "started", 2, 21)
    now = 40
    result, = pool.receive(slot, "done", [None], (30, "broken"))
    assert result[-1] == "broken"
    now = 50
    assert pool.occupancy()["pools"]["fast"] == dict(capacity_ns=80, assigned_ns=30, service_ns=15)


def test_timeout_service_stops_at_watchdog_and_survives_replacement(monkeypatch):
    from oeis_learn import workers

    with closing(Workers(None, solver_workers=1, handler=handle)) as pool:
        pool._send = lambda *_: None
        pool.submit("solver", {"cursor": 1})
        pool.dispatch()
        slot = pool.slots[1]
        slot.opened_ns, slot.assigned_at = 0, 5
        pool.receive(slot, "started", 1, 10)
        slot.process.buffer.append(("timeout", dict(cause="solver_wall_timeout", elapsed_seconds=20e-9), 30))
        monkeypatch.setattr(workers.time, "monotonic_ns", lambda: 50)
        pool.cancel(1)
        assert pool.retired_time["solver"] == dict(capacity_ns=50, assigned_ns=45, service_ns=20)


def test_deferral_and_queue_age_survive_snapshot(monkeypatch):
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(Workers(None, fast_workers=1, solver_workers=1, check_workers=1,
                         handler=handle, timing=timing)) as pool:
        pool.submit("visible", dict(cursor=4, block=False))
        before = pool.pending()
        timing.handoffs.deferred(pool, ("fast", "visible"))
        report = timing.handoffs.snapshot(pool)
        assert report["split"] == [1, 1, 1] and report["cap"] == 8
        assert report["pools"]["check"]["oldest_wait_ms"] > 0
        assert report["pools"]["check"]["deferrals"] == 1
        assert report["pools"]["fast"]["deferrals"] == 0
        assert report["pools"]["check"]["pending"] == 1 and before == pool.pending()
        assert report["pools"]["check"]["recoverable_pending"] == len(before)
        timing.handoffs.deferred(pool, ("fast", "evaluation"), waiting=("evaluation",))
        assert timing.handoffs.snapshot(pool)["pools"]["check"]["deferrals"] == 2


@pytest.mark.parametrize("cause", ["solver_wall_timeout", "worker_loss", "handler_error", "late", "delayed"])
def test_worker_service_is_counted_once_across_boundary(monkeypatch, cause):
    from oeis_learn import handoffs
    now = 0
    monkeypatch.setattr(handoffs, "monotonic_ns", lambda: now)
    metrics = handoffs.Handoffs()
    slot = Slot("solver", SimpleNamespace(pid=4),
                stage="solver", active=deque([{"cursor": 3}]), running=True, serving_at=0)
    pool = SimpleNamespace(slots=[slot], queue_depths=dict, next_stage=lambda lane: None)
    metrics.dispatched(slot, slot.active)
    metrics.reply(slot, "started", 3, now)
    now = 60 * 10**9
    metrics.transition(pool)
    now = 70 * 10**9
    finish = dict(late=65, delayed=55).get(cause)
    if cause == "handler_error":
        pool.timing = CoordinatorTiming(True)
        pool.timing.handoffs = metrics
        pool.flow = Counter()
        pool.track_audit = lambda *args: None
        now = 75 * 10**9
        result, = Workers.receive(pool, slot, "done", [None], (70 * 10**9, "broken"))
        assert result[-1] == "broken"
        assert metrics.counts["solver.collection_ns"] == 5 * 10**9
    elif finish:
        metrics.reply(slot, "done", [None], finish * 10**9)
    else:
        metrics.retired(slot, cause)
    slot.active.clear()
    now = 120 * 10**9
    summary = metrics.snapshot(pool)
    windows = [w for w in summary["windows"] if w["pool"] == "solver"]
    total = finish or 70
    assert [w["busy_worker_s"] for w in windows] == [min(60, total), max(0, total-60)]
    assert summary["pools"]["solver"]["busy_worker_s"] == total
    assert sum(sum(w["failures"].values()) for w in windows) == int(not finish)


# A real stopped subprocess and a two-second wall clock must not compete
# with simultaneous worker startups in other xdist processes.
@pytest.mark.serial
@pytest.mark.parametrize("stage,stall", [("fast", "partial"), ("visible", "before"), ("solver", "before")])
def test_stalled_transport_replaced_once(monkeypatch, stage, stall):
    from oeis_learn import workers
    from worker_fixture import stalled_transport
    monkeypatch.setattr(workers, "worker", stalled_transport)
    monkeypatch.setattr(workers, "TRANSPORT_SECONDS", 2)
    with closing(Workers(None, fast_workers=1, solver_workers=1, check_workers=1, handler=handle)) as pool:
        for i in range(3):
            pool.submit(stage, dict(cursor=i, stall=stall if i == 1 else None))
        results = run_jobs(pool, timeout=9)
        assert [job["cursor"] for _, job, _, _ in results] == [0, 1, 2]
        assert [answer for _, _, answer, _ in results] == [0, None, 2]
        assert [error["cause"] for _, _, _, error in results if error] == ["transport_timeout"]


def test_transport_timeout_saved_and_reopened(monkeypatch, tmp_path, catalog):
    from oeis_learn import workers
    from oeis_learn.run import Run
    from worker_fixture import stalled_transport

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    state = tmp_path / "state"
    with monkeypatch.context() as patch:
        patch.setattr(workers, "worker", stalled_transport)
        patch.setattr(workers, "TRANSPORT_SECONDS", 1)
        with Run(root, state, "cpu") as run:
            run.submit(run.page()[0], "(program (return $index))")
            waiting(run.workers, "fast")[0]["stall"] = "partial"
            run.drain(learn=False)
            assert run.worker_failures == 1 and not run.workers.depth()
    with Run(root, state, "cpu") as run:
        assert run.worker_failure_causes["transport_timeout"] == 1
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
        assert run.archive.entry_ids == ["A000001"]


def test_profile_transport_and_flow(monkeypatch):
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(Workers(None, fast_workers=1, solver_workers=1, check_workers=1,
                         handler=handle, timing=timing)) as pool:
        for i in range(3):
            pool.submit("fast", dict(cursor=i, block=False))
        run_jobs(pool)
        got = timing.handoffs.snapshot(pool)
        assert pool.flow["fast.entered"] == pool.flow["fast.exited"] == 3
        assert got["counts"]["fast.request_frames"] == 1
        assert got["counts"]["fast.reply_bytes"] > 0
        for key in ("owner_queue_ns", "request_encode_ns", "worker_cpu_ns", "reply_decode_ns"):
            assert sum(got["histograms"]["fast."+key].values()) > 0


def test_admission_split_in_worker_flow(tmp_path, monkeypatch, catalog):
    import json
    from oeis_learn import _native
    root = catalog({"A000001": [(i,i) for i in range(30)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (param.get p0))))"
    package = json.loads(_native.frozen_package(source, ["0"]))
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    with closing(Workers(str(root), fast_workers=1, solver_workers=1, check_workers=1,
                         timing=CoordinatorTiming(True))) as pool:
        pool.tested_path = str(tmp_path/"tested")
        pool.submit("admit", dict(cursor=0, prompt=prompt, fit=dict(structure=source, assignment=["0"]),
                                  executable=package))
        assert run_jobs(pool)[0][3] is None
        assert pool.flow["admit.comparison.skipped"] == 1
        assert pool.flow["admit.comparison.calls"] == pool.flow["cache.comparison.write_bytes"] == 0
        assert pool.flow["admit.qualification.calls"] == 1
        for i, stage in enumerate(("admit", "cross_admit"), 1):
            pool.submit(stage, dict(cursor=i, prompt=prompt, fit=dict(structure=source, assignment=["0"]),
                                    executable=package, compare_rewrites=True))
            assert run_jobs(pool)[0][3] is None
            for name in ("simplification", "comparison", "qualification"):
                assert pool.flow[stage+"."+name+".wall_ns"] > 0
                assert pool.flow[stage+"."+name+".cpu_ns"] > 0
        assert pool.flow["cache.comparison.write_bytes"] > 0
        assert pool.flow["cross_admit.comparison.reused"] == 1


@pytest.mark.parametrize("outcome", ["done", "retired"])
def test_batch_replies_delivered_after_pause_belong_to_service_windows(monkeypatch, outcome):
    from oeis_learn import handoffs
    from oeis_learn.autoscale import StartupScaler

    second = 10**9
    now = 0
    monkeypatch.setattr(handoffs, "monotonic_ns", lambda: now)
    metrics = handoffs.Handoffs(window_s=5)
    scaler = StartupScaler(4)
    slot = Slot("check", SimpleNamespace(pid=4),
                stage="cross_admit", active=deque([{"cursor": 3}, {"cursor": 4}]), running=True)
    pool = SimpleNamespace(slots=[slot], queue_depths=dict, next_stage=lambda lane: None, add_worker=pytest.fail)
    monkeypatch.setattr(handoffs.WorkerResources, "sample", lambda *args, **kwargs: None)
    metrics.dispatched(slot, slot.active)
    metrics.reply(slot, "started", 3, second)
    for now in (5 * second, 25 * second):
        metrics.transition(pool)
        scaler.advance(pool, metrics)
    # The first finish and both ends of the next item waited in the pipe.
    # Neither the 20 s pause nor collection latency is native service.
    metrics.reply(slot, "done", [None], 3 * second)
    slot.active.popleft()
    metrics.reply(slot, "started", 4, 4 * second)
    if outcome == "done":
        metrics.reply(slot, "done", [None], 24 * second)
    else:
        slot.cutoff_ns = 24 * second
        metrics.retired(slot, "worker_loss")
    slot.active.clear()
    now = 30 * second
    metrics.transition(pool)
    scaler.advance(pool, metrics)
    rows = [w for w in metrics.windows if w["pool"] == "check"]
    assert [w["busy_worker_s"] for w in rows] == [3, 19, 0]
    assert [w["pools"]["check"]["busy"] for w in scaler.report()["windows"]] == pytest.approx([.6, .95, 0])
    assert metrics.snapshot(pool)["pools"]["check"]["busy_worker_s"] == 22
