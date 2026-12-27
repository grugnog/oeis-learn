"""Recovery pairs, historical queries and selection after damaged saves."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from fixtures.drivers import drain_checks
from oeis_learn import attribution, cli, matching, rewrite
from oeis_learn.evaluation import CurrentArchive


from fixtures.seals import current_roots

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


@pytest.mark.parametrize("workers", [1, 2])
def test_page_retirement_orders_manifest_and_directory_sync(tmp_path, monkeypatch, workers):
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
                checkpoint_pages.archive(image, workers=workers)
        assert image.exists() == (stop != "after_unlink")
        with checkpoint_pages.readable(image) as verified:
            assert verified.read_bytes() == data


def test_parallel_range_failure_retains_source_and_retry_is_identical(tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages as pages

    blocks = [bytes([n]) * pages.PAGE_BYTES for n in range(10)]
    data = b"".join([blocks[0], *blocks, blocks[0], b"tail"])
    digest = hashlib.sha256(data).hexdigest()
    for name in ("reference", "trial"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / digest).write_bytes(data)
    assert pages.archive(tmp_path / "reference" / digest)
    image = tmp_path / "trial" / digest
    folder = image.parent / "pages"
    stage = pages._stage_range

    def interrupt(path, block):
        stage(path, block)
        if block == blocks[5]:
            raise OSError("range failure")

    with monkeypatch.context() as patch:
        patch.setattr(pages, "_stage_range", interrupt)
        with pytest.raises(OSError, match="range failure"):
            pages.archive(image, workers=2)
    assert image.read_bytes() == data
    assert not (folder / (digest + ".json")).exists()
    assert all(p.is_file() for p in folder.iterdir())
    assert pages.archive(image, workers=2, retire=False)
    assert image.read_bytes() == data
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == {
        p.name: p.read_bytes() for p in (tmp_path / "reference" / "pages").iterdir()}
    # A previously shared range must still be read and verified before unlink.
    (folder / hashlib.sha256(blocks[0]).hexdigest()).write_bytes(b"damaged")
    with pytest.raises(ValueError, match="recovery range"):
        pages.archive(image, workers=2)
    assert image.read_bytes() == data


def test_compact_live_rotates_and_reopens_with_independent_fallback(catalog, tmp_path):
    from random import Random
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn import compact, training_snapshot
    from oeis_learn.timing import CoordinatorTiming

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    state = tmp_path / "trial"
    timing = CoordinatorTiming("summary")
    records = []
    with FittedReplay(root, state, timing=timing) as live:
        compact.enable_live_trial(live.db, receipts=True, steps=True)
        live.points.range_workers = 2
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
        session.points.split = split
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
    from scripts.profile_storage import live_space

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
    assert live_space(moved, fallback=True)["allocated"]["learners"] == sum(
        p.stat().st_blocks*512 for p in (first, second))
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
    checkpoint_pages.archive(image)
    _, chunk = checkpoint_pages.segments(image)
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
                DROP TRIGGER reserve_delivery;
                DROP TRIGGER update_delivery;
                DROP TRIGGER release_delivery;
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


@pytest.mark.parametrize("broken", [0, 1])
def test_five_split_checkpoints_independent_ranges_relocated_and_pinned(catalog, tmp_path, broken):
    import shutil
    from oeis_learn import checkpoint_pages, state
    from fixtures.admission import proposal

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    base = tmp_path/"source"
    with CurrentArchive(root, base) as session:
        points = session.points
        points.split = True
        session.db.execute("CREATE TABLE immutable_data(value BLOB)")
        session.db.execute("INSERT INTO immutable_data VALUES(randomblob(360000))")
        for i in range(1, 6):
            session.enqueue([proposal(i)])
            drain_checks(session)
            session.refresh()
            session.publish({}, {}, lambda: 0)
            assert points.head["ranges"]["slot"] == (i-1) % 2
            assert points.head["tail"]["receipts"] == i
        assert points.head["ranges"]["reused"] > 0
        for i in range(1, 6):
            row, _ = points.record(i)
            assert not (points.root/row["work"]).exists()
            with points.publication(i) as (_, publisher):
                assert publisher.db.execute("SELECT count(*) FROM proposals_seen").fetchone() == (i,)
    moved = tmp_path/"moved"
    shutil.move(base, moved)
    points = state.RecoveryPoints(moved)
    recent = [points.record(generation)[0] for generation in (5, 4)]
    assets = [list(checkpoint_pages.segments(points.root/row["work"])) for row in recent]
    assert set(assets[0]).isdisjoint(assets[1])
    assert all(p.stat().st_nlink == 1 for p in assets[0]+assets[1])
    # Reading a sealed image pins its ranges while cleanup is attempted.
    with checkpoint_pages.pin(points.root):
        assert points.cleanup() is None
    orphan = assets[0][1].with_name("b"*64)
    orphan.write_bytes(b"uncommitted")
    foreign = points.root/"pages"/"notes"
    foreign.write_text("operator")
    assert points.cleanup() == len(b"uncommitted")
    assert not orphan.exists() and points.cleanup() == 0 and foreign.is_file()
    assets[broken][1].write_bytes(b"damaged")
    assert points.record()[0]["generation"] == (4 if not broken else 5)
    assert points.cleanup() is None


@pytest.mark.parametrize("point", ["before_range", "after_range", "manifest", "before_rotation",
                                    "before_marker", "marker_synced"])
def test_failed_range_write_does_not_advance_checkpoint(tmp_path, catalog, monkeypatch, point):
    import errno
    from oeis_learn import state

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    base = tmp_path/"state"
    with CurrentArchive(root, base) as session:
        points = session.points
        points.split = True
        for _ in range(2):
            session.publish({}, {}, lambda: 0)
        def fail(phase):
            if phase == point:
                raise OSError(errno.ENOSPC, "scratch full")

        points.range_fault = fail
        with pytest.raises(OSError, match="scratch full"):
            session.publish({}, {}, lambda: 0)
    points = state.RecoveryPoints(base)
    assert points.record()[0]["generation"] == 2
    assert points.record(1)[0]["generation"] == 1
    assert points.cleanup() is not None and points.cleanup() == 0


def test_identical_work_has_independent_manifests_and_verified_reuse(catalog, tmp_path):
    from oeis_learn import checkpoint_pages
    from oeis_learn.timing import CoordinatorTiming

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    timing = CoordinatorTiming("summary")
    with CurrentArchive(root, tmp_path/"history", timing=timing) as session:
        points = session.points
        points.split = True
        first, second, third = [session.save({}) for _ in range(3)]
        assert first["work"] == second["work"] == third["work"]
        a, b, c = map(points.work_paths, (first, second, third))
        assert a == c and set(a).isdisjoint(b)
        assert third["ranges"]["reused"] == sum(p.stat().st_size for p in set(c[1:]))
        assert timing.counters["range_reused_bytes"] == third["ranges"]["reused"]
        assert timing.counters["range_written_bytes"] == sum(p.stat().st_size for p in set(a[1:]+b[1:]))
        assert {"archive_ranges", "verify_ranges", "range_sync"} <= timing.totals.keys()
        assert points.cleanup() == 0
        b[0].write_bytes(b"{}")
        assert points.record()[0] == third
        with pytest.raises(ValueError, match="manifest"):
            checkpoint_pages.verify_cut(points.root/second["work"], second["ranges"])
        assert points.cleanup() is None


def test_partial_range_and_interrupted_cleanup_leave_both_commits(catalog, tmp_path, monkeypatch):
    import errno
    from oeis_learn import checkpoint_pages

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    with CurrentArchive(root, tmp_path/"trial") as session:
        points = session.points
        points.split = True
        points.range_workers = 2
        for _ in range(2):
            session.publish({}, {}, lambda: 0)
        session.db.execute("CREATE TABLE large_tail(payload BLOB)")
        session.db.execute("INSERT INTO large_tail VALUES(randomblob(440000))")
        stage = checkpoint_pages._stage_range

        def truncate(path, data):
            path.write_bytes(b"partial")
            raise OSError(errno.ENOSPC, "partial segment")

        with monkeypatch.context() as patch:
            patch.setattr(checkpoint_pages, "_stage_range", truncate)
            with pytest.raises(OSError, match="partial segment"):
                session.publish({}, {}, lambda: 0)
        assert checkpoint_pages._stage_range is stage

        def stop(phase):
            if phase == "manifest":
                raise InterruptedError("after sync")

        points.range_fault = stop
        with pytest.raises(InterruptedError):
            session.publish({}, {}, lambda: 0)
        assert points.record()[0]["generation"] == 2
        assert points.record(1)[0]["generation"] == 1
        unlink = Path.unlink

        def interrupted(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if path.parent.name == "replica-0":
                raise InterruptedError("after unlink")

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", interrupted)
            assert points.cleanup() is None
        assert points.cleanup() is not None and points.cleanup() == 0
        assert points.record()[0]["generation"] == 2
        assert points.record(1)[0]["generation"] == 1
        points.range_fault = lambda phase: None
        session.publish({}, {}, lambda: 0)
        assert points.record()[0]["generation"] == 3


def test_split_old_failure_and_first_step_survive_single_range_loss(tmp_path, catalog):
    from random import Random
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn import checkpoint_pages, compact, training_snapshot

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path/"history"
    failure = dict(proposal(90), assignment=None)
    with FittedReplay(root, path) as live:
        compact.enable_live_trial(live.db, receipts=True, steps=True)
        points = live.points
        points.split = True
        live.enqueue([failure, proposal(1)])
        drain_checks(live)
        list(live.deliveries())
        rows = []
        for version in range(3):
            view = live.publisher.training()
            ticket, _ = view.sample_batch(Random(version), (1,), version)
            assert view.apply(ticket, version, lambda: None)
            rows.append(live.save({}))
        step = training_snapshot.learning_step(live.db, 1)
        blob, = live.db.execute("SELECT failed FROM proposals_seen WHERE failed IS NOT NULL").fetchone()
        assert blob and step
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
