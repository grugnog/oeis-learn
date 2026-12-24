"""Exact cross-target probes on cold and reused visible index groups."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from oeis_learn import _native
from oeis_learn.matching import prepare_index


@pytest.mark.parametrize("size", [9, 17, 256, 257])
def test_signed_rotation_skips_source_and_retains_prompt_metrics(
    catalog, tmp_path, monkeypatch, size
):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    entries = [f"A{i:06}" for i in range(size)]
    # Visible terms agree. Every continuation differs, including the producer's.
    rows = [(i, i) for i in range(-41, -1, 2)]
    root = catalog({entry: rows + [(i, j) for i in range(20)] for j, entry in enumerate(entries)})
    reader = _native.CatalogReader(str(root))
    path, _ = prepare_index(str(root), tmp_path, reader.revision, lambda: False)
    terms = json.loads(reader.prompt(entries[0]))["terms"]
    assert len(terms) == 20
    checked = 0
    for cursor in (0, size - 1, 2**64 - 1, 0):
        start = cursor % size
        expected = (entries[start:] + entries[:start])[:16]
        *_, probe = json.loads(
            reader.indexed_visible(path, entries[0], "(program (return $index))", terms, cursor, 1)
        )
        assert probe["examined"] == len(expected)
        assert probe["truncated"] == size - len(expected)
        if entries[0] in expected:
            expected.remove(entries[0])
        assert probe["hits"] == [[terms, expected]]
        checked += len(expected)
    stats = json.loads(reader.profile_stats())
    assert stats["lookups"] == 4 and stats["lookup_ns"] > 0
    assert stats.get("group_hits", 0) == (3 if size <= 256 else 0)
    assert stats["group_reads"] == (1 if size <= 256 else 4)
    assert stats["source_reads"] - 1 + stats["prompt_hits"] == checked


def test_hot_group_rechecks_visible_pairs_missing_rows_and_revision(catalog, tmp_path):
    root = catalog(
        {
            "A000001": [(i, 1) for i in range(8)],
            "A000002": [(i, 1) for i in range(8)],
            "A000003": [(i, 2) for i in range(8)],
        }
    )
    reader = _native.CatalogReader(str(root))
    path, _ = prepare_index(str(root), tmp_path, reader.revision, lambda: False)
    terms = json.loads(reader.prompt("A000001"))["terms"]

    def probe(index=path):
        return json.loads(
            reader.indexed_visible(index, "A000001", "(program (return (int 1)))", terms, 0, 1)
        )[2]

    assert probe()["hits"] == probe()["hits"] == [[terms, ["A000002"]]]
    alternate = tmp_path / "other.sqlite"
    alternate.write_bytes(Path(path).read_bytes())
    with closing(sqlite3.connect(alternate, isolation_level=None)) as db:
        db.execute("UPDATE metadata SET revision='other'")
    with pytest.raises(ValueError, match="incompatible visible index"):
        probe(str(alternate))
    assert probe()["hits"] == [[terms, ["A000002"]]]
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        # Simulated collision with a real, unrelated recipient, then an unreadable one.
        db.execute("UPDATE members SET entry='A000003' WHERE entry='A000002'")
        assert probe()["hits"] == probe()["hits"] == []
        db.execute("UPDATE members SET entry='A999999' WHERE ordinal=1")
        for _ in range(2):
            result = probe()
            assert result["hits"] == [] and result["recipient_read_errors"] == 1
        db.execute("UPDATE metadata SET revision='changed'")
        with pytest.raises(ValueError, match="incompatible visible index"):
            probe()
