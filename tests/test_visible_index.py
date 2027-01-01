"""Exhaustive matching across repeated, irregular and overlapping visible layouts."""

import json

import pytest

from fixtures.admission import indexed
from oeis_learn import _native


@pytest.mark.parametrize("size", [9, 17, 256, 257])
def test_repeated_signed_layout_keeps_every_recipient_and_origin(catalog, tmp_path, size):
    entries = [f"A{i:06}" for i in range(1, size + 1)]
    rows = [(i, i) for i in range(-41, -1, 2)]
    root = catalog({entry: rows + [(i, j) for i in range(20)] for j, entry in enumerate(entries)})
    index, _ = indexed(root, tmp_path / "store")
    source = "(program (return $index))"
    executable = _native.frozen_package(source, [])
    for origin, calls in ((entries[0], 20), (entries[-1], 0)):
        work = index.start(source, [], executable, [origin])
        result = json.loads(work.advance(40))
        assert result["complete"] and result["survivors"] == entries
        assert result["origins"][origin]["exact"] == 20
        assert result["calls"] == calls
        assert result["excluded"] == result["unresolved"] == 0


def test_catalog_ranges_keep_rare_layouts_and_all_terminals(catalog, tmp_path):
    from oeis_learn.matching import build_ranges, open_ranges, project_catalog

    huge = str(-(1 << 512))
    rows = {
        "A000001": [(0, 0), (1, 2), (2, 2), (3, 3)],
        "A000002": [(0, 0), (1, 5)],
        "A000003": [(0, 0), (1, 6)],
        "A000004": [(int(huge), int(huge)), (-2, -2), (2, 0), (4, 0)],
        "A000005": [(27, 27), (35, 128)],
        "A000006": [(0, 12)],
    }
    root = tmp_path / "store"
    manifest = project_catalog(catalog(rows), root)
    first = build_ranges(root, manifest)
    assert first == build_ranges(root, manifest)
    with open_ranges(root, first) as path:
        a = _native.CatalogIndex(path, first["digest"])
        b = _native.CatalogIndex(path, first["digest"])
        identity = "(program (return $index))"
        constant = "(program (return (param.get p0)))"
        for index in (a, b):
            def run(source, slots):
                work = index.start(source, slots, _native.frozen_package(source, slots), [])
                return json.loads(work.advance(20))

            result = run(identity, [])
            assert result["survivors"] == ["A000002", "A000003", "A000004", "A000005"]
            assert result["calls"] == 5
            assert index.prompt("A000004") == [(huge, huge), ("-2", "-2")]
            assert index.prompt("A000006") is None
            for entry in rows:
                terms = index.prompt(entry)
                assert index.prompt_length(entry) == (None if terms is None else len(terms))
            with pytest.raises(ValueError):
                index.prompt_length("invalid")
            changed = run(constant, ["27"])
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
