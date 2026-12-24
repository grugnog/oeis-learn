"""Only synthetic originals enter these storage controls."""
from dataclasses import replace
from hashlib import sha256

import pytest

from source_access import Tape, synthetic


@pytest.mark.parametrize("packed", [False, True])
def test_authenticate_range_seeks_and_verify_end(tmp_path, packed):
    raw = tmp_path / "original"
    digest, truth = synthetic(raw, 1101)
    pack = tmp_path / "mapped" if packed else None
    reader = Tape(raw, digest, pack)
    work, answers = reader.run(8, "concurrent")
    assert work["ranges"] == 3
    assert answers == [[1101, truth]] * 2
    second = reader.chunks[1]
    for altered in (replace(second, offset=second.offset + 1),
                    replace(second, previous=bytes(32)),
                    replace(second, first=second.first + 1),
                    replace(second, digest=bytes(32))):
        reader.chunks[1] = altered
        with pytest.raises(ValueError):
            reader.read(8)
    reader.chunks[1] = second
    tail = reader.chunks.pop()
    with pytest.raises(ValueError):
        reader.read(8)
    reader.chunks.append(tail)
    assert reader.read(8)[:2] == (1101, truth)
    if packed:
        with pack.open("r+b") as file:
            file.seek(second.offset)
            file.write(b"?")
        with pytest.raises(ValueError, match="damaged range"):
            reader.read(8)
    raw.write_bytes(b"0 0\n")
    with pytest.raises(ValueError, match="source"):
        reader.read(8)


@pytest.mark.parametrize("packed", [False, True])
def test_signed_decimal_pack_cannot_replace_a_changed_file(tmp_path, packed):
    raw = tmp_path / "original"
    pack = tmp_path / "mapped" if packed else None
    wide = b"1" + b"0" * 5000
    data = b"# header\n-5 +003\n0 -0 # info\n+22 -" + wide + b"\n\n"
    raw.write_bytes(data)
    digest = sha256(data).digest()
    reader = Tape(raw, digest, pack)
    assert reader.read(19)[:2] == (3, sha256(b"-5 3\n0 0\n22 -" + wide + b"\n").hexdigest())
    raw.write_bytes(data.replace(b"003", b"004"))
    with pytest.raises(ValueError):
        reader.read(19)
    with pytest.raises(ValueError, match="wrong original"):
        Tape(raw, digest)


@pytest.mark.parametrize("data", [b"0 0\n0 0\n", b"1 1\n0 0\n", b"5 5\n6 --7\n", b"0 1 2\n"])
def test_refuse_malformed_but_authentic_original(tmp_path, data):
    raw = tmp_path / "original"
    raw.write_bytes(data)
    with pytest.raises(ValueError):
        Tape(raw, sha256(data).digest())
