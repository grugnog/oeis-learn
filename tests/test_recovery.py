"""Check complete publication boundaries, fallback and recovery before dispatch."""

import hashlib
import json
import os
import signal
import sqlite3
from contextlib import closing

import pytest

from fixtures.recovery_ranges import archived_ranges
import torch

from fixtures.drivers import next_page
from fixtures.learner import admit_identity, same_checkpoint_value, training_signature
from oeis_learn import migration_stage
from oeis_learn.run import Run
from oeis_learn.state import RecoveryPoints, saved_status


def test_checkpoint_and_migration_digest_keep_original_tensor_bytes(monkeypatch):
    from oeis_learn import learning

    # An offset view must not include the surrounding storage. A transposed
    # view must hash in logical order, including the original floating bits.
    backing = torch.tensor([7., -0., 0., 1., -2., 9.])
    model = dict(encoder={"offset": backing[1:5], "bf16": backing.to(torch.bfloat16)},
                 writer={"transpose": torch.arange(18).reshape(3, 6).T, "scalar": torch.tensor(3.),
                         "empty": torch.empty((0, 3)), "flag": torch.tensor([True, False])})

    def original_bytes(value):
        return bytes(value.detach().cpu().contiguous().reshape(-1).view(torch.uint8).tolist())

    original = hashlib.sha256()
    for group in ("encoder", "writer"):
        for key, value in sorted(model[group].items()):
            original.update(json.dumps((group, key, str(value.dtype), tuple(value.shape))).encode() + b"\0")
            original.update(original_bytes(value))
    bundle = dict(learner=dict(optimizer=model), rng={}, catalog_order_cursor=[0], pending_search={})
    raw = json.dumps([model, {}, [0], {}, None, None, []], separators=(",", ":"),
                     default=lambda t: [str(t.dtype), list(t.shape), hashlib.sha256(original_bytes(t)).hexdigest()])
    continuation = hashlib.sha256(raw.encode()).hexdigest()
    for fallback in (False, True):
        with monkeypatch.context() as patch:
            if fallback:
                def unavailable(self):
                    raise RuntimeError("NumPy unavailable")
                patch.setattr(torch.Tensor, "numpy", unavailable)
            else:
                def unexpected_copy(self):
                    pytest.fail("materialized a Python list despite the available CPU buffer")
                patch.setattr(torch.Tensor, "tolist", unexpected_copy)
            assert learning.compact_weights_digest(model) == original.hexdigest()
            assert migration_stage.continuation(bundle) == continuation
    backing[0] = -8
    assert learning.compact_weights_digest(model) == original.hexdigest()
    backing[1] = 0.
    assert learning.compact_weights_digest(model) != original.hexdigest()
    assert migration_stage.continuation(bundle) != continuation


def test_tensor_digest_fallback_bounds_python_allocations(monkeypatch):
    from oeis_learn import learning

    value = torch.arange(131073, dtype=torch.int32)
    expected = hashlib.sha256(bytes(value.view(torch.uint8).tolist())).hexdigest()
    tolist = torch.Tensor.tolist
    sizes = []

    def unavailable(self):
        raise RuntimeError("NumPy unavailable")

    def record(self):
        sizes.append(self.numel())
        return tolist(self)

    monkeypatch.setattr(torch.Tensor, "numpy", unavailable)
    monkeypatch.setattr(torch.Tensor, "tolist", record)
    digest = hashlib.sha256()
    learning.update_tensor_digest(digest, value)
    assert digest.hexdigest() == expected
    assert sum(sizes) == value.numel() * value.element_size() and max(sizes) <= 65536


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


@pytest.mark.parametrize("boundary", ["serialize", "work", "learner", "before_commit", "after_commit"])
def test_interrupted_publication_preserves_exact_next_draws(catalog, tmp_path, monkeypatch, boundary):
    from oeis_learn import state

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in (1, 2)})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu", seed=7)) as run:
        admit_identity(run, "A000001")
        run.update_learner(1)
        run.save()
        before = training_signature(run)
        prior = run.archive.points.record()[0]
        admit_identity(run, "A000002")
        run.update_learner(1)
        after = training_signature(run)

        def fail(*args, **kwargs):
            raise OSError("checkpoint interruption")

        # Files may replace an old asset. The final marker must never
        # overwrite another publication at the same generation.
        module, name = (state, "publish_marker") if boundary.endswith("_commit") else (os, "replace")
        publish = getattr(module, name)

        def interrupt(src, dst):
            if src.name == boundary or src.name == "commit" and boundary == "before_commit":
                fail()
            publish(src, dst)
            if src.name == "commit" and boundary == "after_commit":
                fail()

        with monkeypatch.context() as patch:
            if boundary == "serialize":
                patch.setattr(torch, "save", fail)
            else:
                patch.setattr(module, name, interrupt)
            with pytest.raises(OSError, match="checkpoint interruption"):
                run.save()
        assert all((run.archive.points.root / prior[name]).exists() for name in ("learner", "work"))
    with closing(Run(root, path, "cpu")) as recovered:
        committed = boundary == "after_commit"
        assert recovered.archive.generation == recovered.writer.version == 1 + committed
        assert training_signature(recovered) == (after if committed else before)


@pytest.mark.parametrize("fault", [
    "nonfinite_encoder", "nonfinite_writer", "missing_optimizer", "malformed_optimizer",
    "invalid_subset", "visible_score", "visible_parent", "catalog_cursor", "unreadable_work",
])
def test_semantic_fallback_rebuilds_learner_and_search(catalog, tmp_path, fault, monkeypatch):
    """A structurally valid but inconsistent checkpoint must not leak partial state."""
    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in (1, 2)})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu", seed=13)) as run:
        admit_identity(run, "A000001")
        run.update_learner(1)
        run.save()
        expected = training_signature(run)
        prior = run.archive.points.record()[0]
        admit_identity(run, "A000002")
        run.update_learner(1)
        bad = run.capture()
        if fault.startswith("nonfinite"):
            module = bad["learner"][fault.split("_")[1]]
            next(iter(module.values())).flatten()[0] = float("nan")
        elif fault == "missing_optimizer":
            bad["learner"]["optimizer"]["state"].clear()
        elif fault == "malformed_optimizer":
            bad["learner"]["optimizer"]["param_groups"][0]["lr"] = "invalid"
        elif fault == "visible_score":
            bad["best_visible"] = {"A000001": 21}
        elif fault == "visible_parent":
            bad["pending_search"]["parent_blocks"] = ["bad block"]
        elif fault == "catalog_cursor":
            bad["catalog_order_cursor"] = ("A999999", 0, 1)
        elif fault == "invalid_subset":
            prompt, _ = next_page(run)
            bad["catalog_order_cursor"] = (prompt["entry"], 0, 1)
            from oeis_learn.attribution import origin
            job = dict(cursor=1, prompt=prompt, subset=[999], model_version=2, origin=origin("model"),
                       structure="(program (return $index))")
            bad["pending_search"]["jobs"] = [("fast", job)]
        if fault == "unreadable_work":
            run.archive.publish(bad, run.progress(), run.elapsed)
        else:
            from fixtures.drivers import corrupt_publication
            corrupt_publication(run, bad, monkeypatch)
        damaged = run.archive.points.record(require_learner=False)[0]
        if fault == "unreadable_work":
            (run.archive.points.root / damaged["work"]).write_bytes(b"torn")
    with closing(Run(root, path, "cpu")) as restored:
        assert restored.archive.generation == restored.writer.version == 1
        assert restored.archive.rejected
        assert training_signature(restored) == expected and not restored.workers.pending()
        previous = torch.load(restored.archive.points.root / prior["learner"], weights_only=True)["bundle"]
        assert same_checkpoint_value(restored.learner.capture(), previous["learner"])
        assert torch.equal(torch.get_rng_state(), previous["rng"]["torch"])
        assert restored.rng.getstate() == previous["rng"]["search"]
        restored.save()
        assert restored.archive.generation == 3
        assert restored.archive.points.record()[0]["parent"] == [1, prior["work"]]
        assert any(p.name.startswith("0000000000000002-") for p in restored.archive.points._records())


def test_transient_allocation_failure_does_not_rewind_a_healthy_head(catalog, tmp_path, monkeypatch):
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as session:
        for version in (1, 2):
            session.publish(dict(version=version), {}, lambda: 0)
    points = RecoveryPoints(path)
    load = torch.load

    def fail_once(*args, **kwargs):
        monkeypatch.setattr(torch, "load", load)
        raise torch.OutOfMemoryError("allocation failed")

    monkeypatch.setattr(torch, "load", fail_once)
    with pytest.raises(torch.OutOfMemoryError):
        points.record()
    assert points.record()[0]["generation"] == 2


def test_excluded_inventory_cursor_survives_fallback(catalog, tmp_path):
    root = catalog({"A000001": [(0, 0), (1, 1)]})
    with closing(sqlite3.connect(root / "inventory.sqlite")) as db, db:
        db.execute("INSERT INTO entries(aid) VALUES (NULL)")
    dest = tmp_path / "state"
    with Run(root, dest, "cpu") as run:
        excluded, = json.loads(run.reader.page("", 1))
        cursor = excluded["entry"]
        assert excluded["error"] and cursor.startswith("!invalid/")
        run.cursor = cursor
        run.save()
        assert next_page(run)[0]["entry"] == "A000001"
    points = RecoveryPoints(dest)
    last, _ = points.record()
    (points.root / last["learner"]).write_bytes(b"torn")
    with closing(Run(root, dest, "cpu")) as resumed:
        assert resumed.cursor == cursor
        assert [p["entry"] for p in next_page(resumed)] == ["A000001"]


def test_incompatible_catalog_preserves_complete_publication(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(30)]})
    changed = catalog({"A000001": [(i, i) for i in range(31)]}, name="changed", revision="other")
    dest = tmp_path / "state"
    with Run(root, dest, "cpu") as run:
        admit_identity(run, "A000001")
    before = saved_status(dest)
    with pytest.raises(ValueError, match="catalog|projection|snapshot"):
        Run(changed, dest, "cpu")
    assert saved_status(dest) == before
    with closing(Run(root, dest, "cpu")) as run:
        assert run.archive.entry_ids == ["A000001"]


def test_recovery_prompt_deadline_reaps_worker_and_retries(catalog):
    from oeis_learn.workers import RecoveryInterrupted, RecoveryWorker

    root = catalog({"A000001": [(n, n) for n in range(20)]})
    with RecoveryWorker(str(root), lambda: False) as recovery:
        prior = recovery.prompt("A000001")
        os.kill(recovery.slot.pid, signal.SIGSTOP)
        os.waitpid(recovery.slot.pid, os.WUNTRACED)
        with pytest.raises(RecoveryInterrupted, match="wall deadline"):
            recovery.call("recover_prompt", "A000001", wall_seconds=0.2)
        assert recovery.slot is None
        assert recovery.prompt("A000001") == prior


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


@pytest.mark.serial
def test_fresh_process_loss_between_optimizer_and_usage_keeps_same_next_draw(catalog, tmp_path):
    """Kill the writer after AdamW changes the model and before it returns a receipt."""
    import subprocess
    import sys

    root = catalog({f"A{i:06}": [(n, n) for n in range(-3, 29)] for i in (1, 2)})
    path = tmp_path / "loss"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, path, "cpu", seed=711, **options)) as run:
        admit_identity(run, "A000001")
        run.update_learner(1)
        run.decode_pages()
        run.save()
        expected = training_signature(run)
        expected_pages = list(run.decoded_pages)
        expected_search = run.rng.getstate()
        before, _ = run.archive.points.record()
    code = """
import os, sys
from oeis_learn.run import Run
run = Run(sys.argv[1], sys.argv[2], 'cpu', fast_workers=1, solver_workers=1, check_workers=1)
step = run.learner.optimizer.step
def interrupted(*args, **kwargs):
    step(*args, **kwargs)
    os._exit(79)
run.learner.optimizer.step = interrupted
run.update_learner(1)
raise AssertionError('optimizer did not run')
"""
    child = subprocess.run([sys.executable, "-c", code, str(root), str(path)], capture_output=True, timeout=90)
    assert child.returncode == 79, child.stderr.decode()
    with closing(Run(root, path, "cpu", **options)) as restored:
        assert restored.archive.points.record() == (before, [])
        assert training_signature(restored) == expected
        assert restored.rng.getstate() == expected_search and list(restored.decoded_pages) == expected_pages
        assert restored.writer.version == 1
        restored.update_learner(1)
        assert restored.writer.version == 2


@pytest.mark.parametrize("split", [False, True])
def test_recovery_defers_retirement_for_readers_and_partial_inventory(catalog, tmp_path, monkeypatch, split):
    from fixtures.drivers import reclaimed_bytes
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(n, n) for n in range(30)]})
    source = tmp_path/"source"
    with CurrentArchive(root, source) as live:
        live.publish({}, {}, lambda: 0)
        live.publish({}, {}, lambda: 0)
    if split:
        archived_ranges(live.points)
    with CurrentArchive(root, source) as live:
        points = live.points
        first = points.record(1)[0]
        with points.publication(1) as (_, owner), points.publication(2):
            live.publish({}, {}, lambda: 0)
            assert points.cleanup_report(apply=True)["status"] == "deferred"
            assert owner.verify() == first["inputs"]["roots"]
            files = points.work_paths(first)
            assert split or files == [points.root/first["work"]]
    marker = points._records()[-1]
    missing = marker.rename(tmp_path/"saved")
    assert points.cleanup_report(apply=True)["status"] == "deferred" and all(file.is_file() for file in files)
    missing.rename(marker)
    original = type(marker).iterdir

    def interrupted(path):
        for file in original(path):
            yield file
            if path == points.root:
                raise InterruptedError("lost inventory")

    with monkeypatch.context() as patch:
        patch.setattr(type(marker), "iterdir", interrupted)
        assert points.cleanup_report(apply=True)["status"] == "deferred" and all(file.is_file() for file in files)
    assert points.cleanup_report(apply=True)["status"] == "complete"
    assert reclaimed_bytes(points) == 0
    if not split:
        assert not files[0].exists()
    assert points.record(1)[0] == first


def test_split_repack_is_portable_and_excludes_diagnostics(catalog, tmp_path, monkeypatch):
    import errno
    from oeis_learn import repack, review, state
    from oeis_learn.evaluation import CurrentArchive
    from fixtures.admission import proposal
    from fixtures.drivers import drain_checks

    root = catalog({"A000001": [(n, n) for n in range(30)]})
    source, destination = tmp_path/"source", tmp_path/"portable"
    with CurrentArchive(root, source) as live:
        live.enqueue([proposal()])
        drain_checks(live)
        live.refresh()
        live.publish({}, {}, lambda: 0)
    archived_ranges(live.points)
    with CurrentArchive(root, source) as live:
        review.checkpoint(live)
        review.checkpoint(live)
        originals = [live.points.record(n)[0] for n in (1, 2, 3)]
        before = state.replay(root, source, "A000001", generation=1)
    samples = source/"attempt-samples"
    samples.mkdir()
    (samples/"private").write_bytes(b"optional")
    (samples/"redirect").symlink_to(tmp_path)
    with monkeypatch.context() as patch:
        def no_space(*args):
            raise OSError(errno.ENOSPC, "full disk")

        patch.setattr(repack.shutil, "copyfile", no_space)
        with pytest.raises(OSError, match="full disk"):
            repack.repack(source, destination)
        assert not destination.exists() and (samples/"private").is_file()
    repack.repack(source, destination)
    source.rename(tmp_path/"offline")
    assert not (destination/"attempt-samples").exists()
    assert state.replay(root, destination, "A000001", generation=1) == before
    points = RecoveryPoints(destination)
    assert [points.record(n)[0] for n in (1, 2, 3)] == originals
    markers = points._records()
    missing = markers[-1].rename(tmp_path/"old")
    with pytest.raises(ValueError, match="incomplete"):
        repack.repack(destination, tmp_path/"bad")
    missing.rename(markers[-1])
    for damaged, expected in ((2, 3), (3, 2)):
        marker = markers[3-damaged]
        data = marker.read_bytes()
        marker.write_bytes(b"broken")
        assert points.record()[0]["generation"] == expected
        assert points.cleanup_report(apply=True)["status"] == "deferred"
        marker.write_bytes(data)
        learner = points.learner_path(originals[damaged-1])
        held = learner.rename(tmp_path/"learner")
        assert points.record()[0]["generation"] == expected
        held.rename(learner)
