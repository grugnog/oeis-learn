import copy
import sqlite3
import struct

import pytest
import torch

from oeis_learn import state
from oeis_learn.run import Run
from oeis_learn.state import saved_status


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, n):
        self.now += n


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
    root = catalog({"A000001": [(i, i) for i in range(12)]})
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
    root = catalog({"A000001": [(i, i) for i in range(12)]})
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
    if damage in ("missing", "corrupt"):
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
    root = catalog({"A000001": [(i, i) for i in range(12)]})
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
    rows = {"A000001": [(i, i) for i in range(4)]}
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
    root = catalog({"A000001": [(i, i) for i in range(12)]})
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


@pytest.mark.parametrize("damage", ["eos", "other_target", "prompt", "revision"])
def test_training_rows_bound_before_cleanup(catalog, tmp_path, damage):
    import json
    from oeis_learn import _native

    root = catalog({"A000001": [(i, i) for i in range(4)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as r:
        r.submit(r.page()[0], "(program (return $index))")
        r.drain()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        if damage == "revision":
            db.execute("UPDATE discoveries SET revision='foreign'")
        elif damage == "prompt":
            db.execute("UPDATE discoveries SET prompt=?", (json.dumps([["0", "9"]]),))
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

