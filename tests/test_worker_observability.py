from contextlib import closing

import pytest
from test_worker_transport import run_jobs
from worker_fixture import handle

from oeis_learn.native_workers import NativeWorkers
from oeis_learn.timing import CoordinatorTiming
from oeis_learn.workers import Workers


@pytest.mark.parametrize("mode", [False, True, "summary"])
@pytest.mark.parametrize("observed", [False, True])
def test_candidate_reports(mode, observed, monkeypatch):
    if observed:
        monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")

    def oracle(cls):
        timing = CoordinatorTiming(mode)
        with closing(cls(None, handler=handle, timing=timing)) as pool:
            for i in range(18):
                pool.submit(("fast", "solver", "visible")[i % 3], dict(cursor=i, block=False))
            out = sorted(run_jobs(pool), key=lambda row: row[2])
            if mode and observed:
                handoffs = timing.handoffs.snapshot(pool)
                assert {r["stage"] for r in handoffs["recent"]} == {
                    "fast",
                    "solver",
                    "visible",
                }
            return (
                out,
                {k: v for k, v in pool.flow.items() if not k.endswith("_ns")},
                set(pool.occupancy()["pools"]),
            )

    assert oracle(Workers) == oracle(NativeWorkers)


@pytest.mark.parametrize("mode", ["", "summary", "1"])
def test_live_and_saved_reports_feed_existing_readers(mode, trial_source, monkeypatch, capsys):
    import io
    import json

    from assessment.trial_metrics import window
    from oeis_learn import run
    from oeis_learn.native_workers import NativeRecoveryWorker
    from scripts.profile_report import work_balance

    def exercise(name, cls):
        with monkeypatch.context() as m:
            m.setenv("OEIS_PHASE_TIMING", mode)
            m.setenv("OEIS_HANDOFF_METRICS", "1" if mode == "1" else "0")
            m.setattr(run, "Workers", cls)
            if cls is NativeWorkers:
                m.setattr(run, "RecoveryWorker", NativeRecoveryWorker)
            with closing(run.Run(trial_source.catalog, trial_source.clone(name), "cpu")) as r:
                r.drain()

                def report(summary=None):
                    capsys.readouterr()
                    stream = io.StringIO()
                    r.report(summary, log=stream)
                    assert capsys.readouterr().out == stream.getvalue()
                    return json.loads(stream.getvalue())

                a = report()
                r.batch()
                r.drain()
                b = report()
                assert sorted(b["worker_pools"].values()) == [
                    "check",
                    "check",
                    "fast",
                    "solver",
                    "solver",
                ]
                assert ("profile_flow" in b) == bool(mode)
                assert ("worker_handoffs" in b) == (mode == "1")
                if mode:
                    assert not any(v["residual"] for v in work_balance(a, b)["stages"].values())
                    assert window([a, b])["proposals"] > 0
                r.save()
                saved = report(r.progress())
                assert not {"queued_by_stage", "worker_pools", "worker_occupancy"} & saved.keys()
                return set(b), set(saved), set(b["pending_by_stage"]), set(b["proposal_sources"])

    assert exercise("legacy", Workers) == exercise("candidate", NativeWorkers)


def test_handoff_observes_each_slot_in_a_native_dispatch(monkeypatch):
    """A drained queue at the end of dispatch must not hide earlier eligible slots."""
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")

    def exercise(cls):
        timing = CoordinatorTiming(True)
        with closing(
            cls(None, handler=handle, timing=timing, fast_workers=2, solver_workers=2, check_workers=4)
        ) as pool:
            events = []

            def trace(slot, stage):
                timing.handoffs.dispatched(slot, list(slot.active))
                timing.handoffs.transition(pool)
                events.append(
                    (
                        stage,
                        pool.ordinary_since_optional,
                        dict(timing.handoffs.ready),
                        {k: len(q) for k, q in pool.queues.items()},
                    )
                )

            pool._send = trace
            for cursor, stage in enumerate(
                ["fast"] * 2 + ["solver"] * 2 + ["admit"] * 12 + ["visible", "cross_admit"]
            ):
                pool.submit(stage, dict(cursor=cursor, block=False))
            pool.dispatch()
            return events, dict(timing.handoffs.counts)

    expected, counts = exercise(Workers)
    actual, _ = exercise(NativeWorkers)
    assert expected == actual and len(expected) == 8
    assert counts["solver.assigned"] == 2


def test_failed_send_preserves_undispatched_handles():
    with closing(
        NativeWorkers(None, handler=handle, fast_workers=2, solver_workers=1, check_workers=2)
    ) as pool:
        for cursor, stage in enumerate(["fast", "fast", "admit", "cross_admit", "solver"]):
            pool.submit(stage, dict(cursor=cursor, block=False))
        before = pool.pending()

        def fail(slot, stage):
            raise OSError("worker channel unavailable")

        pool._send = fail
        with pytest.raises(OSError, match="channel unavailable"):
            pool.dispatch()
        assert pool.pending() == before
        assert pool.ordinary_since_optional == 0


def test_native_frames_wakes_and_distinct_waits(monkeypatch):
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(NativeWorkers(None, handler=handle, timing=timing, solver_workers=1)) as pool:
        h = timing.handoffs
        for i in range(8):
            pool.submit("solver", dict(cursor=1, subset=[i], block=False))
        assert len(h.enqueued) == 8
        run_jobs(pool)
        pool.add_worker("solver")
        pool.cancel(1)
        counts = h.snapshot(pool)["counts"]
        assert counts["solver.request_frames"] == 8
        assert counts["solver.reply_frames"] == 24
        for field in ("notify_ns", "request_send_ns", "notified", "worker_cpu_ns", "socket_reads"):
            assert counts["solver." + field] > 0
        assert not h.enqueued and len(h.latencies["solver", "wait_ns"]) == 8
        assert not counts.get("invalid_intervals")


@pytest.mark.parametrize("phase", ["encode", "before", "uncertain"])
def test_native_assignment_recovers_with_live_peers(monkeypatch, phase):
    from oeis_learn import native_workers as native

    with closing(NativeWorkers(None, handler=handle, check_workers=2)) as pool:
        pool.ordinary_since_optional = 7
        jobs = [dict(cursor=i, block=False) for i in range(8)]
        for job in jobs:
            pool.submit("admit", job)
        pool.submit("cross_admit", dict(cursor=8, block=False))
        before = pool.pending()
        original = pool._send
        old = pool.slots[-2].process.pid
        peer = pool.slots[-1].process.pid

        def fault(slot, stage):
            if phase == "encode":
                with monkeypatch.context() as m:
                    m.setattr(native, "encode", lambda _: (_ for _ in ()).throw(ValueError("encode")))
                    original(slot, stage)
            if phase == "uncertain":
                original(slot, stage)
            raise OSError("send")

        with monkeypatch.context() as m:
            m.setattr(pool, "_send", fault)
            with pytest.raises((OSError, ValueError)):
                pool.dispatch()
        assert pool.pending() == before
        if phase != "uncertain":
            assert pool.ordinary_since_optional == 7
            assert list(pool.queues["admit"]) == jobs
        with closing(NativeWorkers(None, handler=handle, check_workers=2)) as reopened:
            for stage, job in pool.pending():
                reopened.submit(stage, job)
            assert sorted(r[1]["cursor"] for r in run_jobs(reopened)) == list(range(9))
        rows = run_jobs(pool)
        assert sorted(r[1]["cursor"] for r in rows) == list(range(9))
        assert pool.slots[-1].process.pid == peer
        assert (pool.slots[-2].process.pid != old) == (phase == "uncertain")
        assert not pool.jobs


def test_native_wakes_are_accounted_in_producing_batch(monkeypatch):
    import os
    import signal
    import time

    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(NativeWorkers(None, handler=handle, timing=timing, fast_workers=1, solver_workers=1)) as pool:
        counts = timing.handoffs.counts
        trace = []
        receive = pool._wake_reader.recv

        def read(n):
            data = receive(n)
            trace.append(len(data))
            return data

        pool._wake_reader.recv = read
        for i, stage in enumerate(["fast", "solver", "fast"]):
            job = dict(cursor=i, block=False)
            if i == 2:
                pid = pool.slots[0].process.pid
                os.kill(pid, signal.SIGSTOP)
                os.waitpid(pid, os.WUNTRACED)
                job["payload"] = b"x" * (2 << 20)
                pool.submit(stage, job)
                try:
                    pool.dispatch()
                    time.sleep(0.12)
                finally:
                    os.kill(pid, signal.SIGCONT)
            else:
                pool.submit(stage, job)
            assert run_jobs(pool)[0][2] == i
            pool.poll(0)
            assert sum(trace) == sum(counts[k + ".notified"] for k in ("fast", "solver"))
            for lane in ("fast", "solver"):
                assert counts[lane + ".notified"] + counts[lane + ".coalesced"] == counts[
                    lane + ".reply_frames"
                ]
            if i == 0:
                pool.cancel(0)
        assert counts["fast.request_send_ns"] >= 70_000_000
