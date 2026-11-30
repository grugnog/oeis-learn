"""Standalone check against the distribution that owns the imported native binary."""

import json
from importlib.metadata import distribution
from pathlib import Path

from oeis_learn import _native


def test_installed_guest():
    binary = Path(_native.__file__).resolve()
    dist = distribution("oeis-learn")
    if __name__ == "__main__":
        assert binary in {Path(dist.locate_file(f)).resolve() for f in dist.files}
        import sys

        assert binary.is_relative_to(Path(sys.prefix).resolve())
    assert _native.guest_bytes()[:4] == b"\x00asm"
    result = json.loads(
        _native.execute("(program (return (add $index (int 1))))", [str(2**100)])
    )
    assert result == [
        {"index": str(2**100), "outcome": "value", "value": str(2**100 + 1)}
    ]


if __name__ == "__main__":
    test_installed_guest()
