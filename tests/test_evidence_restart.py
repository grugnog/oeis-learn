"""Small stopped cuts test private commit integrity before any more qualification."""

from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

import pytest

from fixtures.storage_oracle import inventory
from oeis_learn import _native, evidence_parquet, evidence_store as store, migration, migration_evidence
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.evidence_scratch import Files
from oeis_learn.migration_checks import Checker, _admit, _record, _serialized
from oeis_learn.migration_io import Progress
from oeis_learn.tested import encode


def _stop(point):
    def stop(phase):
        if phase == point:
            raise InterruptedError
    return stop


def test_private_schema_has_one_occurrence_projection():
    from oeis_learn import compact, publication

    with closing(_native.Store(":memory:")) as db, compact.publication_transaction(db):
        publication.Publisher(db, "a"*64)
        db.execute("CREATE TABLE selection_history(proposal TEXT PRIMARY KEY,history TEXT)")
        _native.create_evidence_store(db)
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_occurrences'").fetchone()
        compact.enable_active(db)
        _native.install_occurrences(db)
        assert db.execute("SELECT type FROM sqlite_schema WHERE name='evidence_occurrences'").fetchall() == [
            ("view",)]
        assert db.execute("SELECT count(*) FROM evidence_occurrences").fetchone() == (0,)


def _case(old, root):
    return (old.state, old.catalog, root/"new"), dict(stage=root/"preview", rows=1, shard_groups=1)


@pytest.mark.parametrize("phase", ["indexed", "committed"])
def test_restart_checks_every_state_before_work(stopped_publication, tmp_path, phase):
    args, options = _case(stopped_publication, tmp_path)
    with pytest.raises(InterruptedError):
        migration.migrate(*args, **options, fault=_stop(phase))
    image = tmp_path/".preview.preparing"/"work.sqlite"
    changes = [
        "UPDATE discovery_totals SET repeats=repeats+1",
        "UPDATE learning_state SET used=used+1",
        "UPDATE evidence_session SET pins=zeroblob(length(pins))",
        "INSERT INTO qualification_changes VALUES('losses',5)",
        "INSERT INTO comparison_log VALUES('bad',x'11')",
        "INSERT INTO original_rechecks VALUES('x','w','{}',1)",
        "INSERT INTO rewrite_revocations VALUES('v','rule','w')",
        "INSERT INTO evidence_objects VALUES(0,'bad',zeroblob(32),x'00')",
    ]
    if phase == "committed":
        changes += [
            "UPDATE evaluation_sizes SET proposals=proposals+1",
            "UPDATE evaluation_sizes SET verdicts=0",
            "UPDATE learning_use SET offered_generation=0",
            "UPDATE learning_entries SET sampled=3",
            "UPDATE evidence_blocks SET payload=x'00',shard=NULL,group_no=NULL,shard_bytes=NULL",
            "UPDATE evidence_blocks SET digest=zeroblob(32)",
            "UPDATE evidence_blocks SET stored_bytes=1",
            "UPDATE evidence_blocks SET group_no=1",
            "UPDATE audit_events SET slot=20",
            "UPDATE evidence_objects SET payload=x'ff' WHERE kind='guest'",
            "UPDATE extension_observations SET observation='{}'",
        ]
    if phase == "indexed":
        owner = image.parent/"owner"
        original = owner.read_bytes()
        forgery = dict(json.loads(original), initial="0"*64)
        owner.write_bytes(encode(forgery))
        with patch.object(Checker, "check", side_effect=AssertionError("trusted changed empty cut")):
            with pytest.raises(ValueError, match="changed private stage initial cut"):
                migration.migrate(*args, **options, resume=True)
        owner.write_bytes(original)
    with closing(sqlite3.connect(":memory:")) as backup:
        with closing(sqlite3.connect(image)) as db:
            db.backup(backup)
        for change in changes:
            with closing(sqlite3.connect(image)) as db, db:
                assert db.execute(change).rowcount > 0, change
            with patch.object(Checker, "check", side_effect=AssertionError(change)):
                with pytest.raises(ValueError, match="changed|invalid|unexpected|wrong"):
                    migration.migrate(*args, **options, resume=True)
            assert not args[-1].exists() and not options["stage"].exists()
            with closing(sqlite3.connect(image)) as db:
                backup.backup(db)


def test_resume_verifies_each_committed_shard_before_new_work(stopped_publication, tmp_path):
    pytest.importorskip("pyarrow.parquet")
    args, options = _case(stopped_publication, tmp_path)
    commits = 0

    def stop(phase):
        nonlocal commits
        if phase == "committed":
            commits += 1
            if commits == 3:
                raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, **options, fault=stop)
    first = tmp_path/".preview.preparing"/evidence_parquet.name(1)
    raw = first.read_bytes()
    first.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
    with patch.object(Checker, "check", side_effect=AssertionError("skipped shard corruption")):
        with pytest.raises(ValueError, match="changed"):
            migration.migrate(*args, **options, resume=True)
    first.write_bytes(raw)
    opened = []
    read = store._read_block

    def record(db, root, number, *a, **kw):
        opened.append(number)
        return read(db, root, number, *a, **kw)

    with patch.object(store, "_read_block", record), patch.object(Checker, "check", side_effect=InterruptedError):
        with pytest.raises(InterruptedError):
            migration.migrate(*args, **options, resume=True)
    assert opened == [1, 2, 3]
    with pytest.raises(InterruptedError):
        migration.migrate(*args, **options, resume=True, fault=_stop("verified_publication"))
    private = first.parent
    with closing(sqlite3.connect(private/"work.sqlite")) as db, db:
        db.execute("UPDATE discovery_totals SET repeats=repeats+1")
    with pytest.raises(ValueError, match="changed verified publication image"):
        migration.migrate(*args, **options, resume=True)
    with closing(sqlite3.connect(private/"work.sqlite")) as db, db:
        db.execute("UPDATE discovery_totals SET repeats=repeats-1")
    marker = private/"ready"
    raw = marker.read_bytes()
    changed = json.loads(raw)
    changed["payload"]["history"]["compatible_prefix_pairs"] += 1
    changed["digest"] = hashlib.sha256(encode(changed["payload"])).hexdigest()
    marker.write_bytes(encode(changed))
    with pytest.raises(ValueError, match="changed verified publication cut"):
        migration.migrate(*args, **options, resume=True)
    marker.write_bytes(raw)
    with patch.object(store, "_verify", side_effect=AssertionError("repeated independent publication")):
        report = migration.migrate(*args, **options, resume=True)
    assert report["historical"]["events"] == 5


def test_restore_decision_digest_matches_original_hash():
    fixtures = [encode([i, "Ω", -0.0, "a"*i]) for i in range(130)]
    expected = hashlib.sha256()
    actual = _native.MigrationDecisions()
    for record in fixtures:
        expected.update(record)
        actual.update(record)
        actual = _native.MigrationDecisions(bytes(actual.checkpoint()))
        assert actual.hexdigest() == expected.hexdigest()


def _rows(*guests):
    for i, guest in enumerate(guests, 1):
        data = dict(binding=dict(executable=dict(wasm=[0, 255])), guest_sha256=hashlib.sha256(guest).hexdigest(),
                    history=None, revoked=False, prompt=[], qualification=dict(matched=0))
        yield (((f"{i:064x}", 1, "A", 0), data, dict(status="pending", reason="other", prefix=0, coverage=None), None),
               guest, "{}")


def _checked_row(record):
    key, data, decision, prepared = record
    task = _admit((key, data, None), 1)
    return _record(task, decision, prepared, *_serialized(decision, prepared, 1))


@contextmanager
def _writer(root, catalog):
    """Exercise real evidence transactions, including the foreign keys and cut."""
    pytest.importorskip("pyarrow.parquet")
    pins = b"pins"
    start = hashlib.sha256(pins).digest()
    files = Files(root, start.hex(), create=True)
    with CurrentArchive(catalog({"A000001": [(i, i) for i in range(32)]}), root/"target", epoch=2) as target:
        db = target.db
        owner = migration_evidence._initialize(db, pins)
        progress = Progress()
        sink = migration_evidence.Publication(db, target, progress, owner)

        def commit(records, *, rows=16):
            checked = ((_checked_row(record), guest, extra) for record, guest, extra in records)
            groups = store._groups(checked, rows, progress, start)
            return store._commit(db, root, 1, 1, groups, lambda _: None, shard=1, sink=sink, files=files)

        with closing(evidence_parquet.Groups(root)) as groups:
            yield db, groups, commit


def test_writer_refuses_oversized_guests_and_splits_unique_payloads(tmp_path, catalog, monkeypatch):
    with _writer(tmp_path, catalog) as (db, groups, commit):
        monkeypatch.setattr(store, "LIMIT", 4096)
        first = os.urandom(3000)
        records = list(_rows(first, first, b"a"*3000))
        for bad in (b"a"*4097, os.urandom(4097)):
            with pytest.raises(ValueError, match="budget"):
                commit(_rows(bad))
            for table in ("evidence_blocks", "evidence_objects", "audit_events"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
            # The writer keeps an uncommitted shard for its own retry.
            (tmp_path/".segment.tmp").unlink(missing_ok=True)
        blocks, end, chain = commit(records)
        assert (blocks, end) == (2, 3)
        assert store._verify(db, groups, b"pins", 8) == (3, 2, chain)
        assert store._read_block(db, groups, 1, blocks=2, shard_groups=8)[0] == records[:2]


def test_explicit_item_limits_are_enforced_before_lookup():
    for args in ((2**63-1, 1), (1, 2**63-1), (True, 1), (1, 0)):
        with pytest.raises(ValueError):
            store.validate_geometry(*args)
    reader = store.Reader.__new__(store.Reader)
    reader.report = dict(events=1)
    with pytest.raises(ValueError, match="budget"):
        reader.page(1 for _ in range(store.MAX_REQUESTS+1))
    with pytest.raises(ValueError, match="budget"):
        reader.page([1], budget=store.LIMIT+1)
    malformed = dict(domain=store.DOMAIN, layout="parquet", blocks=10**18, shards=0, events=1,
                     shard_groups=8, files={})
    with pytest.raises(ValueError, match="geometry"):
        store.Reader.embedded(None, None, malformed, None)
    with pytest.raises(ValueError, match="layout"):
        store.Reader.embedded(None, None, dict(malformed, layout="sqlite", blocks=1), None)


def test_layout_is_checked_before_opening_a_writer(tmp_path):
    with patch.object(evidence_parquet, "backend", side_effect=AssertionError("wrong storage")):
        evidence_parquet.require_for(tmp_path)
        for report in (None, {}, dict(storage=None), dict(storage=dict(layout="sqlite"))):
            (tmp_path/"migration.json").write_text(json.dumps(report))
            with pytest.raises(ValueError, match="unsupported installed evidence layout"):
                evidence_parquet.require_for(tmp_path)


def test_selection_reuses_arrow_buffers_after_file_eviction(stopped_publication, tmp_path, monkeypatch):
    pq = pytest.importorskip("pyarrow.parquet")
    from test_storage_loading import _staged

    monkeypatch.setattr(evidence_parquet, "OPEN_SHARDS", 1)
    with _staged(stopped_publication, tmp_path, rows=1, shard_groups=1) as reader:
        root = reader.root
        records = list(reader.records())
        read = pq.ParquetFile.read_row_group
        opened = evidence_parquet._open
        seen = []

        def observe(image, *args, **kwargs):
            seen.append(image)
            return read(image, *args, **kwargs)

        monkeypatch.setattr(pq.ParquetFile, "read_row_group", observe)
        with patch.object(evidence_parquet, "_open", wraps=opened) as files:
            for i in (1, 2, 4, 1, 2):
                _, data, _, (_, proposal) = records[i-1]
                assert reader.selection(i, proposal, data["binding"]) == data["history"]
            assert len(seen) == files.call_count == 3
        assert seen[0].closed and seen[1].closed
        part = root/evidence_parquet.name(1)
        part.write_bytes(b"!" + part.read_bytes()[1:])
        with pytest.raises(ValueError, match="digest"):
            reader.selection(1, records[0][3][1], records[0][1]["binding"])
        reader.groups.close()
        assert not reader.groups.selections and not reader.groups.selection_bytes


def test_unchanged_donor_uses_verified_projection_only(stopped_publication, tmp_path):
    pytest.importorskip("pyarrow.parquet")
    from oeis_learn import retained

    args, options = _case(stopped_publication, tmp_path)
    migration.migrate(*args, **options)
    with closing(_native.Store(options["stage"]/"work.sqlite", readonly=True, immutable=True)) as db:
        _, offers, _ = db.publication_tables()
        row, = db.execute(f"SELECT data FROM {offers} ORDER BY rowid LIMIT 1").fetchone()
        proposal = json.loads(row)
        binding = proposal["rewrite"]["selected"]
        selected = dict(entry=proposal["prompt"]["entry"], binding=binding, supporting_proposal=proposal)
        with patch.object(store.Reader, "selection", side_effect=AssertionError("unneeded selection read")):
            assert retained.donor_parent(selected, db, None)["refit"] is None


_CHILD = """
import os, sys
from oeis_learn import migration
from oeis_learn.migration_checks import Checker
old, catalog, dest, stage, phase, restart, committed = sys.argv[1:]
check = Checker.check
def observe(self, task, timings):
    assert task[1]["attempt"]["cursor"] > int(committed), "rechecked committed event"
    return check(self, task, timings)
Checker.check = observe
def stop(point):
    if point == phase:
        os._exit(66)
migration.migrate(old, catalog, dest, stage=stage, rows=1, shard_groups=1,
                  resume=bool(int(restart)), fault=stop)
"""


def test_process_stops_without_cleanup_keep_exactly_one_prefix(stopped_publication, tmp_path):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    args, options = _case(old, tmp_path)
    cuts = [(point, 0) for point in ("temporary", "synced", "renamed", "indexed")]
    cuts.extend((("committed", 1), ("acknowledged", 2)))
    frozen = inventory(old.state)
    image = tmp_path/".preview.preparing"/"work.sqlite"
    prior = 0
    for n, (phase, expected) in enumerate(cuts):
        result = subprocess.run([sys.executable, "-c", _CHILD, *args, options["stage"], phase,
                                 str(int(n > 0)), str(prior)], timeout=60)
        assert result.returncode == 66, phase
        assert not args[-1].exists() and not options["stage"].exists()
        assert inventory(old.state) == frozen
        with closing(sqlite3.connect(image)) as db:
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            for table in ("audit_events", "evidence_blocks", "attested_links", "migration_cut"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (expected,)
        prior = expected
    resumed = migration.migrate(*args, **options, resume=True)
    reference = migration.migrate(*args, **dict(options, stage=tmp_path/"control"))
    assert resumed["historical"] == reference["historical"]
    assert resumed["expected"] == reference["expected"]
    assert inventory(old.state) == frozen


@pytest.mark.parametrize("failure", ["enospc", "short", "sync"])
def test_shard_write_failures_do_not_commit_indexes(tmp_path, catalog, failure):
    pytest.importorskip("pyarrow.parquet")
    import errno
    original_open = Path.open

    class Partial:
        def __init__(self, file):
            self.file = file

        def __getattr__(self, name):
            return getattr(self.file, name)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.file.close()

        def write(self, data):
            if failure == "enospc":
                raise OSError(errno.ENOSPC, "disk full")
            return self.file.write(data[:-1])

    def opening(path, *args, **kwargs):
        file = original_open(path, *args, **kwargs)
        return Partial(file) if path.name == ".segment.tmp" and failure != "sync" else file

    def sync(fd):
        if failure == "sync":
            raise OSError(errno.EIO, "sync failed")
        return original_sync(fd)

    original_sync = os.fsync
    with _writer(tmp_path, catalog) as (db, _, commit):
        with patch.object(Path, "open", opening), patch.object(os, "fsync", sync):
            with pytest.raises((OSError, ValueError)):
                commit(_rows(b"guest"))
        assert not db.in_transaction
        assert not list(tmp_path.glob("*.parquet"))
        for table in ("evidence_blocks", "audit_events", "evidence_objects", "migration_cut"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


def test_ordered_field_map_keeps_missing_null_and_wide_integers(tmp_path, catalog):
    entries = list(_rows(b"one", b"one", b"two"))
    for i, ((_, data, _, _), _, _) in enumerate(entries):
        data["qualification"]["checked_indices"] = [str(-(2**80)), "00", "8"*5001, "+3", str(2**80)]
        if i:
            data["attempt"] = None if i == 1 else -(2**80)
            data["history"] = dict(original=data["binding"], selected=data["binding"], proposed=None)
            data["origin"] = None
        data["model_version"] = 2**100
    original = [json.dumps((r[0], r[1].hex(), r[2]), sort_keys=True, allow_nan=False) for r in entries]
    with _writer(tmp_path, catalog) as (db, groups, commit):
        _, _, chain = commit(entries)
        recovered, _ = store._read_block(db, groups, 1, blocks=1, shard_groups=8)
        assert [json.dumps((r[0], r[1].hex(), r[2]), sort_keys=True, allow_nan=False) for r in recovered] == original
        assert store._verify(db, groups, b"pins", 8) == (3, 1, chain)
        assert db.execute("SELECT count(*) FROM evidence_objects WHERE kind='guest'").fetchone() == (2,)
    with pytest.raises(ValueError, match="substitution"):
        store._restore([{}, ["original", "original"]], {})


def test_worker_budget_and_exact_ordinal_on_error(monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import migration_checks as checks

    tasks = [((str(i), 1, "A", 0), {}, b"a"*5) for i in range(3)]
    assert [len(batch) for batch in checks._batches(tasks, budget=14)] == [2, 1]
    monkeypatch.setattr(_native, "EVIDENCE_BYTES", 4)
    with pytest.raises(ValueError, match="exceeds evidence budget"):
        list(checks._batches(tasks))

    def broken(task, _):
        if task == tasks[1]:
            raise ValueError("damaged proof")
        return task[0], {}, None

    monkeypatch.setattr(checks, "_checker", SimpleNamespace(check=broken), raising=False)
    with pytest.raises(ValueError, match="occurrence 45.*damaged proof"):
        checks._check_batch(44, tasks)


def test_checked_source_compares_canonical_bytes_at_the_first_difference(tmp_path, catalog, monkeypatch):
    from collections import Counter
    guest = b"fixture guest"
    rows = list(_rows(guest, guest))
    for record, _, _ in rows:
        record[1]["origin"] = {"key": ["☃", False, -0.0]}
    inputs = [(record[:2]+(None,), raw, extra) for record, raw, extra in rows]
    with _writer(tmp_path, catalog) as (db, groups, commit):
        _, _, chain = commit(rows)
        calls = Counter()

        def counted(value):
            if isinstance(value, tuple) and len(value) == 2 and value[1] == rows[0][0][1]:
                calls["source"] += 1
            return encode(value)

        def hashed(value=b""):
            if value == guest:
                calls["guest"] += 1
            return hashlib.sha256(value)

        def verify(source):
            return store._verify(db, groups, b"pins", 8, inputs=iter(source))

        with monkeypatch.context() as m:
            m.setattr(store, "encode", counted)
            m.setattr(store, "sha256", hashed)
            assert verify(inputs) == (2, 1, chain)
            assert calls == {"source": 2, "guest": 1}

        task, _, extra = inputs[1]
        changed = dict(task[1], origin={"key": ["☃", 0, 0.0]})
        assert changed == task[1]
        for replacement in (((task[0], changed, None), guest, extra),
                            (task, guest, " {}"), (task, b"wrong", extra), inputs[0], None):
            with pytest.raises(ValueError, match="source and committed event disagree at occurrence 2"):
                verify([inputs[0], replacement] if replacement else inputs[:1])
        join = store._join

        def wrong_claim(*args, **kwargs):
            record, raw, extra = join(*args, **kwargs)
            if record[0] == rows[1][0][0]:
                record[1]["guest_sha256"] = "0"*64
            return record, raw, extra

        monkeypatch.setattr(store, "_join", wrong_claim)
        with pytest.raises(ValueError, match="changed guest"):
            verify(inputs)


def test_installed_publication_interruptions_preserve_pinned_records(stopped_publication, tmp_path, monkeypatch):
    from oeis_learn import evidence_snapshots, review, state
    from oeis_learn.evaluation import CurrentArchive

    old = stopped_publication
    stage, directory = tmp_path / "stage", tmp_path / "installed"
    args = old.state, old.catalog, directory
    report = migration.migrate(*args, stage=stage, rows=1, shard_groups=2)
    migration.migrate(*args, report["digest"], stage=stage)
    stage.rename(tmp_path / "offline")
    with CurrentArchive(old.catalog, directory) as live:
        points = live.points
        first = points.head
        expected = list(points.evidence.records())
        assert len(expected) == 5
        pair = evidence_snapshots.pair

        def copied(*args, **kwargs):
            pair(*args, **kwargs)
            raise InterruptedError("copied")

        for boundary in ("copied", "before_marker"):
            with monkeypatch.context() as patch:
                if boundary == "copied":
                    patch.setattr(evidence_snapshots, "pair", copied)
                else:
                    patch.setattr(points, "checkpoint_fault", _stop(boundary))
                with pytest.raises(InterruptedError):
                    review.checkpoint(live)
            assert points.record() == (first, []) and len(points._records()) == 1
        # A reader can coexist with publication. Its shared pin blocks retirement.
        with points.publication(1) as (_, reader):
            review.checkpoint(live)
            assert points.head["evidence"]["slot"] != first["evidence"]["slot"]
            assert points.cleanup_report(apply=True)["status"] == "deferred"
            assert list(reader.evidence.records()) == expected

        def unacknowledged(generation):
            assert generation == 3
            raise InterruptedError("published")

        monkeypatch.setattr(points, "_remember", unacknowledged)
        with pytest.raises(InterruptedError, match="published"):
            review.checkpoint(live)
    moved = directory.rename(tmp_path / "relocated")
    with state.RecoveryPoints(moved).publication() as (head, reader):
        assert head["generation"] == 3
        assert reader.evidence.page([1, 5, 1]) == [expected[0], expected[4], expected[0]]
