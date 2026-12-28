"""One-way import, source integrity and deterministic restore of historical receipts."""

import json
import sqlite3
import struct
from contextlib import closing

import pytest
import torch

from fixtures.learner import same_checkpoint_value
from oeis_learn import format6, migration
from oeis_learn.run import Run


@pytest.mark.parametrize("name", ["generation-00000001.pt", "checkpoint.pt"])
def test_load_decodes_only_verified_bytes(tmp_path, monkeypatch, name):
    import os, io, hashlib
    def make(n):
        buffer = io.BytesIO()
        torch.save({"x": n}, buffer)
        return format6.MAGIC + struct.pack(">I", format6.FORMAT) + buffer.getvalue()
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
    assert format6.load_checkpoint(path, hashlib.sha256(original).hexdigest()) == {"x": 123}


def _migrate(publication, destination, *args):
    from oeis_learn.cli import main

    return main(["migrate", "--state", str(publication.state), "--catalog", str(publication.catalog),
                 "--destination", str(destination), "--stage", str(publication.state.parent/("preview-"+publication.state.name)),
                 "--layout", "sqlite", *args])


def _unchanged_files(path):
    from hashlib import sha256

    return {file.relative_to(path): sha256(file.read_bytes()).hexdigest()
            for file in path.rglob("*") if file.is_file()}


def test_migration_binds_stopped_publication_and_destination(stopped_publication, catalog, tmp_path, capsys):
    import fcntl

    publication = stopped_publication
    destination = tmp_path / "new"
    before = _unchanged_files(publication.state)
    with (publication.state / "writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="stopped"):
            _migrate(publication, destination, "--preview")
    assert _migrate(publication, destination, "--preview") == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["operation"] == "migrate"
    assert preview["source"]["generation"] == 2
    assert preview["historical"]["events"] == 5
    assert preview["historical"]["classification"] == {"reusable": 4, "pending": 1}
    assert preview["current"]["programs"] == 3
    assert preview["current"]["bindings"] == 4
    assert preview["current"]["entries"] == 1
    assert preview["pending"]["jobs"] == 1
    assert preview["pending"]["discarded_draws"] == 0
    assert preview["pending"]["carried_draws"] == [1]
    assert not destination.exists()
    with pytest.raises(ValueError, match="digest|stale|catalog"):
        _migrate(publication, tmp_path / "other", "--apply", preview["digest"])
    with pytest.raises(ValueError, match="digest|stale|catalog"):
        _migrate(publication, destination, "--apply", "0" * 64)
    assert not destination.exists()
    from types import SimpleNamespace
    changed = catalog({"A000001": [(i, i) for i in range(33)]}, name="changed")
    updated = SimpleNamespace(state=publication.state, catalog=changed)
    with pytest.raises(ValueError, match="digest|stale|catalog"):
        _migrate(updated, destination, "--apply", preview["digest"])
    assert not destination.exists()
    destination.mkdir()
    (destination / "retained").write_text("untouched")
    with pytest.raises(ValueError, match="destination"):
        _migrate(publication, destination, "--apply", preview["digest"])
    assert _unchanged_files(publication.state) == before
    assert (destination / "retained").read_text() == "untouched"


def test_migration_resume_rebuild_and_activate(stopped_publication, tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from oeis_learn import archive_reader, qualification
    from oeis_learn.evaluation import CurrentArchive

    publication = stopped_publication
    before = _unchanged_files(publication.state)
    destination = tmp_path / "new"
    with closing(archive_reader.immutable_image(publication.state / "archive.sqlite")) as db:
        receipt, prior, filename = format6.publication(db)
    old = format6.load_checkpoint(publication.state / filename, receipt["checkpoint_digest"])
    assert _migrate(publication, destination, "--preview") == 0
    preview = json.loads(capsys.readouterr().out)

    def interrupt(*args):
        raise InterruptedError("before activation")

    with monkeypatch.context() as patch:
        patch.setattr(migration, "_verify", interrupt)
        with pytest.raises(InterruptedError):
            _migrate(publication, destination, "--apply", preview["digest"])
    assert not destination.exists()
    assert _migrate(publication, destination, "--apply", preview["digest"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["digest"] == preview["digest"]
    assert result["reconciled"]["current"] == preview["current"]
    assert _unchanged_files(publication.state) == before

    def check_predictions(db):
        verdicts = [v for v, in db.execute("SELECT verdict FROM current_support")]
        assert len(verdicts) == 4
        for verdict in verdicts:
            assert qualification.read_extension(db, verdict) == {"index": "32", "value": "32"}

    with CurrentArchive(publication.catalog, destination) as current:
        assert current.verified_structures == 3
        assert len(current.entry_ids) == 1
        summary = current.saved["summary"]
        assert summary["rewrite_guard"] == "validation"
        assert summary["rewrite_rules"] == list(current.rules)
        assert summary["rewrite_checks"] == current.rewrite_report()
        assert "rewrite_metrics" in summary["historical"]
        assert summary["historical"]["cross_target_mode"] == "disabled"
        assert "cross_target_mode" not in summary
        assert summary["historical"]["trial_allocations"] == prior["trial_allocations"]
        assert "trial_allocations" not in summary
        assert summary["historical"]["qualified_entries_by_band"]["1000-10001"] == 0
        assert "1000-10001" not in summary["qualified_entries_by_band"]
        check_predictions(current.db)
        assert current.db.execute("SELECT count(*) FROM historical_audits").fetchone() == (5,)
        saved = current.saved["bundle"]
        assert saved["pending_search"]["pending_training_examples"] == 1
        assert len(saved["pending_search"]["jobs"]) == 1
        for key in ("learner", "rng", "catalog_order_cursor", "random_proposals"):
            assert same_checkpoint_value(old[key], saved[key]), key
    second = SimpleNamespace(catalog=publication.catalog, state=destination)
    assert _migrate(second, tmp_path / "activated", "--preview") == 0
    activation = json.loads(capsys.readouterr().out)
    assert activation["operation"] == "activate"
    assert activation["target"]["epoch"] == 2
    assert activation["current"] == preview["current"]
    assert _migrate(second, tmp_path / "activated", "--apply", activation["digest"]) == 0
    from oeis_learn.state import replay

    records = replay(publication.catalog, destination, "A000001")
    assert len(records) == 4 and all(r["outcome"] == "pass" for r in records)
    with Run(publication.catalog, tmp_path / "activated", "cpu") as run:
        assert run.archive.verified_structures == 3
        assert run.archive.publisher.epoch == 2
        assert run.pending_training_draws == [1]
        check_predictions(run.archive.db)

    # An online command may have arrived after the stopped publisher's
    # last save and therefore have no corresponding review_items row yet.
    from oeis_learn import review
    with closing(review.controls(destination)) as inbox:
        review.request(inbox, "outstanding", publication.catalog, preview["target"]["snapshot"],
                       "both", "once", 1, 4096)
    pending = migration.migrate(destination, publication.catalog, tmp_path / "blocked", stage=tmp_path/"blocked-stage")
    assert pending["pending"]["blockers"]["drain_or_cancel_requests"] == 1
    assert "requests.sqlite" in pending["rollback"]["assets"]


def test_migration_checks_membership_assets_and_stopped_image(stopped_publication, tmp_path):
    """Corrupt each link in isolation, after independently resealing the training snapshot."""
    src = stopped_publication
    root = src.state
    archive = root / "archive.sqlite"
    image = archive.read_bytes()
    for query, failure in [
        ("UPDATE clean_events SET rowid=-rowid", "admission order"),
        ("DELETE FROM discovery_members WHERE generation=1", "membership digest"),
        ("DELETE FROM qualification_manifests WHERE generation=2", "qualification generation receipt"),
        ("UPDATE evidence_seals SET digest='changed'", "evidence digest"),
        ("UPDATE guests SET bytes=x'00'", "archived guest"),
        ("UPDATE rules SET payload='{}'", "rule digest"),
        ("UPDATE clean_objects SET value='[]' WHERE id=(SELECT prompt FROM clean_results LIMIT 1)",
         "qualification digest"),
        ("DELETE FROM clean_results WHERE id=1", "missing compact"),
        ("DROP TABLE evidence_seals", "evidence digest table"),
    ]:
        archive.write_bytes(image)
        with closing(sqlite3.connect(archive)) as db, db:
            db.execute(query)
            # Reseal unrelated domains to exercise the independent checks.
            from fixtures.format6 import digest
            from fixtures.seals import format6_rows
            if not query.startswith("DROP TABLE"):
                checkpoint, = db.execute("SELECT digest FROM generations WHERE id=2").fetchone()
                seal = digest(f"ordered-training/v1/{checkpoint}/{format6_rows(db)}")
                db.execute("""UPDATE generations SET summary=json_set(summary,'$.training_seal',?),
                           counts=json_set(counts,'$.training_seal',?) WHERE id=2""", (seal,seal))
        before = _unchanged_files(root)
        with pytest.raises(ValueError, match=failure):
            migration._convert(root, src.catalog, tmp_path / "new")
        assert _unchanged_files(root) == before
        assert not (tmp_path / "new").exists()


def test_migration_rejects_modified_inputs_and_reports_missing_originals(stopped_publication, tmp_path):
    src = stopped_publication

    def preview():
        return migration._convert(src.state, src.catalog, tmp_path / "new")

    directory = src.state / "history"
    lineage = directory / "lineage.sqlite"
    lineage.rename(directory / "moved")
    result = preview()
    assert result["historical"]["missing_originals"] == 5 and not result["current"]["programs"]
    (directory / "moved").rename(lineage)
    with closing(sqlite3.connect(lineage)) as db, db:
        db.execute("UPDATE rewrites SET data=x'00'")
    with pytest.raises(ValueError, match="changed rewrite history"):
        preview()
    with closing(sqlite3.connect(src.state / "archive.sqlite")) as db, db:
        db.execute("UPDATE solution_tags SET record='{}'")
    with pytest.raises(ValueError, match="training seal"):
        preview()
    checkpoint = src.state / "generation-00000002.pt"
    with checkpoint.open("ab") as f:
        f.write(b"extra")
    with pytest.raises(ValueError, match="digest mismatch"):
        preview()
    (src.state / "archive.sqlite-wal").write_bytes(b"unpublished")
    with pytest.raises(ValueError, match="nonempty SQLite WAL"):
        preview()


def test_unsupported_sampling_state_remains_blocked():
    from types import SimpleNamespace

    # A pool with no proof of its policy and membership must never be discarded.
    jobs = [["A000001", "loop", "audit", 1, None, 2, False],
            ["A000002", "loop", "audit", 1, None, None, True],
            ["A000003", "loop", "audit", 1, 0, None, False]]
    search = dict(jobs=[], parents={}, coverage={}, probed_layouts=[], ordinary_since_optional=3)
    bundle = dict(loop_pool=dict(records=jobs), pending_search=search, catalog_order_cursor=("", 0, 0))
    source = SimpleNamespace(publisher=None, receipt=dict(catalog_revision="rev"), bundle=bundle)
    pending = migration._pending(source, SimpleNamespace(snapshot=dict(revision="rev")))
    assert pending["blockers"] == {"drain_loop_probes": 3}
    assert search["parent_blocks"] == []
    assert set(search).isdisjoint({"parents", "coverage", "ordinary_since_optional", "probed_layouts"})


def test_stopped_predecessor_can_be_relocated_and_opened_after_activation(
        stopped_publication, tmp_path, monkeypatch):
    from oeis_learn import archive_reader, state

    src = stopped_publication
    before = _unchanged_files(src.state)
    original_connect = sqlite3.connect

    def forbid_live_python_connection(path, *args, **kwargs):
        if "current.sqlite" in str(path):
            assert "?mode=ro&immutable=1" in str(path)
        return original_connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", forbid_live_python_connection)
    destination = tmp_path / "new"
    preview = migration.migrate(src.state, src.catalog, destination, stage=tmp_path/"first-cut")
    migration.migrate(src.state, src.catalog, destination, digest=preview["digest"], stage=tmp_path/"first-cut")
    old = src.state.rename(tmp_path / "relocated")
    with closing(archive_reader.immutable_image(old / "archive.sqlite")) as db:
        publication, summary, filename = format6.publication(db)
        bundle = format6.load_checkpoint(old / filename, publication["checkpoint_digest"])
        assert bundle["learner"]["version"] == summary["model_version"]
        assert summary["qualification_policy"] == format6.POLICY
    assert _unchanged_files(old) == before
    selected, rejected = state.RecoveryPoints(destination).record()
    assert not rejected and selected["generation"] == 1
    assert state.saved_status(destination)["model_version"] == summary["model_version"]


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_split_recovery_survives_reactivation_without_old_or_stage(stopped_publication, tmp_path, layout):
    from fixtures.admission import proposal
    from fixtures.drivers import drain_checks
    from oeis_learn import review, state
    from oeis_learn.evidence import score_model
    from oeis_learn.repack import repack

    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    installed, stage = tmp_path/"installed", tmp_path/"stage"
    options = dict(stage=stage, layout=layout, rows=2, shard_groups=1)
    report = migration.migrate(old.state, old.catalog, installed, **options)
    migration.migrate(old.state, old.catalog, installed, report["digest"], stage=stage)
    stage.rename(tmp_path/"stage-offline")
    old.state.rename(tmp_path/"source-offline")
    with migration.CurrentArchive(old.catalog, installed) as live:
        live.points.split = True
        live.enqueue([proposal(120)])
        drain_checks(live)
        list(live.deliveries())
        review.checkpoint(live)
        review.checkpoint(live)
        for n in (2, 3):
            row = live.points.record(n)[0]
            assert row["evidence"]["through"] == 5
            assert row["tail"]["receipts"] == 1
        assert live.points.cleanup() is not None
    expected = state.replay(old.catalog, installed, "A000001", generation=2)
    score = score_model(installed, 2)["score"]
    portable = tmp_path/"portable"
    repack(installed, portable)
    installed.rename(tmp_path/"installed-offline")
    with migration._read(portable) as source:
        keys = [row[0][0] for row in migration._active_events(source)]
        assert len(keys) > 5 and len(set(keys)) == len(keys)
        source.evidence.verify()
    activated, preview = tmp_path/"activated", tmp_path/"next-stage"
    options["stage"] = preview
    approved = migration.migrate(portable, old.catalog, activated, **options)
    migration.migrate(portable, old.catalog, activated, approved["digest"], stage=preview)
    portable.rename(tmp_path/"portable-offline")
    preview.rename(tmp_path/"next-stage-offline")
    with migration._read(activated) as active:
        assert [row[0][0] for row in migration._active_events(active)] == keys
    rollback = activated/"history/epoch-1"
    assert state.replay(old.catalog, rollback, "A000001", generation=2) == expected
    assert score_model(rollback, 2)["score"] == score
    points = state.RecoveryPoints(rollback)
    for damaged, intact in ((2, 3), (3, 2)):
        row, _ = points.record(damaged)
        for component in [points.work_paths(row)[0], *points.evidence_paths(row)[:1]]:
            backup = component.rename(tmp_path/"damaged")
            assert points.record()[0]["generation"] == intact
            backup.rename(component)
