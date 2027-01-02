"""Pair independence, fallback selection and explicit repair after damage."""

import hashlib
import json
import os

import pytest

from fixtures.drivers import drain_checks, reclaimed_bytes
from fixtures.recovery_ranges import archived_ranges, verified_history, checkpoint_study
from oeis_learn import checkpoint_markers, checkpoint_rotation, review
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"


def test_live_rotates_and_reopens_with_independent_fallback(catalog, tmp_path):
    from random import Random
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn import training_snapshot
    from oeis_learn.timing import CoordinatorTiming

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    state = tmp_path / "trial"
    timing = CoordinatorTiming("summary")
    records = []
    with FittedReplay(root, state, timing=timing) as live:
        for version in range(5):
            live.enqueue([proposal(version+1)])
            drain_checks(live)
            list(live.deliveries())
            view = live.publisher.training()
            ticket, _ = view.sample_batch(Random(version), (1,), version)
            assert view.apply(ticket, version, lambda: None)
            with timing.checkpoint(version + 1):
                records.append(live.save({}))
        assert {"verify_live_steps", "verify_prior", "verify_fallback", "verify_new",
                "sqlite_backup", "archive_ranges", "verify_ranges"} <= timing.publications[-1]["phases"].keys()
        for i, row in enumerate(records):
            assert live.points.record(i+1)[0] == row
            assert (live.points.root / row["work"]).is_file() == (i >= 3)
        # The newest pair can fail independently of the standby. Neither
        # should depend on the archived first three work images.
        (live.points.root / records[-1]["work"]).write_bytes(b"damaged latest")
    with FittedReplay(root, state, restore=True) as resumed:
        assert resumed.points.head == records[-2]
        assert training_snapshot.step_coverage(resumed.db) == records[-2]["step_history"]
        assert training_snapshot.learning_step(resumed.db, 5) is None
        resumed.enqueue([proposal(4), proposal(5)])
        drain_checks(resumed)
        assert resumed.db.execute("SELECT count(*) FROM proposals_seen").fetchone() == (5,)


def test_empty_configuration_and_roots_cannot_bypass_recovery(catalog, tmp_path):
    from oeis_learn.state import saved_status

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "missing-roots"
    with CurrentArchive(root, path) as session:
        for n in (1, 2):
            session.publish(dict(version=n), {}, lambda: 0)
        marker = session.points._records()[0]
        with pytest.raises(ValueError, match="configuration or membership roots"):
            session.points.save(session.db, dict(configuration={}, roots={}), {})
    row = json.loads(marker.read_bytes())
    row["inputs"] = dict(configuration={}, roots={})
    raw = json.dumps(row).encode()
    marker.unlink()
    (marker.parent / f"{2:016}-{hashlib.sha256(raw).hexdigest()}.commit").write_bytes(raw)
    status = saved_status(path)
    assert status["save_generation"] == 1
    assert "configuration or membership roots" in status["recovery_warnings"][0][1]
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 1 and restored.rejected == status["recovery_warnings"]


def test_missing_search_state_falls_back_but_pinned_scoring_survives(catalog, tmp_path, monkeypatch):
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
        with pytest.raises(ValueError, match="incomplete search"):
            run.archive.publish(incomplete, run.progress(), run.elapsed)
        assert run.archive.points.record()[0]["generation"] == 1
        # Simulate the former writer so the legacy reader stays covered.
        with monkeypatch.context() as patch:
            patch.setattr(run.archive.points, "_verify_new", lambda row: ({}, None, None))
            run.archive.publish(incomplete, run.progress(), run.elapsed)

    status = saved_status(path)
    assert status["save_generation"] == 1
    assert "incomplete search" in status["recovery_warnings"][0][1]
    score = score_model(path, 2)
    assert score["generation"] == score["model_version"] == 2
    with closing(Run(root, path, "cpu", **options)) as restored:
        assert restored.archive.generation == restored.writer.version == 1
        assert restored.archive.rejected == status["recovery_warnings"]


@pytest.mark.parametrize("broken", [0, 1])
def test_five_split_checkpoints_independent_ranges_relocated_and_pinned(catalog, tmp_path, broken):
    import shutil
    from oeis_learn import checkpoint_pages, state
    from fixtures.admission import proposal

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    base = tmp_path/"source"
    with CurrentArchive(root, base) as session:
        points = session.points
        session.db.execute("CREATE TABLE immutable_data(value BLOB)")
        session.db.execute("INSERT INTO immutable_data VALUES(randomblob(360000))")
        for i in range(1, 6):
            session.enqueue([proposal(i)])
            drain_checks(session)
            session.refresh()
            session.publish({}, {}, lambda: 0)
    for i, row in enumerate(archived_ranges(points), 1):
        assert row["ranges"]["slot"] == (i-1) % 2
        assert row["tail"]["receipts"] == i
        assert not (points.root/row["work"]).exists()
        with points.publication(i) as (_, publisher):
            assert publisher.db.execute("SELECT count(*) FROM proposals_seen").fetchone() == (i,)
    moved = tmp_path/"moved"
    shutil.move(base, moved)
    points = state.RecoveryPoints(moved)
    recent = [points.record(generation)[0] for generation in (5, 4)]
    assets = [points.work_paths(row) for row in recent]
    assert set(assets[0]).isdisjoint(assets[1])
    assert all(p.stat().st_nlink == 1 for p in assets[0]+assets[1])
    # Reading a sealed image pins its ranges while cleanup is attempted.
    with checkpoint_pages.pin(points.root):
        assert points.cleanup_report(apply=True)["status"] == "deferred"
    orphan = assets[0][1].with_name("b"*64)
    orphan.write_bytes(b"uncommitted")
    foreign = points.root/"pages"/"notes"
    foreign.write_text("operator")
    assert reclaimed_bytes(points) == 0
    assert orphan.read_bytes() == b"uncommitted" and reclaimed_bytes(points) == 0 and foreign.is_file()
    assets[broken][1].write_bytes(b"damaged")
    assert points.record()[0]["generation"] == (4 if not broken else 5)
    assert points.cleanup_report(apply=True)["status"] == "deferred"


def test_split_old_failure_and_first_step_survive_single_range_loss(tmp_path, catalog):
    from random import Random
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn import checkpoint_pages, training_snapshot

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path/"history"
    failure = dict(proposal(90), assignment=None)
    with FittedReplay(root, path) as live:
        points = live.points
        live.enqueue([failure, proposal(1)])
        drain_checks(live)
        list(live.deliveries())
        for version in range(3):
            view = live.publisher.training()
            ticket, _ = view.sample_batch(Random(version), (1,), version)
            assert view.apply(ticket, version, lambda: None)
            live.save({})
        step = training_snapshot.learning_step(live.db, 1)
        blob, = live.db.execute("SELECT failed FROM proposals_seen WHERE failed IS NOT NULL").fetchone()
        assert blob and step
    rows = archived_ranges(points)
    for damaged, intact in ((2, 3), (3, 2)):
        row = rows[damaged-1]
        with points.publication(damaged) as (_, owner):
            size, = owner.db.execute("PRAGMA page_size").fetchone()
            pages = [n for n, in owner.db.execute("""SELECT rootpage FROM sqlite_schema
                      WHERE name IN ('learning_steps','proposals_seen')""")]
            assert len(pages) == 2
        files = points.work_paths(row)[1:]
        for page in pages:
            component = files[(page-1) * size // checkpoint_pages.PAGE_BYTES]
            original = component.rename(tmp_path/"fault")
            with FittedReplay(root, path, restore=True) as restored:
                assert restored.points.head == rows[intact-1]
                assert restored.db.execute("SELECT failed FROM proposals_seen WHERE failed IS NOT NULL").fetchone() == (blob,)
                assert training_snapshot.learning_step(restored.db, 1) == step
                assert restored.enqueue([failure]) == 0
                with pytest.raises(ValueError, match="conflicting"):
                    restored.enqueue([dict(failure, rng_ref="different")])
            original.rename(component)


def test_standalone_identical_pairs_repack_and_recover(catalog, tmp_path):
    from oeis_learn import repack, state
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "identical"
    with CurrentArchive(root, path) as session:
        rows = [session.save({}) for _ in range(3)]
        points = session.points
        assert len({r["work"] for r in rows}) == len({r["learner"] for r in rows}) == 1
        assert len(verified_history(points)[0]) == 3
    moved = tmp_path / "portable"
    repack.repack(path, moved)
    points = state.RecoveryPoints(moved)
    recent = [row for _, row in verified_history(points)[0][-2:]]
    for resolve in (points.learner_path, points.work_path):
        left, right = map(resolve, recent)
        assert not left.samefile(right)
        for broken, generation in ((left, 3), (right, 2)):
            backup = broken.rename(tmp_path / "held")
            try:
                with CurrentArchive(root, moved) as session:
                    assert session.generation == generation
            finally:
                backup.rename(broken)


@pytest.mark.parametrize("when", ["before_publication", "after_publication"])
def test_fallback_change_blocks_retirement(catalog, tmp_path, monkeypatch, when):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    with CurrentArchive(root, tmp_path / "late-change") as session:
        points = session.points
        session.publish({}, {}, lambda: 0)
        first = points.work_path(points.head)
        session.publish({}, {}, lambda: 0)
        fallback = points.work_path(points.head)
        if when == "before_publication":
            compact = checkpoint_rotation.prepare

            def change(*args):
                pending = compact(*args)
                fallback.write_bytes(b"damage")
                return pending

            monkeypatch.setattr(checkpoint_rotation, "prepare", change)
            with pytest.raises(ValueError, match="before publication"):
                session.publish({}, {}, lambda: 0)
            assert len(points._records()) == 2
        else:
            remember = points._remember

            def change(number):
                remember(number)
                fallback.write_bytes(b"damage")

            monkeypatch.setattr(points, "_remember", change)
            session.publish({}, {}, lambda: 0)
            assert points.record()[0]["generation"] == 3
        assert first.exists() and points.record(1)[0]["generation"] == 1


def test_legacy_identical_pair_needs_repack_before_retirement(catalog, tmp_path, monkeypatch):
    from oeis_learn import repack, state

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path, moved = tmp_path / "legacy", tmp_path / "portable"
    with CurrentArchive(root, path) as session:
        points = session.points
        first, second = [session.save({}) for _ in range(2)]
        assert first["work"] == second["work"]
        points.work_path(second).unlink()
        assert second.pop("work_replica")
        marker = points._records()[0]
        # Force a same-tick replacement even on fine-grained filesystems.
        stamp = checkpoint_markers.file_stamp
        before = stamp(points.root.stat())

        def same_tick(info):
            return before if (info.st_dev, info.st_ino) == before[:2] else stamp(info)

        monkeypatch.setattr(checkpoint_markers, "file_stamp", same_tick)
        marker.unlink()
        raw = json.dumps(second, sort_keys=True).encode()
        marker.with_name(f"{2:016d}-{hashlib.sha256(raw).hexdigest()}.commit").write_bytes(raw)
    assert points.record() == (second, [])
    assert "repack" in points.cleanup_report(apply=True)["reasons"][0]
    repack.repack(path, moved)
    copy = state.RecoveryPoints(moved)
    pair = [copy.work_path(row) for _, row in verified_history(copy)[0]]
    assert not pair[0].samefile(pair[1])


@pytest.mark.parametrize("damage", ["marker", "missing", "duplicate", "work"])
def test_fallback_branch_requires_explicit_repair(catalog, tmp_path, damage):
    from oeis_learn import repack
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "diverged"
    with CurrentArchive(root, path) as session:
        for i in (1, 2):
            session.publish({"generation": i}, {}, lambda: 0)
        marker = session.points._records()[0]
        damaged = marker if damage != "work" else session.points.work_path(session.points.head)
        before = damaged.read_bytes()
        if damage == "missing":
            damaged.unlink()
        elif damage == "duplicate":
            duplicate = marker.with_name(marker.name[:17] + "f"*64 + ".commit")
            duplicate.write_bytes(before)
        else:
            damaged.write_bytes(b"truncated")
    with CurrentArchive(root, path) as session:
        points = session.points
        assert session.generation == 1
        for generation in (3, 4):
            session.publish({"generation": generation}, {}, lambda: 0)
            assert session.generation == generation
        branch, _ = points.record(3)
        assert branch["parent"][0] == 1 and branch["rejected"][0][0] == 2
    with CurrentArchive(root, path) as resumed:
        assert resumed.generation == 4
    report = points.cleanup_report(apply=True)
    assert report["status"] == "deferred" and report["reasons"]
    copy = tmp_path / "copy"
    with pytest.raises(ValueError):
        repack.repack(path, copy)
    assert not copy.exists()
    if damage == "duplicate":
        duplicate.unlink()
    else:
        damaged.write_bytes(before)
    if damage == "missing":
        # A legacy writer kept its actual parent but no diagnostic reasons.
        marker = points._records()[1]
        branch.pop("rejected")
        raw = json.dumps(branch, sort_keys=True).encode()
        marker.unlink()
        marker.with_name(f"{3:016d}-{hashlib.sha256(raw).hexdigest()}.commit").write_bytes(raw)
    complete = points.cleanup_report(apply=True)
    assert complete["status"] == "complete"
    assert complete["fallbacks"][0]["reasons_recorded"] == (damage != "missing")
    repack.repack(path, copy)
    with CurrentArchive(root, copy) as resumed:
        assert resumed.generation == 4
        for n in range(1, 5):
            assert resumed.points.record(n)[0]["generation"] == n


@pytest.mark.parametrize("serialize", [False, True])
def test_equal_alternate_repair_after_fallback(catalog, tmp_path, monkeypatch, serialize):
    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 1)
        points = run.points
        parent = points.learner_path(points.head)
        run.publish({}, {}, lambda: 2, reuse_learner=True)
        target = points.learner_path(points.head)
    assert not parent.samefile(target)
    original = parent.read_bytes()
    target.write_bytes(b"damaged alternate")
    with CurrentArchive(root, path) as run:
        assert run.generation == 1

        def save():
            if serialize:
                run.publish({}, {}, lambda: 3)
            else:
                review.checkpoint(run)

        with monkeypatch.context() as patch:
            rename = os.replace

            def stop(src, dst):
                if dst == target:
                    assert src.read_bytes() == original
                    raise OSError("after copying learner")
                rename(src, dst)

            patch.setattr(os, "replace", stop)
            with pytest.raises(OSError, match="after copying learner"):
                save()
        assert parent.read_bytes() == original and target.read_bytes() == b"damaged alternate"
        with points.publication(1):
            save()
        save()
        assert run.generation == 4
    for lost, expected in ((target, 4), (parent, 3)):
        held = lost.rename(tmp_path / "held")
        with CurrentArchive(root, path) as resumed:
            assert resumed.generation == expected
        held.rename(lost)
    assert target.read_bytes() == parent.read_bytes() == original


@pytest.mark.parametrize("link", [True, False])
def test_equal_alternate_does_not_overwrite_foreign_learner(catalog, tmp_path, link):
    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 1)
        points = run.points
        parent = points.learner_path(points.head)
        target = parent.with_name(parent.name + ".replica")
        if link:
            target.hardlink_to(parent)
        else:
            target.write_bytes(b"unowned")
        before = target.read_bytes()
        with pytest.raises(ValueError):
            run.publish({}, {}, lambda: 2, reuse_learner=True)
        assert target.read_bytes() == before and len(points._records()) == 1
