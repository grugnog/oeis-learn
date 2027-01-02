"""The work database, typed cursor spill, exact positions and shared module data."""

from contextlib import closing
from struct import pack

import pytest

from fixtures.seals import current_roots
from oeis_learn import _native
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.tested import encode

ENTRY = "A000001"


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


@pytest.mark.parametrize("count", [65_535, 65_536, 100_001])
def test_signed_position_runs_retain_small_tag_and_extend_long_tag(count):
    start = -32_768
    raw = encode(list(map(str, range(start, start+count))))
    packed = _native.pack_positions(raw)
    assert packed == (pack("<BqH", 1, start, count) if count <= 65_535 else pack("<BqI", 2, start, count))
    assert _native.position_run(packed) == (start, count)
    assert _native.unpack_positions(packed) == raw
    assert _native.unpack_positions(b"\0" + raw) == raw  # older large run


@pytest.mark.parametrize("start,count", [(0, 0), (0, 65_535), (2**63-1, 65_536), (0, 2**32-1)])
def test_bad_position_lengths_fail_before_materialization(start, count):
    for decoder in (_native.position_run, _native.unpack_positions):
        with pytest.raises(ValueError):
            decoder(pack("<BqI", 2, start, count))


def test_spill_remains_a_frozen_typed_snapshot_after_writes():
    with closing(_native.Store(":memory:")) as db:
        db.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, payload)")
        db.executemany("INSERT INTO items VALUES(?,?)",
                       ((i, "x"*2048 if i % 2 else b"x"*2048) for i in range(2400)))
        rows = db.execute("SELECT id,payload FROM items ORDER BY id")
        db.execute("DELETE FROM items")
        for i in range(2400):
            assert rows.fetchone() == (i, "x"*2048 if i % 2 else b"x"*2048)
        assert rows.fetchone() is None


def test_module_reuse_still_validates_each_binding_and_packed_object():
    import hashlib
    import sqlite3

    packed = b"r\x00\x7b\xff"
    digest = hashlib.sha256(packed).digest()
    with closing(_native.Store(":memory:")) as db:
        def expand(raw, key=digest, payload=packed):
            return db.execute("SELECT oeis_binding(?,?,?)", (raw, key, payload)).fetchone()[0]

        _native.active_decodes(True)
        try:
            for n in range(257):
                raw = '{"n":%d, "executable":{"wasm":42}, "cost":1.00}' % n
                expected = raw.replace('"wasm":42', '"wasm":[0,123,255]')
                assert expand(raw) == expand(raw) == expected
            for args in [(raw, digest, packed[:-1]+b"x"), (raw, digest[:-1]), (raw[:-1],),
                         ('{"executable":{}}',), (raw, bytes(32))]:
                with pytest.raises((sqlite3.DatabaseError, ValueError)):
                    expand(*args)
        finally:
            wasm, _, _, _ = _native.active_decodes(False)
        assert wasm == 1


@pytest.mark.parametrize("module", [b"", bytes(range(256)), bytes(reversed(range(256)))])
def test_module_json_preserves_original_lexemes_and_every_byte(module):
    import hashlib
    import json

    payload = b"r"+module
    digest = hashlib.sha256(payload).digest()
    array = json.dumps(list(module), separators=(",", ":"))
    with closing(_native.Store(":memory:")) as db:
        for token in ("7", "7", "73", "7"):
            raw = '{"copy":7, "name":"π","executable":{"wasm":'+token+'},"suffix":7.00}'
            result, = db.execute("SELECT oeis_binding(?,?,?)", (raw, digest, payload)).fetchone()
            assert result == raw.replace('"wasm":'+token, '"wasm":'+array)
