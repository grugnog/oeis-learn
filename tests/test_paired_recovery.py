"""Recovery pairs, historical queries and selection after damaged saves."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from fixtures.drivers import drain_checks, reclaimed_bytes
from fixtures.recovery_ranges import archived_ranges, verified_history
from fixtures.seals import current_roots
from oeis_learn import attribution, checkpoint_files, checkpoint_markers, checkpoint_rotation, cli, matching, rewrite, state
from oeis_learn import migration_stage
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
    monkeypatch.setattr(checkpoint_files, "fsync_directory", observe)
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
            patch.setattr(state, "publish_marker", fail)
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
        checkpoint_pages.claim(image, image, image.name)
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
                # The first sync preserves the resumable transaction. A
                # separate directory barrier must follow its final rename.
                assert folder / "pages" in events[events.index("after_manifest")+1:]
                boundary("before_unlink")
                unlink(path, *args, **kwargs)
                boundary("after_unlink")
            else:
                unlink(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(checkpoint_pages, "fsync_directory", synced)
            patch.setattr(checkpoint_files, "fsync_directory", synced)
            patch.setattr(os, "replace", swapped)
            patch.setattr(Path, "unlink", removed)
            with pytest.raises(OSError, match=stop):
                checkpoint_pages.archive(image)
        assert image.exists() == (stop != "after_unlink")
        with checkpoint_pages.readable(image) as verified:
            assert verified.read_bytes() == data


def test_pack_failure_retains_source_and_retry_is_identical(tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages as pages

    blocks = [bytes([n]) * pages.PAGE_BYTES for n in range(10)]
    data = b"".join([blocks[0], *blocks, blocks[0], b"tail"])
    digest = hashlib.sha256(data).hexdigest()
    for name in ("reference", "trial"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / digest).write_bytes(data)
        pages.claim(directory / digest, directory / digest, digest)
    assert pages.archive(tmp_path / "reference" / digest)
    image = tmp_path / "trial" / digest
    folder = image.parent / "pages"
    stage = pages._compress

    def interrupt(block):
        if block == blocks[5]:
            raise OSError("range failure")
        return stage(block)

    with monkeypatch.context() as patch:
        patch.setattr(pages, "_compress", interrupt)
        with pytest.raises(OSError, match="range failure"):
            pages.archive(image)
    assert image.read_bytes() == data
    assert not (folder / (digest + ".json")).exists()
    assert all(p.is_file() for p in folder.iterdir())
    assert pages.archive(image, retire=False)
    assert image.read_bytes() == data
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == {
        p.name: p.read_bytes() for p in (tmp_path / "reference" / "pages").iterdir()}
    # A previously shared range must still be read and verified before unlink.
    (folder / (digest + ".pack")).write_bytes(b"damaged")
    with pytest.raises(ValueError, match="recovery range"):
        pages.archive(image)
    assert image.read_bytes() == data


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


def test_fresh_work_schema_joins_transaction_and_needs_no_upgrade():
    from contextlib import closing
    from oeis_learn import _native, publication
    from oeis_learn.obligations import WorkLedger

    with closing(_native.Store(":memory:")) as db:
        db.trace(True)
        db.execute("BEGIN")
        WorkLedger(db)
        publication.Publisher(db, "a" * 64)
        statements = db.trace(False)
        assert not any("ALTER TABLE" in sql.upper() for sql in statements)
        assert db.in_transaction
        for name, fields in (("visible_order", {"slot", "born"}),
                             ("learning_use", {"first_step"}), ("work_load", {"extra"})):
            assert fields <= {row[1] for row in db.execute(f"PRAGMA table_info({name})")}
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='visible_delivery'").fetchone()
        db.execute("ROLLBACK")
        assert not db.execute("SELECT name FROM sqlite_schema").fetchall()


def test_live_database_uses_one_sqlite_build(catalog, tmp_path, monkeypatch):
    """Exercise both the writer and the in-process worker at a real WAL boundary."""
    import sqlite3
    from contextlib import closing
    from oeis_learn import _native

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    directory = tmp_path / "native"
    connect = sqlite3.connect

    def separate_files_only(path, *args, **kwargs):
        assert "current.sqlite" not in str(path)
        return connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", separate_files_only)
    with CurrentArchive(root, directory) as run:
        db, reader = run.db, run.worker._reader()
        assert isinstance(db, _native.Store) and isinstance(reader, _native.Store)
        for name, expected in (("journal_mode", "wal"), ("synchronous", 1),
                               ("foreign_keys", 1), ("recursive_triggers", 1)):
            assert db.execute("PRAGMA " + name).fetchone() == (expected,)
        db.execute("SAVEPOINT group_effects")
        db.execute("INSERT INTO visible_order(work,request) VALUES('first',x'0001')")
        assert db.execute("SELECT n,bytes FROM visible_load").fetchone() == (1, 2)
        assert reader.execute("SELECT n,bytes FROM visible_load").fetchone() == (0, 0)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO visible_order(work,request) VALUES('first',x'02')")
        with pytest.raises(RuntimeError, match="transaction"):
            db.backup_to(directory / "invalid")
        db.execute("ROLLBACK TO group_effects")
        db.execute("RELEASE group_effects")
        assert db.execute("SELECT n,bytes FROM visible_load").fetchone() == (0, 0)
        with pytest.raises(sqlite3.OperationalError):
            reader.execute("DELETE FROM visible_order")
        run.publish({}, {}, lambda: 0)
        marker, _ = run.points.record()
        with closing(connect(run.points.root / marker["work"])) as cold:
            assert cold.execute("PRAGMA journal_mode").fetchone() == ("delete",)
            assert current_roots(cold) == marker["inputs"]["roots"] == run.publisher.verify()
    with CurrentArchive(root, directory) as restored:
        assert restored.generation == 1 and not restored.rejected


def test_native_cursor_preserves_types_and_nested_writes(tmp_path):
    from contextlib import closing
    from oeis_learn import _native

    with closing(_native.Store(tmp_path / "typed.sqlite")) as db:
        db.execute("CREATE TABLE typed(i PRIMARY KEY, t TEXT, b TEXT, r, n)")
        rows = [(i, f"Snow ❄ {i}", b"\x00" * 8192, i / 10., None) for i in range(256)]
        assert db.executemany("INSERT INTO typed VALUES (?,?,?,?,?)", iter(rows)).rowcount == len(rows)
        assert db.execute("SELECT :x, :x, :y", dict(y=2, x=1, unused=3)).fetchone() == (1, 1, 2)
        result = db.execute("SELECT * FROM typed ORDER BY i")
        assert result.fetchone() == rows[0]
        db.execute("DELETE FROM typed")
        assert result.fetchmany(12) == rows[1:13]
        assert list(result) == rows[13:]
        assert result.fetchone() is None


def test_invalid_checkpoint_never_retires_its_predecessors(catalog, tmp_path, monkeypatch):
    """Changing the work image during serialization invalidates the freeze."""
    import torch

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "split"
    with CurrentArchive(root, path) as run:
        for generation in (1, 2):
            run.publish({"item": generation}, {}, lambda: 0)
        records = [run.points.record(g)[0] for g in (1, 2)]
        save = torch.save

        def publish_while_serializing(*args, **kwargs):
            run.db.execute("UPDATE evaluation_counts SET n=n+1")
            run.db.execute("INSERT OR REPLACE INTO evaluation_counts VALUES('late',1)")
            save(*args, **kwargs)

        monkeypatch.setattr(torch, "save", publish_while_serializing)
        with pytest.raises(RuntimeError, match="frozen"):
            run.publish({"item": 3}, {}, lambda: 0)
        assert len(run.points._records()) == 2
        for row in records:
            assert all(run.points.digest(run.points.root / row[key]) == row[key] for key in ("work", "learner"))
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 2 and not restored.rejected


def test_recovery_charges_a_repeated_pin_once_per_manifest(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "shared"
    results = (b"shared", b"peer", b"shared")
    with CurrentArchive(root, path) as run:
        for name in ("first", "second"):
            run.ledger.submit(name, b"versions", [(0, 1)], results=results)
        run.publish({}, {}, lambda: 0)
    with CurrentArchive(root, path) as resumed:
        for name in ("first", "second"):
            assert resumed.ledger.get(name).results == results
        assert resumed.db.execute("SELECT pins FROM work_objects WHERE payload=?", (b"shared",)).fetchone() == (2,)
        resumed.db.execute("UPDATE work_objects SET pins=1 WHERE payload=?", (b"shared",))
        with pytest.raises(ValueError, match="pin count"):
            resumed.publish({}, {}, lambda: 0)


def test_recovery_rejects_hash_valid_pin_damage(catalog, tmp_path):
    import sqlite3
    from contextlib import closing
    from oeis_learn.state import saved_status

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "pins"
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 0)
        run.enqueue([dict(run="pin", cursor=1, entry=ENTRY, solver="fast", model_version=0,
                          policy="fit", origin=attribution.origin("model"), rng_ref="r1",
                          structure=IDENTITY, assignment=[])])
        run.publish({}, {}, lambda: 0)
        marker = run.points._records()[0]
    row = json.loads(marker.read_bytes())
    image = marker.parent / row["work"]
    with closing(sqlite3.connect(image)) as db, db:
        assert db.execute("UPDATE work_objects SET pins=pins+1").rowcount > 0
    row["work"] = hashlib.sha256(image.read_bytes()).hexdigest()
    image.rename(image.parent / row["work"])
    data = json.dumps(row).encode()
    marker.unlink()
    (marker.parent / f"{2:016}-{hashlib.sha256(data).hexdigest()}.commit").write_bytes(data)
    status = saved_status(path)
    assert status["save_generation"] == 1
    assert "pin" in status["recovery_warnings"][0][1]
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 1 and not restored.ledger.pending()
        assert restored.rejected == status["recovery_warnings"]


def test_recovery_pages_reject_trailing_bytes_and_overlong_output(tmp_path):
    import zlib
    from oeis_learn import checkpoint_pages

    original = b"page" * 16384
    image = tmp_path / hashlib.sha256(original).hexdigest()
    image.write_bytes(original)
    with pytest.raises(ValueError, match="unowned"):
        checkpoint_pages.archive(image)
    checkpoint_pages.claim(image, image, image.name)
    checkpoint_pages.archive(image)
    _, _, chunk = checkpoint_pages.segments(image)
    for block in (zlib.compress(original) + b"trailing", zlib.compress(original * 2)):
        chunk.write_bytes(block)
        with pytest.raises(ValueError, match="recovery range"):
            checkpoint_pages.materialize(image)


def test_install_failure_never_rewinds_a_verified_pair(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    with CurrentArchive(root, tmp_path / "state") as run:
        for generation in (1, 2):
            run.publish({"item": generation}, {}, lambda: 0)

    class Destination:
        def restore_from(self, source):
            summary, = source.execute("SELECT summary FROM training_status").fetchone()
            assert json.loads(summary)["save_generation"] == 2
            raise ValueError("installation failed")

    with pytest.raises(ValueError, match="^installation failed$"):
        run.points.restore(Destination(), run.configuration)


def test_restore_waits_for_verified_pair_before_discarding_corrupt_tail(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    directory = tmp_path / "remnants"
    with CurrentArchive(root, directory) as run:
        run.publish({"generation": 1}, {}, lambda: 0)
        row, _ = run.points.record()
    tail, work = directory / "current.sqlite", directory / "recovery" / row["work"]
    tail.write_bytes(b"interrupted staging image" * 50)
    original = work.read_bytes()
    work.write_bytes(b"corrupt durable image")
    with pytest.raises(ValueError, match="no valid recovery point"):
        CurrentArchive(root, directory)
    assert tail.read_bytes() == b"interrupted staging image" * 50
    work.write_bytes(original)
    with CurrentArchive(root, directory) as restored:
        assert restored.generation == 1 and restored.saved["bundle"] == {"generation": 1}
        assert restored.db.execute("PRAGMA journal_mode").fetchone() == ("wal",)


@pytest.mark.parametrize("layout", ["pre_load", "pre_pages", "pre_flow"])
def test_older_ledger_rebuilds_only_on_private_copy(catalog, tmp_path, layout):
    import sqlite3
    from contextlib import closing
    from oeis_learn.state import saved_status

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / layout
    with CurrentArchive(root, path) as session:
        session.enqueue([dict(run="legacy", cursor=1, entry=ENTRY, solver="fast", model_version=0,
                              policy="fit", origin=attribution.origin("model"), rng_ref="r1",
                              structure=IDENTITY, assignment=[])])
        session.publish({}, {}, lambda: 0)
        marker, = session.points._records()
        charge = session.ledger.stats()["active_bytes"]
        clock = session.db.execute("SELECT * FROM work_clock").fetchone()
    row = json.loads(marker.read_bytes())
    image = marker.parent / row["work"]
    # Reproduce the successive ledger layouts while retaining every signed
    # manifest, object, scheduling position and durable byte count.
    with closing(sqlite3.connect(image)) as db, db:
        db.executescript("""
            PRAGMA user_version=0;
            DROP TRIGGER forget_continuation;
            DROP TRIGGER reserve_delivery;
            DROP TRIGGER update_delivery;
            DROP TRIGGER release_delivery;
            DROP TABLE continuation_checks;
            DROP TRIGGER admit_work;
            DROP TRIGGER retire_work;
            DROP TRIGGER suspend_work;
            DROP TRIGGER open_load;
            DROP TRIGGER resize_load;
            DROP TABLE work_flow;
            DROP TABLE work_intake;
            DROP TABLE work_repair;
        """)
        if layout != "pre_flow":
            db.executescript("""
                DROP TRIGGER forget_pages;
                DROP TABLE work_pages;
                DROP TABLE work_gaps;
                DROP INDEX delivery_fifo;
                DROP INDEX delivery_age;
                DROP TABLE visible_load;
                ALTER TABLE visible_order DROP COLUMN born;
                ALTER TABLE visible_order DROP COLUMN slot;
            """)
            if layout == "pre_load":
                db.executescript("DROP TRIGGER forget_load; DROP TABLE work_load;")
            else:
                db.execute("ALTER TABLE work_load DROP COLUMN extra")
    row["work"] = hashlib.sha256(image.read_bytes()).hexdigest()
    image = image.rename(image.parent / row["work"])
    raw = json.dumps(row).encode()
    marker.unlink()
    (marker.parent / f"{1:016}-{hashlib.sha256(raw).hexdigest()}.commit").write_bytes(raw)

    assert saved_status(path)["save_generation"] == 1
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 1 and not restored.rejected
        assert restored.db.execute("SELECT * FROM work_clock").fetchone() == clock
        assert restored.ledger.stats()["active_bytes"] == charge > 0
        assert restored.db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert restored.db.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert {name for name, in restored.db.execute(
            "SELECT name FROM sqlite_schema WHERE tbl_name='visible_order'")} >= {
                "delivery_fifo", "delivery_age", "reserve_delivery", "update_delivery", "release_delivery"}
        assert restored.db.execute("SELECT slot,born FROM visible_order").fetchone() == (
            None, clock[1] if layout == "pre_flow" else 0)
        assert restored.db.execute("SELECT n,bytes FROM visible_load").fetchone() == (
            1, restored.db.execute("SELECT length(request) FROM visible_order").fetchone()[0])
        restored.db.verify_ledger()
        assert restored.claim() is not None
    assert hashlib.sha256(image.read_bytes()).hexdigest() == row["work"]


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


@pytest.mark.parametrize("point", ["before_rotation", "before_marker", "marker_synced"])
def test_failed_publication_does_not_advance_checkpoint(tmp_path, catalog, point):
    import errno
    from oeis_learn import state

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    base = tmp_path/"state"
    with CurrentArchive(root, base) as session:
        points = session.points
        for _ in range(2):
            session.publish({}, {}, lambda: 0)
        def fail(phase):
            if phase == point:
                raise OSError(errno.ENOSPC, "scratch full")

        points.checkpoint_fault = fail
        with pytest.raises(OSError, match="scratch full"):
            session.publish({}, {}, lambda: 0)
    points = state.RecoveryPoints(base)
    assert points.record()[0]["generation"] == 2
    assert points.record(1)[0]["generation"] == 1
    assert points.cleanup_report(apply=True)["status"] == "complete" and reclaimed_bytes(points) == 0


def test_historical_ranges_have_independent_manifests(catalog, tmp_path):
    from oeis_learn import checkpoint_pages

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    with CurrentArchive(root, tmp_path/"history") as session:
        points = session.points
        for _ in range(3):
            session.save({})
    first, second, third = archived_ranges(points)
    assert first["work"] == second["work"] == third["work"]
    a, b, c = map(points.work_paths, (first, second, third))
    assert a == c and set(a).isdisjoint(b)
    assert reclaimed_bytes(points) == 0
    b[0].write_bytes(b"{}")
    assert points.record()[0] == third
    with pytest.raises(ValueError, match="manifest"):
        checkpoint_pages.verify_cut(points.root/second["work"], second["ranges"])
    assert points.cleanup_report(apply=True)["status"] == "deferred"


def test_standalone_pack_cannot_substitute_for_historical_ranges(catalog, tmp_path):
    from shutil import copyfile
    from oeis_learn import checkpoint_pages, recovery_inventory

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    with CurrentArchive(root, tmp_path / "history") as session:
        points = session.points
        for _ in range(3):
            session.save({})
    first, _, _ = archived_ranges(points)
    path = points.work_path(first)
    with checkpoint_pages.pin(points.root, exclusive=True):
        with checkpoint_pages.readable(path, header=first["ranges"]) as image:
            copyfile(image, path)
        pending = {path: checkpoint_pages.archive(path, retire=False)}
        deps = {}
        recovery_inventory.pin_history(points, points.history(), pending, deps)
        assets = points.work_paths(first)
        assert set(assets) <= deps.keys()
        assets[0].write_bytes(b"{}")
        with pytest.raises(ValueError, match="manifest"):
            recovery_inventory.pin_history(points, points.history(), pending, {})


def test_interrupted_range_cleanup_and_first_standalone_save(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "history"
    with CurrentArchive(root, directory) as session:
        for _ in range(2):
            session.publish({}, {}, lambda: 0)
    first, second = archived_ranges(session.points)
    with CurrentArchive(root, directory) as session:
        points = session.points
        assert points.head == second
        assert not hasattr(points, "split") and not hasattr(checkpoint_pages, "freeze")
        # A torn old range never grants ownership. An authenticated orphan
        # can be reclaimed on a retry even after the previous unlink failed.
        folder = points.work_paths(first)[0].parent
        torn = folder / ("c" * 64)
        torn.write_bytes(b"partial")
        for key in ("d", "e"):
            orphan = folder / (key * 64)
            orphan.write_bytes(b"unused")
            checkpoint_pages.claim(orphan, orphan, points.digest(orphan))
        unlink = Path.unlink

        def interrupted(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if path.parent == folder:
                raise InterruptedError("after unlink")

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", interrupted)
            assert points.cleanup_report(apply=True)["status"] == "deferred"
        assert reclaimed_bytes(points) == len(b"unused") and reclaimed_bytes(points) == 0
        assert torn.read_bytes() == b"partial"
        assert points.record()[0] == second and points.record(1)[0] == first
        session.publish({}, {}, lambda: 0)
        latest = points.head
        assert latest["parent"] == [2, second["work"]]
        assert "ranges" not in latest and "tail" not in latest
        assert points.work_path(latest).is_file()
        assert points.record(2)[0] == second
    with CurrentArchive(root, directory) as session:
        assert session.points.head == latest
    points.work_path(latest).write_bytes(b"lost")
    with CurrentArchive(root, directory) as session:
        assert session.points.head == second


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


@pytest.mark.parametrize("loss", ["rename", "delete", "migration", "all"])
def test_lost_only_commit_does_not_restart_training(catalog, tmp_path, loss):
    from shutil import rmtree
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "missing"
    with CurrentArchive(root, directory) as session:
        session.publish({"prior": 1}, {}, lambda: 0)
        marker, = session.points._records()
    if loss == "rename":
        marker.rename(marker.with_suffix(".typo"))
    elif loss == "delete":
        marker.unlink()
    else:
        rmtree(directory / "recovery")
        if loss == "migration":
            # A malformed layout would be refused before recovery sees the missing markers.
            (directory / "migration.json").write_text(json.dumps({"storage": {"layout": "parquet"}}))
    tail = directory / "current.sqlite"
    before = tail.read_bytes()
    with pytest.raises(ValueError, match="repair"):
        CurrentArchive(root, directory)
    assert tail.read_bytes() == before
    assert not list(directory.glob("uncommitted-*"))


def test_interrupted_first_save_can_retry(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "fresh"
    with CurrentArchive(root, directory) as session:
        replace = os.replace

        def fail(src, dst):
            if dst.suffix == ".commit":
                raise InterruptedError
            return replace(src, dst)

        with monkeypatch.context() as patch:
            patch.setattr(state, "publish_marker", fail)
            with pytest.raises(InterruptedError):
                session.publish({"first": False}, {}, lambda: 0)
    with CurrentArchive(root, directory) as retry:
        assert retry.generation == 0
        retry.publish({"first": True}, {}, lambda: 0)
    with CurrentArchive(root, directory) as resumed:
        assert resumed.saved["bundle"] == {"first": True}


def test_lost_first_commit_after_rename_cannot_reset(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "first-published"
    with CurrentArchive(root, directory) as session:
        def crash(number):
            assert number == 1
            raise InterruptedError("after rename")

        monkeypatch.setattr(session.points, "_remember", crash)
        with pytest.raises(InterruptedError):
            session.publish({}, {}, lambda: 0)
        marker, = session.points._records()
    marker.unlink()
    with pytest.raises(ValueError, match="repair"):
        CurrentArchive(root, directory)


@pytest.mark.parametrize("previous", [0, 1, 2])
@pytest.mark.parametrize("damage", ["roots", "learner"])
def test_save_validates_each_pair_before_commit(catalog, tmp_path, monkeypatch, previous, damage):
    import torch
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "invalid-pair"
    with CurrentArchive(root, path) as session:
        points = session.points
        for i in range(previous):
            session.publish({"iteration": i}, {}, lambda: 0)
        markers = points._records()
        head = points.head
        with monkeypatch.context() as patch:
            if damage == "roots":
                roots = session.publisher.roots

                def damaged_roots(**options):
                    return dict(roots(**options), evidence="0"*64)

                patch.setattr(session.publisher, "roots", damaged_roots)
            else:
                save = torch.save
                patch.setattr(torch, "save", lambda bundle, path: save({"bundle": 7}, path))
            with pytest.raises(ValueError):
                session.publish({"iteration": previous}, {}, lambda: 0)
        assert points._records() == markers and points.head == head
        for generation in range(1, previous+1):
            assert points.record(generation)[0]["generation"] == generation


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


def test_working_copy_cannot_change_imported_prefix(stopped_publication, tmp_path):
    from oeis_learn import migration, review
    old = stopped_publication
    path, stage = tmp_path / "installed", tmp_path / "stage"
    args = old.state, old.catalog, path
    approved = migration.migrate(*args, stage=stage)
    migration.migrate(*args, approved["digest"], stage=stage)
    for sql in ("UPDATE audit_events SET matched=matched+1 WHERE ordinal=1",
                "UPDATE audit_events SET slot=slot+1 WHERE ordinal=1",
                "UPDATE audit_profiles SET data='{}' WHERE id=1",
                "UPDATE proposal_profiles SET selection='{}' WHERE id=1",
                "UPDATE evidence_objects SET payload=x'11' WHERE id=1",
                "UPDATE evidence_blocks SET chain=zeroblob(32) WHERE id=1"):
        with CurrentArchive(old.catalog, path) as run:
            head = run.points.head
            assert run.db.execute(sql).rowcount > 0
            with pytest.raises(ValueError, match="imported|invalid active publication reference"):
                review.checkpoint(run)
            assert run.points.record()[0] == head and len(run.points._records()) == 1


def test_standalone_rotation_packs_immutable_pages_once(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages as pages
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "history-packed"
    materialize = pages.materialize
    reads = []

    def observe(work, *args, **kwargs):
        reads.append(work)
        return materialize(work, *args, **kwargs)

    monkeypatch.setattr(pages, "materialize", observe)
    with CurrentArchive(root, path) as session:
        session.db.execute("CREATE TABLE corpus(v BLOB)")
        session.db.execute("INSERT INTO corpus VALUES(randomblob(4200000))")
        points = session.points
        originals = []
        for generation in range(1, 6):
            session.publish({"generation": generation}, {}, lambda: 0)
            originals.append(points.work_path(points.head))
        assert reads == originals[:-2]
        folder = points.root / "pages"
        assert len(list(folder.iterdir())) <= pages.ARCHIVE_FILES * 3
        assert sum(p.stat().st_size for p in folder.iterdir()) < 2 * originals[-1].stat().st_size
        for n in range(1, 6):
            assert points.record(n)[0]["generation"] == n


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
            publisher = original(*args)
            seen.append(publisher.db)
            return publisher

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


def test_repack_reports_pinned_and_refreshes_current(catalog, tmp_path):
    from contextlib import closing
    import sqlite3
    from oeis_learn import repack
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    for split in (False, True):
        src = tmp_path / f"source-{split}"
        new = tmp_path / f"copy-{split}"
        with CurrentArchive(root, src) as session:
            session.publish({}, {}, lambda: 0)
            session.db.execute("CREATE TABLE unsaved(v)")
        if split:
            archived_ranges(session.points)
        result = repack.repack(src, new, page_size=8192)
        assert result["skipped_pinned"] == int(split)
        assert result["rewritten"] == int(not split)
        with closing(sqlite3.connect(new / "current.sqlite")) as db:
            assert db.execute("PRAGMA page_size").fetchone() == (8192,)
            assert db.execute("SELECT name FROM sqlite_schema WHERE name='unsaved'").fetchone() is None


def test_repack_checks_installation_and_retained_rollback(stopped_publication, tmp_path):
    from oeis_learn import migration, repack, state

    old = stopped_publication
    installed, stage, dest = tmp_path / "installed", tmp_path / "stage", tmp_path / "copy"
    args = old.state, old.catalog, installed
    approved = migration.migrate(*args, stage=stage)
    migration.migrate(*args, approved["digest"], stage=stage)
    report = json.loads((installed / "migration.json").read_bytes())
    previous = installed / "history" / f'epoch-{report["source"]["epoch"]}'
    prior = state.RecoveryPoints(previous)
    retained = prior.work_path(prior.record()[0])
    assert str(retained.relative_to(previous)) in report["rollback"]["assets"]
    for source in (retained, installed / "installation.json"):
        backup = source.rename(tmp_path / "saved")
        with pytest.raises(ValueError, match="portable dependency"):
            repack.repack(installed, dest)
        source.write_bytes(b"changed")
        with pytest.raises(ValueError, match="portable dependency"):
            repack.repack(installed, dest)
        assert not dest.exists()
        backup.replace(source)
    repack.repack(installed, dest, page_size=8192)
    migration_stage.install_seal(dest, report)
    twice = tmp_path / "twice"
    repack.repack(dest, twice, page_size=4096)
    migration_stage.install_seal(twice, report)
    installed.rename(tmp_path / "offline")
    dest.rename(tmp_path / "also-offline")
    with CurrentArchive(old.catalog, twice) as live:
        assert live.generation == 1
        assert verified_history(state.RecoveryPoints(twice))[0]
    assert (twice / retained.relative_to(installed)).is_file()


def test_cleanup_dry_run_late_retry_and_owned_only(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages, state
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source = tmp_path / "orphaned"
    with CurrentArchive(root, source) as live:
        points = live.points
        live.publish({"first": True}, {}, lambda: 0)
        first = points.work_path(points.head)
        with points.publication(1):
            for i in (2, 3, 4):
                live.publish({"generation": i}, {}, lambda: 0)
            assert first.is_file()
            assert "pin" in points.cleanup_report(apply=True)["reasons"][0]
        live.publish({"generation": 5}, {}, lambda: 0)
        with monkeypatch.context() as patch:
            def stop(*args):
                raise InterruptedError("before marker")
            patch.setattr(points, "_verify_new", stop)
            with pytest.raises(InterruptedError):
                live.publish({"interrupted": True}, {}, lambda: 0)
    directory = source.rename(tmp_path / "moved")
    points = state.RecoveryPoints(directory)
    foreign = points.root / hashlib.sha256(b"unowned").hexdigest()
    foreign.write_bytes(b"unowned")
    stage = points.root / "pages" / "interrupted" / "archive.pack"
    stage.parent.mkdir(parents=True)
    stage.write_bytes(b"unrecognized staged work")
    inspected = points.cleanup_report()
    assert inspected["status"] == "inspection" and not inspected["removed_files"]
    assert inspected["expected_allocated_bytes"] > 0 and inspected["unowned_allocated_bytes"] > 0
    assert inspected["inventory_complete"] and inspected["live_allocated_bytes"] > 0
    assert inspected["staged_allocated_bytes"] == stage.stat().st_blocks*512
    assert inspected["execution_cache"]["overage_bytes"] == 0
    assert inspected["cache_allocated_bytes"] and not inspected["cache_recomputations"]
    assert points.work_path(points.history()[0][1]).is_file()
    with monkeypatch.context() as patch:
        original = checkpoint_pages.remove_owned
        def swap(path, stamp):
            if path.name == first.name:
                path.rename(tmp_path / "quarantine")
                path.write_bytes(b"unrelated")
            original(path, stamp)
        patch.setattr(checkpoint_pages, "remove_owned", swap)
        assert points.cleanup_report(apply=True)["status"] == "deferred"
    replaced = points.root / first.name
    assert replaced.read_bytes() == b"unrelated"
    (tmp_path / "quarantine").replace(replaced)
    result = points.cleanup_report(apply=True)
    assert result["status"] == "complete" and result["removed_files"] >= 3
    assert result["removed_allocated_bytes"] == inspected["expected_allocated_bytes"]
    assert result["net_reclaimed_allocated_bytes"] == (
        result["removed_allocated_bytes"] - result["created_allocated_bytes"])
    assert reclaimed_bytes(points) == 0 and foreign.read_bytes() == b"unowned"
    assert stage.read_bytes() == b"unrecognized staged work"
    assert points.record(1)[0]["generation"] == 1


def test_cleanup_counts_interrupted_unlink_and_resumes(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    with CurrentArchive(root, tmp_path / "partial") as live:
        points = live.points
        live.publish({}, {}, lambda: 0)
        with points.publication(1):
            for n in range(2, 5):
                live.publish({"n": n}, {}, lambda: 0)
    unlink = checkpoint_pages.remove_owned

    def after_unlink(*args):
        unlink(*args)
        raise OSError("injected interruption")

    with monkeypatch.context() as patch:
        patch.setattr(checkpoint_pages, "remove_owned", after_unlink)
        result = points.cleanup_report(apply=True)
    assert result["status"] == "deferred" and result["removed_files"] == 1
    assert 0 < result["removed_allocated_bytes"] < result["expected_allocated_bytes"]
    retry = points.cleanup_report(apply=True)
    assert retry["status"] == "complete"
    assert retry["removed_allocated_bytes"] == result["remaining_allocated_bytes"]
    assert reclaimed_bytes(points) == 0


def test_restore_temp_sweep_needs_owned_inode_and_publisher_lock(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "restore-scratch"
    with CurrentArchive(root, directory) as live:
        live.publish({}, {}, lambda: 0)
        owned, foreign, replaced = (directory / f".restoring-{n:016x}" for n in range(3))
        for path in (owned, foreign, replaced):
            path.write_bytes(b"partial")
        stat = owned.stat()
        for path in (owned, replaced):
            path.with_suffix(".owner").write_text(f"restore/v1 {stat.st_dev} {stat.st_ino}\n")
        installed = directory / ".restoring-1111111111111111.owner"
        current = (directory / "current.sqlite").stat()
        installed.write_text(f"restore/v1 {current.st_dev} {current.st_ino}\n")
        with pytest.raises(BlockingIOError):
            CurrentArchive(root, directory)
        assert owned.exists()
    with CurrentArchive(root, directory) as live:
        assert live.generation == 1
        assert not installed.exists() and (directory / "current.sqlite").is_file()
        assert not owned.exists() and not owned.with_suffix(".owner").exists()
        assert foreign.read_bytes() == replaced.read_bytes() == b"partial"


def test_save_rechecks_bytes_without_replaying_verified_same_writer(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "verified"
    with CurrentArchive(root, directory) as live:
        calls = []
        verify = live.points._verify_image

        def observe(db, row, *args, **kwargs):
            calls.append(row["generation"])
            return verify(db, row, *args, **kwargs)

        monkeypatch.setattr(live.points, "_verify_image", observe)
        for i in range(5):
            live.publish({"i": i}, {}, lambda: 0)
        assert calls == [1, 2, 3, 4, 5]
        head = live.points.head
        original = live.points.work_path(head)
        prior = live.points.work_path(live.points.history()[-2][1])
        original.write_bytes(b"damage since validation")
        with pytest.raises(ValueError, match="fallback|work segment"):
            live.publish({"i": 6}, {}, lambda: 0)
        assert live.points.head == head and prior.is_file()


def test_external_files_are_sealed_once_per_replica(stopped_publication, tmp_path, monkeypatch):
    from oeis_learn import evidence_snapshots, evidence_store, migration, repack, review, state
    old = stopped_publication
    directory, stage = tmp_path / "paired", tmp_path / "approved"
    args = old.state, old.catalog, directory
    opts = dict(stage=stage, rows=1, shard_groups=1)
    report = migration.migrate(*args, **opts)
    migration.migrate(*args, report["digest"], stage=stage)
    with CurrentArchive(old.catalog, directory) as live:
        review.checkpoint(live)
        review.checkpoint(live)
        points = live.points
        head = points.head
        pair = evidence_snapshots.pair
        def break_shard(*args, **kwargs):
            result = pair(*args, **kwargs)
            paths = evidence_snapshots._paths(points.root, points.evidence.report, 1-head["evidence"]["slot"])
            path = next(iter(paths.values()))
            path.rename(tmp_path / "missing-shard")
            return result
        with monkeypatch.context() as patch:
            patch.setattr(evidence_snapshots, "pair", break_shard)
            with pytest.raises(ValueError, match="inventory"):
                review.checkpoint(live)
            assert len(points._records()) == 3 and points.head == head
        paths = evidence_snapshots._paths(points.root, points.evidence.report, 1-head["evidence"]["slot"])
        (tmp_path / "missing-shard").rename(next(iter(paths.values())))
    decodes, reads = [], []
    verify = evidence_store.Reader.verify
    digest = hashlib.file_digest
    def verify_once(reader):
        decodes.append(next(iter(reader.groups.files.values()))[0])
        return verify(reader)
    def hashed(stream, *args, **kwargs):
        if str(getattr(stream, "name", "")).endswith(".parquet"):
            reads.append((os.fstat(stream.fileno()).st_dev, os.fstat(stream.fileno()).st_ino))
        return digest(stream, *args, **kwargs)
    monkeypatch.setattr(evidence_store.Reader, "verify", verify_once)
    monkeypatch.setattr(hashlib, "file_digest", hashed)
    for operation, expected in (
            (lambda: state.RecoveryPoints(directory).cleanup_report(), 0),
            (lambda: state.RecoveryPoints(directory).cleanup_report(apply=True), 2),
            (lambda: repack.repack(directory, tmp_path / "copy"), 2)):
        result = operation()
        assert not result.get("reasons")
        assert len(set(decodes)) == len(decodes) == expected
        assert reads and len(reads) == len(set(reads))
        decodes.clear()
        reads.clear()


def test_offline_recovery_commands_report_live_publisher(catalog, tmp_path, capsys):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source, copy = tmp_path / "busy", tmp_path / "refused"
    with CurrentArchive(root, source) as session:
        session.publish({}, {}, lambda: 0)
        before = session.points._records()
        capsys.readouterr()
        for command, flags in (("cleanup", ["--apply"]), ("repack", ["--destination", str(copy)])):
            assert cli.main([command, "--state", str(source), *flags]) == 1
            result = json.loads(capsys.readouterr().out)
            assert result["status"] == "deferred" and "busy" in result["reasons"][0]
            assert not copy.exists() and session.points._records() == before


def test_offline_recovery_commands_return_json_and_defer_pinned_files(catalog, tmp_path, capsys):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source, exported = tmp_path / "source", tmp_path / "repacked"
    with CurrentArchive(root, source) as session:
        for i in (1, 2):
            session.publish({"i": i}, {}, lambda: 0)
        with session.points.publication(1):
            session.publish({"i": 3}, {}, lambda: 0)
    capsys.readouterr()

    def command(*args):
        assert cli.main([args[0], "--state", str(source), *args[1:]]) == 0
        return json.loads(capsys.readouterr().out)

    with session.points.publication(1):
        pinned = command("cleanup", "--apply")
        assert pinned["status"] == "deferred" and "pin" in pinned["reasons"][0]
    dry = command("cleanup")
    assert dry["status"] == "inspection" and dry["removed_files"] == 0
    result = command("cleanup", "--apply")
    assert result["removed_allocated_bytes"] == dry["expected_allocated_bytes"] > 0
    assert command("cleanup", "--apply")["removed_files"] == 0
    exported_result = command("repack", "--destination", str(exported), "--page-size", "8192")
    assert exported_result["rewritten"] == 2 and exported_result["current_refreshed"]
    assert exported_result["required_catalog_snapshot"] == session.configuration["snapshot"]
    source.rename(tmp_path / "offline")
    with CurrentArchive(root, exported) as restored:
        assert restored.generation == 3


def test_scratch_is_guarded_and_sigkill_residue_is_swept(catalog, tmp_path, monkeypatch):
    import subprocess
    import sys
    import tempfile
    from oeis_learn import checkpoint_pages
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source = tmp_path / "archive"
    with CurrentArchive(root, source) as session:
        session.publish({}, {}, lambda: 0)
        points = session.points
    archived_ranges(points)
    scratch = source / ".scratch"
    scratch.mkdir(mode=0o700)
    foreign = scratch / "oeis-work-unrelated"
    foreign.mkdir()
    (foreign / "foreign").write_bytes(b"unrelated")
    monkeypatch.setenv("TMPDIR", str(scratch))
    monkeypatch.setenv("SQLITE_TMPDIR", str(scratch))
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    code = """
import os, sys
from oeis_learn import checkpoint_pages
from oeis_learn.state import RecoveryPoints
p = RecoveryPoints(sys.argv[1])
row = p.history()[-1][1]
with checkpoint_pages.readable(p.work_path(row), header=row["ranges"]) as image:
    assert image.parent.parent == p.root.parent / ".scratch"
    os._exit(77)
"""
    stopped = subprocess.run([sys.executable, "-c", code, str(source)], capture_output=True, timeout=60)
    assert stopped.returncode == 77, stopped.stderr.decode()
    assert len(list(scratch.iterdir())) == 2
    with checkpoint_pages.pin(points.root):
        with CurrentArchive(root, source) as session:
            assert session.generation == 1 and len(list(scratch.iterdir())) == 2
    with CurrentArchive(root, source) as session:
        assert session.generation == 1 and list(scratch.iterdir()) == [foreign]


def test_completed_private_verification_dies_with_its_owner(catalog, tmp_path):
    """Even a finished worker cannot publish while the owner is absent."""
    import subprocess
    import sys
    from oeis_learn import state

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    dest = tmp_path/"pending"
    code = """
import os, sys
from oeis_learn.evaluation import CurrentArchive
with CurrentArchive(*sys.argv[1:]) as session:
    session.publish({}, {}, lambda: 0)
    session.publish({}, {}, lambda: 0)
    session.publish({}, {}, lambda: 0, background=True)
    session.points.pending.future.result(timeout=30)
    os._exit(21)
"""
    result = subprocess.run([sys.executable, "-c", code, root, dest])
    assert result.returncode == 21
    with CurrentArchive(root, dest) as restarted:
        assert restarted.generation == 2 and not restarted.rejected
        assert len(restarted.points._records()) == 2
        restarted.publish({}, {}, lambda: 0)
    assert state.RecoveryPoints(dest).record()[0]["generation"] == 3


def test_new_freeze_cannot_prepare_two_markers(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    with CurrentArchive(root, tmp_path/"one") as session:
        row = session.save({})
        staging = session.points.root/"staging"
        staging.mkdir()
        token = session.db.freeze(2, None)
        try:
            raw = json.dumps(dict(row, generation=2)).encode()
            session.db.prepare_marker(token, staging/"first", raw)
            with pytest.raises(RuntimeError, match="already prepared"):
                session.db.prepare_marker(token, staging/"second", raw)
        finally:
            session.db.thaw(token)


def test_historical_pack_measures_changed_offsets_and_full_index(tmp_path):
    from oeis_learn import checkpoint_pages as pages
    from oeis_learn.timing import CoordinatorTiming

    def image(raw):
        path = tmp_path / hashlib.sha256(raw).hexdigest()
        path.write_bytes(raw)
        pages.claim(path, path, path.name)
        return path

    data = b"b" * (2 * pages.PAGE_BYTES)
    first = image(data)
    second = image(b"a" + data[1:] + b"tail")
    pages.archive(first)
    timing = CoordinatorTiming("summary")
    pages.archive(second, timing=timing, base=first)
    folder = tmp_path/"pages"
    measured = timing.counters
    assert measured["range_written_bytes"] == (folder/(second.name+".pack")).stat().st_size
    assert measured["range_index_bytes"] == (folder/(second.name+".idx")).stat().st_size
    assert measured["range_changed_bytes"] == pages.PAGE_BYTES + 4
    assert measured["range_frames"] == 3 and measured["range_reused_bytes"] > 0
    with pages.readable(second) as restored:
        assert restored.read_bytes() == b"a" + data[1:] + b"tail"


@pytest.mark.parametrize("phase", ["first-work", "pack"])
def test_killed_private_stage_releases_only_owned_work(catalog, tmp_path, phase):
    import subprocess
    import sys

    source = catalog({ENTRY: [(n, n) for n in range(32)]})
    destination = tmp_path/phase
    code = """
import os, sys
from oeis_learn import checkpoint_pages
from oeis_learn.evaluation import CurrentArchive
with CurrentArchive(*sys.argv[1:3]) as run:
    if sys.argv[3] == 'first-work':
        def stop(path, **kwargs):
            assert kwargs['field'] == 'work' and path.stat().st_size
            os._exit(32)
        run.points._install = stop
    else:
        run.publish({}, {}, lambda: 1)
        run.publish({}, {}, lambda: 2)
        write = checkpoint_pages._write_pack
        def stop(*args):
            write(*args)
            os._exit(32)
        checkpoint_pages._write_pack = stop
    run.publish({}, {}, lambda: 3)
"""
    killed = subprocess.run([sys.executable, "-c", code, source, destination, phase])
    assert killed.returncode == 32
    recovery = destination/"recovery"
    stages = list(recovery.rglob(".checkpoint-*"))
    assert stages and sum(p.stat().st_blocks for stage in stages for p in stage.iterdir())
    legacy = recovery/"tmp-legacy"
    legacy.mkdir()
    (legacy/"notes").write_text("retain")
    with CurrentArchive(source, destination) as live:
        assert live.generation == (0 if phase == "first-work" else 2)
        assert not any(stage.exists() for stage in stages)
        live.publish({}, {}, lambda: 3)
        assert live.generation == (1 if phase == "first-work" else 3)
        assert (legacy/"notes").read_text() == "retain"
