"""Exact checked positions and content sharing independently of recipient decisions."""

import hashlib
import json

import pytest


def test_checked_positions_roundtrip_at_identity_boundary():
    from oeis_learn import _native
    from oeis_learn.evidence_store import _positions
    cases = [(), ("0",), ("-2", "-1", "0", "1"), ("-0",), ("00", "01"),
             ("0", "2"), ("1", "1"), ("-1", "-2"), ("9"*5001,), ("+1",),
             (str(2**63-1), str(2**63)), (str(-(2**63)),), ("\n", "𝞹")]
    cases.extend(tuple(map(str, range(i, i+1025))) for i in (-(2**63), -513, -1, 2**63-1025))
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
