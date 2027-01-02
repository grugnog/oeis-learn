"""Pinned review, historical scoring and relocation of recovery images."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fixtures.admission import proposal
from fixtures.drivers import drain_checks
from fixtures.publication import IDENTITY
from fixtures.recovery_ranges import archived_ranges, verified_history, checkpoint_study
from oeis_learn import attribution, cli, matching, rewrite, state, _native, checkpoint_reports
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"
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
        drain_checks(session)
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

    def check_group(index, snapshot, payload, *, origins):
        assert all(p["id"] != original["id"] for p in payload["proposals"])
        assert origins == ([ENTRY], any(map(rewrite.changed, payload["proposals"])))
        return reopen(index, snapshot, payload, origins=origins)

    monkeypatch.setattr(rewrite, "select_bound", check_selection)
    monkeypatch.setattr(matching, "reopen_group", check_group)
    assert cli.main(["replay", *args, "--catalog", str(root)]) == 0
    assert [r["outcome"] for r in json.loads(capsys.readouterr().out)] == ["pass"] * 3


@pytest.mark.parametrize("split", [False, True])
def test_benchmark_pinned_endpoints_do_not_access_learners(catalog, tmp_path, monkeypatch, split):
    from io import BytesIO
    from oeis_learn import checkpoint_pages
    from oeis_learn.discovery_windows import benchmark
    from oeis_learn.rewrite_failures import export_failures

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
    if split:
        archived_ranges(session.points)
    original = Path.open

    def guarded(self, *args, **kwargs):
        assert self not in learners
        return original(self, *args, **kwargs)

    readable = checkpoint_pages.readable

    def selected(path, *, header=None):
        assert (header is not None) == split
        return readable(path, header=header)

    monkeypatch.setattr(checkpoint_pages, "readable", selected)
    monkeypatch.setattr(Path, "open", guarded)
    assert benchmark(path, 1, 3)["proposals"] == 2
    report = export_failures(path, 1, BytesIO())
    assert report["through_generation"] == 3 and report["cases"] == 0


def test_archived_readers_use_the_verified_image_once(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages, state

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as session:
        session.publish({}, {}, lambda: 0)
        points = session.points
        work = points.root / points.head["work"]
    assert checkpoint_pages.archive(work)
    materialize = checkpoint_pages.materialize
    reads = []

    def observe(image, target=None):
        reads.append(image)
        return materialize(image, target)

    monkeypatch.setattr(checkpoint_pages, "materialize", observe)
    assert state.saved_status(path, ENTRY)["save_generation"] == 1
    with points.publication(1) as (record, owner):
        assert owner.generation == record["inputs"]["roots"]["generation"]
    assert cli.main(["related", "--state", str(path), "--catalog", str(root), "--generation", "1",
                     "--entry", ENTRY, "--mode", "structure"]) == 0
    assert reads == [work, work, work]


def test_repeated_reviews_keep_two_physical_learners_without_reserializing(catalog, tmp_path, monkeypatch):
    from oeis_learn import review
    import torch

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as session:
        session.publish(dict(pending_search={"pending_training_examples": 0}), {}, lambda: 1)
        first = session.points.record()[0]
    with CurrentArchive(root, path) as session:
        with monkeypatch.context() as patch:
            patch.setattr(torch, "save", lambda *a, **kw: pytest.fail("reserialized review learner"))
            review.checkpoint(session)
            prior = session.points.record()[0]
            second = session.points.learner_path(prior)
            assert not second.samefile(session.points.learner_path(first))
            stat = second.stat()
            review.checkpoint(session)
            after = second.stat()
            assert (after.st_ino, after.st_mtime_ns) == (stat.st_ino, stat.st_mtime_ns)
        current = session.points.record()[0]
        assert not session.points.learner_path(current).samefile(second)
        assert session.points.digest(second) == first["learner"]
        assert current["generation"] == 3
        assert current["learner"] == first["learner"]
        assert "summary" not in torch.load(session.points.root / first["learner"], weights_only=True)
        assert current["parent"] == [2, session.points.record(2)[0]["work"]]
    with CurrentArchive(root, path) as session:
        assert session.saved["summary"]["save_generation"] == 3
        assert session.saved["bundle"]["pending_search"]["pending_training_examples"] == 0


def test_moved_review_recovery_and_historical_scoring(catalog, tmp_path):
    from fixtures.admission import proposal
    from oeis_learn.state import replay
    from oeis_learn import review
    from oeis_learn.evidence import score_model
    from oeis_learn.learning import Learner
    from oeis_learn.state import RecoveryPoints
    from oeis_learn import checkpoint_pages, recovery_inventory

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    state = tmp_path / "original"
    learner = Learner("cpu").capture()
    with CurrentArchive(root, state) as session:
        session.enqueue([proposal()])
        drain_checks(session)
        list(session.deliveries())
        progress = dict(catalog_snapshot=session.snapshot["snapshot"], catalog_revision=session.snapshot["revision"],
                        run_id="fixture", model_version=learner["version"])
        for i in range(3):
            session.publish(dict(learner=learner, pending_search=dict(parent_blocks=[bytes([i])])),
                            progress, lambda: i)
    with CurrentArchive(root, state) as session:
        review.checkpoint(session)
        review.checkpoint(session)
        pair = [session.points.record(g)[0] for g in (4, 5)]
        key = pair[0]["learner"]
        assert key == pair[1]["learner"]
    moved = state.rename(tmp_path/"portable")
    points = RecoveryPoints(moved)
    first, second = map(points.learner_path, pair)
    assert not first.samefile(second)
    with checkpoint_pages.pin(points.root):
        history, files = verified_history(points)
        learners = {points.learner_path(row) for _, row in history} & files
        assert learners == {first, second}
        physical = recovery_inventory.census(moved, learners, {}, verified=True)
        assert physical["allocation_by_role"]["pinned"] == sum(p.stat().st_blocks*512 for p in learners)
    results = []
    for generation in range(1, 6):
        with points.publication(generation) as (row, publisher):
            assert publisher.verify() == row["inputs"]["roots"]
        receipt, = replay(root, moved, ENTRY, generation=generation)
        assert receipt["outcome"] == "pass"
        results.append(score_model(moved, generation)["score"])
    assert results == [results[0]]*5
    for damaged, keep in ((second, 4), (first, 5)):
        original = damaged.rename(tmp_path/"fault")
        try:
            with CurrentArchive(root, moved) as session:
                assert session.points.head == pair[keep-4]
                assert session.saved["summary"]["save_generation"] == keep
                assert session.saved["bundle"]["pending_search"]["parent_blocks"] == [bytes([2])]
            assert score_model(moved, keep)["score"] == results[0]
        finally:
            original.rename(damaged)


def test_first_review_detaches_embedded_summary_without_editing_the_source(catalog, tmp_path):
    from oeis_learn import review
    import torch

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    path = tmp_path / "embedded"
    with CurrentArchive(root, path) as session:
        summary = dict(save_generation=1, elapsed_seconds=15)
        bundle = dict(pending_search={"pending_training_examples": 0})
        session.db.execute("INSERT INTO training_status VALUES(?)", (json.dumps(summary),))
        first = session.save(dict(bundle=bundle, summary=summary))
        assert "summary" not in first
        original = session.points.root / first["learner"]
        data = original.read_bytes()
    with CurrentArchive(root, path) as session:
        assert session.saved == dict(bundle=bundle, summary=summary)
        review.checkpoint(session)
        second = session.points.record()[0]
        assert second["summary"]["save_generation"] == 2 and second["learner"] != first["learner"]
        assert torch.load(session.points.root / second["learner"], weights_only=True) == dict(bundle=bundle)
        review.checkpoint(session)
        assert session.points.record()[0]["learner"] == second["learner"]
        assert session.points.record(1)[0] == first
    assert original.read_bytes() == data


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
                    patch.setattr(state, "publish_marker", interrupt)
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


def test_pinned_readers_use_same_verified_image(catalog, tmp_path, monkeypatch):
    from oeis_learn import review, state
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "pinned-reader"
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 0)
    points = state.RecoveryPoints(path)
    controls = review.controls(path)
    try:
        review.request(controls, "job", root, run.snapshot["snapshot"], "both", "once", 1, 100)
        row = controls.execute("SELECT * FROM requests WHERE id='job'").fetchone()
        seen = []
        original = points._verify_image

        def capture(self, *args):
            publisher, proof = original(*args)
            seen.append(publisher.db)
            return publisher, proof

        def check(db):
            assert seen[-1] is db and points.cleanup_report(apply=True)["status"] == "deferred"
            return watermark(db)

        monkeypatch.setattr(type(points), "_verify_image", capture)
        watermark = review.watermark
        monkeypatch.setattr(review, "watermark", check)
        preview = review.preview(path, root, "both")
        assert preview["generation"] == 1
        assert review.committed_status(path, row)["generation"] == 1
    finally:
        controls.close()


def test_list_and_filtered_status_do_not_reexpand_history(catalog, tmp_path, monkeypatch, capsys):
    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.enqueue([proposal()])
        drain_checks(run)
        run.publish({}, {}, lambda: 1)
        run.publish({}, {}, lambda: 2)
        points = run.points
        latest = points.work_path(points.head)
    original = _native.training_seal
    visits = []

    def counted(db, *, scope):
        visits.append(scope)
        return original(db, scope=scope)

    monkeypatch.setattr(_native, "training_seal", counted)
    for kind, flags in [("sequences", ["--format", "ids"]), ("programs", ["--limit", "1"]),
                        ("programs", ["--entry", "A999999", "--format", "jsonl"])]:
        assert cli.main(["list", kind, "--state", str(path), *flags]) == 0
        assert (ENTRY in capsys.readouterr().out) == ("--entry" not in flags)
    assert state.saved_status(path, ENTRY)["first_solution"]["representative"]
    assert not visits
    # A narrow read still hashes every byte of the selected backup.
    latest.write_bytes(b"!" * latest.stat().st_size)
    assert state.saved_status(path, ENTRY)["save_generation"] == 1
    assert not visits
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 1
    assert "evidence" in visits


def test_entry_receipts_are_one_ordered_scan_with_interleaved_entries(tmp_path):
    from oeis_learn import publication

    def vm_steps():
        # Count VDBE instructions using the Python SQLite progress hook
        # against the exact same schema and rows as the native query.
        steps = 0

        def count():
            nonlocal steps
            steps += 1
            return 0

        with closing(sqlite3.connect(path)) as probe:
            probe.execute("SELECT * FROM recipient_verdicts LIMIT 0")
            probe.set_progress_handler(count, 1)
            assert list(checkpoint_reports._entry_receipts(probe, ENTRY)) == expected
            return steps

    path = tmp_path / "entry.sqlite"
    with closing(_native.Store(path)) as db:
        publication.Publisher(db, "d" * 64)
        db.execute("PRAGMA foreign_keys=OFF")
        expected, steps = [], []
        for start in (0, 410):
            db.execute("BEGIN")
            for i in range(start, start + 410):
                entry = ENTRY if i % 2 else "A000002"
                key = str(1000 - i)
                db.execute("INSERT INTO recipient_verdicts VALUES(?,?,?,0,?,0)",
                           (key, key, entry, '{"eligible":true}'))
                membership = ("active", "support", "withdrawn")[i % 3]
                if membership == "active":
                    db.execute("INSERT INTO current_examples VALUES(?,?,?)", (entry, key, key))
                elif membership == "withdrawn":
                    for duplicate in range(2):
                        db.execute("INSERT INTO membership_events VALUES(?,'withdrawal',?,1)", (key, duplicate))
                if entry == ENTRY:
                    expected.append((key, membership))
            db.execute("COMMIT")
            db.trace(True)
            assert list(checkpoint_reports._entry_receipts(db, ENTRY)) == expected
            queries = db.trace(False)
            assert len(queries) == 1
            plan = [r[-1] for r in db.execute("EXPLAIN QUERY PLAN " + queries[0], (ENTRY,))]
            assert any("entry=?" in row for row in plan)
            assert sum("TEMP B-TREE" in row for row in plan) <= 1
            steps.append(vm_steps())
        assert 0 < steps[0] < steps[1] < 2.1 * steps[0]


def test_automatic_rotation_preserves_all_historical_scores(catalog, tmp_path):
    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as live:
        points = live.points
        live.publish(dict(counter=1), {}, lambda: 1)
        score = points.learner_path(points.head)
        live.publish(dict(counter=2), {}, lambda: 2)
        live.publish(dict(counter=3), {}, lambda: 3)
        eligible = points.work_path(points.head)
        live.publish(dict(counter=4), {}, lambda: 4)
        raw = score.read_bytes()
        score.write_bytes(b"!" * len(raw))
        live.publish(dict(counter=5), {}, lambda: 5)
        assert eligible.exists() and points.record()[0]["generation"] == 5
        score.write_bytes(raw)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not eligible.exists()
