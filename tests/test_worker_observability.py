from contextlib import closing

import pytest
from worker_fixture import handle, run_jobs

from fixtures.queues import waiting
from oeis_learn.timing import CoordinatorTiming
from oeis_learn.workers import Workers


@pytest.mark.parametrize("mode", [False, True, "summary"])
@pytest.mark.parametrize("observed", [False, True])
def test_worker_reports(mode, observed, monkeypatch):
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1" if observed else "0")
    timing = CoordinatorTiming(mode)
    with closing(Workers(None, handler=handle, timing=timing)) as pool:
        stages = ("fast", "solver", "visible")
        for i in range(18):
            pool.submit(stages[i % 3], dict(cursor=i, block=False))
        out = sorted(run_jobs(pool), key=lambda row: row[2])
        assert [(s, v, e) for s, _, v, e in out] == [(stages[i % 3], i, None) for i in range(18)]
        assert set(pool.occupancy()["pools"]) == {"fast", "solver", "check"}
        assert bool(timing.handoffs) == bool(mode and observed)
        assert all(slot.process.probe == bool(mode and observed) for slot in pool.slots)
        if timing.handoffs:
            assert {r["stage"] for r in timing.handoffs.snapshot(pool)["recent"]} == set(stages)
        if mode:
            for stage in stages:
                assert pool.flow[stage + ".entered"] == pool.flow[stage + ".completed"] == 6
        else:
            assert not pool.flow


@pytest.mark.parametrize("mode", ["", "summary", "1"])
def test_live_and_saved_reports_preserve_worker_accounting(mode, stopped_publication, monkeypatch, capsys):
    import io
    import json

    from oeis_learn.run import Run
    from scripts.profile_report import work_balance

    monkeypatch.setenv("OEIS_PHASE_TIMING", mode)
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1" if mode == "1" else "0")
    src = stopped_publication
    with closing(Run(src.catalog, src.state, "cpu")) as run:
        def report(summary=None):
            capsys.readouterr()
            stream = io.StringIO()
            run.report(summary, log=stream)
            assert capsys.readouterr().out == stream.getvalue()
            return json.loads(stream.getvalue())

        run.drain()
        a = report()
        run.batch()
        run.drain()
        b = report()
        assert sorted(b["worker_pools"].values()) == ["check", "check", "fast", "solver", "solver"]
        assert ("profile_flow" in b) == bool(mode)
        assert ("profile_solver" in b) == bool(mode)
        assert ("worker_handoffs" in b) == (mode == "1")
        if mode:
            assert not any(v["residual"] for v in work_balance(a, b)["stages"].values())
        run.save()
        saved = report(run.progress())
        assert not {"queued_by_stage", "worker_pools", "worker_occupancy"} & saved.keys()


def test_solver_profile_links_direct_and_recipient_checks(catalog, tmp_path, monkeypatch):
    import json
    from collections import Counter
    from oeis_learn.run import Run

    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    root = catalog({entry: [(n, 9) for n in range(40)] for entry in ("A000001", "A000002")})
    with closing(Run(root, tmp_path / "state", "cpu", cross_target_mode="full")) as run:
        prompt = json.loads(run.reader.prompt("A000001"))
        run.submit(prompt, "(program (return (mul (param.get p0) (param.get p0))))", source="model")
        run.drain(learn=False)
        solver = run.timing.solver
        assert not solver.pending
        counts = sum((values for _, _, values in solver.report()["rows"]), Counter())
        assert counts["fitted"] == counts["full_visible"] == 1
        assert counts["service_ns"] == run.workers.flow["solver.service_ns"] > 0
        for stage in ("admit", "cross_admit"):
            assert counts[stage+".published"] == counts[stage+".eligible"] == counts[stage+".first"] == 1
        assert "profile_solver" not in run.progress()


def test_handoff_observes_each_slot_in_a_native_dispatch(monkeypatch):
    """A drained queue at the end of dispatch must not hide earlier eligible slots."""
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")

    timing = CoordinatorTiming(True)
    with closing(
        Workers(None, handler=handle, timing=timing, fast_workers=2, solver_workers=2, check_workers=4)
    ) as pool:
        events = []

        def trace(slot, stage):
            timing.handoffs.dispatched(slot, list(slot.active))
            timing.handoffs.transition(pool)
            events.append((stage, len(slot.active), pool.ordinary_since_optional,
                           pool.scheduler.depth("admit")))

        pool._send = trace
        for cursor, stage in enumerate(
            ["fast"] * 2 + ["solver"] * 2 + ["admit"] * 12 + ["visible", "cross_admit"]
        ):
            pool.submit(stage, dict(cursor=cursor, block=False))
        pool.dispatch()
        assert events == [
            ("fast", 1, 0, 12), ("fast", 1, 0, 12),
            ("solver", 1, 0, 12), ("solver", 1, 0, 12),
            ("admit", 3, 3, 9), ("admit", 3, 6, 6), ("admit", 2, 8, 4),
            ("cross_admit", 1, 0, 4),
        ]
        assert timing.handoffs.counts["solver.assigned"] == 2


def test_failed_send_preserves_undispatched_handles():
    with closing(
        Workers(None, handler=handle, fast_workers=2, solver_workers=1, check_workers=2)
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
    with closing(Workers(None, handler=handle, timing=timing, solver_workers=1)) as pool:
        h = timing.handoffs
        for i in range(8):
            pool.submit("solver", dict(cursor=1, subset=[i], block=False))
        assert len(h.enqueued) == 8
        run_jobs(pool)
        pool.add_worker("solver")
        pool.cancel(1)
        assert pool.flow["solver.replacements"] == 1
        assert pool.flow["solver.replacement_ns"] > 0
        assert sum(h.bins["solver.dispatch_to_start_ns"].values()) == 8
        counts = h.snapshot(pool)["counts"]
        assert counts["solver.request_frames"] == 8
        assert counts["solver.reply_frames"] == 24
        for field in ("notify_ns", "request_send_ns", "notified", "worker_cpu_ns", "socket_reads"):
            assert counts["solver." + field] > 0
        assert not h.enqueued and len(h.latencies["solver", "wait_ns"]) == 8
        assert not counts.get("invalid_intervals")


@pytest.mark.parametrize("mixed", [False, True])
def test_early_checks_overlap_model_work_without_splitting_a_burst(mixed):
    from collections import Counter

    from oeis_learn.run import Run

    timer = CoordinatorTiming("summary")
    published = []
    stages = ["admit"] * 9
    if mixed:
        stages += ["cross_admit", "visible", "fast", "solver"]
    with closing(
        Workers(
            None, handler=handle, fast_workers=1, solver_workers=1, check_workers=3,
            timing=timer, on_verified=published.append,
        )
    ) as pool:
        pool.ordinary_since_optional = 7
        app = Run.__new__(Run)
        app.workers, app.timing = pool, timer
        app.worker_scaler = None
        app.current = False
        app.ready_fits = []
        app.training_metrics = Counter()
        app.decoded_pages = []
        app.decode_pages = lambda: None
        snapshots = []

        def accept(rows):
            assert not rows
            for cursor, stage in enumerate(stages):
                pool.submit(stage, dict(cursor=cursor, block=False))
            assert not any(s.active for s in pool.slots)

        def train():
            assert not any(s.active for s in pool.slots if s.lane != "check")
            snapshots.extend(
                (s.stage, [j["cursor"] for j in s.active]) for s in pool.slots if s.lane == "check"
            )

        app.accept_results, app.train_pending = accept, train
        app.batch()
        assert [j["cursor"] for _, j in pool.pending()] == list(range(len(stages)))
        rows = run_jobs(pool)
        assert all(error is None for _, _, _, error in rows)
        assert sorted(j["cursor"] for _, j, _, _ in rows) == list(range(len(stages)))
        assert sorted(published) == [i for i, s in enumerate(stages) if s in ("admit", "cross_admit")]
        assert not pool.jobs
        # The blocking polls used for deferral and draining keep their
        # original boundaries, even when result handling adds new work.
        app.poll_results(0.001)
        assert not any(s.active for s in pool.slots)
        assert len(run_jobs(pool)) == len(stages)

    expected = (
        [("admit", [0]), ("cross_admit", [9]), ("admit", list(range(1, 9)))]
        if mixed else [("admit", list(range(i, i + 3))) for i in (0, 3, 6)]
    )
    assert snapshots == expected


@pytest.mark.parametrize("early", [False, True])
@pytest.mark.parametrize("phase", ["encode", "before", "uncertain"])
def test_native_assignment_recovers_with_live_peers(monkeypatch, phase, early):
    from oeis_learn import native_workers as native

    with closing(Workers(None, handler=handle, check_workers=2)) as pool:
        pool.ordinary_since_optional = 7
        jobs = [dict(cursor=i, block=False) for i in range(8)]
        for job in jobs:
            pool.submit("admit", job)
        pool.submit("cross_admit", dict(
            cursor=8, block=False, reserved=True, prompt=dict(entry="A000001"),
            fit=dict(structure="s", assignment=[]),
        ))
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
                if early:
                    pool.dispatch_checks()
                else:
                    pool.dispatch()
        assert pool.pending() == before
        assert pool.reserved_recipients == {"A000001"}
        assert sum(pool.pending_audits.values()) == 1
        if phase != "uncertain":
            assert pool.ordinary_since_optional == 7
            assert waiting(pool, "admit") == jobs
        with closing(Workers(None, handler=handle, check_workers=2)) as reopened:
            for stage, job in pool.pending():
                reopened.submit(stage, job)
            assert sorted(r[1]["cursor"] for r in run_jobs(reopened)) == list(range(9))
        rows = run_jobs(pool)
        assert sorted(r[1]["cursor"] for r in rows) == list(range(9))
        assert pool.slots[-1].process.pid == peer
        assert (pool.slots[-2].process.pid != old) == (phase == "uncertain")
        assert not pool.jobs and not pool.reserved_recipients and not pool.pending_audits


def test_native_wakes_are_accounted_in_producing_batch(monkeypatch):
    import os
    import signal
    import time

    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    timing = CoordinatorTiming(True)
    with closing(Workers(None, handler=handle, timing=timing, fast_workers=1, solver_workers=1)) as pool:
        counts = timing.handoffs.counts
        trace = []
        receive = os.read

        def read(fd, n):
            data = receive(fd, n)
            if fd == pool.io.fileno():
                trace.append(len(data))
            return data

        monkeypatch.setattr(os, "read", read)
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
