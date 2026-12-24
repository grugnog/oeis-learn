"""Private input checks must also run on tiny public fixtures."""
import json
import zipfile

import pytest

from inputs import Export, check
from panels import partition


def test_export_rejects_mixed_files(tmp_path):
    other = tmp_path / "00-manifest-001.zip"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("data", json.dumps({"generation": 29}))
    with pytest.raises(ValueError, match="receipt mismatch"):
        Export(tmp_path)
    with pytest.raises(ValueError, match="receipt mismatch"):
        check(other, "0" * 64)


def test_split_follows_original_replacement_and_family():
    def row(e, structure, *, initial=None, proposed=None, train=False):
        return dict(entry=e, structure=structure, rewrite=dict(
            original={"structure": initial} if initial else None,
            proposed={"structure": proposed} if proposed else None),
            partition="explore" if train else "holdout", sampled=["uniform"])

    class Example:
        def programs(self):
            return iter([
                row("A000001", "S", train=True),
                row("A000002", "T", proposed="S"),
                row("A000003", "U", initial="T"),
                row("A000004", "V"),
                row("A317440", "W"),
            ])

        def memberships(self):
            return iter([(2, "A000001", "old"), (19, "A000002", "new"), (29, "A317440", "demo")])

    panel = partition(Example())
    assert panel["panels"] == dict(representative=[0], mixed=[1, 2, 4], reserved=[3], exploration=[])
    assert panel["cuts"] == {1: ["A000001", "A000002"], 18: ["A000002"]}
