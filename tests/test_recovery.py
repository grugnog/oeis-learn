import json
import copy
import pickle
import sqlite3
import struct

import pytest
import torch

from fixtures.queues import waiting
from oeis_learn import state
from oeis_learn.run import Run
from oeis_learn.state import saved_status


def test_reference_resume_and_unsupported_batch_preserve_existing_publication(catalog, tmp_path, monkeypatch):
    from oeis_learn.writer import Writer

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 22)})
    path = tmp_path / "state"
    with Run(root, path, "cpu", seed=64) as run:
        run.save()
    publication = saved_status(path)
    with Run(root, path, "cpu", writer_backend="device") as run:
        run.decode_pages()
        assert run.progress()["model_writer"]["used"] == "reference"
        assert "HIP" in run.progress()["model_writer"]["last_fallback"]
    assert "requested" not in saved_status(path)["model_writer"]
    monkeypatch.setattr(Writer, "unsupported_device_batch", lambda *_: "unsupported test batch")
    with Run(root, path, "cpu", writer_backend="device") as run:
        # Existing buffered pages are consumed by the original release path.
        assert run.decoded_pages and run.writer.version == publication["model_version"]
        run.decoded_pages.clear()
        run.decode_pages()
        assert run.progress()["model_writer"]["last_fallback"] == "unsupported test batch"
    with Run(root, path, "cpu") as run:
        assert run.progress()["model_writer"]["requested"] == "reference"
        assert run.decoded_pages


def test_unsafe_writer_error_does_not_commit_advanced_catalog(catalog, tmp_path, monkeypatch):
    from oeis_learn import cli, run as run_module
    from oeis_learn.writer import Writer

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 20)})
    path = tmp_path / "state"
    with Run(root, path, "cpu", seed=64):
        pass
    first = saved_status(path)
    calls = []

    def fail(self, memory, padding, budgets, meter=None):
        torch.rand(4)
        calls.append(tuple(budgets))
        raise RuntimeError("simulated unsafe accelerator failure")

    monkeypatch.setattr(Writer, "unsupported_device_batch", lambda *_: None)
    monkeypatch.setattr(Writer, "_sample_device", fail)
    monkeypatch.setattr(run_module.signal, "signal", lambda *_: None)
    code = cli.main(["run", "--catalog", str(root), "--state", str(path), "--device", "cpu",
                     "--writer-backend", "device", "--run-seconds", "20"])
    assert code == 1 and calls
    assert saved_status(path)["checkpoint_digest"] == first["checkpoint_digest"]
    with Run(root, path, "cpu") as run:
        assert run.cursor == "" and not run.decoded_pages
        run.decode_pages()
        assert len(run.decoded_pages[0]) == 8


def test_compact_export_requires_the_exact_completed_publication(catalog, tmp_path, monkeypatch):
    from contextlib import closing

    from oeis_learn.state import Archive, open_reader, validate_model_publication

    root = catalog({"A000001": [(0, 0), (1, 1)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu") as run:
        run.save()
        run.writer.version += 1
    first, second = [state / f"model-{n:08d}.pt" for n in (1, 2)]
    stale = torch.load(second, weights_only=True)
    with closing(open_reader(state)) as db:
        assert validate_model_publication(db, stale)["generation"] == 2
    second.write_bytes(b"incomplete compact write")
    with pytest.raises((ValueError, RuntimeError, pickle.UnpicklingError)):
        torch.load(second, weights_only=True)
    # An incomplete generation is never a source. Recovery rolls it back and
    # can reuse its generation and model version with a different digest.
    with sqlite3.connect(state / "archive.sqlite") as db:
        db.execute("UPDATE generations SET summary=NULL WHERE id=2")
    with closing(open_reader(state)) as db, pytest.raises(ValueError, match="no completed publication"):
        validate_model_publication(db, stale)
    first.unlink()  # Recovery is independent of the optional scoring companion.

    def fail(*_):
        raise OSError("forced optional export failure")

    with monkeypatch.context() as patch:
        patch.setattr(Archive, "export_model", fail)
        with Run(root, state, "cpu") as run:
            run.writer.version += 1
            with torch.no_grad():
                next(run.writer.parameters()).add_(0.25)
    assert saved_status(state)["save_generation"] == 2
    with closing(open_reader(state)) as db, pytest.raises(ValueError, match="differs from its completed publication"):
        validate_model_publication(db, stale)
    with Run(root, state, "cpu") as run:
        assert run.writer.version == 1
    newest = torch.load(state / "model-00000003.pt", weights_only=True)
    with closing(open_reader(state)) as db:
        assert validate_model_publication(db, newest)["checkpoint_digest"] == saved_status(state)["checkpoint_digest"]
        tensor = next(t for t in newest["writer"].values() if t.is_floating_point())
        tensor.view(torch.uint8).reshape(-1)[3].bitwise_xor_(0x80)
        assert torch.isfinite(tensor).all()
        with pytest.raises(ValueError, match="compact weights lack a matching publication digest"):
            validate_model_publication(db, newest)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, n):
        self.now += n


@pytest.fixture
def stall_timer(monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import timing

    calls = []
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setattr(timing, "faulthandler", SimpleNamespace(
        dump_traceback_later=calls.append,
        cancel_dump_traceback_later=lambda: calls.append("cancel"),
    ))
    return calls


def test_hourly_save_pauses_stall_timer_and_reports_phases(catalog, tmp_path, stall_timer, monkeypatch, capsys):
    from contextlib import closing

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest, clock = tmp_path / "state", Clock()
    with closing(Run(root, dest, "cpu", clock=clock)) as run, run.timing.watch_stalls():
        capture = run.archive.capture_loops

        def slow_capture(probes):
            assert stall_timer == [10, "cancel"]
            clock.advance(40)
            return capture(probes)

        monkeypatch.setattr(run.archive, "capture_loops", slow_capture)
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
    for phase in ("capture_loops", "pack_parents", "serialize_bundle", "commit_generation", "complete"):
        assert any(f"phase={phase} " in line for line in messages)
    saved = saved_status(dest)
    assert saved["discovery_clock"]["save_stalls"] == 40
    assert "coordinator_timing" not in saved


def test_failed_checkpoint_preserves_exception_and_stall_timer_scope(catalog, tmp_path, stall_timer, monkeypatch, capsys):
    from contextlib import closing

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "state"
    with closing(Run(root, dest, "cpu")) as run, run.timing.watch_stalls():
        def fail(*args):
            assert stall_timer == [10, "cancel"]
            raise OSError("failed bundle")

        monkeypatch.setattr(run.archive, "write_bundle", fail)
        with pytest.raises(OSError, match="failed bundle"):
            run.save()
        assert stall_timer == [10, "cancel", 10]
    assert stall_timer[-1] == "cancel"
    logs = capsys.readouterr()
    assert "phase=failed " in logs.err and "phase=complete " not in logs.err
    assert not logs.out


def test_run_deadline_and_hourly_save_share_one_generation(catalog, tmp_path, monkeypatch):
    from functools import partial
    from types import SimpleNamespace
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
        run.submit(run.page()[0], "(program (return $index))")
        clock.advance(3600 if len(completed) == 1 else 5)

    publish = state.Archive.write_bundle

    def write(archive, *args):
        clock.advance(2)
        return publish(archive, *args)

    monkeypatch.setattr(Run, "batch", batch)
    monkeypatch.setattr(state.Archive, "write_bundle", write)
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
    import json
    from contextlib import closing
    from functools import partial
    from types import SimpleNamespace
    from oeis_learn import cli, run as runner
    from oeis_learn.workers import Workers
    from worker_fixture import solver_stall

    root = catalog({"A000001": [(0, 9), (1, 9)]})
    dest, clock = tmp_path / "state", Clock()
    active = []

    def batch(run):
        prompt, = run.page()
        run.ordinal = 1
        run.workers.submit("solver", dict(
            cursor=1, prompt=prompt, structure="(program (return (param.get p0)))",
            subset=[0], stop_at="before_query",
        ))
        active.append(run)
        clock.advance(3600)

    write_bundle = state.Archive.write_bundle

    def write(archive, *args):
        if archive.generation == 0:
            pool = active[0].workers
            pool.dispatch()
            slot = next(slot for slot in pool.slots if slot.lane == "solver")
            slot.process.join(timeout=8)
            assert not slot.process.is_alive()
            clock.advance(2)
        return write_bundle(archive, *args)

    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(Run, "batch", batch)
    # The in-process CLI must leave the test runner's interrupt handlers intact.
    monkeypatch.setattr(runner.signal, "signal", lambda *_: None)
    monkeypatch.setattr(runner, "Run", partial(Run, clock=clock))
    monkeypatch.setattr(runner, "Workers", partial(Workers, handler=solver_stall))
    monkeypatch.setattr(state.Archive, "write_bundle", write)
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
def test_clean_stop_reconciles_solver_expiry_during_final_save(
    catalog, tmp_path, monkeypatch, entrypoint, stall_timer, capsys,
):
    from contextlib import closing
    from functools import partial
    from types import SimpleNamespace

    from oeis_learn import cli, run as runner
    from oeis_learn.workers import Workers
    from worker_fixture import solver_stall

    root = catalog({f"A{i:06d}": [(n, i) for n in range(24)] for i in (9, 16, 25)})
    dest, clock = tmp_path / "state", Clock()
    active = []
    # The CLI arms the timer on entry and on the first progress report.
    expected_timer = [10, 10, "cancel"] if entrypoint == "cli" else []

    def batch(run):
        for cursor, prompt in enumerate(run.page(), 1):
            run.ordinal = cursor
            run.workers.submit("solver", dict(cursor=cursor, prompt=prompt, subset=[0],
                structure="(program (return (param.get p0)))",
                stop_at="before_query" if cursor == 1 else None))
        active.append(run)
        clock.advance(1)

    write_bundle = state.Archive.write_bundle

    def write(archive, *args):
        # Neither publication nor the drain between them may rearm it.
        assert stall_timer == expected_timer
        if archive.generation == 0:
            pool = active[0].workers
            pool.dispatch()
            solver = next(slot for slot in pool.slots if slot.lane == "solver")
            solver.process.join(timeout=8)
            assert not solver.process.is_alive()
            assert (tmp_path / "started").exists()
        return write_bundle(archive, *args)

    with monkeypatch.context() as patch:
        patch.setattr(runner, "Workers", partial(Workers, handler=solver_stall))
        patch.setattr(state.Archive, "write_bundle", write)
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
    assert logs.err.count("phase=complete ") == 2
    assert stall_timer == expected_timer
    if entrypoint == "cli":
        final = json.loads(logs.out.splitlines()[-1])
        assert final["save_generation"] == 2 and "shutdown_timing" in final
    durable = saved_status(dest)
    receipt, = durable["timeout_receipts"]
    assert durable["worker_failures"] == 1 and durable["pending_by_stage"]["solver"] == 2
    assert receipt["attempt"]["cursor"] == 1 and receipt["cause"] == "solver_wall_timeout"
    with closing(Run(root, dest, "cpu", solver_workers=1, check_workers=1)) as resumed:
        assert [(stage, job["cursor"]) for stage, job in resumed.workers.pending()] == [
            ("solver", 2), ("solver", 3)]
        resumed.drain()
        assert resumed.archive.entry_ids == ["A000016", "A000025"]
        assert resumed.worker_failures == 1


def test_timed_run_resumes_buffer_and_random_choices(catalog, tmp_path, monkeypatch):
    from functools import partial
    from types import SimpleNamespace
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
        prompt = r.page()[0]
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
        original_bundle = state.Archive.write_bundle
        original_commit = state.Archive.commit_generation

        def bundle(self, *args):
            result = original_bundle(self, *args)
            clock.advance(7)
            return result

        def commit(self, *args):
            original_commit(self, *args)
            clock.advance(3)

        patch.setattr(state.Archive, "write_bundle", bundle)
        patch.setattr(state.Archive, "commit_generation", commit)
        with Run(root, dest, "cpu", clock=clock) as r:
            prompt = r.page()[0]
            r.submit(prompt, "(program (return $index))")
            r.drain()
            clock.advance(50)
    for _ in range(2):
        clock.advance(9000)
        s = saved_status(dest)
        assert s["elapsed_seconds"] == 60 and s["new_full_solves_per_hour"] == 60
        with Run(root, dest, "cpu", clock=clock) as r:
            assert r.progress()["elapsed_seconds"] == 60
            assert r.progress()["new_full_solves_per_hour"] == 60
            assert r.writer.version == 1 and r.learner.optimizer.state


@pytest.mark.parametrize("crash", ["before_pointer", "before_timing", "after_timing"])
def test_interrupted_publication(catalog, tmp_path, monkeypatch, crash):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as r:
        pass
    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        original = state.Archive.complete_generation

        def fail(*args):
            if crash == "after_timing":
                original(*args)
            raise InterruptedError("power loss")

        name = (
            "commit_generation" if crash == "before_pointer" else "complete_generation"
        )
        patch.setattr(state.Archive, name, fail)
        with Run(root, dest, "cpu") as r:
            prompt = r.page()[0]
            r.submit(prompt, "(program (return $index))")
            r.drain()
    expected = int(crash == "after_timing")
    assert saved_status(dest)["sequences_solved"] == expected
    for _ in range(2):
        with Run(root, dest, "cpu") as r:
            assert len(r.archive.examples) == expected
            assert r.writer.version == expected
            assert (
                r.archive.db.execute("SELECT count(*) FROM discoveries").fetchone()[0]
                == expected
            )


@pytest.mark.parametrize(
    "damage", ["missing", "corrupt", "newer", "permission", "contents"]
)
def test_validate_before_fallback(catalog, tmp_path, damage, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as r:
        pass
    with Run(root, dest, "cpu") as r:
        r.submit(r.page()[0], "(program (return $index))")
        r.drain()
    bundle = sorted(dest.glob("generation-*.pt"))[-1]
    if damage == "missing":
        bundle.unlink()
    elif damage == "corrupt":
        bundle.write_bytes(bundle.read_bytes()[:50])
    elif damage == "newer":
        with bundle.open("r+b") as f:
            f.seek(len(state.MAGIC))
            f.write(struct.pack(">I", state.FORMAT + 1))
    elif damage == "contents":
        # A valid, checksummed, supported format with incompatible weights must
        # survive too. Shape validation is part of selection, before cleanup.
        import hashlib

        with bundle.open("rb") as f:
            header = f.read(len(state.MAGIC) + 4)
            import io

            data = torch.load(io.BytesIO(f.read()), weights_only=True)
        data["learner"]["encoder"] = {}
        with bundle.open("wb") as f:
            f.write(header)
            stream = io.BytesIO()
            torch.save(data, stream)
            f.write(stream.getvalue())
        with sqlite3.connect(dest / "archive.sqlite") as db:
            db.execute(
                "UPDATE generations SET digest=? WHERE id=2",
                (hashlib.sha256(bundle.read_bytes()).hexdigest(),),
            )
    else:

        def denied(self, *args):
            raise PermissionError("uncertain read")

        monkeypatch.setattr(state.Archive, "read_bundle", denied)
    if damage in ("missing", "corrupt", "contents"):
        with Run(root, dest, "cpu") as r:
            assert r.archive.generation == 1 and r.writer.version == 0
            assert not r.archive.examples
        assert saved_status(dest)["sequences_solved"] == 0
    else:
        before = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
        with pytest.raises((ValueError, PermissionError)):
            Run(root, dest, "cpu")
        assert saved_status(dest)["sequences_solved"] == 1
        assert before == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}


def test_metadata_change_and_unknown_archive_preserve_state(
    catalog, tmp_path, monkeypatch
):
    root = catalog({"A000001": [(i, i) for i in range(3)]})
    dest = tmp_path / "run"
    monkeypatch.setenv("OEIS_CODE_REVISION", "first")
    with Run(root, dest, "cpu"):
        pass
    monkeypatch.setenv("OEIS_CODE_REVISION", "second")
    with Run(root, dest, "cpu") as r:
        assert r.metadata[-1]["code_revision"] == "second"
    monkeypatch.delenv("OEIS_CODE_REVISION")
    monkeypatch.delenv("OEIS_IMAGE_DIGEST", raising=False)
    with Run(root, dest, "cpu"):
        pass
    with sqlite3.connect(dest / "archive.sqlite") as db:
        db.execute("PRAGMA user_version=999")
    bundles = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    with pytest.raises(ValueError, match="unsupported"):
        Run(root, dest, "cpu")
    assert bundles == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}


def test_unpublished_first_generation_and_concurrent_status(
    catalog, tmp_path, monkeypatch
):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    observed = []

    def inspect_then_interrupt(self, n, summary):
        observed.append(saved_status(dest))
        raise InterruptedError("before completion marker")

    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        patch.setattr(state.Archive, "complete_generation", inspect_then_interrupt)
        with Run(root, dest, "cpu") as r:
            r.submit(r.page()[0], "(program (return $index))")
            r.drain()
    assert observed == [{"save_generation": None}]
    with Run(root, dest, "cpu") as r:
        assert (
            r.archive.generation == 0
            and r.writer.version == 0
            and not r.archive.examples
        )
    with monkeypatch.context() as patch, pytest.raises(InterruptedError):
        patch.setattr(state.Archive, "complete_generation", inspect_then_interrupt)
        with Run(root, dest, "cpu") as r:
            r.submit(r.page()[0], "(program (return $index))")
            r.drain()
    assert (
        observed[-1]["save_generation"] == 1 and observed[-1]["sequences_solved"] == 0
    )


def test_incompatible_revision_and_unusable_predecessor_preserve_generations(
    catalog, tmp_path
):
    rows = {"A000001": [(i, i) for i in range(24)]}
    root = catalog(rows)
    other = catalog(rows, name="other", revision="different")
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as r:
        r.submit(r.page()[0], "(program (return $index))")
        r.drain()
        r.save()
    with pytest.raises(ValueError, match="revision"):
        Run(other, dest, "cpu")
    paths = sorted(dest.glob("generation-*.pt"))
    paths[0].write_bytes(b"torn")
    paths[-1].unlink()
    with pytest.raises(ValueError, match="both saved bundles"):
        Run(root, dest, "cpu")
    assert saved_status(dest)["save_generation"] == 2
    assert paths[0].read_bytes() == b"torn"
    assert not paths[-1].exists()

@pytest.mark.parametrize("empty", [True, False])
def test_orphaned_bundle_is_preserved(catalog, tmp_path, empty):
    root = catalog({"A000001": [(0, 0), (1, 1)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu"):
        pass
    bundle, = dest.glob("generation-*.pt")
    before = bundle.read_bytes()
    archive = dest / "archive.sqlite"
    archive.unlink()
    if empty:
        archive.touch()
    with pytest.raises(ValueError, match="existing generation"):
        Run(root, dest, "cpu")
    assert bundle.read_bytes() == before
    assert archive.exists() == empty


@pytest.mark.parametrize("fallback", [True, False])
def test_invalid_pending_subset_precedes_rollback(catalog, tmp_path, fallback):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as r:
        prompt = r.page()[0]
        r.submit(prompt, "(program (return $index))")
        waiting(r.workers, "fast")[0]["subset"] = [21]
        if fallback:
            r.save()
            waiting(r.workers, "fast")[0]["subset"] = [0]
            r.drain()
    if fallback:
        sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    before = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    summary = saved_status(dest)
    with pytest.raises(ValueError, match="pending job"):
        Run(root, dest, "cpu")
    assert saved_status(dest) == summary
    assert {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")} == before
    with sqlite3.connect(dest / "archive.sqlite") as db:
        assert db.execute("SELECT count(*) FROM discoveries").fetchone() == (int(fallback),)


@pytest.mark.parametrize("damage", ["eos", "other_target", "prompt", "revision", "origin"])
def test_training_rows_bound_before_cleanup(catalog, tmp_path, damage):
    import json
    from oeis_learn import _native

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as r:
        r.submit(r.page()[0], "(program (return $index))")
        r.drain()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        if damage == "revision":
            db.execute("UPDATE evidence_seals SET revision='foreign'")
        elif damage == "prompt":
            db.execute("UPDATE clean_results SET prompt=?", (state.compact.intern(db, '[["0","9"]]'),))
        elif damage == "origin":
            record, = db.execute("SELECT record FROM solution_tags").fetchone()
            tags = dict(json.loads(record), parents="corrupt")
            db.execute("UPDATE solution_tags SET record=?", (json.dumps(tags),))
        else:
            target = ([_native.vocabulary().index("eos")] if damage == "eos"
                      else json.loads(_native.tokens("(program (return (int 0)))")))
            db.execute("UPDATE clean_programs SET target=?", (state.compact.intern(db, json.dumps(target)),))
    before = saved_status(dest)
    with pytest.raises(ValueError):
        Run(root, dest, "cpu")
    assert saved_status(dest) == before and len(list(dest.glob("generation-*.pt"))) == 1

@pytest.mark.parametrize("damage", [
    "missing_moment", "missing_step", "invalid_step", "partial_state",
    "missing_lr", "invalid_lr", "negative_variance",
])
@pytest.mark.parametrize("fallback", [False, True])
def test_optimizer_validated_before_cleanup(catalog, tmp_path, damage, fallback):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        p = run.page()[0]
        run.submit(p, "(program (return $index))")
        run.drain()
        optimizer = run.learner.optimizer
        good = copy.deepcopy(optimizer.state_dict())
        param = next(iter(optimizer.state))
        if damage == "partial_state":
            del optimizer.state[param]
        elif damage == "missing_lr":
            del optimizer.param_groups[0]["lr"]
        elif damage == "invalid_lr":
            optimizer.param_groups[0]["lr"] = "unusable"
        elif damage == "negative_variance":
            optimizer.state[param]["exp_avg_sq"].flatten()[0] = -1
        elif damage == "invalid_step":
            optimizer.state[param]["step"] = torch.tensor(float("nan"))
        else:
            del optimizer.state[param]["step" if damage == "missing_step" else "exp_avg_sq"]
        if fallback:
            run.save()
            optimizer.load_state_dict(good)
            run.submit(p, "(program (return (to_bigint (to_control $index))))")
            run.drain()
    if fallback:
        sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    before = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    prior = saved_status(dest)
    with sqlite3.connect(dest / "archive.sqlite") as db:
        archive_before = list(db.iterdump())
    with pytest.raises(ValueError, match="optimizer"):
        with Run(root, dest, "cpu"):
            pass
    assert before == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    assert saved_status(dest) == prior
    with sqlite3.connect(dest / "archive.sqlite") as db:
        assert list(db.iterdump()) == archive_before


@pytest.mark.parametrize("gap", [False, True])
def test_impossible_publication_history_preserved(catalog, tmp_path, gap):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
        run.save()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        db.execute("UPDATE generations SET summary=NULL WHERE id=1" if gap else "UPDATE generations SET summary=NULL")
        previous = db.execute("SELECT id,summary FROM generations ORDER BY id").fetchall()
    before = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    with pytest.raises(ValueError, match="history"):
        Run(root, dest, "cpu")
    with sqlite3.connect(dest / "archive.sqlite") as db:
        assert db.execute("SELECT id,summary FROM generations ORDER BY id").fetchall() == previous
        assert db.execute("SELECT count(*) FROM discoveries").fetchone() == (1,)
    assert before == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}


@pytest.mark.parametrize("entry,count", [("A999999", 1), ("A000001", 13)])
@pytest.mark.parametrize("fallback", [True, False])
def test_best_counts_bound_to_visible_split(catalog, tmp_path, entry, count, fallback):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        run.counts.update([(entry, count)])
        if fallback:
            run.save()
            run.submit(run.page()[0], "(program (return $index))")
            run.drain()
    if fallback:
        sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    before = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    prior = saved_status(dest)
    with pytest.raises(ValueError, match="visible count"):
        Run(root, dest, "cpu")
    assert saved_status(dest) == prior
    assert before == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}


@pytest.mark.parametrize("damage", ["label", "literals", "guest"])
def test_executable_bound_to_training_and_replay(catalog, tmp_path, damage):
    import json
    from oeis_learn.state import replay

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    identity = "(program (return $index))"
    alternative = "(program (return (to_bigint (to_control $index))))"
    with Run(root, dest, "cpu") as run:
        for source in (identity, alternative):
            run.submit(json.loads(run.reader.prompt("A000001")), source)
        run.drain()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        if damage == "label":
            db.execute("UPDATE clean_objects SET value=? WHERE value=?", ("(program (return (int 0)))", identity))
        elif damage == "literals":
            db.execute("""UPDATE clean_programs SET literals=?
                WHERE structure=(SELECT id FROM clean_objects WHERE value=?)""",
                (state.compact.intern(db, '["7"]'), alternative))
        else:
            db.execute("""UPDATE clean_programs SET rule='missing-rule'
                WHERE structure=(SELECT id FROM clean_objects WHERE value=?)""", (identity,))
    results = replay(root, dest, "A000001")
    assert len(results) == 2
    assert sum(r["outcome"] == "pass" for r in results) == 1
    with pytest.raises(ValueError):
        Run(root, dest, "cpu")
    assert saved_status(dest)["sequences_solved"] == 1


def test_recovery_rejects_missing_digest_table(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        prompt = run.page()[0]
        for expr in ("$index", "(to_bigint (to_control $index))"):
            run.submit(prompt, f"(program (return {expr}))")
        run.drain()
        run.save()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        db.execute("DROP TABLE evidence_seals")
    with pytest.raises(ValueError, match="digest"):
        state.replay(root, dest, "A000001")
    summary = saved_status(dest)
    bundles = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    with pytest.raises(ValueError, match="digest"):
        Run(root, dest, "cpu")
    assert saved_status(dest) == summary
    assert bundles == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    with sqlite3.connect(dest / "archive.sqlite") as db:
        assert db.execute("PRAGMA user_version").fetchone() == (state.ARCHIVE_FORMAT,)
        assert db.execute("SELECT COUNT(*) FROM discoveries").fetchone() == (2,)
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_seals'").fetchone()


def test_missing_guest_prevents_fallback_cleanup(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        p = run.page()[0]
        for n, source in enumerate(("$index", "(to_bigint (to_control $index))")):
            run.submit(p, f"(program (return {source}))")
            run.drain()
            if n == 0:
                run.save()
    sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    with sqlite3.connect(dest / "archive.sqlite") as db:
        db.execute("DELETE FROM guests")
    before = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    with pytest.raises(ValueError, match="guest"):
        Run(root, dest, "cpu")
    assert saved_status(dest)["save_generation"] == 2
    assert before == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}


@pytest.mark.parametrize("cursor", ["!invalid/not-a-rowid", "!invalid/9999", "!invalid/1", "A999999", "z"])
@pytest.mark.parametrize("fallback", [False, True])
def test_unresolvable_order_cursor_preserves_generations(catalog, tmp_path, cursor, fallback):
    root = catalog({"A000001": [(0, 0), (1, 1)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        run.cursor = cursor
        if fallback:
            run.save()
            run.cursor = ""
            run.submit(run.page()[0], "(program (return $index))")
            run.drain()
    if fallback:
        sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    before = {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}
    prior = saved_status(dest)
    with pytest.raises(ValueError, match="catalog cursor"):
        Run(root, dest, "cpu")
    assert saved_status(dest) == prior
    assert before == {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}


def archive_contents(dest):
    with sqlite3.connect(dest / "archive.sqlite") as db:
        return list(db.iterdump()), {p.name: p.read_bytes() for p in dest.glob("generation-*.pt")}


@pytest.mark.parametrize("fallback", [False, True])
def test_lost_alternative_preserved_with_rejected_head(catalog, tmp_path, fallback):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    first, second = "(program (return $index))", "(program (return (to_bigint (to_control $index))))"
    with Run(root, dest, "cpu") as run:
        prompt = run.page()[0]
        run.submit(prompt, first)
        run.drain()
        run.save()
        for source in (first, second, second):
            run.submit(prompt, source)
        run.drain()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        assert db.execute("SELECT count(*) FROM discovery_members").fetchone() == (2,)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("DELETE FROM evidence_seals WHERE structure=?", (second,))
    if fallback:
        sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    rows = state.replay(root, dest, "A000001")
    assert {r["structure"]: r["outcome"] for r in rows} == {first: "pass", second: "unavailable"}
    before = archive_contents(dest)
    from contextlib import closing
    with closing(Run(root, dest, "cpu")) as run:
        assert run.archive.generation == 1 and set(run.archive.examples["A000001"]) == {first}
    rejected, = dest.glob("rejected-*")
    assert archive_contents(rejected) == before
    assert "digest" in (rejected / "reason.txt").read_text() or fallback


@pytest.mark.parametrize("digest,missing_file", [(None, False), (None, True), ("garbage", False), ("F" * 64, False)])
def test_uncertain_digest_preserves_generations(catalog, tmp_path, digest, missing_file):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        run.save()
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        db.execute("UPDATE generations SET digest=? WHERE id=2", (digest,))
    if missing_file:
        sorted(dest.glob("generation-*.pt"))[-1].unlink()
    before = archive_contents(dest)
    from contextlib import closing
    with closing(Run(root, dest, "cpu")) as run:
        assert run.archive.generation == 1 and not run.archive.examples
    rejected, = dest.glob("rejected-*")
    assert archive_contents(rejected) == before
    assert "bundle digest" in (rejected / "reason.txt").read_text()


@pytest.mark.parametrize("model,value", [("encoder", float("inf")), ("writer", float("nan"))])
@pytest.mark.parametrize("fallback", [False, True])
def test_nonfinite_weights_precede_activation(catalog, tmp_path, model, value, fallback):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        weight = next(getattr(run, model).parameters()).detach().flatten()
        original = weight[0].clone()
        weight[0] = value
        if fallback:
            run.save()
            weight[0] = original
            run.submit(run.page()[0], "(program (return $index))")
            run.drain()
    if fallback:
        sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    before = archive_contents(dest)
    with pytest.raises(ValueError, match=f"nonfinite {model}"):
        Run(root, dest, "cpu")
    assert archive_contents(dest) == before


@pytest.mark.parametrize("fallback", [False, True])
def test_resume_after_excluded_inventory_key(catalog, tmp_path, fallback):
    import json
    root = catalog({"A000001": [(0, 0), (1, 1)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("INSERT INTO entries(aid) VALUES (NULL)")
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        excluded, = json.loads(run.reader.page("", 1))
        cursor = excluded["entry"]
        assert excluded["error"] and cursor.startswith("!invalid/")
        run.cursor = cursor
        if fallback:
            run.save()
            assert run.page()[0]["entry"] == "A000001"
    if fallback:
        sorted(dest.glob("generation-*.pt"))[-1].write_bytes(b"torn")
    with Run(root, dest, "cpu") as resumed:
        assert resumed.cursor == cursor
        assert [p["entry"] for p in resumed.page()] == ["A000001"]


def test_blocked_startup_source_has_a_deadline_and_retries(catalog, tmp_path, monkeypatch):
    import os
    from contextlib import closing
    from oeis_learn import workers

    root = catalog({"A000001": [(i, i) for i in range(40)]})
    dest = tmp_path / "archive"
    with Run(root, dest, "cpu") as run:
        prompt, = run.page()
        original = "(program (return $index))"
        run.submit(prompt, original)
        run.drain(learn=False)
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=json_remove(result,'$.projections')")
    path, = (root / "git-bfiles").iterdir()
    content = path.read_bytes()
    path.unlink()
    os.mkfifo(path)
    before = archive_contents(dest)
    monkeypatch.setattr(workers, "AUDIT_WALL_SECONDS", 4.0)
    try:
        with pytest.raises(ValueError, match="wall deadline"):
            Run(root, dest, "cpu")
        assert archive_contents(dest) == before
    finally:
        path.unlink()
        path.write_bytes(content)
    with closing(Run(root, dest, "cpu")) as restored:
        assert restored.archive.generation == 1


@pytest.mark.parametrize("boundary", [
    "serialize", "sync", "rename", "directory_sync", "hash", "lineage", "pending_rows",
    "commit", "publication", "export", "prune", "disk_full",
])
def test_publication_boundaries_preserve_exact_next_work(catalog, tmp_path, monkeypatch, boundary):
    from contextlib import closing
    from pathlib import Path
    from conftest import admit_identity, training_signature

    class Crash(BaseException):
        pass

    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in range(1, 4)})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu", seed=15)) as run:
        for aid in ("A000002", "A000001"):
            admit_identity(run, aid)
            run.save()
        old = training_signature(run)
        admit_identity(run, "A000003")
        run.update_learner(2)
        new = training_signature(run)
        obj, name = {
            "serialize": (torch, "save"), "sync": (state.os, "fsync"),
            "rename": (Path, "replace"), "directory_sync": (state, "fsync_directory"),
            "hash": (state.hashlib, "file_digest"), "lineage": (run.archive.lineage, "flush"),
            "pending_rows": (run.archive, "insert_pending"), "commit": (run.archive, "commit_generation"),
            "publication": (run.archive, "complete_generation"), "export": (run.archive, "export_model"),
            "prune": (Path, "unlink"), "disk_full": (run.archive, "insert_pending"),
        }[boundary]
        original = getattr(obj, name)
        def interrupt(*args, **kw):
            result = original(*args, **kw)
            if boundary == "prune" and args[0].name != "generation-00000001.pt":
                return result
            if boundary == "disk_full":
                raise sqlite3.OperationalError("database or disk is full")
            raise Crash(boundary)
        with monkeypatch.context() as patch:
            patch.setattr(obj, name, interrupt)
            with pytest.raises(sqlite3.OperationalError if boundary == "disk_full" else Crash):
                run.save()
    published = boundary in {"publication", "export", "prune"}
    assert saved_status(path)["save_generation"] == (3 if published else 2)
    assert (path / "generation-00000002.pt").exists()
    with closing(Run(root, path, "cpu")) as recovered:
        assert recovered.writer.version == int(published)
        assert training_signature(recovered) == (new if published else old)


@pytest.mark.parametrize("damage", ["mixed", "unchanged_date", "both_missing", "activation", "seal",
                                    "missing_member", "bad_index"])
def test_independent_recovery_attempts(catalog, tmp_path, damage, monkeypatch):
    import os
    from contextlib import closing
    from conftest import admit_identity, training_signature
    from oeis_learn.workers import Workers

    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in (1, 2)})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu", seed=42)) as run:
        admit_identity(run, "A000001")
        run.save()
        expected = training_signature(run)
        admit_identity(run, "A000002")
        run.update_learner(1)
        run.save()
    first, last = sorted(path.glob("generation-*.pt"))
    if damage == "mixed":
        last.write_bytes(first.read_bytes())
    elif damage == "unchanged_date":
        stat = last.stat()
        data = bytearray(last.read_bytes())
        data[-1] ^= 1
        last.write_bytes(data)
        os.utime(last, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    elif damage == "both_missing":
        first.unlink()
        last.unlink()
    else:
        with closing(sqlite3.connect(path / "archive.sqlite")) as db, db:
            if damage == "missing_member":
                db.execute("DELETE FROM discovery_members WHERE generation=2")
            elif damage == "bad_index":
                db.execute("UPDATE clean_results SET stop_reason='stale' WHERE entry='A000002'")
            elif damage == "seal":
                db.execute("UPDATE evidence_seals SET digest='stale' WHERE entry='A000002'")
            else:
                db.execute("UPDATE clean_events SET extra=json_set(extra,'$.bad',1) WHERE generation=2")
    monkeypatch.setattr(Workers, "submit", lambda *a: pytest.fail("premature dispatch"))
    if damage == "both_missing":
        with pytest.raises(ValueError, match="both saved bundles"):
            Run(root, path, "cpu")
        assert saved_status(path)["save_generation"] == 2
        return
    with closing(Run(root, path, "cpu")) as recovered:
        assert recovered.archive.generation == 1 and recovered.writer.version == 0
        assert training_signature(recovered) == expected
        admit_identity(recovered, "A000002")
        recovered.save()
    with closing(Run(root, path, "cpu")) as restored:
        assert restored.archive.generation == 2 and len(restored.archive.entry_ids) == 2


def test_membership_commit_keeps_previous_pointer_until_publication(catalog, tmp_path, monkeypatch):
    from conftest import admit_identity
    from contextlib import closing

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu")) as run:
        run.save()
        admit_identity(run, "A000001")
        seen = []
        for obj, name in ((run.archive.lineage, "flush"), (run.archive, "write_bundle"),
                          (run.archive, "commit_generation"), (run.archive, "complete_generation"),
                          (state, "compact_model")):
            def inspect(*args, fn=getattr(obj, name), name=name, **kwargs):
                result = fn(*args, **kwargs)
                with closing(state.open_reader(path)) as db:
                    pointer, = db.execute("SELECT value FROM info WHERE key='head'").fetchone()
                    if name == "commit_generation":
                        assert db.execute("SELECT counts,summary FROM generations WHERE id=2").fetchone() == ("{}", None)
                    seen.append((name, int(pointer), state.latest(db)[0]))
                return result
            monkeypatch.setattr(obj, name, inspect)
        run.save()
        assert seen == [("flush", 1, 1), ("write_bundle", 1, 1), ("commit_generation", 1, 1),
                        ("complete_generation", 2, 2), ("compact_model", 2, 2)]


@pytest.mark.parametrize("failure", ["novelty", "learner", "search", "manifest", "no_valid"])
def test_failed_attempt_is_discarded_before_pruning_or_dispatch(
        catalog, tmp_path, monkeypatch, capsys, failure):
    from contextlib import closing
    from conftest import admit_identity, training_signature
    from oeis_learn.workers import Workers

    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in (1, 2)})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu", seed=11)) as run:
        admit_identity(run, "A000001")
        run.novelty.record_template("first")
        run.update_learner(1)
        if failure == "no_valid":
            run.novelty.template_count += 1
        run.save()
        expected = training_signature(run)
        rng = torch.get_rng_state()
        weights = copy.deepcopy(run.learner.capture())
        run.novelty.record_template("second")
        admit_identity(run, "A000002")
        run.update_learner(2)
        run.submit(run.page()[0], "(program (return $index))")
        if failure in ("novelty", "no_valid"):
            run.novelty.template_count += 1
        elif failure == "learner":
            next(run.encoder.parameters()).detach().flatten()[0] = float("nan")
        elif failure == "search":
            run.cursor = "A999999"
        run.save()
    if failure == "manifest":
        with closing(sqlite3.connect(path / "archive.sqlite")) as db, db:
            db.execute("UPDATE qualification_manifests SET digest='wrong' WHERE generation=2")
    monkeypatch.setattr(Workers, "submit", lambda *a: pytest.fail("dispatched a rejected job"))
    before = archive_contents(path)
    initial = torch.get_rng_state()
    if failure == "no_valid":
        with pytest.raises(ValueError, match="template count"):
            Run(root, path, "cpu")
        assert torch.equal(torch.get_rng_state(), initial)
        assert archive_contents(path) == before and not list(path.glob("rejected-*"))
        return
    with closing(Run(root, path, "cpu")) as run:
        from conftest import same_checkpoint_value
        assert run.archive.generation == 1
        assert same_checkpoint_value(weights, run.learner.capture())
        assert training_signature(run) == expected and torch.equal(torch.get_rng_state(), rng)
        assert run.novelty.template_count == 1
        run.novelty.record_template("second")
        assert run.novelty.template_count == 2
        run.save()
    rejected, = path.glob("rejected-*")
    assert archive_contents(rejected) == before
    reason = (rejected / "reason.txt").read_text()
    assert "generation 2" in reason and reason.strip() in capsys.readouterr().err
    with closing(Run(root, path, "cpu")) as run:
        assert run.archive.generation == 2 and run.novelty.template_count == 2
        assert training_signature(run) == expected


@pytest.mark.parametrize("fault", ["preservation", "timeout", "bundle_oom", "optimizer_oom"])
def test_operational_failure_does_not_rewind_a_run(catalog, tmp_path, monkeypatch, fault):
    from contextlib import closing
    from oeis_learn.workers import RecoveryInterrupted

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu")) as run:
        run.save()
        run.save()
    if fault == "preservation":
        (path / "generation-00000002.pt").write_bytes(b"torn")
        def fail(*args):
            raise OSError("disk full")
        monkeypatch.setattr(state.os, "link", fail)
        expected = OSError
    elif fault == "timeout":
        def interrupt(*args):
            raise RecoveryInterrupted("worker timed out")
        monkeypatch.setattr(state.Archive, "activate_compact", interrupt)
        expected = RecoveryInterrupted
    else:
        owner, name = (state, "load_checkpoint") if fault == "bundle_oom" else (torch.optim.AdamW, "load_state_dict")
        original = getattr(owner, name)

        def allocation_failure(*args, **kwargs):
            # A transient failure would let a second attempt rewind a healthy head.
            monkeypatch.setattr(owner, name, original)
            raise torch.OutOfMemoryError("allocation failed")

        monkeypatch.setattr(owner, name, allocation_failure)
        expected = torch.OutOfMemoryError
    before = archive_contents(path)
    rng = torch.get_rng_state()
    with pytest.raises(expected), closing(Run(root, path, "cpu")):
        pass
    assert archive_contents(path) == before
    assert not list(path.glob("rejected-*"))
    assert torch.equal(torch.get_rng_state(), rng)


def test_same_generation_admission_order_is_bound(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.rewrite import review
    from oeis_learn import _native
    import sqlite3
    import json
    root = catalog({f"A{i:06}": [(n, n) for n in range(26)] for i in (1, 2)})
    state = tmp_path / "ordered"
    src = "(program (return $index))"
    with Run(root, state, "cpu") as run:
        for prompt in run.page():
            run.verified(review(run.reader, prompt, src, [], json.loads(_native.frozen_package(src, [])),
                                _native.guest_bytes()))
    with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
        db.execute("UPDATE clean_events SET rowid=-rowid")
        assert db.total_changes == 2
    with pytest.raises(ValueError, match="order"):
        Run(root, state, "cpu")


@pytest.mark.parametrize("name", ["generation-00000001.pt", "checkpoint.pt"])
def test_load_decodes_only_verified_bytes(tmp_path, monkeypatch, name):
    import os, io, hashlib
    def make(n):
        buffer = io.BytesIO()
        torch.save({"x": n}, buffer)
        return state.MAGIC + struct.pack(">I", state.FORMAT) + buffer.getvalue()
    path = tmp_path / name
    original, replacement = make(123), make(234)
    assert len(original) == len(replacement)
    path.write_bytes(original)
    before = path.stat()
    load = torch.load
    def replace(*args, **kwargs):
        path.write_bytes(replacement)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert path.stat().st_ino == before.st_ino
        return load(*args, **kwargs)
    monkeypatch.setattr(torch, "load", replace)
    assert state.load_checkpoint(path, hashlib.sha256(original).hexdigest()) == {"x": 123}


def test_recovery_prompt_batches_are_ordered_bounded_and_interruptible(catalog, monkeypatch):
    from oeis_learn.workers import RecoveryWorker

    entries = [f"A{n:06}" for n in range(131, 0, -1)]
    root = catalog({entry: [(0, n), (1, n + 1)] for n, entry in enumerate(entries)})
    stopped = False
    with RecoveryWorker(str(root), lambda: stopped) as recovery:
        batches = []
        call = recovery.call

        def counted(stage, entry, **payload):
            batches.append(len(payload["entries"]))
            return call(stage, entry, **payload)

        monkeypatch.setattr(recovery, "call", counted)
        assert [(entry, json.loads(raw)["entry"]) for entry, raw in recovery.prompts(entries)] == [
            (entry, entry) for entry in entries
        ]
        assert batches == [64, 64, 3]
        # Finish earlier entries in order, even if a later read failed.
        records = recovery.prompts([*entries[:30], "A999999", entries[-1]])
        assert [next(records)[0] for _ in range(30)] == entries[:30]
        with pytest.raises(ValueError, match="A999999"):
            next(records)
        records = recovery.prompts(entries)
        assert next(records)[0] == entries[0]
        stopped = True
        with pytest.raises(InterruptedError):
            next(records)


def test_device_failures_keep_checkpoint_and_resume_verification(catalog, tmp_path):
    from fixtures.decoder import check_run_faults

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 130)})
    receipt = check_run_faults(root, tmp_path, "cpu", entry="A000001", program="(program (return $index))")
    assert receipt["unsafe"]["submissions"] == 0
    assert receipt["unsafe"]["draws_injected"] == 1
    assert receipt["retry"]["fallback"].startswith("illegal")
    assert receipt["reference_restart"] == receipt["reference"]
    assert receipt["cpu_reopen"]["checkpoint_digest"] == receipt["publication"]["digest"]


def test_profile_requires_verified_terminal_publication(profile_cli):
    head = dict(run_id="r", catalog_revision="c", generation=2, model_version=3, checkpoint_digest="d")
    first = dict(head, generation=1)
    saved = dict(head, save_generation=2)
    live = dict(saved, queued_by_stage={})
    profile_cli.verify_exit(first, head, live, saved)
    profile_cli.verify_exit(first, dict(head, generation=3), live, dict(saved, save_generation=3))
    for change in ({"run_id": "other"}, {"model_version": 4}, {"checkpoint_digest": "stale"},
                   {"save_generation": 1}):
        with pytest.raises(ValueError):
            profile_cli.verify_exit(first, head, live, dict(saved, **change))
    with pytest.raises(ValueError):
        profile_cli.verify_exit(first, head, live, None)
    with pytest.raises(ValueError):
        profile_cli.verify_exit(head, head, live, saved)
    rows = [dict(save_generation=g, training_metrics={"optimizer_steps": n})
            for g, n in [(1, 0), (2, 10), (2, 11)]]
    assert not profile_cli.continued(rows[:2])
    assert profile_cli.continued(rows)


def test_profile_publication_after_return(monkeypatch):
    from oeis_learn.timing import CoordinatorTiming
    t = CoordinatorTiming("summary")
    with t.checkpoint(7):
        with t.span("commit_generation"):
            pass
    snap = t.snapshot()["publications"][0]
    assert snap["generation"] == 7 and snap["next_update_ns"] is None
    assert snap["phases"]["commit_generation"][0] > 0
    t.optimizer_returned()
    assert t.snapshot()["publications"][0]["next_update_ns"] >= snap["end_ns"]
