"""Save-time proof reuse, external assets and exact installed dependencies."""

import hashlib
import os
from contextlib import closing
from pathlib import Path

import pytest

from fixtures.publication import ranked_history, evaluated, indexed_publisher
from fixtures.recovery_ranges import archived_ranges, checkpoint_study
from oeis_learn import cli, _native, publication, review, checkpoint_pages as pages
from oeis_learn.evaluation import CurrentArchive


ENTRY = "A000001"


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


@pytest.mark.parametrize("split,at", [(False, "before_marker"), (True, "before_marker"),
                                       (False, "before_unlink"), (False, "sidecar"),
                                       (False, "marker_before_unlink")])
def test_final_save_pins_exact_prompts_and_absences(catalog, tmp_path, split, at):
    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 1)
        run.publish({}, {}, lambda: 2)
    if split:
        archived_ranges(run.points)
    with CurrentArchive(root, path) as run:
        points = run.points
        old = points.work_paths(points.record(1)[0])
        prompt = points.prompt_paths(points.head)[1]
        prior = points.work_path(points.head)
        sidecar = prior.with_name(prior.name + "-wal")
        held = tmp_path / "held"

        def replace_prompt(phase):
            if phase == "before_unlink" and at == "marker_before_unlink":
                marker = points._records()[0]
                marker.rename(held)
                marker.write_bytes(b"!" * held.stat().st_size)
            elif phase == at:
                prompt.rename(held)
                prompt.write_bytes(b"!" * held.stat().st_size)
            elif phase == "before_marker" and at == "sidecar":
                sidecar.write_bytes(b"late journal")

        points.checkpoint_fault = replace_prompt
        if at.endswith("before_unlink"):
            run.publish({}, {}, lambda: 3)
            assert len(points._records()) == 3
        else:
            with pytest.raises(ValueError, match="before publication"):
                run.publish({}, {}, lambda: 3)
            assert len(points._records()) == 2
        assert all(p.exists() for p in old)
        if at == "sidecar":
            sidecar.unlink()
        elif at == "marker_before_unlink":
            held.replace(points._records()[0])
        else:
            held.replace(prompt)
    with CurrentArchive(root, path) as resumed:
        assert resumed.generation == (3 if at.endswith("before_unlink") else 2)
        assert points.record(1)[0]["generation"] == 1


def test_save_reuses_only_unchanged_pinned_work(catalog, tmp_path, monkeypatch):
    root, path = checkpoint_study(catalog, tmp_path)
    reads = []
    real = hashlib.file_digest

    def count(stream, *args, **kwargs):
        reads.append(Path(stream.name))
        return real(stream, *args, **kwargs)

    with CurrentArchive(root, path) as live:
        live.publish({}, {}, lambda: 1)
        points = live.points
        work = points.work_path(points.head)
        monkeypatch.setattr(hashlib, "file_digest", count)
        live.publish({}, {}, lambda: 2)
        assert work not in reads
        current = points.work_path(points.head)
        current.write_bytes(b"!" * current.stat().st_size)
        with pytest.raises(ValueError, match="fallback work"):
            live.publish({}, {}, lambda: 3)
        assert current in reads and len(points._records()) == 2


def test_exact_template_proof_is_consumed_once_on_the_same_restored_cut(catalog, tmp_path, monkeypatch):
    from oeis_learn import novelty
    from oeis_learn.run import Run

    root, path = checkpoint_study(catalog, tmp_path)
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, path, "cpu", **options)) as live:
        live.novelty.record_template("a" * 64)
        live.save()
        saved = live.novelty.snapshot()
    verify = novelty.verify_templates
    visits = []

    def counted(*args, **kwargs):
        visits.append(args[2])
        return verify(*args, **kwargs)

    monkeypatch.setattr(novelty, "verify_templates", counted)
    with closing(Run(root, path, "cpu", **options)) as restored:
        assert restored.novelty.snapshot() == saved
        assert visits == [1]
        restored.archive.db.execute("UPDATE proposal_templates SET digest=?", ("b" * 64,))
        with pytest.raises(ValueError, match="membership"):
            novelty.Novelty(saved).attach(restored.archive)


def test_installed_metadata_and_hourly_save_work(stopped_publication, tmp_path, monkeypatch, capsys):
    """Count visits, independent of machine speed or the learner's size."""
    from oeis_learn import evidence_snapshots, migration
    from oeis_learn.recovery_inventory import Purpose, walk
    from oeis_learn.timing import CoordinatorTiming
    from scripts.profile_report import storage_cut

    old = stopped_publication
    path, stage = tmp_path / "installed", tmp_path / "stage"
    args = old.state, old.catalog, path
    report = migration.migrate(*args, stage=stage, rows=1, shard_groups=1)
    migration.migrate(*args, report["digest"], stage=stage)
    capsys.readouterr()
    for command in (["list", "sequences", "--format", "ids"], ["list", "programs", "--limit", "1"],
                    ["status", "--entry", ENTRY], ["list", "programs", "--entry", "A999999", "--format", "jsonl"]):
        _native.active_decodes(True)
        try:
            assert cli.main([*command, "--state", str(path)]) == 0
        finally:
            wasm, offers, _, _ = _native.active_decodes(False)
        assert (wasm, offers) == (0, 0)
        assert bool(capsys.readouterr().out) == ("A999999" not in command)
    timing = CoordinatorTiming("summary")
    hashed = []
    def track(stream, *args, **kwargs):
        if isinstance(getattr(stream, "name", None), (str, Path)):
            hashed.append(Path(stream.name))
        return digest(stream, *args, **kwargs)

    digest = hashlib.file_digest
    monkeypatch.setattr(hashlib, "file_digest", track)
    with CurrentArchive(old.catalog, path, timing=timing) as live:
        points = live.points
        expected = len(points.evidence.groups.files)
        assert expected > 1
        assert sum(p.suffix == ".parquet" for p in hashed) == expected
        verify_image = points._verify_image
        observed = []
        def trace_verification(db, *args):
            db.trace(True)
            try:
                return verify_image(db, *args)
            finally:
                observed.extend(db.trace(False))

        monkeypatch.setattr(points, "_verify_image", trace_verification)
        for n in range(2, 6):
            prior = points.work_path(points.head)
            hashed.clear()
            observed.clear()
            walks = timing.counters["recovery_directory_walks"]
            live.db.trace(True)
            with timing.checkpoint(n):
                review.checkpoint(live)
            observed.extend(live.db.trace(False))
            assert sum("pragma integrity_check" in q.lower() for q in observed) == 1
            assert sum("pragma foreign_key_check" in q.lower() for q in observed) == 1
            assert sum("FROM template_keys" in q for q in observed) == 1
            assert not any("FROM proposal_templates" in q for q in observed)
            assert timing.counters["verified_imported_events"] == (n-1) * points.evidence.report["events"]
            assert timing.counters["verified_imported_blocks"] == (n-1) * points.evidence.report["blocks"]
            assert timing.counters["evidence_files"] == (n-1) * expected
            for counter in ("evidence_bounds_ns", "evidence_inventory_ns", "evidence_paths_ns"):
                assert timing.counters[counter] > 0
            assert prior not in hashed
            assert sum(p.suffix == ".parquet" for p in hashed) == (expected if n == 2 else 0)
            # A fresh cut before capture and another at rename are
            # mandatory even on a filesystem with coarse directory stamps.
            assert timing.counters["recovery_directory_walks"] - walks <= 4
        # Replacing a same-sized shard must invalidate the warm writer's
        # receipt even if the attacker restores its original mtime.
        paths = evidence_snapshots._paths(points.root, points.evidence.report, points.head["evidence"]["slot"])
        shard = next(iter(paths.values()))
        initial = shard.stat()
        original = shard.read_bytes()
        shard.write_bytes(b"!" * len(original))
        os.utime(shard, ns=(initial.st_atime_ns, initial.st_mtime_ns))
        with pytest.raises(ValueError, match="inventory"):
            review.checkpoint(live)
        assert len(points._records()) == 5 and shard in hashed
        shard.write_bytes(original)
    with pages.pin(points.root):
        inventory = walk(points, Purpose.PORTABLE)
        installation = walk(points, Purpose.INSTALL)
        cost = walk(points, Purpose.COST)
        selected = walk(points, Purpose.DIAGNOSIS)
    assert cost.paths == installation.paths == inventory.paths - {path / "requests.sqlite"}
    assert selected.paths < installation.paths
    assert any(p.is_relative_to(path / "history") for p in cost.paths)
    original, alias = path / "report.log", path / "report-alias"
    original.write_bytes(b"one inode")
    alias.hardlink_to(original)
    profile = storage_cut(dict(state=path))
    cleanup = points.cleanup_report()
    assert cleanup["status"] == "inspection", cleanup["reasons"]
    assert cleanup["physical_allocated_bytes"] == profile["allocated"]
    assert cleanup["physical_logical_bytes"] == profile["logical"]
    assert cleanup["physical_aliases"] == profile["aliases"] == 1
    volume, = profile["volumes"].values()
    assert cleanup["allocation_by_category"] == {k: v["allocated"] for k, v in volume["categories"].items()}
    (path / ".profile-clone").touch()
    assert points.cleanup_report(apply=True)["status"] == "deferred"


def test_verified_projection_reuses_only_unchanged_expansions_on_the_same_cut(catalog, tmp_path):
    import sqlite3

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = indexed_publisher(db, snapshot, True)
        for cursor in range(1, 9):
            publisher.publish(publication.prepare(*evaluate(cursor)))
        db.trace(True)
        _native.active_decodes(True)
        roots = publisher.verify()
        wasm, offers, _, expanded = _native.active_decodes(False)
        statements = db.trace(False)
        assert wasm <= 1 and offers == 8 and expanded > 0
        assert sum("SELECT entry,structure,assignment,verdict FROM current_support" in q for q in statements) == 1
        assert roots == publisher.roots()
        # Cached object ids and unchanged digest columns do not prove bytes.
        db.execute("UPDATE evidence_objects SET payload=zeroblob(length(payload)) WHERE kind='wasm'")
        with pytest.raises((sqlite3.DatabaseError, ValueError)):
            publisher.verify()


def test_only_preguard_installations_can_reprove_legacy_review_orders():
    with closing(_native.Store(":memory:")) as db:
        ranked_history(db)
        for name, in db.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'invalidate_rank_*'"):
            db.execute(f'DROP TRIGGER "{name}"')
        db.executescript("""
            DROP TABLE audit_rank_guard;
            UPDATE audit_rank_cut SET version=1;
            DELETE FROM audit_order;
            INSERT INTO audit_order VALUES(0,1,1),(0,2,2),(1,1,1),(1,2,2);
            CREATE TABLE evidence_inventory(id INTEGER PRIMARY KEY, data BLOB);
            INSERT INTO evidence_inventory VALUES(1,CAST('{"imported":{}}' AS BLOB));
        """)
        with pytest.raises(ValueError, match="review ranks"):
            _native.transition_digest(db)
        db.execute("""UPDATE evidence_inventory SET data=CAST('{"events":2}' AS BLOB)""")
        assert _native.transition_digest(db)
        for mode in (0, 1):
            db.execute("SAVEPOINT corruption")
            db.execute("UPDATE audit_order SET source=3-source WHERE qualify=?", (mode,))
            with pytest.raises(ValueError, match="review ranks"):
                _native.transition_digest(db)
            db.execute("ROLLBACK TO corruption")
            db.execute("RELEASE corruption")


def test_interleaved_seal_uses_exact_bytes_for_each_repeated_binding(catalog, tmp_path):
    """Id order interleaves evaluations. A repeated digest cannot excuse changed bytes."""
    import sqlite3

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = indexed_publisher(db, snapshot, True)
        for cursor in range(1, 13):
            publisher.publish(publication.prepare(*evaluate(cursor, assignment=["80", str(cursor % 3)])))
        _native.active_decodes(True)
        try:
            roots = publisher.verify()
        finally:
            wasm, _, _, _ = _native.active_decodes(False)
        assert wasm <= 3
        assert roots == publisher.roots()
        _native.active_decodes(True)
        try:
            assert publisher.verify() == roots
        finally:
            wasm, offers, _, _ = _native.active_decodes(False)
        assert (wasm, offers) == (0, 0)
        db.execute("UPDATE evidence_objects SET payload=zeroblob(length(payload)) WHERE kind='offer'")
        with pytest.raises((sqlite3.DatabaseError, ValueError)):
            publisher.verify()
