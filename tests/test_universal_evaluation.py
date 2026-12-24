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


def test_successful_routes_share_selection_not_attribution(catalog, tmp_path, monkeypatch):
    from oeis_learn import attribution, rewrite

    root = catalog({
        "A000001": [(n, n if n != 3 else -1) for n in range(40)],
        "A000002": [(n, n) for n in range(40)],
        "A000003": [(n, n) for n in range(20)],
    })
    store = tmp_path / "store"
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    calls = []
    prepare = rewrite.select_bound

    def count(*args, **kwargs):
        calls.append(args[1])
        return prepare(*args, **kwargs)

    monkeypatch.setattr(rewrite, "select_bound", count)
    with matching.open_ranges(store, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    batch = matching.FittedBatch(index, snapshot)
    structure = "(program (return (add $index (int 0))))"
    requests = []
    for n, op in enumerate(attribution.OPERATIONS):
        if op == "unknown":
            continue
        requests.append(dict(run="local", cursor=n, entry="A000002" if n % 2 else "A000001",
                             origin=attribution.origin(op), model_version=6, solver="fast",
                             policy="fixed", rng_ref=f"page/0/{n}", structure=structure, assignment=[]))
    for request in requests:
        batch.register(**request)
    batch.register(**requests[0])  # retry
    batch.register(**dict(requests[0], cursor=100, assignment=None))
    with pytest.raises(ValueError, match="proposal"):
        batch.register(**dict(requests[1], model_version=7))
    assert len(batch.failed) == 1
    group, = batch.start()
    assert calls == [structure]
    assert len(group.proposals) == len(requests)
    assert {p["origin"]["operation"] for p in group.proposals} == set(attribution.OPERATIONS) - {"unknown"}
    assert all(p["model_version"] == 6 for p in group.proposals)
    assert group.binding["structure"] == IDENTITY
    assert group.proposals[0]["rewrite"]["disposition"] == "unchecked"
    assert group.proposals[0]["rewrite"]["preconditions"]["assignment"] == []
    delta = json.loads(group.work.advance(100))
    assert delta["survivors"] == ["A000002", "A000003"]
    assert delta["origins"]["A000001"]["match_mask"][3:5] == [False, True]
    assert delta["origins"]["A000002"]["exact"] == 20
    with pytest.raises(ValueError, match="sealed"):
        batch.register(**dict(requests[1], cursor=101))


def test_completed_sets_allow_empty_and_preserve_new_origins(catalog, tmp_path):
    root = catalog({"A000001": [(n, n) for n in range(40)],
                    "A000002": [(n, n) for n in range(100, 140)]})
    store = tmp_path / "store"
    receipt = matching.build_ranges(store, matching.project_catalog(root, store))
    with matching.open_ranges(store, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"], cache_entries=1)

    def begin(program, origins=(), policy="ordinary"):
        return index.start(program, [], _native.frozen_package(program, []), list(origins), policy=policy)

    cold = begin(IDENTITY)
    partial = json.loads(cold.advance(2))
    assert partial["unresolved"] and not partial["reused_set"]
    repeat = begin(IDENTITY)
    assert not json.loads(repeat.advance(1))["reused_set"]
    full = json.loads(cold.advance(100))
    assert full["complete"] and len(full["survivors"]) == 2
    del cold, repeat
    warm = json.loads(begin(IDENTITY, ["A000002"]).advance(100))
    assert warm["reused_set"] and warm["origins"]["A000002"]["exact"] == 20
    assert warm["new_calls"] == 20  # new origin must be scored even on a hit
    assert warm["survivors"] == full["survivors"]
    assert not json.loads(begin(IDENTITY, policy="changed").advance(100))["reused_set"]
    never = "(program (return (int 0)))"
    absent = json.loads(begin(never).advance(100))
    assert not absent["survivors"] and absent["complete"]
    cached = json.loads(begin(never).advance(1))
    assert cached["reused_set"] and not cached["survivors"] and cached["new_calls"] == 0
    after_eviction = json.loads(begin(IDENTITY).advance(100))
    assert not after_eviction["reused_set"] and after_eviction["survivors"] == full["survivors"]


def test_only_exact_current_siblings_can_skip_checks(catalog, tmp_path):
    from oeis_learn.tested import TestedStore, RecipientResults

    root = catalog({f"A{i:06}": [(n, n) for n in range(40)] for i in (1, 2, 3)})
    work, delta, revision = visible(root, tmp_path / "store")
    db = TestedStore(tmp_path / "results", entries=0, fingerprint=lambda _: b"conflict")
    reader = _native.CatalogReader(str(root))
    entries = delta["survivors"]
    keys = dict(split=matching.SPLIT, rules=["rule"], policy="ordinary", binding=work.identity)
    try:
        first = RecipientResults(db, reader, revision, entries[:1], **keys)
        assert first.missing == entries[:1]
        actual = json.loads(work.check(str(root), revision, first.missing).advance(100))["checks"]
        first.record(actual)
        partial = RecipientResults(db, reader, revision, entries, **keys)
        assert partial.missing == entries[1:] and partial.reused == actual
        pending = work.check(str(root), revision, partial.missing)
        assert not json.loads(pending.advance(3))["checks"]
        assert RecipientResults(db, reader, revision, entries, **keys).missing == entries[1:]
        partial.record(json.loads(pending.advance(100))["checks"])
        assert not RecipientResults(db, reader, revision, entries, **keys).missing
        for k, v in (("split", "different"), ("rules", []), ("policy", "revoked"), ("binding", b"other")):
            changed = RecipientResults(db, reader, revision, entries, **{**keys, k: v})
            assert changed.missing == entries
        next((root / "git-bfiles").iterdir()).write_bytes(b"0 0\n")
        assert RecipientResults(db, reader, revision, entries, **keys).missing == entries
    finally:
        db.close()


def test_rebinding_and_visible_parent_coverage(catalog, tmp_path):
    from fixtures.parents import position_parents
    from oeis_learn import attribution

    # Two complementary masks. The negative result at a held-out position
    # on the other recipient must not affect any of these edit parents.
    root = catalog({
        "A000001": [(n, n % 2) for n in range(40)],
        "A000002": [(n, int(n > 20)) for n in range(40)],
    })
    store = tmp_path / "store"
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    batch = matching.FittedBatch(index, snapshot)
    for n in range(2):
        batch.register(run="local", cursor=n, entry="A000001", origin=attribution.origin("constant_refit"),
                       model_version=4, solver="z3", policy="fixed", rng_ref=f"proposal/{n}",
                       structure="(program (return (param.get p0)))", assignment=[str(n)])
    groups = list(batch.start())
    assert len(groups) == 2 and groups[0].identity != groups[1].identity
    parents = {}
    for n, group in enumerate(groups):
        assert group.proposals[0]["rewrite"]["preconditions"]["assignment"] == [str(n)]
        report = json.loads(group.work.advance(50))
        group.retain(parents, report)
    assert parents["A000002"].perfect
    assert not parents["A000001"].perfect
    positions = position_parents(parents["A000001"])
    assert len(positions) == 20
    assert all(positions[i]["assignment"] == [str(i % 2)] for i in range(20))
    assert position_parents(parents["A000002"])[0]["origin"]["route"] == "cross_target"
