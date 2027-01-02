"""End-to-end visible matching against the uncached, per-entry oracle."""

import json

import pytest

from fixtures.drivers import FittedReplay, advance_check, drain_checks, drain_run, open_groups
from fixtures.receipts import learning_summary
from fixtures.evaluation import evaluate, shared_recipients
from oeis_learn import _native, attribution, matching, qualification, rewrite
from oeis_learn.tested import RecipientResults, TestedStore as ResultsStore

IDENTITY = "(program (return $index))"
COUNT = ("(program (local $b0 bigint) (local $c0 control) "
         "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
         "(return (get $b0)))")


def indexed(root, store, **options):
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        return _native.CatalogIndex(path, receipt["digest"], **options), snapshot


def fitted(index, snapshot, cursor, program=IDENTITY):
    batch = matching.FittedBatch(index, snapshot)
    batch.register(run="fixture", cursor=cursor, entry="A000001", origin=attribution.origin("model"),
                   model_version=1, solver="fast", policy="uniform", rng_ref="seed/8",
                   structure=program, assignment=[])
    group, = open_groups(batch)
    return group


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
    index, _ = indexed(root, tmp_path / "store")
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
    program = COUNT
    package = _native.frozen_package(program, [])
    index, _ = indexed(root, tmp_path / "store")
    work = index.start(program, [], package, ["A000002"])
    with pytest.raises(ValueError):
        work.advance(0)
    result = json.loads(work.advance(10))
    assert not result["complete"] and result["unresolved"] == 1
    assert result["excluded"] == 1 and not result["survivors"]
    assert result["origins"]["A000002"]["outcomes"] == ["value", "fuel_exhausted"]
    assert json.loads(work.advance(10))["new_calls"] == 0


def visible(root, store, origins=(), program=IDENTITY):
    index, manifest = indexed(root, store)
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
    replayed = json.loads(work.advance(1))
    assert replayed["answers"] == delta["answers"]
    assert replayed["calls"] == delta["calls"]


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
    program = COUNT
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
    root = catalog({
        "A000001": [(n, n if n != 3 else -1) for n in range(40)],
        "A000002": [(n, n) for n in range(40)],
        "A000003": [(n, n) for n in range(20)],
    })
    index, snapshot = indexed(root, tmp_path / "store")
    calls = []
    prepare = rewrite.select_bound

    def count(*args, **kwargs):
        calls.append(args[0])
        return prepare(*args, **kwargs)

    monkeypatch.setattr(rewrite, "select_bound", count)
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
    group, = open_groups(batch)
    assert calls == [structure]
    assert len(group.proposals) == len(requests)
    assert {p["origin"]["operation"] for p in group.proposals} == set(attribution.OPERATIONS) - {"unknown"}
    assert all(p["model_version"] == 6 for p in group.proposals)
    assert group.binding["structure"] == IDENTITY
    assert group.proposals[0]["rewrite"]["disposition"] == "unchecked"
    assert group.proposals[0]["rewrite"]["preconditions"]["assignment"] == []
    delta = group.advance(100)
    assert delta["survivors"] == ["A000002", "A000003"]
    assert delta["origins"]["A000001"]["match_mask"][3:5] == [False, True]
    assert delta["origins"]["A000002"]["exact"] == 20
    with pytest.raises(ValueError, match="sealed"):
        batch.register(**dict(requests[1], cursor=101))


def test_completed_sets_allow_empty_and_preserve_new_origins(catalog, tmp_path):
    root = catalog({"A000001": [(n, n) for n in range(40)],
                    "A000002": [(n, n) for n in range(100, 140)]})
    index, _ = indexed(root, tmp_path / "store", cache_entries=1)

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
    # Score the new origin using positions already proven by the visible search.
    assert warm["new_calls"] == 0 and len(warm["answers"]) == 20
    assert warm["survivors"] == full["survivors"]
    assert not json.loads(begin(IDENTITY, policy="changed").advance(100))["reused_set"]
    never = "(program (return (int 0)))"
    absent = json.loads(begin(never).advance(100))
    assert not absent["survivors"] and absent["complete"]
    cached = json.loads(begin(never).advance(1))
    assert cached["reused_set"] and not cached["survivors"] and cached["new_calls"] == 0
    # Rejection needed just one position for the second layout. A new
    # origin also needs each later position, including those after a miss.
    late = json.loads(begin(never, ["A000002"]).advance(30))
    assert late["reused_set"] and 0 < late["new_calls"] < 20
    assert len(late["answers"]) == 20 and late["origins"]["A000002"]["exact"] == 0
    after_eviction = json.loads(begin(IDENTITY).advance(100))
    assert not after_eviction["reused_set"] and after_eviction["survivors"] == full["survivors"]


def test_only_exact_current_siblings_can_skip_checks(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(n, n) for n in range(40)] for i in (1, 2, 3)})
    index, snapshot = indexed(root, tmp_path / "store")
    group = fitted(index, snapshot, 1)
    entries = group.advance(100)["survivors"]
    db = ResultsStore(tmp_path / "results", entries=0, fingerprint=lambda _: b"conflict")
    verifier = qualification.OriginalVerifier(root, snapshot, db)
    reader, revision = verifier.reader, snapshot["revision"]
    try:
        group.recipients = tuple(entries[:1])
        first = verifier.start(group)
        assert first.resolved.missing == entries[:1]
        raw = json.loads(group.work.check(str(root), revision, entries[:1]).advance(100))
        with pytest.raises(ValueError, match="coverage"):
            first.resolved.record(raw["checks"])
        assert not verifier.start(group).reused
        actual = first.advance(100)["checks"]
        group.recipients = tuple(entries)
        partial = verifier.start(group)
        assert partial.resolved.missing == entries[1:] and partial.reused == actual
        assert partial.advance(3)["checks"] == actual
        assert verifier.start(group).resolved.missing == entries[1:]
        assert sorted(partial.advance(100)["checks"]) == entries[1:]
        assert not verifier.start(group).resolved.missing
        lineage = group.proposals[0]["rewrite"]
        keys = dict(split=matching.SPLIT, rules=[lineage["version"], *lineage["rules"]],
                    policy=[group.policy, "ordinary/v1", 0], binding=group.work.identity,
                    validate=first.resolved.validate)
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

    # Two complementary masks. The negative result at a held-out position
    # on the other recipient must not affect any of these edit parents.
    root = catalog({
        "A000001": [(n, n % 2) for n in range(40)],
        "A000002": [(n, int(n > 20)) for n in range(40)],
    })
    index, snapshot = indexed(root, tmp_path / "store")
    batch = matching.FittedBatch(index, snapshot)
    for n in range(2):
        batch.register(run="local", cursor=n, entry="A000001", origin=attribution.origin("constant_refit"),
                       model_version=4, solver="z3", policy="fixed", rng_ref=f"proposal/{n}",
                       structure="(program (return (param.get p0)))", assignment=[str(n)])
    groups = list(open_groups(batch))
    assert len(groups) == 2 and groups[0].identity != groups[1].identity
    parents = {}
    for n, group in enumerate(groups):
        assert group.proposals[0]["rewrite"]["preconditions"]["assignment"] == [str(n)]
        report = group.advance(50)
        from oeis_learn import retained
        for entry, fit, score, tags, _, encoder in matching.visible_parents(index, group.proposals, report):
            retained.remember(parents, entry, fit, score, tags, encoder=encoder)
    assert parents["A000002"].perfect
    assert not parents["A000001"].perfect
    positions = position_parents(parents["A000001"])
    assert len(positions) == 20
    assert all(positions[i]["assignment"] == [str(i % 2)] for i in range(20))
    assert position_parents(parents["A000002"])[0]["origin"]["route"] == "cross_target"


def test_thousand_exact_recipients_share_one_guest_stream(catalog, tmp_path):
    pairs = tuple((i, i) for i in range(24))
    root = catalog({f"A{i:06}": pairs for i in range(1, 1001)})
    index, snapshot = indexed(root, tmp_path / "store")

    def evaluate_once(cursor):
        group = fitted(index, snapshot, cursor)
        delta = group.advance(12)
        assert delta["complete"] and len(delta["survivors"]) == 1000
        return group

    db = ResultsStore(tmp_path / "cache.sqlite", entries=0)
    try:
        verifier = qualification.OriginalVerifier(root, snapshot, db)
        group = evaluate_once(1)
        pending = verifier.start(group)
        first = pending.advance(23)
        assert not first["checks"] and len(first["pending"]) == 1000
        assert first["new_calls"] == 11
        assert all(cursor == 23 for cursor in first["pending"].values())
        last = pending.advance(1)
        assert len(last["checks"]) == 1000 and not last["pending"]
        assert last["calls"] == 24 and last["new_calls"] == 1 and not last["reused"]
        assert all(c["eligible"] and c["matched"] == 24 for c in last["checks"].values())
        del group, pending
        warm = verifier.start(evaluate_once(2)).advance(1)
        assert warm["checks"] == last["checks"] and len(warm["reused"]) == 1000
        assert warm["positions"] == 0 and warm["calls"] == 0
        assert not warm["pending"]
    finally:
        db.close()


def test_verifier_binds_snapshot_and_rejects_moving_inventory(catalog, tmp_path):
    import sqlite3
    from contextlib import closing

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    index, snapshot = indexed(root, tmp_path / "store")
    other = catalog({"A000001": [(i, i + 1) for i in range(24)]}, name="other")
    db = ResultsStore(tmp_path / "cache.sqlite")
    try:
        with pytest.raises(ValueError, match="snapshot"):
            qualification.OriginalVerifier(other, snapshot, db)
        group = fitted(index, snapshot, 3)
        verifier = qualification.OriginalVerifier(root, snapshot, db)
        with pytest.raises(ValueError, match="visible"):
            verifier.start(group)
        assert group.advance(100)["complete"]
        started = verifier.start(group)
        with closing(sqlite3.connect(root / "inventory.sqlite")) as writer, writer:
            writer.execute("UPDATE processed SET signature='changed'")
        with pytest.raises(ValueError, match="snapshot"):
            started.advance(100)
        assert db.db.execute("SELECT COUNT(*) FROM completed").fetchone() == (0,)
    finally:
        db.close()


def test_unresolved_origin_cannot_block_an_exact_sibling(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(100000000, 100000004)],
                    "A000002": [(i, i) for i in range(24)]})
    index, snapshot = indexed(root, tmp_path / "store")
    group = fitted(index, snapshot, 1, COUNT)
    delta = group.advance(100)
    assert delta["unresolved"] == 1 and delta["survivors"] == ["A000002"]
    assert delta["missing_origin_positions"] == ["100000000", "100000001"]
    db = ResultsStore(tmp_path / "cache.sqlite")
    try:
        pending = qualification.OriginalVerifier(root, snapshot, db).start(group)
        result = pending.advance(24)
        assert result["checks"]["A000002"]["eligible"]
        after = group.advance(10)
        assert not after["complete"] and after["new_calls"] == 0
        assert after["spans"] == delta["spans"]
    finally:
        db.close()


def test_retry_failed_batch_write_and_refuse_changed_warm_source(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(24)],
                    "A000002": [(i, i if i < 23 else 0) for i in range(24)]})
    index, snapshot = indexed(root, tmp_path / "store")
    group = fitted(index, snapshot, 1)
    assert group.advance(100)["complete"]
    db = ResultsStore(tmp_path / "cache.sqlite")
    try:
        verifier = qualification.OriginalVerifier(root, snapshot, db)
        pending = verifier.start(group)
        put = db.put

        def interrupted(*args):
            put(*args)
            raise OSError("disk full")

        with monkeypatch.context() as patch:
            patch.setattr(db, "put", interrupted)
            with pytest.raises(OSError, match="disk full"):
                pending.advance(24)
        assert not db.hot and db.db.execute("SELECT COUNT(*) FROM completed").fetchone() == (0,)
        result = pending.advance(24)
        assert result["calls"] == 24
        assert set(result["checks"]) == {"A000001", "A000002"}
        warm = verifier.start(group)
        path = next((root / "git-bfiles").iterdir())
        before = path.read_bytes()
        path.write_bytes(b"0 0\n")
        reply = warm.advance(24)
        blocked, = set(reply["checks"]) - set(reply["stamps"])
        assert reply["checks"][blocked]["first_unresolved"] == 0
        assert len(reply["reused"]) == 1 and blocked not in reply["reused"]
        path.write_bytes(before)
        assert len(verifier.start(group).advance(24)["stamps"]) == 2
    finally:
        db.close()


def test_concurrent_consumers_charge_a_shared_call_to_one_stage(catalog, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    root = catalog({"A000001": [(i, i) for i in range(40)],
                    "A000002": [(i, i) for i in range(10, 50)]})
    index, snapshot = indexed(root, tmp_path / "store")
    # Register both consumers on the same owner before either has advanced.
    groups = [fitted(index, snapshot, cursor) for cursor in (1, 2)]
    barrier = Barrier(2)

    def advance(item):
        barrier.wait()
        return item.advance(60)

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(advance, groups)
        assert a["survivors"] == b["survivors"] == ["A000001", "A000002"]
        assert a["origins"] == b["origins"] and a["answers"] == b["answers"]
        assert a["calls"] + b["calls"] == a["new_calls"] + b["new_calls"] == 30
        checks = [g.work.check(str(root), snapshot["revision"], g.recipients) for g in groups]
        left, right = map(json.loads, pool.map(advance, checks))
        assert left["checks"] == right["checks"]
        assert left["new_calls"] + right["new_calls"] == 20
        assert left["calls"] == right["calls"] == 50
    for group, prior in zip(groups, (a, b)):
        after = group.advance(1)
        assert after["calls"] == prior["calls"] and after["new_calls"] == 0


def test_unfinished_visible_slice_restores_across_owners(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    index, snapshot = indexed(root, tmp_path / "index")
    group = fitted(index, snapshot, 1)
    assert not group.advance(9)["complete"]
    saved = group.work.snapshot()
    del group
    group = fitted(index, snapshot, 1)
    group.work.restore(saved)
    delta = group.advance(11)
    assert delta["complete"] and delta["new_calls"] == 11
    assert json.loads(group.work.stats())["restored"] == 9
    with pytest.raises(ValueError):
        fitted(index, snapshot, 2, COUNT).work.restore(saved)


def replay_fits():
    for n, op in enumerate(attribution.OPERATIONS, 1):
        if op != "unknown":
            yield dict(run="replay", cursor=n, entry="A000001", solver="fast", model_version=12,
                       policy="standard", origin=attribution.origin(op), rng_ref=f"seed/8/{n}",
                       structure=IDENTITY, assignment=[])


def test_durable_evaluation_requeues_only_unacknowledged_slices(catalog, tmp_path):
    root = catalog({"A000001": [(i, i + (i == 2)) for i in range(40)],
                    "A000002": [(i, i) for i in range(24)],
                    "A000003": [(i, i) for i in range(46)],
                    "A000004": [(i, i + (i == 23)) for i in range(43)]})
    state = tmp_path / "out"
    rows = list(replay_fits())
    rows.append(dict(rows[0], cursor=100, assignment=None))
    with FittedReplay(root, state, slice_limit=7) as session:
        assert session.enqueue(rows) == 1
        assert session.enqueue(rows) == 0
        with pytest.raises(ValueError, match="conflict"):
            session.enqueue([dict(rows[0], model_version=99)])
        assert session.ledger.pending() == 1
        first = session.claim()
        reply = session.worker.advance(first)
        session.receive(first, reply)
        assert session.stats()["guest_calls"] == 7
        stale = session.claim()
        late = session.worker.advance(stale)
    with FittedReplay(root, state, slice_limit=7) as session:
        with pytest.raises(ValueError):
            session.receive(stale, late)
        while session.stats()["guest_calls"] < 25:
            advance_check(session)
        assert session.ledger.pending() == 1
        committed_calls = session.stats()["guest_calls"]
        session.save(dict(order=[8], policy="fixed"))
        drain_checks(session)
        assert session.ledger.pending() == 0
        one = session.publisher.verify()
        # The seven calls from the interrupted handoff are already in the
        # execution store. Only acknowledged frames contribute to the counters.
        assert session.stats()["guest_calls"] == 46 - stale.limit
        assert set(session.publisher.training().entry_ids) == {"A000002", "A000003"}
    with FittedReplay(root, state, slice_limit=7, restore=True) as session:
        assert session.saved == dict(order=[8], policy="fixed")
        assert session.ledger.pending() == 1
        drain_checks(session)
        assert session.stats()["guest_calls"] == committed_calls
        assert session.publisher.verify() == one
        assert session.enqueue(rows) == 0


def test_authenticated_slices_cannot_skip_or_publish_bad_frames(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    with FittedReplay(root, tmp_path / "out", slice_limit=64) as session:
        session.enqueue(replay_fits())
        job = session.claim()
        reply = session.worker.advance(job)
        before = session.publisher.roots()
        with pytest.raises(ValueError):
            session.receive(job, reply[:-1])
        assert session.publisher.roots() == before
        assert session.ledger.pending() == 1
        session.receive(job, reply)
        drain_checks(session)
        assert len(session.publisher.training().entry_ids) == 1


def test_short_match_is_published_while_a_late_contradiction_is_pending(catalog, tmp_path):
    from fixtures.admission import proposal

    root = catalog(shared_recipients(1, late_at=11_362))
    with FittedReplay(root, tmp_path / "run", slice_limit=256) as session:
        session.enqueue([proposal()])
        while not session.db.execute("SELECT 1 FROM recipient_verdicts").fetchone():
            assert advance_check(session)
        assert session.publisher.training().entry_ids == ["A000002"]
        assert session.ledger.pending()
        drain_checks(session)
        late, = session.db.execute(
            "SELECT result FROM recipient_verdicts WHERE entry='A000003'").fetchone()
        outcome = json.loads(late)
        assert outcome["matched"] == outcome["first_failure"]["ordinal"] == 11_361
        assert not outcome["eligible"]
        assert session.stats()["guest_calls"] == 11_362
        assert not session.ledger.pending()
        session.publisher.verify()


@pytest.mark.parametrize("workers", [1, 3])
def test_process_pool_publishes_every_earned_binding(catalog, tmp_path, workers):
    root = catalog(shared_recipients(1000))
    fits = list(replay_fits())
    fits.append(dict(fits[0], structure="(program (return (int 1)))", cursor=100))
    with FittedReplay(root, tmp_path / "run", slice_limit=7) as session:
        session.enqueue(fits)
        drain_checks(session, workers=workers)
        assert len(session.publisher.training().entry_ids) == 1000
        assert session.stats()["guest_calls"] == 24 + 12
        assert session.ledger.pending() == 0
        session.publisher.verify()


@pytest.mark.parametrize("guard", [False, True])
def test_current_run_real_fits_optimizer_order_and_pending_recovery(catalog, tmp_path, guard):
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i + (i == 1)) for i in range(40)],
                    "A000002": [(i, i) for i in range(25)], "A000003": [(i, i) for i in range(50)]})
    state = tmp_path / "train"
    opts = dict(fast_workers=1, solver_workers=1, check_workers=2, archive_transfer=True)
    with Run(root, state, "cpu", seed=123, guard_rewrites=guard, **opts) as run:
        prompt = json.loads(run.reader.page("", 1))[0]["prompt"]
        for op in attribution.OPERATIONS:
            if op != "unknown":
                source = "(program (return (add $index (int 0))))" if op == "model" else IDENTITY
                run.submit(prompt, source, tags=attribution.origin(op))
        drain_run(run)
        checks = run.progress()["rewrite_checks"]
        assert checks["training"]["comparisons"] == (3 if guard else 0)  # Origin and both recipients.
        assert checks["maintenance"]["comparisons"] == 0
        assert set(run.archive.entry_ids) == {"A000002", "A000003"}
        assert run.counts.get("A000001") == 19
        assert learning_summary(run.archive.publisher.db)["used"] == ["A000002","A000003"]
        assert run.writer.version == 1
        run.submit(prompt, "(program (return (int 1)))")
        rng, trained = run.rng.getstate(), run.learning_rng.getstate()
        run.maybe_save()
    with Run(root, state, "cpu", **opts) as run:
        assert run.writer.version == 1
        assert run.progress()["rewrite_checks"] == checks
        assert run.rng.getstate() == rng and run.learning_rng.getstate() == trained
        assert set(run.archive.entry_ids) == {"A000002", "A000003"}
        drain_run(run)
        assert not run.archive.ledger.pending()
        assert run.archive.generation >= 1
        run.batch()
        drain_run(run)
        assert run.writer.version >= 2


def test_corrupt_newest_work_generation_uses_exact_predecessor(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(70)]})
    path = tmp_path / "state"
    with FittedReplay(root, path, slice_limit=8) as replay:
        replay.enqueue(replay_fits())
        assert advance_check(replay)
        replay.save(dict(position=1))
        initial = replay.stats()["guest_calls"]
        drain_checks(replay)
        generation = replay.save(dict(position=2))
        (replay.points.root / generation["work"]).write_bytes(b"torn")
    with FittedReplay(root, path, restore=True, slice_limit=8) as replay:
        assert replay.saved["position"] == 1 and replay.rejected
        assert replay.stats()["guest_calls"] == initial
        drain_checks(replay)
        # The exact successful proof remains reusable outside the torn learner generation.
        # The indexed calls already made by the saved owner survive loss of the newest learner.
        assert replay.stats()["guest_calls"] == initial and replay.stats()["reused"] == 1
        assert replay.publisher.training().entry_ids == ["A000001"]


def test_evaluator_backpressure_and_staged_arguments(catalog, tmp_path, monkeypatch):
    from oeis_learn import native_workers
    from oeis_learn.evaluation import worker_slice
    from oeis_learn.obligations import WorkPressure

    root = catalog({"A000001": [(i, i) for i in range(80)]})
    fits = list(replay_fits())
    more = [dict(fits[0], cursor=100, structure="(program (return (int 1)))")]
    with FittedReplay(root, tmp_path / "state", max_pending=1, slice_limit=8) as replay:
        replay.enqueue(fits)
        with pytest.raises(WorkPressure):
            replay.enqueue(more)
        monkeypatch.setattr(native_workers, "MAX", len(replay.ledger.get(
            replay.db.execute("SELECT id FROM work_items").fetchone()[0]).results[0]) * 3)
        job = replay.job(replay.claim())
        assert job["packed"]
        attempt = job["lease"].attempt
        replay.complete(job, None, "worker_failure")
        assert not list(replay.spool.iterdir())
        job = replay.job(replay.claim())
        assert job["lease"].attempt >= attempt
        replay.complete(job, worker_slice(replay.worker, job), None)
        assert not list(replay.spool.iterdir())
        drain_checks(replay)
        # Retiring work does not free the delivery slot until consumption.
        with pytest.raises(WorkPressure):
            replay.enqueue(more)
        assert sum(len(rows) for rows, _ in replay.deliveries()) == len(fits)
        assert replay.enqueue(more) == 1
        drain_checks(replay)
        assert not replay.ledger.pending()


@pytest.mark.parametrize("rejected", [False, True])
def test_compare_each_recipient_before_publication(catalog, tmp_path, monkeypatch, rejected):
    program = "(program (return (add $index (int 0))))"
    root = catalog({f"A{i:06}": [(n, n) for n in range(31)] for i in (1, 2)})
    original = rewrite.advance_comparison

    def compare(*args, **kwargs):
        answer = original(*args, **kwargs)
        if answer["complete"] and rejected:
            answer["accepted"] = False
        return answer

    monkeypatch.setattr(rewrite, "advance_comparison", compare)
    state = tmp_path / "state"
    with FittedReplay(root, state, slice_limit=8, compare_rewrites=True) as replay:
        replay.enqueue([dict(next(replay_fits()), structure=program)])
        for _ in range(5):
            assert advance_check(replay)
        assert not replay.publisher.training().entry_ids
        replay.save(dict(version=1))
    with FittedReplay(root, state, restore=True, slice_limit=8, compare_rewrites=True) as replay:
        drain_checks(replay)
        assert replay.db.execute("SELECT count(*) FROM comparison_log").fetchone()[0] == 2
        assert replay.stats()["visible_comparison_positions"] == len(replay.index.prompt("A000001"))
        assert replay.rewrite_report()["training"]["visible_events"] == 0
        assert list(replay.publisher.training().examples["A000001"]) == [program if rejected else IDENTITY]
        assert replay.publisher.verify()


@pytest.mark.parametrize("detailed", [False, True])
def test_evaluation_progress_is_per_session_and_replay_safe(catalog, tmp_path, detailed):
    root = catalog({"A000001": [(i, i) for i in range(35)],
                    "A000002": [(i, i + (i == 34)) for i in range(35)]})
    fits = list(replay_fits())
    with FittedReplay(root, tmp_path / "state", slice_limit=16, detailed=detailed) as replay:
        replay.enqueue(fits)
        replay.enqueue(fits)
        assert replay.stats()["arrivals"] == len(fits)
        assert replay.stats()["groups"] == 1
        drain_checks(replay, workers=1)
        counts = replay.stats()
        assert counts["programs"] == counts["offered"] == 1
        assert counts["visible_recipients"] == counts["checked"] == 2
        assert counts["guest_calls"] == 35 and counts["pairs"] == 70
        assert counts["stop_source_end"] == counts["stop_mismatch"] == 1
        assert counts["pending_checks"] == counts["used"] == 0
        assert bool(replay.profile) == detailed
        if detailed:
            assert replay.profile["check.worker_ns"]["max"] > 0
            for hist in replay.profile.values():
                assert sum(hist["bins"].values()) == hist["count"]
            assert sum(v["total"] for k,v in replay.profile.items() if k.endswith(".guest_calls")) == 35
        replay.save({})
    with FittedReplay(root, tmp_path / "state", restore=True) as replay:
        assert replay.stats()["guest_calls"] == 35
        assert not replay.profile


def test_stalled_slice_replaces_owner_and_resumes_the_whole_stream(catalog, tmp_path, monkeypatch):
    import os
    import signal
    import time

    from oeis_learn import workers

    root = catalog({"A000001": [(i, i) for i in range(241)]})
    with FittedReplay(root, tmp_path / "work", slice_limit=7) as session:
        session.enqueue([next(replay_fits())])
        pool = workers.Workers(str(root), fast_workers=1, solver_workers=1, check_workers=1)
        try:
            original = next(s.process.pid for s in pool.slots if s.lane == "check")
            os.kill(original, signal.SIGSTOP)
            with monkeypatch.context() as patch:
                patch.setattr(workers, "TRANSPORT_SECONDS", 0.3)
                session.dispatch(pool, 1)
            deadline = time.monotonic() + 45
            failures = []
            while session.ledger.pending() or pool.depth():
                assert time.monotonic() < deadline, session.stats()
                for _, job, result, error in pool.poll(0.1):
                    if error:
                        failures.append(error["cause"])
                    session.complete(job, result, error)
                session.dispatch(pool, 1)
            assert failures == ["transport_timeout"]
            assert next(s.process.pid for s in pool.slots if s.lane == "check") != original
            assert session.stats()["guest_calls"] == 241
            assert session.publisher.training().entry_ids == ["A000001"]
        finally:
            pool.close()


def test_crash_before_first_save_quarantines_unsaved_work(catalog, tmp_path):
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(i, i) for i in range(30)]})
    state = tmp_path / "training"
    with CurrentArchive(root, state) as archive:
        archive.enqueue([next(replay_fits())])
        drain_checks(archive)
        assert archive.publisher.training().entry_ids == ["A000001"]
        with pytest.raises(BlockingIOError):
            CurrentArchive(root, state)
    with CurrentArchive(root, state) as recovered:
        assert not recovered.generation and not recovered.entry_ids
        assert not recovered.ledger.pending()
        assert recovered.stats()["arrivals"] == 0
        assert len(list(state.glob("uncommitted-*/current.sqlite"))) == 1


def test_regular_monitor_uses_incremental_aggregates(catalog, tmp_path):
    from oeis_learn.run import Run

    root = catalog({f"A{i:06}": [(n, n) for n in range(95 + 5*i)] for i in range(1, 4)})
    state = tmp_path / "metrics"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with Run(root, state, "cpu", seed=8, **options) as run:
        run.submit(json.loads(run.reader.prompt("A000001")), IDENTITY)
        drain_run(run)
        run.progress()
        archive = run.archive
        expected = qualification.current_progress(archive.db, archive.stats())
        statements = []
        archive.db.trace(True)
        now = run.progress()
        statements = archive.db.trace(False)
        for key in ("qualified_entries_by_band", "sequences_solved", "verified_structures", "verification"):
            assert now[key] == expected[key]
        assert now["verification"]["used"] == 3
        assert now["current_discovery"]["structures"] == 1
        queries = " ".join(" ".join(s.lower().split()) for s in statements)
        for query in ("from current_support", "from membership_events group by",
                      "from learning_use", "count(distinct structure)"):
            assert query not in queries
    with Run(root, state, "cpu", **options) as run:
        resumed = run.progress()
        for key in ("qualified_entries_by_band", "current_discovery", "sequences_solved", "verified_structures"):
            assert resumed[key] == now[key]
        assert resumed["verification"]["used"] == 3


def test_replay_current_generation_reruns_frozen_recipient_without_training_cache(catalog, tmp_path, capsys):
    from oeis_learn.cli import main
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.state import replay

    root = catalog({"A000001": [(n, n + (n == 1)) for n in range(41)],
                    "A000002": [(n, n) for n in range(261)],
                    "A000003": [(n, n + (n == 260)) for n in range(261)]})
    state = tmp_path / "training"
    with CurrentArchive(root, state) as archive:
        archive.enqueue([next(replay_fits())])
        drain_checks(archive)
        archive.publish(dict(model_version=0), {}, lambda: 0)
        archive.publish(dict(model_version=1), {}, lambda: 1)
    before = {p: p.stat().st_mtime_ns for p in state.rglob("*") if p.is_file()}
    assert main(["replay", "--state", str(state), "--catalog", str(root), "--entry", "A000002",
                 "--generation", "1"]) == 0
    row, = json.loads(capsys.readouterr().out)
    assert row["outcome"] == "pass" and row["generation"] == 1 and row["ordinals"] == [0, 261]
    assert row["recorded"]["eligible"] and row["executed"] == 261
    failed, = replay(root, state, "A000003")
    assert failed["outcome"] == "pass" and failed["generation"] == 2
    assert failed["recorded"]["stop_reason"] == "mismatch" and not failed["recorded"]["eligible"]
    assert {p: p.stat().st_mtime_ns for p in state.rglob("*") if p.is_file()} == before
    with pytest.raises(ValueError):
        replay(root, state, "A000002", generation=3)


def test_prefetched_check_batch_replays_once_across_save(catalog, tmp_path):
    from oeis_learn.run import Run

    root = catalog({f"A{i+1:06}": [(n, n+i) for n in range(40)] for i in range(10)})
    opts = dict(fast_workers=1, solver_workers=1, check_workers=1)
    state = tmp_path / "batch"
    with Run(root, state, "cpu", seed=8, **opts) as run:
        sample = next(replay_fits())
        proposals = [dict(sample, cursor=i+1, assignment=[str(i)], rng_ref=f"seed/8/{i+1}",
                          structure="(program (return (add $index (param.get p0))))") for i in range(10)]
        run.archive.enqueue(proposals)
        run.accept_results([])
        assert run.workers.depth("evaluation") == 8
        assert run.archive.ledger.stats()["ready"] == 2
        run.accept_results([])
        assert run.archive.ledger.stats()["leased"] == 8
        run.sample_deferral_depths()
        assert run.deferral_depths["last"]["evaluation"] == 10
        run.save()
    with Run(root, state, "cpu", **opts) as run:
        drain_run(run)
        counts = run.archive.stats()
        assert counts["pending"] == 0
        assert counts["checked"] == counts["programs"] == counts["arrivals"] == 10
        assert len(run.archive.entry_ids) == 10


def test_incarnation_fences_identical_saved_ticks_and_completed_timing(catalog, tmp_path):
    from oeis_learn.evaluation import worker_slice
    from fixtures.drivers import FittedReplay

    root = catalog({"A000001": [(i, i) for i in range(30)]})
    state = tmp_path / "state"
    with FittedReplay(root, state, detailed=True) as s:
        s.enqueue([next(replay_fits())])
        s.save({})
        stale = s.job(s.claim())
        stale_result = worker_slice(s.worker, stale)
    with FittedReplay(root, state, detailed=True, restore=True) as s:
        current = s.job(s.claim())
        assert current["lease"] == stale["lease"]
        assert current["incarnation"] != stale["incarnation"]
        before = s.publisher.verify()
        with pytest.raises(ValueError, match="incarnation"):
            s.complete_batch([(stale, stale_result)])
        assert s.publisher.verify() == before
        assert s.ledger.get(current["lease"].work_id) == current["lease"]
        s.complete_batch([(current, worker_slice(s.worker, current))])
        stage = current["lease"].queue
        for key in ("owner_cpu_ns", "completion_to_commit_ns", "release_ns"):
            assert s.profile[stage + "." + key]["count"] == 1
        drain_checks(s)
        assert s.stats()["new_verdicts"] == s.stats()["new_eligible"] == 1
        assert s.stats()["service_" + stage] >= 1


@pytest.mark.serial
def test_real_workers_drain_a_finite_backlog_through_repeated_saturation(catalog, tmp_path):
    from contextlib import closing

    from fixtures.admission import proposal
    from oeis_learn.obligations import WorkPressure
    from oeis_learn.workers import Workers

    # Supply new work faster than two checkers can accept it. Preserve a
    # mixture of short results and long continuations in every intake round.
    shifts = range(1, 49)
    root = catalog({f"A{i:06}": [(n, n + i) for n in range(257 if i % 6 == 1 else 24)]
                    for i in shifts})
    arrivals = [proposal(i, "(program (return (add $index (param.get p0))))", [str(i)])
                for i in shifts]
    with (FittedReplay(root, tmp_path / "state", slice_limit=32, max_pending=8) as owner,
          closing(Workers(str(root), fast_workers=1, solver_workers=1, check_workers=2)) as pool):
        at, refused = 0, set()
        while at < len(arrivals) or owner.ledger.pending():
            while at < len(arrivals):
                try:
                    accepted = owner.enqueue([arrivals[at]])
                except WorkPressure:
                    # A later check can finish before the oldest visible
                    # delivery. Either queue can still hold all eight slots.
                    pressure = owner.stats()
                    assert 8 in (pressure["pending"], pressure["pending_visible"])
                    assert pressure["work_added"] == at
                    refused.add(at)
                    break
                assert accepted == 1
                at += 1
            owner.dispatch_training(pool, 2)
            assert pool.pending()
            replies = pool.poll(.1)
            if not replies:
                continue
            assert all(stage == "evaluation" and not error for stage, _, _, error in replies)
            owner.complete_batch([(job, value) for _, job, value, _ in replies])
            list(owner.deliveries())
            stats = owner.stats()
            assert stats["pending"] == stats["work_added"] - stats["work_removed"]
            assert stats["work_added"] == at
            assert stats["pending"] <= 8 and not stats["parked"]
        assert len(refused) > 1
        assert stats["work_removed"] == len(arrivals)
        assert stats["bytes"] == stats["pending_checks"] == stats["pending_visible"] == 0
        assert owner.publisher.training().entry_ids == [f"A{i:06}" for i in shifts]
        owner.publisher.verify()
