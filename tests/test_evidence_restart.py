"""Small stopped cuts test private commit integrity before any more qualification."""

from contextlib import closing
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
from oeis_learn import _native, evidence_parquet, evidence_store as store, migration
from oeis_learn.migration_checks import Checker
from oeis_learn.tested import encode


def _stop(point):
    def stop(phase):
        if phase == point:
            raise InterruptedError
    return stop


def _case(old, root, layout="sqlite"):
    return (old.state, old.catalog, root/"new"), dict(stage=root/"preview", layout=layout, rows=1, shard_groups=1)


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
            "UPDATE evaluation_sizes SET proposals=1",
            "UPDATE evaluation_sizes SET verdicts=0",
            "UPDATE learning_use SET offered_generation=0",
            "UPDATE learning_entries SET sampled=3",
            "UPDATE evidence_blocks SET payload=zeroblob(stored_bytes)",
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
                with pytest.raises(ValueError, match="changed|invalid|unexpected"):
                    migration.migrate(*args, **options, resume=True)
            assert not args[-1].exists() and not options["stage"].exists()
            with closing(sqlite3.connect(image)) as db:
                backup.backup(db)


def test_resume_only_opens_last_committed_shard(stopped_publication, tmp_path):
    pytest.importorskip("pyarrow.parquet")
    args, options = _case(stopped_publication, tmp_path, "parquet")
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
    assert opened == [3]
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
                    history=None, prompt=[], qualification=dict(matched=0))
        yield (((f"{i:064x}", 1, "A", 0), data, dict(status="pending", reason="other", prefix=0), None),
               guest, "{}")


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_writer_refuses_oversized_guests_and_splits_unique_payloads(tmp_path, layout, monkeypatch):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    monkeypatch.setattr(store, "LIMIT", 4096)
    first = os.urandom(3000)
    records = list(_rows(first, first, b"a"*3000))
    start = hashlib.sha256(b"pins").digest()
    with closing(_native.Store(tmp_path/"index.sqlite")) as db:
        _native.create_evidence_store(db)
        for i, bad in enumerate((b"a"*4097, os.urandom(4097))):
            failed = tmp_path/str(i)
            failed.mkdir()
            with pytest.raises(ValueError, match="budget"):
                groups = store._groups(_rows(bad), None, 4, store.Progress(), start)
                store._commit(db, failed, layout, 1, 1, groups, lambda _: None, shard=1)
            for table in ("evidence_blocks", "evidence_objects", "evidence_occurrences"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        groups = store._groups(records, None, 4, store.Progress(), start)
        blocks, end, chain = store._commit(db, tmp_path, layout, 1, 1, groups, lambda _: None, shard=1)
        assert (blocks, end) == (2, 3)
        assert store._verify(db, tmp_path, layout, b"pins", 8) == (3, 2, chain)
        assert store._read_block(db, tmp_path, 1, layout, blocks=2)[0] == records[:2]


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
    with pytest.raises(ValueError, match="geometry"):
        reader._open(dict(layout="sqlite", blocks=10**18, shards=0, events=1, shard_groups=8, files={}))


def test_selection_reuses_arrow_buffers_after_file_eviction(stopped_publication, tmp_path, monkeypatch):
    pq = pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    root = tmp_path/"store"
    report = store.prepare(old.state, old.catalog, root, layout="parquet", rows=1, shard_groups=1)
    monkeypatch.setattr(evidence_parquet, "OPEN_SHARDS", 1)
    with store.Reader(root, report["digest"]) as reader:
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

    args, options = _case(stopped_publication, tmp_path, "parquet")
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
import os, sys, sqlite3
from contextlib import closing
from pathlib import Path
from oeis_learn import migration
from oeis_learn.migration_checks import Checker
old, catalog, dest, stage, layout, phase, restart, committed = sys.argv[1:]
with closing(sqlite3.connect((Path(old)/"archive.sqlite").as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
    done = set(db.execute("SELECT id FROM clean_events ORDER BY generation,rowid LIMIT ?", (int(committed),)))
check = Checker.check
def observe(self, task, timings):
    assert (task[0][0],) not in done, "rechecked committed event"
    return check(self, task, timings)
Checker.check = observe
def stop(point):
    if point == phase:
        os._exit(66)
migration.migrate(old, catalog, dest, stage=stage, layout=layout, rows=1, shard_groups=1,
                  resume=bool(int(restart)), fault=stop)
"""


@pytest.mark.parametrize("layout", ["parquet", "sqlite"])
def test_process_stops_without_cleanup_keep_exactly_one_prefix(stopped_publication, tmp_path, layout):
    old = stopped_publication
    args, options = _case(old, tmp_path, layout)
    cuts = []
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
        cuts.extend((point, 0) for point in ("temporary", "synced", "renamed"))
    cuts.extend((("indexed", 0), ("committed", 1), ("acknowledged", 2)))
    frozen = inventory(old.state)
    image = tmp_path/".preview.preparing"/"work.sqlite"
    prior = 0
    for n, (phase, expected) in enumerate(cuts):
        result = subprocess.run([sys.executable, "-c", _CHILD, *args, options["stage"], layout, phase,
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
def test_shard_write_failures_do_not_commit_indexes(tmp_path, failure):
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
    with closing(_native.Store(tmp_path/"index.sqlite")) as db:
        _native.create_evidence_store(db)
        groups = store._groups(_rows(b"guest"), None, 1, store.Progress(), b"")
        with patch.object(Path, "open", opening), patch.object(os, "fsync", sync):
            with pytest.raises((OSError, ValueError)):
                store._commit(db, tmp_path, "parquet", 1, 1, groups, lambda _: None, shard=1)
        assert not db.in_transaction
        assert not list(tmp_path.glob("*.parquet"))
        for table in ("evidence_blocks", "evidence_occurrences", "evidence_objects"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_ordered_field_map_keeps_missing_null_and_wide_integers(tmp_path, layout):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    entries = list(_rows(b"one", b"one", b"two"))
    for i, ((_, data, _, _), _, _) in enumerate(entries):
        data["qualification"]["checked_indices"] = [str(-(2**80)), "0", str(2**80)]
        if i:
            data["attempt"] = None if i == 1 else -(2**80)
            data["history"] = dict(original=data["binding"], selected=data["binding"], proposed=None)
            data["origin"] = None
        data["model_version"] = 2**100
    original = [json.dumps((r[0], r[1].hex(), r[2]), sort_keys=True, allow_nan=False) for r in entries]
    with closing(_native.Store(tmp_path/"index.sqlite")) as db:
        _native.create_evidence_store(db)
        groups = store._groups(entries, None, 16, store.Progress(), hashlib.sha256(b"pins").digest())
        _, _, chain = store._commit(db, tmp_path, layout, 1, 1, groups, lambda _: None, shard=1)
        recovered, _ = store._read_block(db, tmp_path, 1, layout)
        assert [json.dumps((r[0], r[1].hex(), r[2]), sort_keys=True, allow_nan=False) for r in recovered] == original
        assert store._verify(db, tmp_path, layout, b"pins", 8) == (3, 1, chain)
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


def test_rule_cache_bounds_retained_payload_and_rechecks_after_eviction(monkeypatch):
    from oeis_learn import format6

    monkeypatch.setattr(format6, "EVIDENCE_BYTES", 1024)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("CREATE TABLE guests(id TEXT PRIMARY KEY,bytes); CREATE TABLE rules(id,guest,payload);")
        reader = format6.DirectReader(db, "fixture")
        keys = []
        for n in range(4):
            guest = bytes([n])*640
            payload = json.dumps({"version": n})
            stamp = hashlib.sha256(guest).hexdigest()
            key = hashlib.sha256((stamp+payload).encode()).hexdigest()
            db.execute("INSERT INTO guests VALUES(?,?)", (stamp, guest))
            db.execute("INSERT INTO rules VALUES(?,?,?)", (key, stamp, payload))
            keys.append((key, stamp))
            assert reader.assets(key) == ({"version": n}, guest, stamp)
            assert reader.asset_bytes <= 1024
            assert len(reader.guests) == len(reader.rules) == 1
        key, stamp = keys[0]
        db.execute("UPDATE guests SET bytes=zeroblob(1025) WHERE id=?", (stamp,))
        with pytest.raises(ValueError, match="archived guest"):
            reader.assets(key)


def test_streamed_decision_encoding_handles_json_boundaries():
    from oeis_learn import migration
    from oeis_learn.tested import encode

    raw = encode(["x" * 65533, 'a"b', "x\\y", "\n", "\u2603"])
    base = ("abc", 3, "A", 1, "accepted", "source_end", 2, 2)
    old, current = migration.AuditTotals(), migration.AuditTotals()
    for verdict in (None, "ref"):
        old.add((*base, raw.decode(), verdict))
        current.add((*base, raw, verdict))
        assert current.report() == old.report()
