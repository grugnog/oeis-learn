"""Save timing, shutdown and pending work across checkpoint boundaries."""

import copy
import json
from contextlib import closing
from functools import partial
from types import SimpleNamespace

import pytest
import torch

from fixtures.drivers import drain_run, next_page
from oeis_learn.attribution import origin
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.run import Run
from oeis_learn.state import RecoveryPoints, saved_status


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, n):
        self.now += n


@pytest.fixture
def stall_timer(monkeypatch):
    from oeis_learn import timing

    calls = []
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setattr(timing, "faulthandler", SimpleNamespace(
        dump_traceback_later=calls.append,
        cancel_dump_traceback_later=lambda: calls.append("cancel"),
    ))
    return calls


def test_hourly_save_pauses_stall_timer_and_reports_phases(catalog, tmp_path, stall_timer, monkeypatch, capsys):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest, clock = tmp_path / "state", Clock()
    with closing(Run(root, dest, "cpu", clock=clock)) as run, run.timing.watch_stalls():
        capture = run.capture

        def slow_capture():
            assert stall_timer == [10, "cancel"]
            clock.advance(40)
            return capture()

        monkeypatch.setattr(run, "capture", slow_capture)
        clock.advance(3600)
        assert run.maybe_save()
        assert stall_timer == [10, "cancel", 10]
        run.report()
        assert stall_timer[-2:] == [10, 10]
        assert not run.finish(saved=True)
        assert stall_timer[-1] == "cancel"
    assert stall_timer == [10, "cancel", 10, 10, "cancel"]
    logs = capsys.readouterr()
    assert json.loads(logs.out)["save_generation"] == 1
    messages = [line for line in logs.err.splitlines() if line.startswith("checkpoint generation=1 ")]
    for phase in ("publish", "pack_parents", "serialize_bundle", "commit_generation", "complete"):
        assert any(f"phase={phase} " in line for line in messages)
    saved = saved_status(dest)
    assert saved["discovery_clock"]["save_stalls"] == 40
    assert "coordinator_timing" not in saved


def test_failed_checkpoint_preserves_exception_and_stall_timer_scope(catalog, tmp_path, stall_timer, monkeypatch, capsys):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "state"
    with closing(Run(root, dest, "cpu")) as run, run.timing.watch_stalls():
        def fail(*args):
            assert stall_timer == [10, "cancel"]
            raise OSError("failed bundle")

        monkeypatch.setattr(run.archive, "publish", fail)
        with pytest.raises(OSError, match="failed bundle"):
            run.save()
        assert stall_timer == [10, "cancel", 10]
    assert stall_timer[-1] == "cancel"
    logs = capsys.readouterr()
    assert "phase=failed " in logs.err and "phase=complete " not in logs.err
    assert not logs.out


def test_run_deadline_and_hourly_save_share_one_generation(catalog, tmp_path, monkeypatch):
    from oeis_learn import cli, run as run_module

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "timed"
    clock = Clock()
    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(run_module, "Run", partial(Run, clock=clock))
    monkeypatch.setattr(run_module.signal, "signal", lambda *_: None)
    completed = []

    def batch(run):
        completed.append([job["cursor"] for _, job in run.workers.pending()])
        run.submit(next_page(run)[0], "(program (return $index))")
        clock.advance(3600 if len(completed) == 1 else 5)

    publish = CurrentArchive.publish

    def write(archive, *args, **kwargs):
        clock.advance(2)
        return publish(archive, *args, **kwargs)

    monkeypatch.setattr(Run, "batch", batch)
    monkeypatch.setattr(CurrentArchive, "publish", write)
    args = ["run", "--catalog", str(root), "--state", str(dest), "--device", "cpu", "--run-seconds"]
    assert cli.main([*args, "3601", "--proposal-batch-size", "8"]) == 0
    first = saved_status(dest)
    assert (first["save_generation"], first["elapsed_seconds"]) == (1, 3602)
    assert first["proposal_batch_size"] == 8

    clock.advance(9000)
    assert cli.main([*args, "5"]) == 0
    second = saved_status(dest)
    assert (second["save_generation"], second["elapsed_seconds"]) == (2, 3609)
    assert second["proposal_batch_size"] == 64
    assert first["discovery_clock"]["active_seconds"] == 3602
    assert second["discovery_clock"]["active_seconds"] == 3609
    assert second["discovery_clock"]["save_stalls"] == 4
    assert completed == [[], [1]]
    with Run(root, dest, "cpu", clock=clock) as resumed:
        assert [job["cursor"] for _, job in resumed.workers.pending()] == [1, 2]


def test_clean_stop_persists_timeout_collected_after_hourly_save(catalog, tmp_path, monkeypatch, capsys):
    from oeis_learn import cli, run as runner
    from oeis_learn.workers import Workers
    from worker_fixture import solver_stall

    root = catalog({"A000001": [(0, 9), (1, 9)]})
    dest, clock = tmp_path / "state", Clock()
    active = []

    def batch(run):
        prompt, = next_page(run)
        run.ordinal = 1
        run.workers.submit("solver", dict(
            cursor=1, prompt=prompt, origin=origin("model"), model_version=0, structure="(program (return (param.get p0)))",
            subset=[0], stop_at="before_query",
        ))
        active.append(run)
        clock.advance(3600)

    write_bundle = CurrentArchive.publish

    def write(archive, *args, **kwargs):
        if archive.generation == 0:
            pool = active[0].workers
            pool.dispatch()
            slot = next(slot for slot in pool.slots if slot.lane == "solver")
            slot.process.join(timeout=8)
            assert not slot.process.is_alive()
            clock.advance(2)
        return write_bundle(archive, *args, **kwargs)

    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(Run, "batch", batch)
    # The in-process CLI must leave the test runner's interrupt handlers intact.
    monkeypatch.setattr(runner.signal, "signal", lambda *_: None)
    monkeypatch.setattr(runner, "Run", partial(Run, clock=clock))
    monkeypatch.setattr(runner, "Workers", partial(Workers, handler=solver_stall))
    monkeypatch.setattr(CurrentArchive, "publish", write)
    monkeypatch.setenv("OEIS_TEST_READY", str(tmp_path / "started"))
    assert cli.main(["run", "--catalog", str(root), "--state", str(dest), "--device", "cpu",
                     "--run-seconds", "3601", "--solver-fit-seconds", "0.1",
                     "--solver-workers", "1", "--check-workers", "1"]) == 0
    live = json.loads(capsys.readouterr().out.splitlines()[-1])
    durable = saved_status(dest)
    assert live["worker_failures"] == durable["worker_failures"] == 1
    assert live["timeout_receipts"] == durable["timeout_receipts"]
    with closing(Run(root, dest, "cpu", solver_workers=1, check_workers=1)) as resumed:
        assert not resumed.workers.pending() and resumed.worker_failures == 1


@pytest.mark.parametrize("entrypoint", ["cli", "context"])
def test_clean_stop_reconciles_solver_expiry_before_final_save(
    catalog, tmp_path, monkeypatch, entrypoint, stall_timer, capsys,
):
    from oeis_learn import cli, run as runner
    from oeis_learn.workers import Workers
    from worker_fixture import solver_stall

    root = catalog({f"A{i:06d}": [(n, i) for n in range(24)] for i in (9, 16, 25)})
    dest, clock = tmp_path / "state", Clock()
    active = []
    # The CLI arms the timer on entry and on the first progress report.
    expected_timer = [10, 10, "cancel"] if entrypoint == "cli" else []

    def batch(run):
        for cursor, prompt in enumerate(next_page(run), 1):
            run.ordinal = cursor
            run.workers.submit("solver", dict(cursor=cursor, prompt=prompt, subset=[0], origin=origin("model"), model_version=0,
                structure="(program (return (param.get p0)))",
                stop_at="before_query" if cursor == 1 else None))
        active.append(run)
        clock.advance(1)

    write_bundle = CurrentArchive.publish
    quiesce = Workers.quiesce

    def stop(pool):
        assert stall_timer == expected_timer
        pool.dispatch()
        solver = next(slot for slot in pool.slots if slot.lane == "solver")
        solver.process.join(timeout=8)
        assert not solver.process.is_alive()
        assert (tmp_path / "started").exists()
        return quiesce(pool)

    def write(archive, *args, **kwargs):
        assert not active[0].workers.slots
        assert stall_timer == expected_timer
        return write_bundle(archive, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Workers, "quiesce", stop)
        patch.setattr(runner, "Workers", partial(Workers, handler=solver_stall))
        patch.setattr(CurrentArchive, "publish", write)
        patch.setenv("OEIS_TEST_READY", str(tmp_path / "started"))
        if entrypoint == "cli":
            patch.setattr(cli, "time", SimpleNamespace(monotonic=clock))
            patch.setattr(runner.signal, "signal", lambda *_: None)
            patch.setattr(runner, "Run", partial(Run, clock=clock))
            patch.setattr(Run, "batch", batch)
            assert cli.main(["run", "--catalog", str(root), "--state", str(dest), "--device", "cpu",
                             "--run-seconds", "1", "--solver-fit-seconds", "0.1",
                             "--solver-workers", "1", "--check-workers", "1"]) == 0
        else:
            with Run(root, dest, "cpu", clock=clock, solver_fit_seconds=0.1,
                     solver_workers=1, check_workers=1) as run:
                batch(run)

    logs = capsys.readouterr()
    assert logs.err.count("phase=complete ") == 1
    assert stall_timer == expected_timer
    if entrypoint == "cli":
        final = json.loads(logs.out.splitlines()[-1])
        assert final["save_generation"] == 1 and "shutdown_timing" in final
    durable = saved_status(dest)
    receipt, = durable["timeout_receipts"]
    assert durable["worker_failures"] == 1 and durable["pending_by_stage"]["solver"] == 2
    assert receipt["attempt"]["cursor"] == 1 and receipt["cause"] == "solver_wall_timeout"
    with closing(Run(root, dest, "cpu", solver_workers=1, check_workers=1)) as resumed:
        assert [(stage, job["cursor"]) for stage, job in resumed.workers.pending()] == [
            ("solver", 2), ("solver", 3)]
        drain_run(resumed)
        assert resumed.archive.entry_ids == ["A000016", "A000025"]
        assert resumed.worker_failures == 1


def test_timed_run_resumes_buffer_and_random_choices(catalog, tmp_path, monkeypatch):
    from oeis_learn import cli, run as run_module
    from oeis_learn.workers import Workers

    root = catalog({f"A{i:06}": [(n, n) for n in range(4)] for i in range(1, 25)})
    dest, clock = tmp_path / "draw-rate", Clock()
    batch = Run.batch
    previous_jobs, saved_rng = [], None

    def one_page(run):
        nonlocal previous_jobs, saved_rng
        assert run.workers.pending() == previous_jobs
        if saved_rng is not None:
            assert run.decoded_pages and run.rng.getstate() == saved_rng
            prompts = [p["entry"] for p, _ in run.decoded_pages[0]]
            expected = prompts
        batch(run)
        jobs = run.workers.pending()
        if saved_rng is not None:
            new = jobs[len(previous_jobs):]
            assert [j["prompt"]["entry"] for _, j in new if j["proposal_source"] == "independent"] == expected
        previous_jobs, saved_rng = jobs, run.rng.getstate()
        clock.advance(1)

    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(run_module, "Run", partial(Run, seed=13, clock=clock))
    monkeypatch.setattr(run_module.signal, "signal", lambda *_: None)
    monkeypatch.setattr(Workers, "dispatch", lambda self: None)
    monkeypatch.setattr(Run, "batch", one_page)
    args = ["run", "--catalog", str(root), "--state", str(dest), "--device", "cpu", "--run-seconds", "1"]
    for generation in range(1, 4):
        assert cli.main(args) == 0
        summary = saved_status(dest)
        assert (summary["save_generation"], summary["independent_draw_rate"]) == (generation, 1.0)
        assert summary["proposal_sources"]["model"]["submitted"] == generation * 8


@pytest.mark.parametrize("hourly", [False, True])
def test_version_zero_restore(catalog, tmp_path, hourly):
    root = catalog({"A000001": [(i, 1) for i in range(12)]})
    dest = tmp_path / "run"
    clock = Clock()
    with Run(root, dest, "cpu", seed=71, clock=clock) as r:
        initial = copy.deepcopy(r.encoder.state_dict())
        prompt = next_page(r)[0]
        r.counts.update([(prompt["entry"], 3)])
        from oeis_learn.retained import Parents

        parent = Parents()
        parent.add(
            dict(
                structure="(program (return $index))",
                assignment=[],
                score=dict(
                    exact=1, mean_error=5/6, error_ratio=["5", "6"], match_mask=[False, True] + [False] * 4,
                    errors=[1, 0, 1, 1, 1, 1]
                ),
            )
        )
        r.parents[prompt["entry"]] = parent
        r.submit(prompt, "(program (return $index))")
        rng = r.rng.getstate()
        clock.advance(3601 if hourly else 10)
        if hourly:
            r.maybe_save()
            assert saved_status(dest)["model_version"] == 0
    saved = saved_status(dest)
    assert saved["model_version"] == 0 and saved["sequences_solved"] == 0
    with Run(root, dest, "cpu", clock=clock) as r:
        assert (
            r.writer.version == 0
            and not r.archive.examples
            and not r.learner.optimizer.state
        )
        assert r.cursor == "A000001" and r.rng.getstate() == rng
        assert (
            r.counts.snapshot() == {"A000001": 3}
            and r.parents["A000001"].choice_records() == parent.choice_records()
        )
        assert [(s, j["cursor"]) for s, j in r.workers.pending()] == [("fast", 1)]
        for k, v in initial.items():
            torch.testing.assert_close(r.encoder.state_dict()[k], v)


def test_elapsed_includes_both_durable_writes_once(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    dest = tmp_path / "run"
    clock = Clock()
    with monkeypatch.context() as patch:
        install = RecoveryPoints._install

        def delayed_install(self, path, **kwargs):
            result = install(self, path, **kwargs)
            clock.advance({"learner": 7, "work": 3}[path.name])
            return result

        patch.setattr(RecoveryPoints, "_install", delayed_install)
        with Run(root, dest, "cpu", clock=clock) as r:
            prompt = next_page(r)[0]
            r.submit(prompt, "(program (return $index))")
            drain_run(r)
            clock.advance(50)
    for _ in range(2):
        clock.advance(9000)
        s = saved_status(dest)
        assert s["discovery_clock"]["active_seconds"] == 60 and s["new_full_solves_per_hour"] == 60
        with Run(root, dest, "cpu", clock=clock) as r:
            assert r.progress()["discovery_clock"]["active_seconds"] == 60
            assert r.progress()["new_full_solves_per_hour"] == 60
            assert r.writer.version == 1 and r.learner.optimizer.state


def test_periodic_current_save_restores_last_step_after_uncommitted_update(catalog, tmp_path):
    import json
    from oeis_learn.state import saved_status
    from oeis_learn.run import Run

    clock = Clock()
    root = catalog({"A000001": [(i, i + (i == 9)) for i in range(24)],
                    "A000002": [(i, i) for i in range(30)]})
    state = tmp_path / "new"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1, clock=clock,
                   training_batch_size=8)
    run = Run(root, state, "cpu", seed=3, **options)
    try:
        prompt = json.loads(run.reader.prompt("A000001"))
        run.submit(prompt, "(program (return $index))")
        drain_run(run)
        clock.advance(3601)
        assert run.maybe_save()
        assert saved_status(state)["sequences_solved"] == 1
        sealed = run.archive.publisher.verify()
        version = run.writer.version
        run.update_learner(1)
        assert run.writer.version == version + 1
    finally:
        run.close()
    with Run(root, state, "cpu", **options) as resumed:
        assert resumed.writer.version == version and resumed.archive.publisher.verify() == sealed
        resumed.update_learner(1)
        assert resumed.writer.version == version + 1
    assert saved_status(state)["save_generation"] == 2


def test_clean_stop_settles_pending_hourly_save_once(catalog, tmp_path, stall_timer, capsys):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest, clock = tmp_path/"study", Clock()
    with closing(Run(root, dest, "cpu", clock=clock)) as run, run.timing.watch_stalls():
        run.save()
        clock.advance(3601)
        assert run.maybe_save()
        item = run.timing.publications[-1]
        assert item["outcome"] == "pending"
        assert run.archive.generation == 1 and run.archive.admission_generation == 2
        assert not run.finish(saved=True)
        assert stall_timer[-1] == "cancel"
        assert item["outcome"] == "complete" and item["settled_ns"] >= item["end_ns"]
        assert item["settle_ns"] > 0
        counters = run.timing.counters
        parts = sum(counters[f"settle_{name}_ns"] for name in ("recheck", "training", "export", "commit", "retire"))
        assert parts > 0 and parts + counters["checkpoint_wait_ns"] == counters["checkpoint_settle_ns"]
        assert counters["checkpoint_settle_ns"] <= item["settle_ns"]
        assert run.archive.points.pending is None
        assert run.archive.generation == 2 and "pending_generation" not in run.progress()
        assert len(run.timing.publications) == 2
    assert saved_status(dest)["save_generation"] == 2
    lines = [line for line in capsys.readouterr().err.splitlines() if "checkpoint generation=2 " in line]
    assert "phase=pending " in lines[-2] and "phase=complete " in lines[-1]


def test_post_commit_update_and_settlement_cost_are_distinct():
    from oeis_learn.timing import CoordinatorTiming
    timing = CoordinatorTiming("summary")
    with timing.checkpoint(2, trigger="periodic"):
        timing.capture_pending = True
    timing.optimizer_returned()
    row = timing.publications[-1]
    assert row["overlap_updates"] == 1 and row["next_update_ns"] is None
    timing.counters["export_written_bytes"] += 11
    timing.committed(2)
    timing.settled_checkpoint("complete", row["end_ns"])
    assert row["export_bytes"] == 11 and row["next_update_ns"] is None
    timing.optimizer_returned()
    assert row["end_ns"] <= row["commit_ns"] <= row["settled_ns"] <= row["next_update_ns"]


def test_final_periodic_settlement_is_durable(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest, clock = tmp_path/"study", Clock()
    with closing(Run(root, dest, "cpu", clock=clock)) as run:
        run.save()
        clock.advance(3601)
        assert run.maybe_save()
        original = run.archive.settle_checkpoint
        def slow(**kwargs):
            if run.archive.points.pending is not None:
                clock.advance(7)
            return original(**kwargs)
        monkeypatch.setattr(run.archive, "settle_checkpoint", slow)
        run.finish(saved=True)
        assert run.archive.points.clock_at_commit is None
        assert saved_status(dest)["discovery_clock"]["save_stalls"] == run.save_stalls == 7
