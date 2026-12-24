"""End-to-end visible matching against the uncached, per-entry oracle."""

import json

import pytest

from fixtures.evaluation import evaluate
from oeis_learn import _native, matching

IDENTITY = "(program (return $index))"


def test_origin_miss_and_independent_recipients(catalog, tmp_path):
    root = catalog({
        "A000001": [(i, 0 if i == 1 else i) for i in range(40)],
        "A000002": [(i, i) for i in range(20)],
        "A000003": [(i, i) for i in range(-4, 42, 2)],
        "A000004": [(i, i if i != 25 else 0) for i in range(35)],
        "A000005": [(i, i) for i in range(1000, 1042)],
        "A000006": [(i, i + 1) for i in range(40)],
        "A000007": [(7, 7)],
    })
    origins = ["A000001", "A000001", "A000005"]
    old = _native.frozen_package(IDENTITY, [])
    expected = evaluate(root, old, origins)
    projection = matching.project_catalog(root, tmp_path / "store")
    packed = matching.build_ranges(tmp_path / "store", projection)
    with matching.open_ranges(tmp_path / "store", packed) as path:
        index = _native.CatalogIndex(path, packed["digest"])
    work = index.start(IDENTITY, [], old, origins)
    for _ in range(100):
        result = json.loads(work.advance(3))
        assert result["new_calls"] <= 3
        assert len(result["survivors"]) + result["unresolved"] + result["excluded"] == 6
        if result["complete"]:
            break
    assert result["complete"]
    assert result["survivors"] == expected["survivors"]
    for entry, score in expected["origins"].items():
        assert result["origins"][entry] == score
    assert result["origins"]["A000001"]["match_mask"][1:3] == [False, True]
    assert len({r["index"] for r in result["answers"]}) == result["calls"]
    assert json.loads(work.advance(1))["new_calls"] == 0


def test_unknown_is_neither_a_negative_nor_a_success(catalog, tmp_path):
    # A single shared exhausted value leaves one entry pending. The other
    # still has an independent, cheap contradiction.
    root = catalog({
        "A000001": [(i, i) for i in range(100000000, 100000006)],
        "A000002": [(0, 1), (100000000, 0), (100000001, 0), (100000002, 0)],
    })
    program = ("(program (local $b0 bigint) (local $c0 control) "
               "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
               "(return (get $b0)))")
    package = _native.frozen_package(program, [])
    snapshot = matching.project_catalog(root, tmp_path / "store")
    packed = matching.build_ranges(tmp_path / "store", snapshot)
    with matching.open_ranges(tmp_path / "store", packed) as path:
        index = _native.CatalogIndex(path, packed["digest"])
    work = index.start(program, [], package, ["A000002"])
    with pytest.raises(ValueError):
        work.advance(0)
    result = json.loads(work.advance(10))
    assert not result["complete"] and result["unresolved"] == 1
    assert result["excluded"] == 1 and not result["survivors"]
    assert result["origins"]["A000002"]["outcomes"] == ["value", "fuel_exhausted"]
    assert json.loads(work.advance(10))["new_calls"] == 0


def visible(root, store, origins=(), program=IDENTITY):
    manifest = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, manifest)
    with matching.open_ranges(store, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    package = _native.frozen_package(program, [])
    work = index.start(program, [], package, list(origins))
    return work, json.loads(work.advance(100)), manifest["revision"]


def test_joint_checks_independent_stops_and_complete_original(catalog, tmp_path):
    from fixtures.catalog import CatalogEntry

    root = catalog({
        "A000001": [(i, i if i != 2 else -2) for i in range(40)],
        "A000002": [(i, i) for i in range(20)],
        "A000003": [(i, i) for i in range(19)],
        "A000004": [(i, 0 if i == 28 else i) for i in range(36)],
        "A000005": CatalogEntry([(i, i) for i in range(-8, 33, 2)], offset=0),
        "A000006": CatalogEntry([(i, i) for i in range(40)], source="main"),
        "A000007": CatalogEntry([(i, i) for i in range(40)], source="missing"),
        "A000008": CatalogEntry([(-5, 0), *[(i, i) for i in range(40)]], offset=0),
    })
    work, delta, revision = visible(root, tmp_path / "store", ["A000001"])
    expected = evaluate(root, _native.frozen_package(IDENTITY, []), ["A000001"])
    assert delta["survivors"] == expected["survivors"]
    with pytest.raises(ValueError, match="survivor"):
        work.check(str(root), revision, ["A000001"])
    with pytest.raises(ValueError, match="revision"):
        work.check(str(root), "other", delta["survivors"])
    checks = work.check(str(root), revision, delta["survivors"])
    received = {}
    with pytest.raises(ValueError):
        checks.advance(0)
    for _ in range(100):
        result = json.loads(checks.advance(2))
        assert result["positions"] <= 2
        assert not received.keys() & result["checks"].keys()
        received.update(result["checks"])
        assert set(received).isdisjoint(result["pending"])
        assert set(received) | set(result["pending"]) == set(delta["survivors"])
        if not result["pending"]:
            break
    assert received == expected["checks"]
    assert received["A000005"]["held_out"] == 13
    assert received["A000008"]["first_failure"]["ordinal"] == 0
    assert received["A000007"]["first_unresolved"] == 0
    assert not received["A000003"]["eligible"]
    # The only extra position in A000008 is its pre-offset failure. All
    # shared calls, including the entire origin demand, count just once.
    assert result["calls"] == len(set(range(40)) | {-8, -6, -5, -4, -2})
    assert json.loads(checks.advance(1))["checks"] == {}
    # No verifier-only result can join the visible publication.
    assert json.loads(work.advance(1))["answers"] == delta["answers"]


def test_joint_checks_partial_warm_and_missing_original(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(n, n) for n in range(40)] for i in range(1, 5)})
    work, delta, revision = visible(root, tmp_path / "store")
    recipients = delta["survivors"]
    first = work.check(str(root), revision, recipients[:1])
    a = json.loads(first.advance(100))
    assert a["calls"] == 40
    rest = work.check(str(root), revision, recipients[1:])
    b = json.loads(rest.advance(100))
    assert b["calls"] == a["calls"]
    assert set(b["checks"]) == set(recipients[1:])
    assert all(v["eligible"] for v in b["checks"].values())
    next((root / "git-bfiles").iterdir()).write_bytes(b"0 0\n")
    stale = work.check(str(root), revision, recipients)
    c = json.loads(stale.advance(1))
    assert c["calls"] == a["calls"] and not c["pending"]
    assert all(v["stop_reason"] == "source_conflict" and not v["eligible"]
               for v in c["checks"].values())


def test_original_file_extends_past_the_old_reporting_window(catalog, tmp_path):
    end = 11364
    root = catalog({
        "A000001": ((i, i) for i in range(end)),
        "A000002": ((i, -1 if i == 11362 else i) for i in range(end)),
    })
    work, delta, revision = visible(root, tmp_path / "store")
    checks = work.check(str(root), revision, delta["survivors"])
    first = json.loads(checks.advance(10001))
    assert not first["checks"] and first["pending"] == {"A000001": 10001, "A000002": 10001}
    complete = json.loads(checks.advance(end))
    assert complete["calls"] == end
    good, late = (complete["checks"][aid] for aid in ("A000001", "A000002"))
    assert good["source_end"] and good["eligible"] and good["held_out"] == end - 20
    assert late["matched"] == 11362 and late["first_failure"]["index"] == "11362"
    assert not late["eligible"] and not complete["pending"]


def test_nonreturns_remain_per_recipient(catalog, tmp_path):
    from fixtures.catalog import CatalogEntry

    pairs = [(i, i) for i in range(22)]
    root = catalog({
        "A000001": CatalogEntry([(-1, -1), *pairs], offset=0),
        "A000002": pairs,
        "A000003": [*pairs, (100000000, 100000000)],
    })
    program = ("(program (local $b0 bigint) (local $c0 control) "
               "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
               "(return (get $b0)))")
    work, delta, revision = visible(root, tmp_path / "store", program=program)
    result = json.loads(work.check(str(root), revision, delta["survivors"]).advance(100))
    expected = evaluate(root, _native.frozen_package(program, []))
    assert result["checks"] == expected["checks"]
    invalid, eligible, pending = result["checks"].values()
    assert invalid["first_failure"]["error"] == "invalid_operation"
    assert eligible["eligible"]
    assert pending["first_unresolved"] == 22 and pending["stop_reason"] == "fuel_exhausted"
    assert not pending["eligible"] and pending["first_failure"] is None
