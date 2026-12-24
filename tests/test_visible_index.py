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


def test_catalog_ranges_keep_rare_layouts_and_all_terminals(catalog, tmp_path):
    from oeis_learn.matching import build_ranges, open_ranges, project_catalog

    huge = str(-(1 << 512))
    rows = {
        "A000001": [(0, 0), (1, 1), (2, 2), (3, 3)],
        "A000002": [(0, 0), (1, 5)],
        "A000003": [(0, 0), (1, 6)],
        "A000004": [(-8, int(huge)), (-2, 9), (2, 0), (4, 0)],
        "A000005": [(27, 12), (35, 128)],
        "A000006": [(0, 12)],
    }
    root = tmp_path / "store"
    manifest = project_catalog(catalog(rows), root)
    first = build_ranges(root, manifest)
    assert first == build_ranges(root, manifest)
    with open_ranges(root, first) as path:
        a = _native.CatalogIndex(path, first["digest"])
        b = _native.CatalogIndex(path, first["digest"])
        outputs = {"0": "0", "1": "2", "-8": huge, "-2": "9", "27": "12"}
        for index in (a, b):
            result = json.loads(index.probe(["1", "0"], outputs))
            assert result["survivors"] == ["A000002", "A000003", "A000004", "A000005"]
            assert result["calls"] == 3
            assert index.prompt("A000004") == [("-8", huge), ("-2", "9")]
            assert index.prompt("A000006") is None
            changed = json.loads(index.probe([], {**outputs, "0": None, "-8": str(int(huge) + 1)}))
            assert changed["survivors"] == ["A000005"]
            assert changed["excluded"] == 4
        with pytest.raises(ValueError, match="digest"):
            _native.CatalogIndex(path, "f" * 64)
    assert manifest["coverage"]["unavailable"].keys() == {"A000006"}
    assert a.prompt("A000002") == [("0", "0")]  # mapping outlives publisher handle
    with pytest.raises(ValueError, match="seal"):
        _native.CatalogIndex(str(root / first["digest"]), first["digest"])


@pytest.mark.parametrize("rows", [
    [["A000001", [], []]], [["A000001", ["0", "0"], ["1", "1"]]],
    [["A000001", ["3", "-1"], ["1", "1"]]],
    [["A000001", ["-0"], ["1"]]], [["A000001", ["0"], ["1", "2"]]],
    [["A000001", ["0"], ["1"]], ["A000001", ["0"], ["2"]]],
])
def test_ranges_reject_ambiguous_inputs(tmp_path, rows):
    raw = tmp_path / "prompts"
    raw.write_text("".join(json.dumps(row) + "\n" for row in rows))
    with pytest.raises(ValueError):
        _native.build_ranges(str(raw), str(tmp_path / "index"))


def test_signed_layout_partitions_match_a_direct_scan(catalog, tmp_path):
    """Exercise gaps and overlapping but unequal layouts at each suspension."""
    import random
    from oeis_learn import matching

    rng = random.Random(53)
    rows = {}
    for n in range(1, 101):
        indices = sorted(rng.sample(range(-45, 71), rng.randint(2, 40)))
        rows[f"A{n:06}"] = [(i, i if rng.randrange(5) else i + 1) for i in indices]
    root = tmp_path / "store"
    manifest = matching.project_catalog(catalog(rows), root)
    receipt = matching.build_ranges(root, manifest)
    with matching.open_ranges(root, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    program = "(program (return $index))"
    work = index.start(program, [], _native.frozen_package(program, []), ["A000008"])
    prompts = {k: v[:len(v) // 2] for k, v in rows.items()}
    for _ in range(200):
        step = json.loads(work.advance(1))
        known = {int(a["index"]) for a in step["answers"]}
        pending = index.residual(step["spans"])
        assert len(pending) == step["unresolved"] == len(set(pending))
        excluded = {k for k, v in prompts.items() if any(i in known and i != y for i, y in v)}
        exact = {k for k, v in prompts.items() if all(i in known and i == y for i, y in v)}
        # Each previously seen value can settle prompts visited earlier in
        # the same slice on the next visit. A pending row cannot be lost.
        assert set(step["survivors"]) <= exact
        assert set(rows) - set(pending) - set(step["survivors"]) <= excluded
        assert not set(step["survivors"]) & set(pending)
        assert len(step["survivors"]) + len(pending) + step["excluded"] == len(rows)
        if step["complete"]:
            assert set(step["survivors"]) == exact
            assert not pending and step["excluded"] == len(excluded)
            break
    else:
        pytest.fail("finite visible work did not drain")
    with pytest.raises(ValueError):
        index.residual([(0, 0, 1), (0, 0, 1)])
    with pytest.raises(ValueError):
        index.residual([(0, 1, 999999)])


def test_malformed_sealed_index_and_stale_projection(catalog, tmp_path):
    import hashlib
    from oeis_learn import matching

    store = tmp_path / "store"
    root = catalog({"A000001": [(0, 0), (1, 1)]})
    receipt = matching.build_ranges(store, matching.project_catalog(root, store))
    raw = (store / receipt["digest"]).read_bytes()
    for changed in (raw[:13], raw[:-1], raw + b"0"):
        digest = hashlib.sha256(changed).hexdigest()
        (store / digest).write_bytes(changed)
        with pytest.raises(ValueError):
            with matching.open_ranges(store, dict(receipt, digest=digest)):
                pytest.fail("invalid range structure accepted")
    with pytest.raises(ValueError, match="projection"):
        with matching.open_ranges(store, dict(receipt, projection="0" * 64)):
            pytest.fail("substitution accepted")
