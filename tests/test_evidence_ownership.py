"""Scratch ownership is independent of a filename, the SQL cut and the sealed stage."""

import json

import pytest

from fixtures.shards import evidence_rows, checked_row, evidence_writer
from fixtures.storage_oracle import inventory
from oeis_learn import cli, evidence_parquet, migration, migration_evidence
from oeis_learn.migration_io import Progress


def stop(phase):
    def interrupt(point):
        if point == phase:
            raise InterruptedError(point)
    return interrupt


@pytest.mark.parametrize("name", [".segment.tmp", ".ready.tmp", "work.sqlite-journal",
                                  "events-0000000000000001.parquet"])
def test_reserved_names_are_not_ownership(tmp_path, name):
    path = tmp_path/name
    path.write_bytes(b"foreign")
    with pytest.raises(ValueError, match="private"):
        migration_evidence._owned(tmp_path)
    assert path.read_bytes() == b"foreign"


@pytest.mark.parametrize("point,name,how", [
    ("committed", ".segment.tmp", "foreign"),
    ("committed", ".ready.tmp", "foreign"),
    ("committed", "work.sqlite-journal", "foreign"),
    ("committed", evidence_parquet.name(2), "foreign"),
    ("committed", evidence_parquet.name(1), "replace"),
    ("synced", ".segment.tmp", "replace"),
    ("renamed", evidence_parquet.name(1), "replace"),
    ("synced", ".segment.tmp", "hardlink"),
    ("verified_publication", "ready", "replace"),
])
def test_resume_preserves_uncertain_files(stopped_publication, tmp_path, point, name, how):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    original = inventory(old.state)
    args = old.state, old.catalog, tmp_path/"new"
    opts = dict(stage=tmp_path/"stage", rows=1, shard_groups=1)
    with pytest.raises(InterruptedError):
        migration.migrate(*args, **opts, fault=stop(point))
    root = tmp_path/".stage.preparing"
    suspect = root/name
    if how == "hardlink":
        (tmp_path/"held").hardlink_to(suspect)
    else:
        alternate = tmp_path/"alternate"
        alternate.write_bytes(suspect.read_bytes() if how == "replace" else b"foreign")
        alternate.replace(suspect)
    before = inventory(root)
    with pytest.raises(ValueError, match="private"):
        migration.migrate(*args, **opts, resume=True)
    assert inventory(root) == before and inventory(old.state) == original
    assert not opts["stage"].exists() and not args[-1].exists()


def test_parquet_never_overwrites_foreign_shard(tmp_path, catalog):

    shard = tmp_path/evidence_parquet.name(1)
    shard.write_bytes(b"foreign")
    with evidence_writer(tmp_path, catalog) as (db, _, commit):
        with pytest.raises((FileExistsError, ValueError)):
            commit(evidence_rows(b"guest"))
        assert db.execute("SELECT count(*) FROM evidence_blocks").fetchone() == (0,)
    assert shard.read_bytes() == b"foreign"


@pytest.mark.parametrize("point", ["after_seal", "scratch_unlinked", "scratch_parent_sync"])
def test_cleanup_retains_seal_and_restarts(stopped_publication, tmp_path, point, capsys):
    old = stopped_publication
    before = inventory(old.state)
    stage = tmp_path/"stage"
    args = old.state, old.catalog, tmp_path/"new"
    with pytest.raises(InterruptedError, match=point):
        migration.migrate(*args, stage=stage, fault=stop(point))
    report = json.loads((stage/"preview.json").read_bytes())
    frozen = inventory(stage)
    cmd = ["migrate", "--state", str(old.state), "--catalog", str(old.catalog),
           "--destination", str(args[2]), "--stage", str(stage), "--no-progress"]
    capsys.readouterr()
    for _ in range(2):
        assert cli.main(cmd + ["--preview", "--resume"]) == 0
        assert json.loads(capsys.readouterr().out) == report
        assert not (tmp_path/".stage.preparing").exists()
        assert not args[2].exists()
        assert inventory(stage) == frozen and inventory(old.state) == before
    if point == "after_seal":
        assert cli.main(cmd + ["--apply", report["digest"]]) == 0
        assert (args[2]/"installation.json").is_file()
        assert inventory(old.state) == before


def test_sealed_resume_rejects_changed_inputs_before_retirement(stopped_publication, tmp_path):
    old = stopped_publication
    stage, scratch = tmp_path/"stage", tmp_path/".stage.preparing"
    with pytest.raises(InterruptedError):
        migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, fault=stop("after_seal"))
    before = inventory(scratch)
    with pytest.raises(ValueError, match="destination"):
        migration.migrate(old.state, old.catalog, tmp_path/"other", stage=stage, resume=True)
    (stage/"work.sqlite").write_bytes(b"damaged")
    with pytest.raises(ValueError, match="stage"):
        migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, resume=True)
    assert inventory(scratch) == before and not (tmp_path/"new").exists()


@pytest.mark.parametrize("name", ["work.sqlite", "ready", ".segment.tmp", "owner"])
def test_sealed_cleanup_defers_foreign_files(stopped_publication, tmp_path, name):
    old = stopped_publication
    stage = tmp_path/"stage"
    with pytest.raises(InterruptedError):
        migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, fault=stop("after_seal"))
    report = json.loads((stage/"preview.json").read_bytes())
    root = tmp_path/".stage.preparing"
    foreign = root/name
    foreign.write_bytes(b"foreign")
    before = inventory(root)
    result = migration_evidence.cleanup(stage, report)
    assert result["state"] == "deferred"
    assert result["bytes"] == sum(p.lstat().st_blocks*512 for p in (root, *root.iterdir()))
    assert inventory(root) == before and foreign.read_bytes() == b"foreign"


def test_cleanup_defers_changed_stage_after_inspection(stopped_publication, tmp_path):
    from oeis_learn import migration_stage
    old = stopped_publication
    stage = tmp_path/"stage"
    with pytest.raises(InterruptedError):
        migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, fault=stop("after_seal"))
    report = json.loads((stage/"preview.json").read_bytes())
    root = tmp_path/".stage.preparing"
    before = inventory(root)
    _, _, stamps = migration_stage._manifest(stage, sealed=True, progress=Progress(),
                                             shards=migration_stage._shards(report))
    (stage/"work.sqlite").write_bytes(b"damaged")
    for pin in (None, stamps):
        result = migration_evidence.cleanup(stage, report, stamps=pin)
        assert result["state"] == "deferred" and inventory(root) == before


def test_cleanup_reports_volume_failure_and_retries(stopped_publication, tmp_path):
    import errno
    old = stopped_publication
    stage = tmp_path/"stage"
    with pytest.raises(InterruptedError):
        migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, fault=stop("after_seal"))
    report = json.loads((stage/"preview.json").read_bytes())
    frozen = inventory(stage)

    def full(point):
        if point == "scratch_unlinked":
            raise OSError(errno.ENOSPC, "no space")

    result = migration_evidence.cleanup(stage, report, fault=full)
    assert result["state"] == "deferred" and result["bytes"] > 0
    assert "free space" in result["detail"] and "--resume" in result["detail"]
    with pytest.raises(ValueError, match="free space.*--resume"):
        migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, resume=True, fault=full)
    assert migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, resume=True) == report
    assert inventory(stage) == frozen


def test_resume_reports_cumulative_publication_mix(stopped_publication, tmp_path, monkeypatch):
    seen = []
    begin, update = Progress.begin, Progress.update

    def starting(self, phase, **fields):
        if phase == "preparing_evidence":
            seen.append((fields["events"], fields.get("prefix_pairs"), fields.get("reusable")))
        return begin(self, phase, **fields)

    def committed(self, n, total, **fields):
        if "prefix_pairs" in fields:
            seen.append((n, fields["prefix_pairs"], fields["reusable"]))
        return update(self, n, total, **fields)

    old = stopped_publication
    args = old.state, old.catalog, tmp_path/"new"
    opts = dict(stage=tmp_path/"stage", rows=2, shard_groups=1)
    with pytest.raises(InterruptedError):
        migration.migrate(*args, **opts, fault=stop("committed"))
    monkeypatch.setattr(Progress, "begin", starting)
    monkeypatch.setattr(Progress, "update", committed)
    preview = migration.migrate(*args, **opts, resume=True)
    assert seen[0] == (2, 64, 2)
    assert seen[-1] == (5, preview["historical"]["compatible_prefix_pairs"], 5)


def test_native_link_verification_does_not_recount_views(stopped_publication, tmp_path, monkeypatch):
    traces = []
    validate = migration_evidence.Publication.validate_cut

    def observe(self, ordinal):
        self.db.trace(True)
        try:
            return validate(self, ordinal)
        finally:
            traces.extend(self.db.trace(False))

    monkeypatch.setattr(migration_evidence.Publication, "validate_cut", observe)
    old = stopped_publication
    migration.migrate(old.state, old.catalog, tmp_path/"new", stage=tmp_path/"stage")
    counts = [q for q in traces if q.startswith("SELECT count(*) FROM ")]
    assert "SELECT count(*) FROM proposal_keys" in counts
    for table in ("historical_audits", "attested_links", "fitted_proposals", "selection_history"):
        assert f"SELECT count(*) FROM {table}" not in counts


def test_shard_hash_reused_only_under_immutable_stamp(stopped_publication, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    opened = []
    original = evidence_parquet._open

    def observe(path, expected, digest, verified):
        if path.parent.name == ".stage.preparing":
            opened.append((path.name, bool(verified)))
        return original(path, expected, digest, verified)

    monkeypatch.setattr(evidence_parquet, "_open", observe)
    migration.migrate(old.state, old.catalog, tmp_path/"new", stage=tmp_path/"stage",
                      rows=2, shard_groups=2)
    assert opened == [(evidence_parquet.name(i), True) for i in (1, 2)]


def test_parquet_uses_column_slices_for_logical_block_lengths():
    from oeis_learn import evidence_store as store
    from oeis_learn.tested import encode

    records = list(evidence_rows(b"g", b"g"))
    for i, ((_, data, *_), _, _) in enumerate(records):
        data.update(origin={"unknown": "☃"*200, "key": i}, history={"null": None, "number": -0.0})
    rows = []
    projections = []
    for n, (record, guest, _) in enumerate(records, 1):
        shared, row = store._split(checked_row(record), guest, '{ "unknown" : "Ω" }', lengths={})
        refs = dict(zip(shared, range(1, len(shared)+1)))
        projections.append(store.Occurrence.projected(n, 1, n-1, store._projection(record, refs)))
        rows.append([*row, refs])
    columns, size = evidence_parquet.columns(rows, projections)
    assert size == len(encode(rows)) and len(columns) == len(rows)


def test_admission_slices_keep_the_occurrence_and_progress_framing():
    from hashlib import sha256
    from oeis_learn import evidence_store as store, migration_checks as checks
    from oeis_learn.tested import encode
    key = ("id", 4, "Ω", False)
    task = checks._admit((key, {"number": -0., "empty": None}, b"guest"), 7)
    verdict = {"status": "reusable"}
    batch = {"proposal": "☃", "list": [True, False]}
    prepared = (batch, "proposal")
    record = checks._record(task, verdict, prepared, *checks._serialized(verdict, prepared, 7))
    parts = record.slices()
    assert b"".join(parts) == encode(record)
    assert store._advance(b"origin", parts, "{}") == sha256(b"origin"+encode([record, "{}"])).digest()
    assert record.publication_bytes == len(encode(batch))


@pytest.mark.parametrize("where", ["input", "proof", "extra", "utf8", "guest"])
def test_serial_limits_precede_publication(monkeypatch, where):
    from types import SimpleNamespace
    from oeis_learn import _native, evidence_store as store, migration_checks as checks
    monkeypatch.setattr(_native, "EVIDENCE_BYTES", 256)
    progress = Progress()
    progress.committed = 19
    checked = []

    def process(self, task, timings):
        checked.append(task[0][0])
        return task[0], {"proof": "x"*300 if where == "proof" else "ok"}, None

    monkeypatch.setattr(checks.Checker, "check", process)
    src = SimpleNamespace(receipt=dict(model_version=1))
    target = SimpleNamespace(index=None, snapshot={}, publisher=SimpleNamespace(epoch=1),
                             worker=SimpleNamespace(verifier=SimpleNamespace(reader=None)),
                             configuration=dict(policy="policy"))
    task = (("id", 1, "A", 1), {"body": "x"*300 if where == "input" else "ok"}, None)
    extra = {"extra": "x"*300, "utf8": "é"*140}.get(where, "{}")
    guest = b"x"*300 if where == "guest" else b"guest"
    with pytest.raises(ValueError, match="occurrence 20.*budget.*resume") as caught:
        list(store._checked([(task, guest, extra)], src, target, 1, progress))
    assert caught.value.ordinal == 20
    assert checked == (["id"] if where == "proof" else [])
    assert progress.committed == 19 and progress.active_ordinal == 20


def test_output_reservations_throttle_slow_first_worker(monkeypatch):
    from concurrent.futures import Future
    from types import SimpleNamespace
    from oeis_learn import _native, migration_checks as checks
    progress = Progress()
    monkeypatch.setattr(_native, "EVIDENCE_BYTES", 1024)
    monkeypatch.setattr(checks, "IN_FLIGHT_BYTES", 7*1024)
    batches = checks._batches
    monkeypatch.setattr(checks, "_batches", lambda tasks: batches(tasks, limit=1))
    pending = set()
    peak = 0

    class Reply(Future):
        def result(self):
            pending.remove(self)
            return super().result()

    def submit(fn, batch):
        nonlocal peak
        future = Reply()
        pending.add(future)
        peak = max(peak, len(pending))
        future.set_result(([(batch[0][0], {"proof": "a"*900}, None)], {}))
        return future

    tasks = [((str(n), 1, "a", 1), {}, None) for n in range(12)]
    rows = list(checks._ordered(SimpleNamespace(submit=submit), tasks, 6, progress, []))
    assert [r[0] for r in rows] == [task[0] for task in tasks]
    assert 1 <= peak <= 2 and not pending


def test_first_scratch_unlink_requires_unchanged_stage(stopped_publication, tmp_path):
    old = stopped_publication
    stage = tmp_path/"stage"

    def change(point):
        if point == "after_seal":
            path = stage/"work.sqlite"
            path.write_bytes(b"x"*path.stat().st_size)
        if point == "scratch_unlinked":
            pytest.fail("retired after a stage change")

    with pytest.raises(ValueError, match="changed"):
        migration.migrate(old.state, old.catalog, tmp_path/"new", stage=stage, fault=change)
    assert (tmp_path/".stage.preparing/work.sqlite").is_file()


def test_no_replace_exposes_only_single_link(tmp_path):
    from oeis_learn.evidence_scratch import publish

    temp, dest = tmp_path/"writing", tmp_path/"ready"
    temp.write_bytes(b"first")
    publish(temp, dest)
    assert not temp.exists() and dest.stat().st_nlink == 1
    temp.write_bytes(b"second")
    with pytest.raises(FileExistsError):
        publish(temp, dest)
    assert temp.read_bytes() == b"second" and dest.read_bytes() == b"first"


def test_repair_replaces_only_the_owned_damaged_replica(stopped_publication, tmp_path):
    import os
    from oeis_learn import checkpoint_pages, review, state
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.timing import CoordinatorTiming

    old = stopped_publication
    stage, directory = tmp_path / "stage", tmp_path / "installed"
    args = old.state, old.catalog, directory
    report = migration.migrate(*args, stage=stage, rows=1, shard_groups=2)
    migration.migrate(*args, report["digest"], stage=stage)
    timing = CoordinatorTiming("summary")
    with CurrentArchive(old.catalog, directory, timing=timing) as live:
        points = live.points
        expected = list(points.evidence.records())
        total = sum(size for size, _ in points.evidence.report["files"].values())
        review.checkpoint(live)
        assert timing.counters["evidence_written_bytes"] == total > 0
        survivor = points.head
        review.checkpoint(live)
        assert timing.counters["evidence_written_bytes"] == timing.counters["evidence_reused_bytes"] == total
        damaged = points.head
        good = {path: (path.stat().st_ino, path.read_bytes()) for path in points.evidence_paths(survivor)}
        bad = points.evidence_paths(damaged)[0]
    assert checkpoint_pages.owned(bad) and all(not bad.samefile(path) for path in good)
    original = bad.read_bytes()
    bad.write_bytes(original[:-1])
    with CurrentArchive(old.catalog, directory, timing=timing) as live:
        points = live.points
        assert points.head == survivor and list(points.evidence.records()) == expected
        owned = bad.rename(tmp_path / "saved")
        bad.write_bytes(b"foreign")
        with pytest.raises(ValueError, match="unowned conflicting evidence replica"):
            review.checkpoint(live)
        assert bad.read_bytes() == b"foreign" and points.record()[0] == survivor
        owned.replace(bad)
        review.checkpoint(live)
        repaired = points.head
        assert repaired["generation"] == 4 and repaired["parent"] == [2, survivor["work"]]
        assert repaired["evidence"] == damaged["evidence"]
        assert timing.counters["evidence_repairs"] == 1
        assert bad.read_bytes() == original
        assert {path: (path.stat().st_ino, path.read_bytes()) for path in good} == good
    # Ownership grants retirement rights only. Read both copies without it.
    os.removexattr(bad, checkpoint_pages.OWNER)
    with state.RecoveryPoints(directory).publication() as (head, owner):
        assert head == repaired and list(owner.evidence.records()) == expected
    bad.write_bytes(b"lost")
    with state.RecoveryPoints(directory).publication() as (head, owner):
        assert head == survivor and list(owner.evidence.records()) == expected


def test_late_occurrence_conflict_rollback_and_lost_ack_preserve_proof(catalog, tmp_path, monkeypatch):
    import zlib
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn.compact import publication_transaction
    from qualification_replay import effects, replay

    root = catalog({"A000001": [(n, n) for n in range(-5, 40)]})
    with FittedReplay(root, tmp_path / "evidence") as live:
        live.guard_rewrites = False
        first, = replay(live, [[proposal(1)]])
        original = effects(live)
        assert original and len(first) == 1
        assert live.publisher.training().entry_ids == ["A000001"]
        late = [proposal(2, "(program (return (add $index (int 0))))")]
        with pytest.raises(ValueError, match="identity collision"):
            with publication_transaction(live.db):
                live.db.execute("UPDATE screen_roots SET identity=?", (zlib.compress(b"other"),))
                live.enqueue(late)

        def fail_release(*_):
            raise OSError("lost reservation")

        with monkeypatch.context() as patch:
            patch.setattr(live, "_store_visible", fail_release)
            with pytest.raises(OSError, match="reservation"):
                live.enqueue(late)
        assert live.db.execute("SELECT count(*) FROM fitted_proposals").fetchone() == (1,)
        assert effects(live) == original and not live.feedback_ready()

        assert live.enqueue(late) == 0
        # A connection can close after the writer commits but before the
        # caller sees confirmation. The retry must not attach a second time.
        assert live.enqueue(late) == 0
        assert [p["cursor"] for rows, _ in live.deliveries() for p in rows] == [2]
        assert live.db.execute("SELECT count(*) FROM fitted_proposals").fetchone() == (2,)
        assert live.stats()["screen_attachments"] == 1 and effects(live) == original
        assert live.publisher.training().entry_ids == ["A000001"]
