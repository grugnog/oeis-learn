"""Recovery pairs, historical queries and selection after damaged saves."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from oeis_learn import attribution, cli, matching, rewrite
from oeis_learn.evaluation import CurrentArchive


ENTRY = "A000001"
IDENTITY = "(program (return $index))"
PADDED = "(program (return (add $index (int 0))))"


def test_shared_selection_reports_and_replays_only_surviving_origins(catalog, tmp_path, capsys, monkeypatch):
    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        def fit(cursor, structure, assignment, operation="model"):
            return dict(run="fits", cursor=cursor, entry=ENTRY, solver="fast", model_version=1,
                        policy="fit", origin=attribution.origin(operation), rng_ref=str(cursor),
                        structure=structure, assignment=assignment)
        branch = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"
        session.enqueue([fit(1, PADDED, []), fit(2, IDENTITY, [], "independent"),
                         fit(3, branch, ["50", "0"]), fit(4, branch, ["60", "0"])])
        session.drain()
        session.refresh()
        verdict = session.view.support[ENTRY, IDENTITY]
        original = session.publisher.verdict(verdict)["supporting_proposal"]
        assert original["structure"] == PADDED
        session.db.execute("INSERT INTO revoked_proposals VALUES(?,?)", (original["id"], "witness"))
        session.publish({}, {}, lambda: 0)
        proof = session.publisher.verdict(verdict)
        assert len(proof["proposals"]) == 2  # historical provenance stays intact
        assert proof["supporting_proposal"]["structure"] == IDENTITY

    args = ["--state", str(state), "--entry", ENTRY]
    assert cli.main(["status", *args]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["first_solution"]["origin"]["operation"] == "independent"
    assert len(summary["audits"]) == len(summary["qualifications"]) == 3
    assert sum(r["membership"] == "support" for r in summary["qualifications"]) == 1
    select, reopen = rewrite.select_bound, matching.reopen_group

    def check_selection(structure, *args, **kwargs):
        assert structure != PADDED
        return select(structure, *args, **kwargs)

    def check_group(index, snapshot, payload):
        assert all(p["id"] != original["id"] for p in payload["proposals"])
        return reopen(index, snapshot, payload)

    monkeypatch.setattr(rewrite, "select_bound", check_selection)
    monkeypatch.setattr(matching, "reopen_group", check_group)
    assert cli.main(["replay", *args, "--catalog", str(root)]) == 0
    assert [r["outcome"] for r in json.loads(capsys.readouterr().out)] == ["pass"] * 3


def test_first_save_syncs_state_before_publishing(catalog, tmp_path, monkeypatch):
    from oeis_learn import state

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    directory = tmp_path / "nested" / "state"
    synced = []
    sync = state.fsync_directory

    def observe(path):
        sync(path)
        synced.append(path)

    monkeypatch.setattr(state, "fsync_directory", observe)
    with CurrentArchive(root, directory) as session:
        points = session.points
        replace = os.replace

        def fail(src, dst):
            if dst.suffix == ".commit":
                assert directory.parent in synced
                assert directory in synced
                assert points.root in synced
                raise OSError("before commit")
            replace(src, dst)

        for after in (False, True):
            with monkeypatch.context() as patch:
                def fail_directory(path):
                    if path == directory:
                        if after:
                            sync(path)
                        raise OSError("recovery directory sync")
                    sync(path)
                patch.setattr(state, "fsync_directory", fail_directory)
                with pytest.raises(OSError, match="recovery directory sync"):
                    session.publish({}, {}, lambda: 0)
            assert not points._records()
        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", fail)
            with pytest.raises(OSError, match="before commit"):
                session.publish({}, {}, lambda: 0)
        assert not points._records()
        session.publish({}, {}, lambda: 0)
        first = points._records()[0]
        assert synced[-1] == points.root
        with monkeypatch.context() as patch:
            def fail_after(path):
                if path == points.root and len(points._records()) == 2:
                    raise OSError("after commit")
                sync(path)
            patch.setattr(state, "fsync_directory", fail_after)
            with pytest.raises(OSError, match="after commit"):
                session.publish({}, {}, lambda: 0)
        assert first.exists()
        assert points.record(1)[0]["generation"] == 1


def test_page_retirement_orders_manifest_and_directory_sync(tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages, state

    data = b"historical work" * 9000
    sync, replace, unlink = state.fsync_directory, os.replace, Path.unlink
    for stop in ("before_directory", "after_directory", "before_manifest", "after_manifest",
                 "before_unlink", "after_unlink"):
        folder = tmp_path / stop
        folder.mkdir()
        image = folder / hashlib.sha256(data).hexdigest()
        image.write_bytes(data)
        events = []

        def synced(path):
            if path == folder:
                boundary("before_directory")
            sync(path)
            events.append(path)
            if path == folder:
                boundary("after_directory")

        def boundary(tag):
            events.append(tag)
            if stop == tag:
                raise OSError(stop)

        def swapped(src, dst):
            if dst.suffix == ".json":
                boundary("before_manifest")
                replace(src, dst)
                boundary("after_manifest")
            else:
                replace(src, dst)

        def removed(path, *args, **kwargs):
            if path == image:
                assert folder in events
                assert events.index(folder / "pages") > events.index("after_manifest")
                boundary("before_unlink")
                unlink(path, *args, **kwargs)
                boundary("after_unlink")
            else:
                unlink(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(state, "fsync_directory", synced)
            patch.setattr(os, "replace", swapped)
            patch.setattr(Path, "unlink", removed)
            with pytest.raises(OSError, match=stop):
                checkpoint_pages.archive(image)
        assert image.exists() == (stop != "after_unlink")
        with checkpoint_pages.readable(image) as verified:
            assert verified.read_bytes() == data


def test_benchmark_pinned_endpoints_do_not_access_learners(catalog, tmp_path, monkeypatch):
    from oeis_learn.discovery_windows import benchmark

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as session:
        learners = set()
        for i in range(3):
            progress = dict(run_id="same", proposal_sources={"model": {"submitted": i}},
                            training_metrics={"optimizer_steps": 0}, decoded_tokens=i, worker_failures=0,
                            proposal_deferral_seconds=0, discovery_clock=dict(active_seconds=i, save_stalls=0,
                                                                            scope="active", from_generation=1),
                            discovery_events=dict(first_ids=0, first_by_band={}, first_by_source={}, first_by_route={}))
            session.publish(dict(index=i), progress, lambda: i)
            learners.add(session.points.root / session.points.record()[0]["learner"])
    original = Path.open

    def guarded(self, *args, **kwargs):
        assert self not in learners
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    assert benchmark(path, 1, 3)["proposals"] == 2


def test_repeated_reviews_share_learner_and_recover_current_summary(catalog, tmp_path):
    from oeis_learn import review
    import torch

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as session:
        session.publish(dict(pending_search={"pending_training_examples": 0}), {}, lambda: 1)
        first = session.points.record()[0]
    with CurrentArchive(root, path) as session:
        review.checkpoint(session)
        review.checkpoint(session)
        current = session.points.record()[0]
        assert current["generation"] == 3
        assert current["learner"] == first["learner"]
        assert "summary" not in torch.load(session.points.root / first["learner"], weights_only=True)
        assert current["parent"] == [2, session.points.record(2)[0]["work"]]
    with CurrentArchive(root, path) as session:
        assert session.saved["summary"]["save_generation"] == 3
        assert session.saved["bundle"]["pending_search"]["pending_training_examples"] == 0


def test_rotation_preserves_exact_historical_models(catalog, tmp_path, monkeypatch, capsys):
    from oeis_learn.evidence import score_model
    from oeis_learn.learning import Learner

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    path = tmp_path / "state"
    learner = Learner("cpu").capture()
    with CurrentArchive(root, path) as session:
        progress = dict(catalog_snapshot=session.snapshot["snapshot"], catalog_revision=session.snapshot["revision"],
                        run_id="fixture", model_version=learner["version"])
        files = []
        for i in range(3):
            bundle = dict(learner=learner, pending_search=dict(parent_blocks=[bytes([i])]))
            if i == 2:
                replace = os.replace

                def interrupt(src, dst):
                    if dst.suffix == ".commit":
                        raise OSError("before commit")
                    replace(src, dst)

                with monkeypatch.context() as patch:
                    patch.setattr(os, "replace", interrupt)
                    with pytest.raises(OSError, match="before commit"):
                        session.publish(bundle, progress, lambda: i)
                assert all(p.is_file() for p in files)
                assert session.points.record()[0]["generation"] == 2
            session.publish(bundle, progress, lambda: i)
            row = session.points.record()[0]
            files.append(session.points.root / row["learner"])
            if i == 0:
                before = score_model(path, 1)
        assert [p.is_file() for p in files] == [False, True, True]
        after = score_model(path, 1)
        assert before["score"] == after["score"]
        assert before["compact_weights_sha256"] == after["compact_weights_sha256"]
        compact = session.points.root / after["file"]
        assert session.points.digest(compact) == after["sha256"]
        assert cli.main(["related", "--state", str(path), "--catalog", str(root), "--generation", "1",
                         "--mode", "writer", "--entry", ENTRY, "--format", "json"]) == 0
        report = json.loads(capsys.readouterr().out)
        assert report["model"]["digest"] == after["compact_weights_sha256"]
        assert report["model"]["segment"] == compact.name
        compact.write_bytes(b"damaged scoring model")
        with pytest.raises(ValueError):
            score_model(path, 1)


def test_range_pointer_is_durable_before_use_and_repairable(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(40)]})
    target = tmp_path / "state"
    pointer = target / "prompts" / "ranges.json"
    sync = os.fsync

    def fail_pending(fd):
        if Path(f"/proc/self/fd/{fd}").resolve() == pointer.with_name("pending"):
            raise OSError("range sync interrupted")
        sync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail_pending)
        with pytest.raises(OSError, match="range sync interrupted"):
            CurrentArchive(root, target)
    assert not pointer.exists()
    with CurrentArchive(root, target) as arc:
        arc.publish({}, {}, lambda: 0)
    prior = pointer.read_bytes()
    pointer.write_bytes(b"{")
    with CurrentArchive(root, target) as resumed:
        assert resumed.generation == 1 and pointer.read_bytes() == prior


def test_missing_search_state_falls_back_but_pinned_scoring_survives(catalog, tmp_path):
    from contextlib import closing
    from fixtures.learner import admit_identity
    from oeis_learn.evidence import score_model
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "incomplete"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, path, "cpu", seed=53, **options)) as run:
        admit_identity(run, ENTRY)
        run.update_learner(1)
        run.save()
        run.update_learner(1)
        incomplete = run.capture()
        del incomplete["rng"], incomplete["catalog_order_cursor"]
        # The model, optimizer, summary and both content hashes still agree.
        run.archive.publish(incomplete, run.progress(), run.elapsed)

    status = saved_status(path)
    assert status["save_generation"] == 1
    assert "incomplete search" in status["recovery_warnings"][0][1]
    score = score_model(path, 2)
    assert score["generation"] == score["model_version"] == 2
    with closing(Run(root, path, "cpu", **options)) as restored:
        assert restored.archive.generation == restored.writer.version == 1
        assert restored.archive.rejected == status["recovery_warnings"]
