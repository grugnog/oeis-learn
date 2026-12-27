"""Exact checked positions and content sharing independently of recipient decisions."""

from collections import Counter
import hashlib
import json

import pytest

from fixtures.storage import layout_sample


@pytest.mark.parametrize("skew", (True, False))
def test_position_sample_calibrates_shape_without_guessing_frequencies(skew):
    events = list(layout_sample(skew=skew))
    assert len(events) == 2048
    assert len({entry for _, entry, _ in events}) == 1069
    assert len({generation for generation, _, _ in events}) == 45
    frequencies = Counter(layout for _, _, layout in events)
    assert len(frequencies) == 177
    assert (max(frequencies.values()) > 100) == skew
    assert all(all(int(v) == int(layout[0])+i for i, v in enumerate(layout)) for layout in frequencies)
    # Same layout in different prompt contexts cannot establish a shared answer.
    assert len({(e, p) for _, e, p in events}) == 1069
    # Keep the two generated workloads close to both observed totals while
    # varying sharing. These checks describe fixtures, never operator data.
    sizes = {layout: len(json.dumps(layout, separators=(",", ":"))) for layout in frequencies}
    assert sum(sizes.values()) == pytest.approx(418819, rel=.01)
    assert sum(count*sizes[layout] for layout, count in frequencies.items()) == pytest.approx(3987026, rel=.01)


def test_checked_positions_roundtrip_at_old_identity_boundary():
    from oeis_learn import _native
    from oeis_learn.evidence_store import _positions
    cases = [(), ("0",), ("-2", "-1", "0", "1"), ("-0",), ("00", "01"),
             ("0", "2"), ("1", "1"), ("-1", "-2"), ("9"*5001,), ("+1",),
             (str(2**63-1), str(2**63)), (str(-(2**63)),), ("\n", "𝞹")]
    cases.extend(tuple(map(str, range(i, i+1025))) for i in (-(2**63), -513, -1, 2**63-1025))
    cases.extend({layout for _, _, layout in layout_sample()})
    cases.extend(tuple(map(str, range(-i, 5000-i))) for i in range(64))
    cases.extend((str(i), str(i+2)) for i in range(2048))
    for values in cases:
        raw = json.dumps(values, separators=(",", ":")).encode()
        packed = _native.pack_positions(raw)
        decoded = _native.unpack_positions(packed)
        assert _positions(packed) == list(values)
        assert raw == decoded
        assert hashlib.sha256(decoded).digest() == hashlib.sha256(raw).digest()
    assert len(_native.pack_positions(json.dumps(list(map(str, range(5000))), separators=(",", ":")).encode())) < 20
    for raw in (b'[ "001", "2" ]\n', br'["\u0031","2","3","4"]', b'["0","1","2","3"] '):
        assert _native.unpack_positions(_native.pack_positions(raw)) == raw
    for raw in (b"[null]", b"{}", b"[\"1\", 2]", b"not json"):
        with pytest.raises(ValueError):
            _native.pack_positions(raw)
    for invalid in (b"", b"\x01", b"\xff", b"\x01"+b"\xff"*12):
        with pytest.raises(ValueError):
            _native.unpack_positions(invalid)
        with pytest.raises(ValueError):
            _positions(invalid)


def test_native_object_keys_are_typed_and_compare_the_entire_value():
    from contextlib import closing
    from oeis_learn import _native, compact

    with closing(_native.Store(":memory:")) as db, compact.publication_transaction(db):
        _native.create_evidence_store(db)
        data = b"\x00\x01\xff"
        keys = _native.intern_evidence(db, [("wasm", data), ("guest", data), ("wasm", data)])
        assert keys[0] == keys[2] != keys[1]
        # A digest hit with changed bytes must fail during both insertion and resolution.
        assert _native.read_evidence(db, [keys[2], keys[1], keys[0]], 9) == [
            ("wasm", data), ("guest", data), ("wasm", data)]
        with pytest.raises(ValueError, match="budget"):
            _native.read_evidence(db, keys, 8)
        with pytest.raises(ValueError, match="missing"):
            _native.read_evidence(db, [12345], 1024)
        db.execute("UPDATE evidence_objects SET payload=? WHERE id=?", (b"bad", keys[0]))
        with pytest.raises(ValueError, match="collision"):
            _native.intern_evidence(db, [("wasm", data)])
        with pytest.raises(ValueError, match="digest"):
            _native.read_evidence(db, [keys[0]], 64)


def test_shared_layout_does_not_collapse_recipient_evidence():
    from contextlib import closing
    from oeis_learn import _native, compact

    with closing(_native.Store(":memory:")) as db, compact.publication_transaction(db):
        _native.create_evidence_store(db)
        packed = _native.pack_positions(b'["-1","0","1"]')
        keys = _native.intern_evidence(db, [("layout", packed), ("prompt", b"one"), ("layout", packed),
                                           ("prompt", b"two"), ("proof", b"one")])
        assert keys[0] == keys[2]
        assert len(set(keys)) == 4


def test_original_envelope_is_independent_of_layout_and_recipient(stopped_publication):
    from contextlib import closing
    from oeis_learn import _native, format6, migration
    import sqlite3

    with migration._read(stopped_publication.state) as source:
        generation, revision = source.receipt["generation"], source.receipt["catalog_revision"]
        expected = list(migration._legacy_events(source))
        assert b"\0asm" == expected[0][2][:4] == bytes(_native.guest_bytes())[:4]
        assert sum(key[-1] for key, *_ in expected) == 3
        reader = format6.DirectReader(source.db, revision)
        row = source.db.execute(format6.DIRECT_EVENTS, (generation, revision, generation)).fetchone()
        reader.prefetch([row])
        key = row[11]
        reader.raw[key] = reader.raw[key] + " "
        with pytest.raises(ValueError, match="noncanonical"):
            reader.read(row)
        prompt = json.loads(reader.raw[key])
        prompt[0][1] = "9"*5001
        reader.raw[key] = format6.encode(prompt)
        with pytest.raises(ValueError, match="digest"):
            reader.read(row)
    with closing(sqlite3.connect(stopped_publication.state/"archive.sqlite")) as db, db:
        db.execute("UPDATE clean_events SET rowid=10001 WHERE rowid=1")
    with pytest.raises(ValueError, match="admission"):
        with migration._read(stopped_publication.state):
            pytest.fail("accepted changed order")


def test_layout_storage_modes_charge_dictionary_index_and_occurrences():
    from contextlib import closing
    import sqlite3
    from oeis_learn import _native

    def allocated(layouts, shared):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE events(layout NOT NULL)")
            if shared:
                db.execute("CREATE TABLE layouts(id INTEGER PRIMARY KEY, body BLOB UNIQUE)")
            for value in layouts:
                if shared:
                    db.execute("INSERT OR IGNORE INTO layouts(body) VALUES(?)", (value,))
                    value, = db.execute("SELECT id FROM layouts WHERE body=?", (value,)).fetchone()
                db.execute("INSERT INTO events VALUES(?)", (value,))
            return db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]

    for count in (1, 64, 177, 2048):
        runs = [_native.pack_positions(json.dumps([str(i+j) for j in range(20)],
                separators=(",", ":")).encode()) for i in range(-count, 0)]
        layouts = [runs[i % count] for i in range(2048)]
        inline, shared = (allocated(layouts, reuse) for reuse in (False, True))
        assert inline > 0 and shared > 0
        if count in (1, 2048):
            assert (shared < inline) == (count == 1)
