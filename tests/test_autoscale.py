import pytest

from fixtures.drivers import drain_run, next_page
from oeis_learn.autoscale import StartupScaler


FREE = dict(cpu_headroom=2., minimum_available_bytes=2 << 30)


def frame(solver=0., check=0., wait=10., service=2., seconds=5.):
    return {lane: dict(seconds=seconds, busy=busy, p95_queue_ms=wait, median_service_ms=service,
                       assigned_worker_s=0., p95_wait_ms=100., queue_end=99, failures={})
            for lane, busy in (("solver", solver), ("check", check))}


def test_round_the_combined_starting_pool_once():
    assert StartupScaler(.5).split == StartupScaler(3).split == (2, 1, 1)
    assert StartupScaler(4).split == (2, 2, 1)
    assert StartupScaler(6).split == (2, 3, 2)
    for cores in range(3, 34):
        scaler = StartupScaler(cores)
        assert sum(scaler.split) == 2 + min(cores, 28) * 6 // 7 < scaler.budget


def test_warmup_sustained_pressure_cooldown_and_frozen_budget():
    a = StartupScaler(32)
    assert a.split == (2, 12, 12) and a.budget == 30
    calls = []
    for lane in ("solver", "check", "check", "solver"):
        for i in range(3):
            before = len(calls)
            a.observe(frame(**{lane: .88}), FREE, calls.append)
            assert len(calls) - before == int(i == 2)
    assert calls == ["solver", "check", "check", "solver"]
    assert a.split == (2, 14, 14)
    assert not a.settled  # last process must warm up
    a.observe(frame(.95, .95), FREE, calls.append)
    assert a.settled and a.reason == "budget"
    a.observe(frame(.95, .95), FREE, calls.append)
    assert len(calls) == 4 and a.elapsed == 65


def test_sustained_check_pressure_stops_at_cpu_headroom_limit():
    scaler = StartupScaler(32)
    grown = []
    for _ in range(6):
        scaler.observe(frame(solver=.37, check=.76, wait=55., service=8.), FREE, grown.append)
    assert grown == ["check", "check"]
    for _ in range(4):
        scaler.observe(frame(check=.76), FREE | {"cpu_headroom": .5}, pytest.fail)
    assert scaler.split == (2, 12, 14) and scaler.reason == "headroom"
    for _ in range(6):
        scaler.observe(frame(check=.95, wait=250.), FREE, pytest.fail)
    assert scaler.split == (2, 12, 14)


@pytest.mark.parametrize("sample", [frame(.74, .74), frame(.95, wait=1., service=.5),
                                     frame(.98, wait=5., service=6.), frame(.99, wait=None),
                                     frame(check=None), frame(.95, service=None)])
def test_depth_or_work_already_assigned_does_not_trigger_growth(sample):
    a = StartupScaler(32)
    for _ in range(4):
        a.observe(sample, FREE, pytest.fail)
    assert a.settled and a.reason == "stable"


@pytest.mark.parametrize("missing", [dict(cpu_headroom=.99), dict(cpu_headroom=None),
                                     dict(minimum_available_bytes=None), dict(minimum_available_bytes=2**30-1)])
def test_congestion_requires_cpu_and_memory_headroom(missing):
    a = StartupScaler(4)
    assert a.split == (2, 2, 1) and a.budget == 6
    for _ in range(4):
        a.observe(frame(.9, .95), FREE | missing, pytest.fail)
    assert a.settled and a.reason == "headroom"


def test_no_chasing_alternating_bursts_or_stalled_coordinator():
    a = StartupScaler(32)
    for i in range(18):
        a.observe(frame(i % 2, 1 - i % 2), FREE, pytest.fail)
    assert a.settled and a.elapsed <= 90
    b = StartupScaler(32)
    b.observe(frame(.99, seconds=101.), FREE, pytest.fail)
    assert b.reason == "deadline"


def test_resource_failure_keeps_the_existing_split():
    def fail_start(_):
        raise OSError("too many open files")
    a = StartupScaler(32)
    for _ in range(3):
        a.observe(frame(check=.91), FREE, fail_start)
    assert a.settled and a.reason == "start_failed"
    assert "open files" in a.report()["error"]
    assert a.split == (2, 12, 12)


def test_busiest_delayed_pool_has_priority_and_growth_is_bounded():
    a = StartupScaler(64)
    calls = []
    for _ in range(18):
        a.observe(frame(.78, .96), FREE, calls.append)
    assert a.split == (2, 12, 16) and calls == ["check"] * 4
    assert a.report()["elapsed_s"] == 65


@pytest.mark.parametrize("assigned,busy,wait,expected", [
    (.88, .56, 810., ["check"]), (.99, .03, 810., []), (.6, .56, 810., []), (.88, .56, 5., []),
])
def test_busy_batches_can_scale_but_coordinator_delay_alone_cannot(assigned, busy, wait, expected):
    a = StartupScaler(4)
    sample = frame(check=busy, wait=wait)
    sample["check"]["assigned_worker_s"] = assigned * 5
    calls = []
    for _ in range(3):
        a.observe(sample, FREE, calls.append)
    assert calls == expected


def test_default_cli_excludes_manual_pool_counts(tmp_path):
    from unittest.mock import patch
    from oeis_learn import cli

    argv = ["run", "--auto-workers", "--state", str(tmp_path / "state"), "--catalog", "unused", "--device", "cpu"]
    with patch("oeis_learn.run.dispatch_command", return_value=0) as dispatch:
        assert cli.main(argv) == 0
        args = dispatch.call_args.args[0]
        assert args.auto_workers and args.fast_workers is args.check_workers is args.solver_workers is None
        for option in ("--fast-workers", "--solver-workers", "--check-workers"):
            with pytest.raises(SystemExit):
                cli.main(argv + [option, "2"])
        assert dispatch.call_count == 1
        plain = [word for word in argv if word != "--auto-workers"]
        assert cli.main(plain) == 0 and dispatch.call_args.args[0].auto_workers
        assert cli.main(plain + ["--no-auto-workers"]) == 0
        assert not dispatch.call_args.args[0].auto_workers
        assert cli.main(plain + ["--solver-workers", "9"]) == 0
        assert not dispatch.call_args.args[0].auto_workers
        assert dispatch.call_args.args[0].solver_workers == 9


def test_growth_and_pending_work_across_restart(tmp_path, catalog, monkeypatch):
    from contextlib import closing
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status
    from oeis_learn.timing import WorkerResources

    monkeypatch.setattr(WorkerResources, "cpu_capacity", staticmethod(lambda: 8))
    monkeypatch.setattr(WorkerResources, "snapshot", lambda self: FREE)
    monkeypatch.delenv("OEIS_PHASE_TIMING", raising=False)
    monkeypatch.delenv("OEIS_HANDOFF_METRICS", raising=False)
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    dest = tmp_path / "state"
    with closing(Run(root, dest, "cpu", auto_workers=True)) as run:
        assert run.worker_scaler.split == (2, 3, 3)
        initial = list(run.workers.slots)
        m = run.timing.handoffs
        p = next_page(run)[0]
        run.submit(p, "(program (return $index))")
        pending = run.workers.pending()
        def tick(solver, check):
            for lane, info in frame(solver, check).items():
                m.windows.append(dict(pool=lane, **info))
            m.window_index += 1
            run.scale_workers()
        for _ in range(3):
            tick(.91, 0)
        assert run.solver_workers == 4 and run.check_workers == 3
        for _ in range(4):
            tick(0, .95)
        assert run.workers.pending() == pending
        assert run.workers.slots[:len(initial)] == initial
        assert [s.lane for s in run.workers.slots[len(initial):]] == ["solver", "check"]
        assert run.check_workers == 4 and run.worker_scaler.settled
        assert run.workers.timing is None and run.timing.handoffs is None
        run.save()
    status = saved_status(dest)
    assert status["worker_scaling"]["split"] == [2, 4, 4]
    assert status["settings_history"][-1]["settings"]["solver_workers"] == 4
    with closing(Run(root, dest, "cpu", auto_workers=True)) as run:
        assert run.worker_scaler.split == (2, 3, 3)
        assert not run.worker_scaler.settled and run.workers.depth("fast") == 1
        drain_run(run)
        assert run.worker_failures == 0 and run.archive.short == 1
        run.save()
    with closing(Run(root, dest, "cpu", check_workers=3)) as run:
        assert run.worker_scaler is None and run.check_workers == 3
        assert "worker_scaling" not in run.progress()
        assert run.workers.depth() == 0 and run.archive.short == 1


def test_inflight_timestamp_and_failure_survive_end_of_measurement(monkeypatch):
    from contextlib import closing
    from oeis_learn.timing import CoordinatorTiming
    from oeis_learn.workers import Workers

    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    with closing(Workers(None, solver_workers=1, check_workers=1, timing=CoordinatorTiming(True))) as pool:
        slot = next(s for s in pool.slots if s.lane == "check")
        sent = []
        slot.process.send = lambda *args, **kw: sent.append(kw["measured"])
        for i in (1, 2):
            pool.submit("evaluation", dict(cursor=i))
        pool.dispatch()
        assert sent == [True]
        pool.timing.handoffs = None
        # No diagnostics consumer remains for previously dispatched reply envelopes.
        [(stage, _, result, error)] = pool.receive(slot, "done", ["ok"], 1000)
        assert (stage, result, error) == ("evaluation", "ok", None)
        assert pool.receive(slot, "done", [None], (1003, "failed"))[0][-1] == "failed"
        assert not slot.active


def test_new_worker_receives_work_and_uses_normal_replacement():
    import time
    from contextlib import closing
    from oeis_learn.workers import Workers
    from worker_fixture import handle

    with closing(Workers(None, solver_workers=1, check_workers=1, handler=handle)) as pool:
        pool.add_worker("check")
        original = pool.slots[-1]
        for i in range(16):
            pool.submit("evaluation", dict(cursor=i, block=False))
        pool.dispatch()
        assert len(original.active) == 8
        deadline = time.monotonic() + 20
        replies = []
        while pool.depth() and time.monotonic() < deadline:
            replies.extend(pool.poll(.1))
        assert len(replies) == 16
        assert sorted(answer for _, _, answer, err in replies if not err) == list(range(16))
        original.process.kill()
        while pool.slots[-1] is original and time.monotonic() < deadline:
            assert not pool.poll(.1)
        assert pool.slots[-1] is not original and pool.slots[-1].lane == "check"
        assert len(pool.slots) == 4


def test_preserve_requested_diagnostics_after_settling(tmp_path, catalog, monkeypatch):
    from contextlib import closing
    from oeis_learn.run import Run
    from oeis_learn.timing import WorkerResources

    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    monkeypatch.setattr(WorkerResources, "cpu_capacity", staticmethod(lambda: 2))
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    with closing(Run(root, tmp_path / "state", "cpu", auto_workers=True)) as run:
        metrics = run.timing.handoffs
        metrics.window_start -= metrics.window_ns
        run.batch()
        assert run.worker_scaler.settled and run.worker_scaler.reason == "budget"
        assert run.timing.handoffs is metrics and metrics.window_ns == 60_000_000_000
        assert run.workers.timing is run.timing


def test_current_writer_restores_policy_across_worker_modes(catalog, tmp_path, monkeypatch):
    from contextlib import closing
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status, restore_allocation
    from oeis_learn.timing import WorkerResources

    monkeypatch.setattr(WorkerResources, "cpu_capacity", staticmethod(lambda: 3))
    root = catalog({"A000001": [(i, i + 100) for i in range(30)],
                    "A000002": [(i, i) for i in range(35)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu", seed=1, fast_workers=1, solver_workers=1, check_workers=1)) as run:
        first, other = next_page(run)
        run.submit(first, "(program (return $index))")
        drain_run(run, learn=False)
        assert run.archive.entry_ids == [other["entry"]]
        run.update_learner(1)
        assert run.writer.version > 0
        version = run.writer.version
        allocation = run.allocation.snapshot()
        assert run.worker_scaler is None
        run.save()
    saved = saved_status(state)
    settings = saved["settings_history"][-1]["settings"]
    assert settings["independent_draw_rate"] == 1.0
    assert settings["discovery_policy"] == allocation["identity"]
    assert "auto_workers" not in settings
    assert [settings[f"{lane}_workers"] for lane in ("fast", "solver", "check")] == [1, 1, 1]
    with pytest.raises(ValueError, match="archive transfer"):
        restore_allocation({"allocation": allocation}, saved, None, archive_transfer=True)
    with closing(Run(root, state, "cpu", auto_workers=True, writer_backend="device",
                     writer_variant="compiled")) as run:
        assert run.worker_scaler.split == (2, 1, 1)
        assert run.writer.version == version and run.allocation.snapshot() == allocation
        assert run.archive.entry_ids == [other["entry"]]
        assert run.writer.sample(*run.encode([other]), [8])
        writer = run.progress()["model_writer"]
        assert (writer["requested"], writer["used"], writer["variant"]) == ("device", "reference", "compiled")
        assert "HIP" in writer["last_fallback"]
        run.save()
    resumed = saved_status(state)
    assert resumed["worker_scaling"]["split"] == [2, 1, 1]
    assert resumed["settings_history"][-1]["settings"]["auto_workers"] is True
    assert resumed["settings_history"][-1]["settings"]["discovery_policy"] == allocation["identity"]
    assert resumed["model_writer"]["used"] == "reference" and resumed["model_writer"]["variant"] == "compiled"
    assert "requested" not in resumed["model_writer"]


def test_check_pressure_includes_time_staged_for_worker_capacity(monkeypatch):
    from contextlib import closing
    from oeis_learn import _native, handoffs
    from oeis_learn.obligations import WorkLedger

    now = 1_000_000
    monkeypatch.setattr(handoffs, "monotonic_ns", lambda: now)
    with closing(_native.Store(":memory:")) as db:
        queue = WorkLedger(db)
        metrics = handoffs.Handoffs()
        queue.observe_waits(metrics)
        queue.submit("fresh-one", b"v", [(0, 3)])
        now += 12_000_000
        # Coalescing a larger request cannot reset the original queue age.
        assert queue.submit("fresh-one", b"v", [(0, 4)])
        now += 18_000_000
        lease = queue.claim("owner")
        job = {"lease": lease}
        metrics.arrival("evaluation", job)
        assert now - metrics.enqueued["evaluation", id(job)] == 30_000_000
        now += 100_000_000
        queue.interrupt(lease)
        now += 2_000_000
        replacement = {"lease": queue.claim("next")}
        metrics.arrival("evaluation", replacement)
        assert now - metrics.enqueued["evaluation", id(replacement)] == 2_000_000
        queue.finish(replacement["lease"])
        queue.submit("review", b"v", [(0, 2)], queue="maintenance")
        now += 20_000_000
        review = {"lease": queue.claim("maintenance")}
        metrics.arrival("evaluation", review)
        assert metrics.enqueued["evaluation", id(review)] == now
        queue.finish(review["lease"])
        queue.observe_waits(None)
        queue.submit("restored", b"v", [(0, 2)])
        now += 60_000_000
        queue.observe_waits(metrics)
        assert metrics.check_waiting == {"restored": now}


def test_settled_scaler_ignores_delayed_capacity_windows(monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import autoscale

    # A late completion may refine service for a recorded window. A second
    # observation must never add another worker or rewrite a settled decision.
    scaler = StartupScaler(4)
    scaler.observe(frame(.90), FREE, pytest.fail)
    scaler.observe(frame(.90), FREE, pytest.fail)
    scaler.observe(frame(.90), FREE, lambda lane: None)
    scaler.observe(frame(), FREE, pytest.fail)
    assert scaler.settled
    before = scaler.report()
    metrics = SimpleNamespace(window_index=10, windows=[], window_start=90_000_000_000, started=0)
    monkeypatch.setattr(autoscale, "WorkerResources", lambda: pytest.fail("sample after settlement"))
    scaler.advance(SimpleNamespace(slots=[], add_worker=pytest.fail), metrics)
    assert scaler.report() == before


def test_service_ends_at_worker_loss_even_if_owner_pauses():
    from collections import Counter, deque
    from oeis_learn.native_workers import Endpoint
    from oeis_learn.workers import Slot, Workers

    endpoint = Endpoint.__new__(Endpoint)
    endpoint.id, endpoint.probe, endpoint.invalid = None, False, False
    endpoint.buffer = deque()
    endpoint.ingest([(7, 8, 125, 75, True, b"", 0, 0, None, (0, 0, None, 0))])
    slot = Slot("check", endpoint, stage="evaluation", opened_ns=1, assigned_at=50,
                serving_at=100, running=True)
    workers = Workers.__new__(Workers)
    workers.timing = None
    assert workers.collect(slot) == ([], True)
    assert workers.collect(slot) == ([], False)
    # Classification still needs the started marker until retirement.
    assert slot.running
    totals = Counter()
    slot.account(totals, 10_000)
    assert totals["service_ns"] == 25
    assert totals["assigned_ns"] == 9950


def demand(lane, wait=25.):
    rows = frame(**{lane: .95}, wait=wait)
    for name, row in rows.items():
        row.update(completed=10 if name == lane else 0, queue_end=3 if name == lane else 0)
        if name != lane:
            row.update(p95_queue_ms=None, median_service_ms=None)
    return rows


def continuing(split=(2, 2, 2), ceiling=16):
    from oeis_learn.autoscale import ContinuingScaler

    scaler = ContinuingScaler(sum(split) - 2, ceiling)
    scaler.restore(dict(scaler.policy(), split=list(split), startup_done=True))
    return scaler


def test_trial_starts_with_startup_grows_first_and_rechecks_moves():
    from oeis_learn.autoscale import ContinuingScaler

    scaler = ContinuingScaler(4, 16)
    events = []
    for _ in range(4):
        scaler.observe(frame(), FREE, pytest.fail, pytest.fail)
    assert scaler.startup.settled and scaler.split == (2, 2, 1)
    for _ in range(2):
        scaler.observe(demand("check"), FREE, events.append, pytest.fail)
    assert events == ["check"] and scaler.split == (2, 2, 2)
    # Leave new capacity a full window. Continuous pressure without any
    # improvement must not keep taking seats from the other stage.
    for _ in range(5):
        scaler.observe(demand("check"), FREE, pytest.fail, pytest.fail)
    assert scaler.split == (2, 2, 2)
    move = lambda a, b: events.append((a, b)) or True
    for _ in range(3):
        scaler.observe(demand("check", wait=10.), FREE, pytest.fail, move)
    assert events[-1] == ("solver", "check") and scaler.split == (2, 1, 3)
    for _ in range(3):
        scaler.observe(demand("solver"), FREE, pytest.fail, move)
    assert events[-1] == ("check", "solver") and scaler.split == (2, 2, 2)


@pytest.mark.parametrize("cause", ["pause", "gc", "storage", "publication", "missing", "loss",
                                   "no_sample", "late", "memory", "busy_donor", "short"])
def test_continuing_sizing_resets_streak_on_disturbance(cause):
    scaler = continuing()
    scaler.observe(demand("check"), FREE, pytest.fail, pytest.fail)
    rows, resources = demand("check"), dict(FREE)
    if cause == "loss":
        rows["solver"]["failures"] = {"worker_loss": 1}
    if cause == "missing":
        del rows["solver"]
    if cause == "no_sample":
        rows["check"]["median_service_ms"] = None
    if cause == "late":
        rows["check"]["p95_collection_ms"] = 900.
    if cause == "memory":
        resources["minimum_available_bytes"] = None
    if cause == "busy_donor":
        rows["solver"].update(assigned_worker_s=9., queue_end=12)
    if cause == "short":
        rows["check"]["seconds"] = .5
    disturbed = cause if cause in {"gc", "pause", "storage", "publication"} else None
    scaler.observe(rows, resources, pytest.fail, pytest.fail, disturbed=disturbed)
    scaler.observe(demand("check"), FREE, pytest.fail, pytest.fail)
    assert scaler.split == (2, 2, 2)
    scaler.observe(demand("check"), FREE, pytest.fail, lambda a, b: False)
    assert scaler.split == (2, 2, 2) and scaler.report()["windows"][-1]["reason"] == "no_idle_owner"


def test_continuing_sizing_preserves_budget_caps_and_manual_settings():
    from oeis_learn.autoscale import ContinuingScaler
    from oeis_learn.run import Run

    for split in ((2, 1, 2), (2, 5, 16)):
        scaler = continuing(split)
        for _ in range(6):
            scaler.observe(demand("check"), FREE, pytest.fail, pytest.fail)
        assert scaler.split == split
    with pytest.raises(ValueError):
        ContinuingScaler(5, 28)
    with pytest.raises(ValueError):
        Run(None, None, "cpu", worker_trial=16, solver_workers=1)
    with pytest.raises(ValueError):
        Run(None, None, "cpu", worker_trial=16, auto_workers=True, solver_workers=1)
    with pytest.raises(ValueError):
        continuing((2, 20, 8))


def test_trial_moves_restore_the_effective_split_without_a_false_settings_period(tmp_path, catalog, monkeypatch):
    from oeis_learn.run import Run
    from oeis_learn.timing import WorkerResources

    monkeypatch.setattr(WorkerResources, "cpu_capacity", staticmethod(lambda: 4))
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", auto_workers=True, worker_trial=16) as run:
        scaler = run.worker_scaler
        for _ in range(4):
            scaler.observe(frame(), FREE, pytest.fail, pytest.fail)
        for wait in (25., 25., 25., 10., 10.):
            scaler.observe(demand("check", wait), FREE, run.workers.add_worker, run.workers.transfer_idle)
        run.scale_workers()
        assert run.check_workers == 3 and run.solver_workers == 1
        periods = list(run.settings_history)
        run.save()
    with Run(root, dest, "cpu", auto_workers=True, worker_trial=16) as run:
        assert run.worker_scaler.split == (2, 1, 3)
        assert run.settings_history == periods
        assert sum(slot.lane == "check" for slot in run.workers.slots) == 3
    with Run(root, dest, "cpu", solver_workers=2, check_workers=1) as run:
        assert run.worker_scaler is None and run.check_workers == 1
        assert run.settings_history[-1]["settings"] != periods[-1]["settings"]
