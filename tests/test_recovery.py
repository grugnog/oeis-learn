import json
from conftest import legacy_archive
import copy
import pickle
import sqlite3
import struct

import pytest
import torch

from oeis_learn import state
from oeis_learn.run import Run
from oeis_learn.state import saved_status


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
    first.unlink()  # Legacy recovery points have no compact companion.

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
            slot.transport.join(timeout=8)
            assert not slot.transport.is_alive()
            clock.advance(2)
        return write_bundle(archive, *args)

    monkeypatch.setattr(cli, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(Run, "batch", batch)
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
def test_clean_stop_reconciles_solver_expiry_during_final_save(catalog, tmp_path, monkeypatch, entrypoint):
    from contextlib import closing
    from functools import partial
    from types import SimpleNamespace

    from oeis_learn import cli, run as runner
    from oeis_learn.workers import Workers
    from worker_fixture import solver_stall

    root = catalog({f"A{i:06d}": [(n, i) for n in range(24)] for i in (9, 16, 25)})
    dest, clock = tmp_path / "state", Clock()
    active = []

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
        if archive.generation == 0:
            pool = active[0].workers
            pool.dispatch()
            solver = next(slot for slot in pool.slots if slot.lane == "solver")
            solver.transport.join(timeout=8)
            assert not solver.transport.is_alive()
            assert (tmp_path / "started").exists()
        return write_bundle(archive, *args)

    with monkeypatch.context() as patch:
        patch.setattr(runner, "Workers", partial(Workers, handler=solver_stall))
        patch.setattr(state.Archive, "write_bundle", write)
        patch.setenv("OEIS_TEST_READY", str(tmp_path / "started"))
        if entrypoint == "cli":
            patch.setattr(cli, "time", SimpleNamespace(monotonic=clock))
            patch.setattr(runner, "Run", partial(Run, clock=clock))
            patch.setattr(Run, "batch", batch)
            assert cli.main(["run", "--catalog", str(root), "--state", str(dest), "--device", "cpu",
                             "--run-seconds", "1", "--solver-fit-seconds", "0.1",
                             "--solver-workers", "1", "--check-workers", "1"]) == 0
        else:
            with Run(root, dest, "cpu", clock=clock, solver_fit_seconds=0.1,
                     solver_workers=1, check_workers=1) as run:
                batch(run)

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
        from oeis_learn.run import Parents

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
            and r.parents["A000001"].choices() == parent.choices()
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
        r.workers.queues["fast"][0]["subset"] = [21]
        if fallback:
            r.save()
            r.workers.queues["fast"][0]["subset"] = [0]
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
        from conftest import forensic_tables
        forensic_tables(db)
        if damage == "revision":
            db.execute("UPDATE discoveries SET revision='foreign'")
        elif damage == "prompt":
            db.execute("UPDATE discoveries SET prompt=?", (json.dumps([["0", "9"]]),))
        elif damage == "origin":
            record, = db.execute("SELECT record FROM solution_tags").fetchone()
            tags = dict(json.loads(record), parents="corrupt")
            db.execute("UPDATE solution_tags SET record=?", (json.dumps(tags),))
        else:
            target = ([_native.vocabulary().index("eos")] if damage == "eos"
                      else json.loads(_native.tokens("(program (return (int 0)))")))
            db.execute("UPDATE discoveries SET target=?", (json.dumps(target),))
    before = saved_status(dest)
    with pytest.raises(ValueError):
        Run(root, dest, "cpu")
    assert saved_status(dest) == before and len(list(dest.glob("generation-*.pt"))) == 1

def test_legacy_rounded_parent_tie_is_rescored_before_use(catalog, tmp_path):
    import json
    from oeis_learn import _native
    from oeis_learn.run import Parents

    y = 10**400
    root = catalog({"A000001": list(enumerate([0, 0, y, 0, 0, 0]))})
    dest = tmp_path / "legacy"
    sources = [
        "(program (return (select (eq $index (int 0)) (int 0) (select (eq $index (int 1)) (int 1) (param.get p0)))))",
        "(program (return (select (eq $index (int 0)) (int 1) (select (eq $index (int 1)) (int 0) (param.get p0)))))",
    ]
    with Run(root, dest, "cpu") as run:
        prompt = run.page()[0]
        candidates = []
        for source, delta in zip(sources, [2, 1]):
            assignment = [str(y - delta)]
            ground = _native.validate_assignment(source, assignment)
            _, score = json.loads(_native.visible_batch([(ground, prompt["terms"])]))[0]
            del score["error_ratio"], score["failures"]
            candidates.append(dict(structure=source, assignment=assignment, score=score))
        assert candidates[0]["score"]["mean_error"] == candidates[1]["score"]["mean_error"]
        parent = Parents()
        parent.winner = candidates[0]
        parent.by_position = dict(enumerate(candidates))
        run.parents["A000001"] = parent
    for _ in range(2):
        with Run(root, dest, "cpu") as run:
            choices = run.parents["A000001"].choices()
            assert [p["structure"] for p in choices] == [sources[1], sources[0]]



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


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("damage", ["label", "literals", "guest"])
def test_executable_bound_to_training_and_replay(catalog, tmp_path, old, damage):
    import json
    from oeis_learn import _native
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
        if old:
            legacy_archive(db)
        other = "(program (return (int 0)))"
        if damage == "label":
            if old:
                db.execute("UPDATE discoveries SET structure=?,target=? WHERE structure=?", (other, _native.tokens(other), identity))
            else:
                db.execute("UPDATE clean_objects SET value=? WHERE value=?", (other, identity))
        elif damage == "literals":
            if old:
                db.execute("UPDATE discoveries SET literals='[\"7\"]' WHERE structure=?", (alternative,))
            else:
                from oeis_learn.compact import intern
                db.execute("""UPDATE clean_programs SET literals=?
                    WHERE structure=(SELECT id FROM clean_objects WHERE value=?)""", (intern(db, '["7"]'), alternative))
        elif old:
            db.execute("UPDATE discoveries SET rule='missing-rule' WHERE structure=?", (identity,))
        else:
            db.execute("""UPDATE clean_programs SET rule='missing-rule'
                WHERE structure=(SELECT id FROM clean_objects WHERE value=?)""", (identity,))
    results = replay(root, dest, "A000001")
    assert len(results) == 2 + int(not old and damage == "label")
    assert sum(r["outcome"] == "pass" for r in results) == 1
    with pytest.raises(ValueError):
        Run(root, dest, "cpu")
    assert saved_status(dest)["sequences_solved"] == 1
    if old:
        with sqlite3.connect(dest / "archive.sqlite") as db:
            assert db.execute("PRAGMA user_version").fetchone() == (1,)
            assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_seals'").fetchone()


def test_old_archive_migrates_historical_rules_once(catalog, tmp_path, monkeypatch):
    import hashlib
    import json

    root = catalog({"A000001": [(i, 6) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        run.submit(run.page()[0], "(program (return (add (param.get p0) (param.get p0))))")
        run.drain()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        legacy_archive(db)
        guest, payload = db.execute("SELECT guest,payload FROM rules").fetchone()
        settings = json.loads(payload)
        settings["fuel"] += 100
        rule = json.dumps(settings, sort_keys=True)
        key = hashlib.sha256((guest + rule).encode()).hexdigest()
        db.execute("INSERT INTO rules VALUES (?,?,?)", (key, guest, rule))
        db.execute("UPDATE discoveries SET rule=?", (key,))
    checked = []
    inspect = state.ArchivedEvidence.check
    def observe(*args, **kwargs):
        result = inspect(*args, **kwargs)
        checked.append(result[2] is not None)
        return result
    monkeypatch.setattr(state.ArchivedEvidence, "check", observe)
    for _ in range(2):
        with Run(root, dest, "cpu") as run:
            assert not run.archive.entry_ids
            assert run.archive.db.execute("PRAGMA user_version").fetchone() == (state.FORENSIC_FORMAT,)
    assert checked == [True, False]
    assert state.replay(root, dest, "A000001")[0]["outcome"] == "pass"


def test_lost_digest_table_is_not_a_legacy_archive(catalog, tmp_path):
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
    results = state.replay(root, dest, "A000001")
    assert len(results) == 2
    assert all(r["outcome"] == "unavailable" and "digest" in r["detail"] for r in results)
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
        from conftest import forensic_tables
        forensic_tables(db)
        assert db.execute("SELECT count(*) FROM discovery_members").fetchone() == (2,)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("DELETE FROM discoveries WHERE structure=?", (second,))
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
    assert "membership" in (rejected / "reason.txt").read_text()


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


def test_v2_alternatives_stay_replayable_until_requalified(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        prompt = run.page()[0]
        for expr in ("$index", "(to_bigint (to_control $index))"):
            run.submit(prompt, f"(program (return {expr}))")
            run.drain()
            run.save()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        legacy_archive(db, version=2)
    with Run(root, dest, "cpu") as resumed:
        assert not resumed.archive.entry_ids
        assert resumed.archive.db.execute("SELECT count(*) FROM discovery_members").fetchone() == (2,)
    assert [r["outcome"] for r in state.replay(root, dest, "A000001")] == ["pass", "pass"]


@pytest.mark.parametrize("stage", ["recover_evidence", "recover_parent"])
def test_interrupted_migration_preserves_archive_and_retries(catalog, tmp_path, monkeypatch, capsys, stage):
    import os
    import signal
    from oeis_learn import workers
    from worker_fixture import blocked_recovery, compile_gate

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
        if stage == "recover_parent":
            del run.parents["A000001"].winner["score"]["error_ratio"]
    if stage == "recover_evidence":
        with sqlite3.connect(dest / "archive.sqlite") as db:
            legacy_archive(db)
    before = archive_contents(dest)
    ready, pidfile = tmp_path / "compiling", tmp_path / "worker.pid"
    killed = False
    def interrupt():
        nonlocal killed
        if not ready.exists():
            return False
        if stage == "recover_evidence":
            return True
        if not killed:
            os.kill(int(pidfile.read_text()), signal.SIGKILL)
            killed = True
        return False
    with monkeypatch.context() as patch:
        patch.setenv("OEIS_TEST_COMPILER", compile_gate())
        patch.setenv("OEIS_TEST_READY", str(ready))
        patch.setenv("OEIS_TEST_RECOVERY_PID", str(pidfile))
        patch.setattr(workers, "recovery_stage", blocked_recovery)
        with pytest.raises((ValueError, InterruptedError), match="interrupt"):
            Run(root, dest, "cpu", stopped=interrupt)
    pid = int(pidfile.read_text())
    assert pid != os.getpid() and str(pid) in capsys.readouterr().err
    assert archive_contents(dest) == before
    with Run(root, dest, "cpu") as restored:
        assert restored.archive.entry_ids == ([] if stage == "recover_evidence" else ["A000001"])
        assert restored.parents["A000001"].winner["score"]["error_ratio"] == ["0", "1"]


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


@pytest.mark.parametrize("version", [1, 4])
def test_replay_frozen_historical_discovery(historical_discovery, version):
    import hashlib

    catalog, destination = historical_discovery(version)
    with sqlite3.connect(destination / "archive.sqlite") as db:
        assert db.execute("PRAGMA user_version").fetchone() == (version,)
        guest, guest_digest, rules = db.execute(
            "SELECT bytes,guests.id,payload FROM guests JOIN rules ON guests.id=rules.guest"
        ).fetchone()
        assert hashlib.sha256(guest).hexdigest() == guest_digest
        assert json.loads(rules)["fuel"] > 0
        wasm, literals = db.execute("SELECT wasm,literals FROM discoveries").fetchone()
        assert wasm.startswith(b"\0asm") and json.loads(literals) == ["7"]
    verdict, = state.replay(catalog, destination, "A000001")
    assert verdict["outcome"] == "pass" and verdict["kind"] == "full"
    assert verdict["checked_indices"] == list(map(str, range(100)))


@pytest.mark.parametrize("legacy", [False, True])
def test_blocked_startup_source_has_a_deadline_and_retries(catalog, tmp_path, monkeypatch, legacy):
    import os
    from contextlib import closing
    from oeis_learn import workers, _native
    from oeis_learn.rewrite import review

    root = catalog({"A000001": [(i, i) for i in range(40)]})
    dest = tmp_path / "archive"
    with Run(root, dest, "cpu") as run:
        prompt, = run.page()
        original = "(program (return $index))"
        if legacy:
            # No pending parent needs a source read before the unsealed evidence.
            run.verified(review(run.reader, prompt, original, [], json.loads(_native.frozen_package(original, [])),
                                _native.guest_bytes()))
        else:
            run.submit(prompt, original)
            run.drain(learn=False)
    if legacy:
        with sqlite3.connect(dest / "archive.sqlite") as db:
            legacy_archive(db)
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
    with closing(Run(root, path, "cpu", inspect_only=True)) as restored:
        assert restored.archive.generation == 2 and len(restored.archive.entry_ids) == 2


def test_study_intervals_do_not_double_count_overlaps():
    from oeis_learn.timing import interval_union_ns
    assert interval_union_ns([]) == 0
    assert interval_union_ns([(5, 15), (3, 8), (7, 9), (20, 25), (25, 30)]) == 22


@pytest.mark.parametrize("use_snapshot", [True, False])
def test_copy_recovery_study_tracks_completed_work_and_open_pauses(tmp_path, catalog, monkeypatch, use_snapshot):
    monkeypatch.setenv("OEIS_TRAINING_SNAPSHOT", str(int(use_snapshot)))
    from contextlib import closing
    from conftest import admit_identity
    from oeis_learn.timing import CoordinatorTiming

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    path = tmp_path / "copy"
    assert "recovery_study" not in CoordinatorTiming(True).snapshot()
    monkeypatch.setenv("OEIS_RECOVERY_STUDY", "1")
    with closing(Run(root, path, "cpu", seed=21)) as run:
        run.update_learner(1)
        assert run.timing.snapshot()["recovery_study"]["first_update_ns"] is None
        admit_identity(run, "A000001")
        run.save()
    with closing(Run(root, path, "cpu")) as run:
        def snapshot():
            return run.timing.snapshot()["recovery_study"]

        assert snapshot()["first_update_ns"] is None
        run.update_learner(1)
        first = snapshot()
        assert first["first_update_ns"] > first["launch_ns"]
        assert first["launch_to_update_ns"] == first["first_update_ns"] - first["launch_ns"]
        assert first["activation_seconds"]["training_snapshot" if use_snapshot else "sqlite_read"] > 0
        assert first["startup_union_ns"] < first["launch_to_update_ns"]
        assert first["startup_union_ns"] < first["stage_union_ns"]
        phases = {s["phase"] for s in first["startup"]}
        if use_snapshot:
            assert {"verify_training_snapshot", "decode_training_snapshot"} <= phases
        else:
            assert "membership_joins" in phases
        assert {"select_checkpoint", "bundle_checks", "bundle_load",
                "restore_search", "learner_restore",
                "archive_activation", "novelty_attach", "pending_dispatch"} <= phases
        assert {"training_draw", "prepare_input", "optimizer"} <= first["first_use"].keys()
        run.save()
        run.save()
        pending = snapshot()
        assert pending["pause_union_ns"] is None
        assert all(s["pause_ns"] is None for s in pending["saves"])
        run.update_learner(1)
        resumed = snapshot()
        assert resumed["first_update_ns"] == first["first_update_ns"]
        duration = 0
        for save in resumed["saves"]:
            if use_snapshot:
                assert {"capture_training_snapshot", "seal_training_snapshot"} <= {s["phase"] for s in save["stages"]}
            assert {"capture_state", "bundle_serialize", "bundle_fsync", "bundle_hash",
                    "commit_generation", "publication", "export_model"} <= {s["phase"] for s in save["stages"]}
            assert first["first_update_ns"] <= save["start_ns"] < save["end_ns"]
            assert save["end_ns"] <= save["next_draw_ns"] < save["next_update_ns"]
            assert save["pause_ns"] == save["next_draw_ns"] - first["first_update_ns"]
            duration += save["end_ns"] - save["start_ns"]
        assert resumed["save_union_ns"] == duration < resumed["pause_union_ns"]
        assert resumed["pause_union_ns"] == resumed["saves"][0]["pause_ns"]
        assert pending["saves"][0]["pause_ns"] is None
        assert "recovery_study" not in json.dumps(saved_status(path))


def test_study_waits_for_device_and_bounds_save_history(monkeypatch):
    from oeis_learn import timing

    now = 100
    def synchronize():
        nonlocal now
        now += 10

    monkeypatch.setattr(timing.time, "monotonic_ns", lambda: now)
    study = timing.RecoveryStudy(now, synchronize)
    with study.saving(1):
        now += 2
    study.observe("training_draw", now, now)
    study.optimizer_completed()
    first = study.snapshot()
    assert first["launch_to_update_ns"] == 12 and first["device_fence"]
    assert first["pause_union_ns"] is None  # No previous update.
    for generation in range(2, 19):
        with study.saving(generation):
            now += 1
    study.observe("training_draw", now, now)
    study.optimizer_completed()
    result = study.snapshot()
    assert result["save_union_ns"] == len(result["saves"]) == 16
    assert result["saves_omitted"] == 2
    assert result["pause_union_ns"] == 17
    assert result["saves"][0]["next_update_ns"] == now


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
    with pytest.raises(ValueError, match="verification"):
        Run(root, path, "cpu", inspect_only=True)
    assert torch.equal(torch.get_rng_state(), initial)
    assert archive_contents(path) == before
    if failure == "no_valid":
        with pytest.raises(ValueError, match="template count"):
            Run(root, path, "cpu")
        assert torch.equal(torch.get_rng_state(), initial)
        assert archive_contents(path) == before and not list(path.glob("rejected-*"))
        return
    with closing(Run(root, path, "cpu")) as run:
        from oeis_learn.clean_state import same_checkpoint_value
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


@pytest.mark.parametrize("exhaustive", [False, True])
def test_same_generation_admission_order_is_bound(catalog, tmp_path, monkeypatch, exhaustive):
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
    monkeypatch.setenv("OEIS_EXHAUSTIVE_RECOVERY", str(int(exhaustive)))
    with pytest.raises(ValueError, match="order"):
        Run(root, state, "cpu", inspect_only=True)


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


def test_checkpoint_space_sample_includes_buffered_tail(tmp_path):
    import hashlib
    from oeis_learn.rebuild_inventory import Progress, active_monitor

    path = tmp_path / "checkpoint.pt"
    payload = torch.arange(9 << 20, dtype=torch.uint8)
    with path.open("wb") as stream:
        stream.write(state.MAGIC + struct.pack(">I", state.FORMAT))
        torch.save(payload, stream)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    # Only the synchronous sample can be guaranteed before the file closes.
    monitor = Progress()
    token = active_monitor.set(monitor)
    try:
        assert torch.equal(state.load_checkpoint(path, digest), payload)
    finally:
        active_monitor.reset(token)
    assert sum(monitor.peak.values()) >= path.stat().st_size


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
