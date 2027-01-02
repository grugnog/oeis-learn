"""Check lease transitions against independently counted recipients and SQLite commits."""

import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from oeis_learn import _native
from oeis_learn.compact import publication_transaction
from oeis_learn.obligations import StaleLease, WorkLedger, WorkPressure


@pytest.fixture
def db():
    with closing(_native.Store(":memory:")) as connection:
        yield connection


VERSIONS = b"binding\0guest\xffsnapshot\0policy"
RESULT = b"\xff\0values" * 1024


def recipients(lease):
    return {i for start, end in lease.spans for i in range(start, end)}


def test_coalescing_and_shared_execution_preserve_union_and_pins(db):
    ledger = WorkLedger(db)
    assert ledger.submit("a", VERSIONS, [(8, 10), (1, 4), (4, 6)], results=[RESULT])
    assert ledger.submit("a", VERSIONS, [(2, 7), (9, 12)], results=[RESULT])
    assert not ledger.submit("a", VERSIONS, [(2, 3)], results=[RESULT])
    assert ledger.pending() == 1
    assert ledger.get("a").spans == ((1, 7), (8, 12))
    with pytest.raises(ValueError, match="incompatible"):
        ledger.submit("a", VERSIONS + b"!", [(1, 7)])
    before = ledger.stats()["bytes"]
    assert recipients(ledger.get("a")) == set(range(1, 12)) - {7}
    for bad in ([(0, 0)], [(7, 3)]):
        with pytest.raises(ValueError):
            ledger.submit("b", VERSIONS, bad)
    assert ledger.get("b") is None
    ledger.submit("b", VERSIONS, [(0, 1)], results=[RESULT])
    assert before < ledger.stats()["bytes"] < before + len(RESULT)
    first = ledger.claim("worker-1")
    assert first.work_id == "a" and first.results == (RESULT,)
    assert not ledger.submit("a", VERSIONS, [(1, 7), (8, 12)])
    ledger.finish(first)
    last = ledger.claim("worker-2")
    assert last.results == first.results
    ledger.finish(last)
    assert ledger.stats()["bytes"] == ledger.pending() == 0


def test_incompatible_extension_preserves_cursors_and_repeated_pins(db):
    ledger = WorkLedger(db)
    for key in ("a", "b"):
        ledger.submit(key, VERSIONS, [(0, 4)], results=[RESULT, b"other", RESULT], execution_key=b"same")
    with pytest.raises(ValueError, match="incompatible"):
        ledger.submit("a", VERSIONS, [(4, 6)], results=[b"other"], execution_key=b"same")
    lease = ledger.claim("worker")
    assert ledger.claim("sibling") is None
    ledger.yield_work(lease, cursor=1, results=(b"first",))
    peer = ledger.claim("worker")
    assert peer.results == (RESULT, b"other", RESULT) and peer.cursor == 0
    ledger.finish(peer)
    again = ledger.claim("worker")
    assert again.results == (b"first",) and again.cursor == 1
    ledger.finish(again)
    assert ledger.stats()["bytes"] == 0


def test_thousand_recipients_only_uncommitted_slices_replay(tmp_path):
    path = tmp_path / "ledger.sqlite"
    with closing(_native.Store(path)) as db:
        db.execute("CREATE TABLE evidence(recipient INTEGER PRIMARY KEY)")
        ledger = WorkLedger(db, slice_limit=113)
        ledger.submit("binding", VERSIONS, [(i, i + 1) for i in reversed(range(1000))])
        assert ledger.stats()["bytes"] < 1024  # no expanded recipient vector
        first = ledger.claim("worker")
        assert first.spans == ((0, 1000),) and first.cursor == 0
        with publication_transaction(db):
            db.executemany("INSERT INTO evidence VALUES(?)", [(i,) for i in range(first.limit)])
            ledger.yield_work(first, cursor=113, spans=[(113, 1000)], results=(RESULT,), queue="check")
        lost = ledger.claim("worker")
        db.execute("BEGIN")
        db.execute("INSERT INTO evidence VALUES(113)")
        ledger.yield_work(lost, cursor=114, spans=[(114, 1000)], results=(b"uncommitted",))
        # Simulate a crash before acknowledgment. Closing rolls back the whole delta.

    with closing(_native.Store(path)) as db:
        ledger = WorkLedger(db, slice_limit=83)
        assert ledger.get("binding").state == "leased"
        assert ledger.recover() == 1
        assert ledger.get("binding").epoch > lost.epoch
        assert ledger.recover() == 0
        assert db.execute("SELECT count(*) FROM evidence").fetchone()[0] == 113
        for n in range(20):
            lease = ledger.claim(f"restart-{n % 3}")
            if lease is None:
                break
            assert lease.epoch > lost.epoch and lease.queue == "check"
            assert lease.results == (RESULT,) and lease.versions == VERSIONS
            assert lease.spans == ((lease.cursor, 1000),)
            stop = min(1000, lease.cursor + lease.limit)
            with publication_transaction(db):
                db.executemany("INSERT INTO evidence VALUES(?)", [(i,) for i in range(lease.cursor, stop)])
                if stop < 1000:
                    ledger.yield_work(lease, cursor=stop, spans=[(stop, 1000)])
                else:
                    ledger.finish(lease)
    with closing(_native.Store(path)) as db:
        ledger = WorkLedger(db)
        assert ledger.recover() == 0 and ledger.pending() == 0 and ledger.get("binding") is None
        assert list(db.execute("SELECT recipient FROM evidence ORDER BY recipient")) == [(i,) for i in range(1000)]


def test_no_commit_through_publisher_and_no_stale_assignment_alias(db):
    db.execute("BEGIN")
    db.execute("CREATE TABLE published(id TEXT)")
    ledger = WorkLedger(db)
    ledger.submit("eval", VERSIONS, [(42, 43)])
    db.execute("ROLLBACK")
    assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='published'").fetchall()
    ledger = WorkLedger(db)
    assert ledger.pending() == 0
    ledger.submit("eval", VERSIONS, [(42, 43)])
    lease = ledger.claim("old")
    ledger.interrupt(lease)
    assert ledger.get("eval").epoch > lease.epoch
    newer = ledger.claim("old")
    assert newer.attempt == lease.attempt + 1 and newer.allowance == lease.allowance
    for stale in [lease, replace(newer, owner="other"), replace(newer, cursor=3), replace(newer, versions=b"stale")]:
        with pytest.raises(StaleLease):
            ledger.finish(stale)
        with pytest.raises(StaleLease):
            ledger.yield_work(stale, cursor=4)
        with pytest.raises(StaleLease):
            ledger.interrupt(stale)
    assert ledger.get("eval").state == "leased"
    db.execute("BEGIN")
    ledger.finish(newer)
    db.execute("ROLLBACK")
    ledger.finish(newer)
    ledger.submit("eval", VERSIONS, [(42, 43)])
    replacement = ledger.claim("old")
    assert replacement.epoch > newer.epoch
    with pytest.raises(StaleLease):
        ledger.finish(newer)
    ledger.finish(replacement)


def test_escalate_then_park_without_polling_until_policy_changes(db):
    ledger = WorkLedger(db, allowances=(1, 3))
    ledger.submit("eval", VERSIONS, [(22, 23)])
    first = ledger.claim("one")
    ledger.yield_work(first, cursor=3, reason="exhausted", results=(b"prefix",))
    second = ledger.claim("two")
    assert second.attempt == 2 and second.allowance == 3 and second.cursor == 3
    ledger.yield_work(second, cursor=3, reason="exhausted")
    parked = ledger.get("eval")
    assert parked.state == "parked" and parked.reason == "exhausted"
    assert ledger.stats()["parked"] == ledger.pending() == 1
    assert ledger.request_repair(0) == 1
    for _ in range(5):
        assert ledger.claim("idle") is None
    assert ledger.get("eval") == parked
    revised = WorkLedger(db, allowances=(1, 3, 12))
    assert revised.request_repair(0) == 1
    again = revised.claim("three")
    # A higher schedule makes the cursor retryable. Explicit repair
    # with no extra tiers preserves its actual saved allowance.
    assert again.allowance == 3 and again.results == (b"prefix",) and again.cursor == 3
    for reason in ("missing_source", "paused"):
        revised.yield_work(again, cursor=3, reason=reason)
        assert revised.claim("idle") is None and revised.get("eval").reason == reason
        assert revised.request_repair(3) == 1
        again = revised.claim("next")
        assert again.allowance == 8 and again.results == (b"prefix",) and again.cursor == 3
    revised.finish(again)


def test_bound_intake_and_slices_even_when_successor_wont_fit(db):
    ledger = WorkLedger(db, max_pending=2, max_bytes=4096, slice_limit=5)
    ledger.submit("first", VERSIONS, [(0, 1000000000)], cursor=4, results=(b"important",))
    ledger.submit("other", VERSIONS, [(0, 1)])
    assert ledger.stats()["draining"]
    with pytest.raises(WorkPressure):
        ledger.submit("too-many", VERSIONS, [(0, 1)])
    first = ledger.claim("one")
    assert first.limit == 5
    with pytest.raises(ValueError):
        ledger.yield_work(first, cursor=3)
    with pytest.raises(ValueError):
        ledger.yield_work(first, cursor=10)
    with pytest.raises(ValueError):
        ledger.yield_work(first, cursor=5, spans=[(0, 1000000001)])
    with pytest.raises(WorkPressure):
        ledger.yield_work(first, cursor=5, results=(RESULT,))
    assert ledger.get("first") == first
    assert ledger.get("too-many") is None
    ledger.finish(first)
    with pytest.raises(WorkPressure):
        ledger.submit("too-large", VERSIONS, [(0, 1)], results=[RESULT])
    assert ledger.pending() == 1
    assert ledger.submit("fits", VERSIONS, [(0, 1)])
    while lease := ledger.claim("one"):
        ledger.finish(lease)
    assert ledger.stats()["bytes"] == 0


def test_rotating_classes_and_oldest_survive_restarts_under_continuous_load(db):
    queues = ("fresh", "check", "group", "rare", "maintenance")
    ledger = WorkLedger(db)
    ledger.submit("old", VERSIONS, [(0, 1)], queue="check")
    old = ledger.claim("worker")
    ledger.yield_work(old, cursor=1)
    for queue in queues:
        ledger.submit(queue, VERSIONS, [(0, 1)], queue=queue)
    seen = set()
    for i in range(18):
        ledger = WorkLedger(db)
        ledger.submit(f"fresh-{i}", VERSIONS, [(0, 1)])
        lease = ledger.claim("worker")
        seen.add(lease.work_id)
        if lease.work_id == "old":
            assert lease.age > old.age
        ledger.yield_work(lease, cursor=lease.cursor + 1, queue=lease.queue)
    assert set(queues) | {"old"} <= seen
    assert ledger.stats()["oldest_age"] >= i
    while lease := ledger.claim("worker"):
        ledger.finish(lease)
    assert ledger.pending() == 0 and ledger.stats()["oldest_age"] == 0


@pytest.mark.parametrize("bad", [[], [(0, 0)], [(10, 3)], [(-5, 1)], [(0, 1 << 65)]])
def test_reject_invalid_spans_before_inserting(db, bad):
    ledger = WorkLedger(db)
    with pytest.raises((ValueError, OverflowError)):
        ledger.submit("bad", VERSIONS, bad)
    assert not ledger.pending()


def test_different_origins_share_one_owner_for_exact_execution(db):
    ledger = WorkLedger(db)
    for work_id, key in [("first", VERSIONS), ("second", VERSIONS), ("changed", VERSIONS + b"!")]:
        ledger.submit(work_id, work_id.encode(), [(0, 1)], execution_key=key, results=(b"request",))
    with pytest.raises(ValueError, match="incompatible"):
        ledger.submit("second", b"second", [(0, 1)], execution_key=VERSIONS + b"!")
    first = ledger.claim("worker-1")
    assert first.work_id == "first" and first.results == (b"request",)
    changed = ledger.claim("worker-2")
    assert changed.work_id == "changed" and ledger.claim("worker-3") is None
    ledger.yield_work(first, cursor=1, results=(b"next",))
    second = ledger.claim("worker-3")
    assert second.work_id == "second" and ledger.claim("worker-1") is None
    ledger.finish(second)
    again = ledger.claim("worker-1")
    assert again.results == (b"next",) and again.cursor == 1
    ledger.finish(again)
    ledger.finish(changed)
    assert ledger.stats()["bytes"] == 0


def test_pin_charges_and_lease_order_when_a_result_repeats_the_execution_key(db):
    ledger = WorkLedger(db)
    execution = _native.identity_bytes("work-execution/v1", [VERSIONS])
    results = (RESULT, b"", execution, RESULT)
    for name in ("first", "second"):
        ledger.submit(name, VERSIONS, [(0, 4)], execution_key=VERSIONS, results=iter(results))
    charge = sum(32 + len(value) for value in set(results))
    manifests, = db.execute("SELECT sum(length(manifest)) FROM work_items").fetchone()
    assert ledger.stats()["bytes"] == manifests + charge
    assert ledger.stats()["active_bytes"] == manifests + 2 * charge
    assert dict(db.execute("SELECT payload,pins FROM work_objects")) == dict.fromkeys(results, 2)
    first = ledger.claim("one")
    assert first.results == results
    with pytest.raises(StaleLease):
        ledger.finish(replace(first, results=results[::-1]))
    ledger.yield_work(first, cursor=1, results=(b"next", RESULT, b"next"))
    second = ledger.claim("two")
    assert second.results == results
    ledger.finish(second)
    assert ledger.claim("next").results == (b"next", RESULT, b"next")
    assert dict(db.execute("SELECT payload,pins FROM work_objects")) == dict.fromkeys((execution, RESULT, b"next"), 1)
    db.verify_ledger()


def test_dependent_claim_and_review_cancellation_roll_back_on_late_page_failure(db):
    ledger = WorkLedger(db)
    db.execute("CREATE TABLE review_runnable(id TEXT,work TEXT PRIMARY KEY)")
    for name, queue in (("first", "fresh"), ("peer", "check"), ("review", "maintenance")):
        ledger.submit(name, VERSIONS, [(0, 4)], queue=queue, execution_key=VERSIONS, results=(RESULT,))
    first = ledger.claim("one", review=True)
    assert first.work_id == "first" and ledger.claim("two", review=True) is None
    before = ledger.stats()
    assert before["runnable"] == 2 and before["blocked"] == 1
    with pytest.raises(sqlite3.IntegrityError), publication_transaction(db):
        db.execute("INSERT INTO review_runnable VALUES('job','review')")
        assert ledger.stats()["runnable"] == 3
        assert ledger.discard_ready("review")
        ledger.finish(first)
        peer = ledger.claim("two", review=True)
        assert peer.work_id == "peer" and peer.age == ledger.get("peer").age
        # A failed member rolls back to its own savepoint inside the group.
        with pytest.raises(sqlite3.IntegrityError):
            ledger.update_load("peer", [(0, b"p"), (0, b"duplicate")], [], [], 1, 0, "{}")
        assert not list(db.execute("SELECT * FROM work_pages"))
        assert ledger.get("peer") == peer and ledger.pending() == 1
        ledger.update_load("peer", [(0, b"p")], [], [], 1, 0, "{}")
        ledger.update_load("peer", [(1, b"q"), (0, b"duplicate")], [], [], 2, 0, "{}")
    assert ledger.stats() == before and ledger.get("first") == first
    assert ledger.get("peer").state == "ready" and ledger.get("review").state == "ready"
    assert not list(db.execute("SELECT * FROM work_pages"))
    assert not list(db.execute("SELECT * FROM review_runnable"))
    db.verify_ledger()


@pytest.mark.parametrize("damage", ["manifest", "payload", "lost"])
def test_damaged_continuation_cannot_issue_a_lease(db, damage):
    ledger = WorkLedger(db)
    ledger.submit("one", VERSIONS, [(0, 1)], results=(b"data",))
    with publication_transaction(db):
        if damage == "manifest":
            db.execute("UPDATE work_items SET manifest=zeroblob(length(manifest))")
        elif damage == "payload":
            db.execute("UPDATE work_objects SET payload=? WHERE payload=?", (b"fake", b"data"))
        else:
            db.execute("DELETE FROM work_objects WHERE payload=?", (b"data",))
    with pytest.raises(ValueError, match="obligation"):
        ledger.claim("worker")
    assert ledger.stats()["ready"] == 1


def test_conflicting_bytes_at_the_same_address_cannot_coalesce_or_add_a_pin(db):
    ledger = WorkLedger(db)
    ledger.submit("one", VERSIONS, [(0, 1)], results=(b"left",))
    db.execute("BEGIN")
    db.execute("UPDATE work_objects SET payload=? WHERE payload=?", (b"right", b"left"))
    for work_id in ("one", "two"):
        with pytest.raises(ValueError, match="obligation result"):
            ledger.submit(work_id, VERSIONS, [(0, 1)], results=(b"left",))
        assert ledger.pending() == 1
        assert db.execute("SELECT pins FROM work_objects WHERE payload=?", (b"right",)).fetchone() == (1,)
    db.execute("ROLLBACK")
    assert ledger.claim("worker").results == (b"left",)


def test_real_sqlite_full_preserves_lease_and_rollback(db):
    db.execute("PRAGMA page_size=512")
    db.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY)")
    ledger = WorkLedger(db)
    ledger.submit("one", VERSIONS, [(0, 1)], results=(b"preserved",))
    first = ledger.claim("worker")
    before = ledger.stats()
    db.execute("PRAGMA max_page_count=1")
    with pytest.raises(sqlite3.OperationalError, match="full"), publication_transaction(db):
        db.execute("INSERT INTO evidence VALUES(1)")
        ledger.yield_work(first, cursor=1, results=(RESULT,))
    assert not list(db.execute("SELECT * FROM evidence"))
    assert before == ledger.stats() and ledger.get("one") == first
    db.execute("PRAGMA max_page_count=1024")
    with publication_transaction(db):
        db.execute("INSERT INTO evidence VALUES(1)")
        ledger.yield_work(first, cursor=1, results=(RESULT,))
    replacement = ledger.claim("worker")
    assert replacement.results == (RESULT,) and replacement.cursor == 1
    ledger.finish(replacement)
    assert ledger.stats()["bytes"] == 0


def test_late_extension_cannot_replay_a_finished_range(db):
    ledger = WorkLedger(db)
    ledger.submit("root", VERSIONS, [(0, 16)])
    first = ledger.claim("worker")
    ledger.yield_work(first, cursor=8, spans=[(0, 8)])
    assert not ledger.submit("root", VERSIONS, [(0, 16)])
    with pytest.raises(WorkPressure, match="drain"):
        ledger.submit("root", VERSIONS, [(0, 32)])
    assert ledger.get("root").spans == ((0, 8),)


def test_parked_pins_are_durable_but_do_not_consume_active_capacity(db):
    ledger = WorkLedger(db, max_pending=1, max_bytes=4096)
    for i in range(6):
        ledger.submit(str(i), VERSIONS, [(0, 1)], results=(bytes([i]) * 3000,))
        ledger.yield_work(ledger.claim("w"), cursor=1, reason="paused")
    summary = ledger.stats()
    assert summary["parked"] == 6 and summary["bytes"] > 2 * ledger.max_bytes
    assert summary["active_bytes"] == 0 and not ledger.draining()
    # An active owner sharing a parked payload must still pay for its pins.
    ledger.submit("live", VERSIONS, [(0, 1)], results=(bytes(3000),))
    assert ledger.stats()["active_bytes"] > 3000 and ledger.draining()
    with pytest.raises(WorkPressure):
        ledger.submit("later", VERSIONS, [(0, 1)])
    ledger.finish(ledger.claim("live"))
    assert ledger.stats()["bytes"] == summary["bytes"]
    assert all(ledger.get(str(i)).results == (bytes([i]) * 3000,) for i in range(6))


def test_parked_work_survives_the_old_production_ceiling(db):
    ledger = WorkLedger(db)
    size = 2 * ledger.max_pending + 1
    for i in range(size):
        ledger.submit(str(i), VERSIONS, [(0, 1)])
        ledger.yield_work(ledger.claim("check"), cursor=1, reason="paused")
    restored = WorkLedger(db)
    assert restored.recover() == 0
    assert restored.pending() == size and not restored.draining()
    assert restored.submit("new", VERSIONS, [(0, 1)])
    restored.finish(restored.claim("worker"))
    assert restored.pending() == size and not restored.ready_training()


def test_native_ledger_pressure_repair_and_recovery(tmp_path):
    path = str(tmp_path / "work.sqlite")
    with closing(_native.Store(path)) as connection:
        ledger = WorkLedger(connection, max_pending=1, slice_limit=2)
        for name in ("one", "two"):
            ledger.submit(name, VERSIONS, [(0, 3)], results=(RESULT, RESULT))
            ledger.yield_work(ledger.claim("check"), cursor=1, reason="missing_source")
        assert connection.execute("SELECT pins FROM work_objects WHERE payload=?", (RESULT,)).fetchone() == (2,)
        before = ledger.stats()
        assert before["parked"] == 2 and before["active_bytes"] == 0
        ledger.submit("short", VERSIONS, [(0, 1)], results=(RESULT,))
        short = ledger.claim("lost")
        assert ledger.request_repair(2) == 2 and ledger.stats()["pending_repairs"] == 2
    with closing(_native.Store(path)) as connection:
        ledger = WorkLedger(connection, max_pending=1, slice_limit=2)
        assert ledger.recover() == 1
        with pytest.raises(StaleLease):
            ledger.finish(short)
        ledger.finish(ledger.claim("replacement"))
        ledger.refill_repair()
        lease = ledger.claim("replacement")
        assert (lease.work_id, lease.allowance, lease.cursor) == ("one", 4, 1)
        ledger.failed(lease, "interrupted")
        again = ledger.claim("replacement")
        assert again.limit == 1 and again.results == (RESULT, RESULT)
        ledger.failed(again, "interrupted")
        assert ledger.get("one").state == "parked"
        ledger.refill_repair()
        second = ledger.claim("replacement")
        assert (second.work_id, second.allowance) == ("two", 4)
        ledger.finish(second)
        ledger.refill_repair()
        assert ledger.claim("replacement") is None
        assert ledger.stats()["pending_repairs"] == 0 and ledger.stats()["parked"] == 1
        assert ledger.request_repair(0) == 1
        ledger.finish(ledger.claim("last"))
        stats = ledger.stats()
        assert stats["work_added"] == stats["work_removed"] == 3
        assert stats["work_parked"] == stats["work_reactivated"] == 3
        assert stats["bytes"] == stats["active_bytes"] == stats["pending"] == 0


def test_native_pages_gaps_and_reservations_rollback_at_exact_limit(tmp_path):
    with closing(_native.Store(str(tmp_path / "work.sqlite"))) as connection:
        ledger = WorkLedger(connection)
        ledger.submit("a", VERSIONS, [(0, 5)], results=(RESULT,))
        lease = ledger.claim("worker")
        ledger.max_bytes = ledger.stats()["active_bytes"] + 5
        before = ledger.stats()
        with pytest.raises(WorkPressure):
            ledger.update_load("a", [(0, b"page")], [], [("e", 0, "gap", b"xx")], 4, 1, "{}")
        assert ledger.stats() == before and ledger.get("a") == lease
        ledger.update_load("a", [(0, b"page")], [], [("e", 0, "gap", b"x")], 4, 1, "{}")
        assert ledger.stats()["active_bytes"] == ledger.max_bytes
        ledger.update_load("a", [], [], [("e", 0, "gap", None)], 4, 1, "{}")
        assert ledger.stats()["bytes"] == before["bytes"] + 4
        ledger.finish(lease)
        assert ledger.stats()["bytes"] == 0


def expected_claim(db, *, review=False, only=None):
    """Independent order from committed rows, without native scheduling helpers."""
    turn, = db.execute("SELECT turn FROM work_clock").fetchone()
    reserved = ("fresh", "group", "check", "rare", "maintenance", None)[turn % 6]
    held = {key for key, in db.execute("SELECT execution FROM work_items WHERE state='leased'")}
    rows = list(db.execute("SELECT id,queue,execution,born,waiting FROM work_items WHERE state='ready'"))
    active = dict(db.execute("SELECT work,id FROM review_runnable")) if review else {}
    candidates = []
    for key, queue, execution, born, waiting in rows:
        if execution in held:
            continue
        if queue == "check" and any(q == "check" and x == execution and b < born for _, q, x, b, _ in rows):
            continue
        if only and active.get(key) != only or review and queue == "maintenance" and key not in active:
            continue
        candidates.append((queue != reserved, waiting, key))
    return min(candidates)[2] if candidates else None


def test_claims_follow_committed_rotation_and_sibling_exclusion(db):
    ledger = WorkLedger(db)
    for index, queue in enumerate(("rare", "group", "check", "fresh", "maintenance", "check", "fresh")):
        ledger.submit(str(index), VERSIONS, [(0, 10)], queue=queue, results=(RESULT, RESULT),
                      execution_key=b"same" if index in (0, 2, 5) else bytes([index]))
    ledger.submit("peer", VERSIONS, [(10, 15)], queue="group", results=(RESULT, RESULT),
                  execution_key=bytes([1]))
    ledger.record_intake(3)
    assert ledger.awaiting_service() and ledger.fresh_pending() and ledger.ready_training() == 4
    while ledger.pending():
        expected = expected_claim(db)
        db.execute("BEGIN")
        first = ledger.claim("held")
        db.execute("ROLLBACK")
        held = ledger.claim("held")
        assert first == held and held.work_id == expected
        expected = expected_claim(db)
        second = ledger.claim("other")
        assert (second.work_id if second else None) == expected
        if second:
            ledger.finish(second)
        if held.attempt == 1:
            ledger.yield_work(held, cursor=held.cursor + 1, results=(RESULT,))
        else:
            ledger.finish(held)
    assert not list(db.execute("SELECT * FROM work_objects"))
    assert not ledger.awaiting_service() and not ledger.fresh_pending() and not ledger.ready_training()


def test_review_selection_respects_pauses_and_check_birth_after_yield(db):
    ledger = WorkLedger(db)
    db.execute("CREATE TABLE review_runnable(id TEXT,work TEXT PRIMARY KEY)")
    for name, queue in (("older", "check"), ("short", "fresh"), ("younger", "check"),
                        ("review", "maintenance")):
        ledger.submit(name, VERSIONS, [(0, 2)], queue=queue, execution_key=b"same" if queue == "check" else None)

    def compare():
        for turn in range(6):
            for only in (None, "active", "paused"):
                db.execute("BEGIN")
                db.execute("UPDATE work_clock SET turn=?", (turn,))
                # Simulate each position in the authenticated rotation.
                db.execute("""UPDATE continuation_checks SET value=(
                    SELECT oeis_continuation(6,1,tick,turn) FROM work_clock) WHERE kind=6""")
                expected = expected_claim(db, review=True, only=only)
                selected = ledger.claim("owner", review=True, only_review=only)
                assert (selected.work_id if selected else None) == expected
                db.execute("ROLLBACK")

    compare()
    db.execute("INSERT INTO review_runnable VALUES('active','review')")
    compare()
    first = ledger.claim("one", review=True)
    assert first.work_id == "short"
    older = ledger.claim("two", review=True)
    assert older.work_id == "older"
    compare()
    ledger.yield_work(older, cursor=1)
    compare()
    assert ledger.claim("three", review=True).work_id == "older"


@pytest.mark.parametrize("size", [64, 256, 512])
def test_fixed_slice_preserves_coverage_and_fuel_across_rollback_and_retry(db, size):
    ledger = WorkLedger(db, slice_limit=size)
    ledger.submit("long", VERSIONS, [(0, 1025)], queue="check")
    lease = ledger.claim("owner")
    assert lease.limit == size
    db.execute("BEGIN")
    ledger.yield_work(lease, cursor=size, spans=[(size, 1025)])
    db.execute("ROLLBACK")
    assert ledger.get("long") == lease
    ledger.failed(lease, "interrupted")
    covered = []
    while held := ledger.claim("replacement"):
        assert held.allowance == 1 and held.limit == (size if covered else size // 2)
        assert held.spans == ((held.cursor, 1025),)
        end = min(1025, held.cursor + held.limit)
        covered.extend(range(held.cursor, end))
        if end == 1025:
            ledger.finish(held)
        else:
            ledger.yield_work(held, cursor=end, spans=[(end, 1025)])
    assert covered == list(range(1025)) and not ledger.pending()


@pytest.mark.parametrize("legacy", ["no_load", "no_extra"])
def test_backfill_legacy_reservations_counts_each_distinct_object_once(db, legacy, tmp_path):
    ledger = WorkLedger(db)
    ledger.submit("work", VERSIONS, [(0, 1)], results=(RESULT, RESULT))
    expected = ledger.stats()["active_bytes"]
    for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='trigger'").fetchall():
        db.execute(f'DROP TRIGGER "{name}"')
    from fixtures.recovery_ranges import before_recipient_turns
    before_recipient_turns(db)
    db.execute("PRAGMA user_version=0")
    db.execute("DROP TABLE continuation_checks")
    db.execute("DROP TABLE work_flow")
    db.execute("DROP TABLE work_intake")
    db.execute("DROP TABLE work_repair")
    db.execute("DROP TABLE work_pages")
    db.execute("DROP TABLE work_gaps")
    if legacy == "no_load":
        db.execute("DROP TABLE work_load")
    else:
        db.execute("ALTER TABLE work_load DROP COLUMN extra")
    image = tmp_path / "predecessor"
    db.backup_to(image)
    with (closing(_native.Store(tmp_path / "current.sqlite", restore=True)) as copy,
          closing(_native.Store(image, readonly=True, immutable=True)) as old):
        with pytest.raises(ValueError, match="verified recovery"):
            copy.restore_from(db)
        old.verify_ledger()
        copy.restore_from(old)
        restored = WorkLedger(copy)
        copy.verify_ledger()
        assert restored.stats()["active_bytes"] == expected
        lease = restored.claim("worker")
        assert lease.results == (RESULT, RESULT)
        restored.finish(lease)
        assert restored.stats()["bytes"] == 0
        copy.verify_ledger()
    assert db.execute("SELECT count(*) FROM work_items").fetchone() == (1,)
    assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='work_flow'").fetchone()


def test_stale_sparse_reply_cannot_replace_earlier_debt(catalog, tmp_path):
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay, advance_check, drain_checks

    entry = "A000001"
    root = catalog({entry: [(i, i + int(i in {110, 999})) for i in range(1_000)]})
    state = tmp_path / "state"
    with FittedReplay(root, state, slice_limit=30) as archive:
        archive.enqueue([proposal()], probes=[(entry, 999)])
        assert advance_check(archive)
        assert advance_check(archive)
        assert not archive.publisher.training().entry_ids
        lease = archive.claim()
        stale = archive.worker.advance(lease)
        archive.ledger.interrupt(lease)
        with pytest.raises(StaleLease):
            archive.receive(lease, stale)
        archive.save({})
    for name in ("executions.sqlite", "cache.sqlite"):
        (state / name).unlink(missing_ok=True)
    with FittedReplay(root, state, slice_limit=30, restore=True) as archive:
        assert not archive.publisher.training().entry_ids
        drain_checks(archive)
        assert not archive.ledger.pending()
        verdict, = archive.db.execute("SELECT id FROM recipient_verdicts").fetchone()
        result = archive.publisher.verdict(verdict)["check"]
        assert result["matched"] == 110 and result["first_failure"]["ordinal"] == 110
        assert result["sparse"][0]["ordinal"] == 999
        assert not archive.publisher.training().entry_ids
