"""Recovery of scheduler debt, work identities and committed progress."""

import hashlib
import json
from contextlib import closing

import pytest

from fixtures.publication import ranked_history, SHORT, IDENTITY
from fixtures.storage_variety import import_templates
from oeis_learn import attribution, _native, evidence_snapshots, novelty
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.obligations import WorkLedger


ENTRY = "A000001"


@pytest.mark.parametrize("layout", ["pre_load", "pre_pages", "pre_flow"])
def test_older_ledger_rebuilds_only_on_private_copy(catalog, tmp_path, layout):
    import sqlite3
    from contextlib import closing
    from oeis_learn.state import saved_status

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / layout
    with CurrentArchive(root, path) as session:
        session.enqueue([dict(run="legacy", cursor=1, entry=ENTRY, solver="fast", model_version=0,
                              policy="fit", origin=attribution.origin("model"), rng_ref="r1",
                              structure=IDENTITY, assignment=[])])
        session.publish({}, {}, lambda: 0)
        marker, = session.points._records()
        charge = session.ledger.stats()["active_bytes"]
        clock = session.db.execute("SELECT * FROM work_clock").fetchone()
    row = json.loads(marker.read_bytes())
    image = marker.parent / row["work"]
    # Reproduce the successive ledger layouts while retaining every signed
    # manifest, object, scheduling position and durable byte count.
    with closing(sqlite3.connect(image)) as db, db:
        from fixtures.recovery_ranges import before_recipient_turns
        before_recipient_turns(db)
        db.executescript("""
            PRAGMA user_version=0;
            DROP TRIGGER forget_continuation;
            DROP TRIGGER reserve_delivery;
            DROP TRIGGER update_delivery;
            DROP TRIGGER release_delivery;
            DROP TABLE continuation_checks;
            DROP TRIGGER admit_work;
            DROP TRIGGER retire_work;
            DROP TRIGGER suspend_work;
            DROP TRIGGER open_load;
            DROP TRIGGER resize_load;
            DROP TABLE work_flow;
            DROP TABLE work_intake;
            DROP TABLE work_repair;
        """)
        if layout != "pre_flow":
            db.executescript("""
                DROP TRIGGER forget_pages;
                DROP TABLE work_pages;
                DROP TABLE work_gaps;
                DROP INDEX delivery_fifo;
                DROP INDEX delivery_age;
                DROP TABLE visible_load;
                ALTER TABLE visible_order DROP COLUMN born;
                ALTER TABLE visible_order DROP COLUMN slot;
            """)
            if layout == "pre_load":
                db.executescript("DROP TRIGGER forget_load; DROP TABLE work_load;")
            else:
                db.execute("ALTER TABLE work_load DROP COLUMN extra")
    row["work"] = hashlib.sha256(image.read_bytes()).hexdigest()
    image = image.rename(image.parent / row["work"])
    raw = json.dumps(row).encode()
    marker.unlink()
    (marker.parent / f"{1:016}-{hashlib.sha256(raw).hexdigest()}.commit").write_bytes(raw)

    assert saved_status(path)["save_generation"] == 1
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 1 and not restored.rejected
        assert restored.db.execute("SELECT * FROM work_clock").fetchone() == clock
        assert restored.ledger.stats()["active_bytes"] == charge > 0
        assert restored.db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert restored.db.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert {name for name, in restored.db.execute(
            "SELECT name FROM sqlite_schema WHERE tbl_name='visible_order'")} >= {
                "delivery_fifo", "delivery_age", "reserve_delivery", "update_delivery", "release_delivery"}
        assert restored.db.execute("SELECT slot,born FROM visible_order").fetchone() == (
            None, clock[1] if layout == "pre_flow" else 0)
        assert restored.db.execute("SELECT n,bytes FROM visible_load").fetchone() == (
            1, restored.db.execute("SELECT length(request) FROM visible_order").fetchone()[0])
        restored.db.verify_ledger()
        assert restored.claim() is not None
    assert hashlib.sha256(image.read_bytes()).hexdigest() == row["work"]


@pytest.mark.parametrize("damage", [
    "UPDATE work_pages SET data=x'6566' WHERE page=1",
    "UPDATE work_gaps SET page=2",
    "UPDATE work_gaps SET cursor=x'0102'",
    "UPDATE work_items SET allowance=2",
    "UPDATE work_load SET unresolved=2",
    "UPDATE visible_order SET request=x'0201'",
    "UPDATE visible_order SET delta=x'0504'",
    "DROP TABLE continuation_checks",
])
def test_ledger_refuses_same_charge_substitutions(damage):
    with closing(_native.Store(":memory:")) as db:
        ledger = WorkLedger(db)
        ledger.submit("work", b"inputs", [(0, 2)])
        ledger.update_load("work", [(1, b"ab"), (2, b"cd")], [], [(SHORT, 1, "blocked", b"xx")], 2, 1, "{}")
        db.execute("INSERT INTO visible_order(work,request,delta) VALUES('work',x'0102',x'0405')")
        db.verify_ledger()
        db.execute("SAVEPOINT damage")
        db.execute(damage)
        assert not list(db.execute("PRAGMA foreign_key_check"))
        with pytest.raises(ValueError):
            db.verify_ledger()
        db.execute("ROLLBACK TO damage")
        db.execute("RELEASE damage")
        db.verify_ledger()


def test_new_save_binds_completed_ranks_and_transition_independently_of_live_tail():
    with closing(_native.Store(":memory:")) as db:
        ranked_history(db)
        db.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        novelty.install_index(db)
        import_templates(db, [("old", "a"*64, 8), ("live", "b"*64, 9)])
        prior = dict(generation=1)
        evidence_snapshots.verify_baseline(db, prior, None, None, publishing=True)
        db.execute("INSERT INTO proposal_templates VALUES('live','new',2)")
        for change in [
            "UPDATE template_keys SET source_generation=77 WHERE period=1",
            "UPDATE template_keys SET key=zeroblob(32) WHERE period=1",
            "UPDATE template_keys SET generation=2 WHERE period=1",
            "UPDATE template_periods SET name='new' WHERE id=1",
            "UPDATE audit_order SET source=3-source WHERE qualify=0",
            "UPDATE audit_order SET source=3-source WHERE qualify=1",
            "UPDATE audit_rank_cut SET epoch=epoch+1",
            "DROP TABLE audit_rank_guard",
        ]:
            db.execute("SAVEPOINT damage")
            db.execute(change)
            with pytest.raises(ValueError):
                evidence_snapshots.verify_baseline(db, {}, prior, None, publishing=True)
            with pytest.raises(ValueError):
                evidence_snapshots.verify_baseline(db, prior, None, None, publishing=False)
            db.execute("ROLLBACK TO damage")
            db.execute("RELEASE damage")
        successor = {}
        evidence_snapshots.verify_baseline(db, successor, prior, None, publishing=True)
        assert successor["transition"] == prior["transition"]


@pytest.mark.parametrize("kind,table,values", [
    (6, "work_clock", (1, 2)),
    (7, "work_intake", (-1, 0)),
    (7, "work_intake", (1, 0)),
    (7, "work_intake", (0, 2)),
    (8, "work_repair", (2, 0, 1)),
    (8, "work_repair", (1, 2, 1)),
    (8, "work_repair", (1, -1, 4)),
])
def test_ledger_rejects_impossible_schedules_even_with_matching_witnesses(kind, table, values):
    with closing(_native.Store(":memory:")) as db:
        ledger = WorkLedger(db)
        ledger.submit("work", b"version", [(0, 1)])
        assert db.execute("SELECT tick FROM work_clock").fetchone() == (1,)
        args = ",".join("?" for _ in values)
        if kind == 6:
            db.execute("UPDATE work_clock SET tick=?,turn=?", values)
        else:
            db.execute(f"INSERT INTO {table} VALUES(1,{args})", values)
        db.execute(f"INSERT OR REPLACE INTO continuation_checks VALUES(?,1,0,oeis_continuation(?,1,{args}))",
                   (kind, kind, *values))
        with pytest.raises(ValueError, match="continuation"):
            db.verify_ledger()


def test_five_check_predecessor_keeps_existing_seals_and_upgrades_only_once(tmp_path):
    path = tmp_path / "predecessor"
    with closing(_native.Store(":memory:")) as db:
        ledger = WorkLedger(db)
        ledger.submit("work", b"version", [(0, 1)])
        ledger.record_intake(1)
        db.execute("INSERT INTO visible_order(work,request,delta) VALUES('work',x'0102',x'0304')")
        # The previous release had five check kinds and a cascading release.
        from fixtures.recovery_ranges import before_recipient_turns
        before_recipient_turns(db)
        db.executescript("""
            PRAGMA user_version=0;
            DELETE FROM continuation_checks WHERE kind>5;
            DROP TRIGGER release_delivery;
            CREATE TRIGGER release_delivery AFTER DELETE ON visible_order BEGIN
              DELETE FROM continuation_checks WHERE kind=5 AND key=old.seq AND part=0;
              UPDATE visible_load SET n=n-1,bytes=bytes-length(old.request)-coalesce(length(old.delta),0);
            END;
            CREATE TRIGGER forget_gap AFTER DELETE ON work_gaps BEGIN
              DELETE FROM continuation_checks WHERE kind=4 AND key=old.work AND part=old.entry;
            END;
        """)
        expected = list(db.execute("SELECT * FROM continuation_checks ORDER BY kind,key,part"))
        with pytest.raises(ValueError, match="ledger"):
            WorkLedger(db)
        with closing(_native.Store(tmp_path/"current.sqlite", restore=True)) as live:
            with pytest.raises(ValueError, match="verified recovery image"):
                live.restore_from(db)
        db.backup_to(path)
    original = path.read_bytes()
    with (closing(_native.Store(path, readonly=True, immutable=True)) as before,
          closing(_native.Store(tmp_path/"current.sqlite", restore=True)) as after):
        before.verify_ledger()
        after.restore_from(before)
        assert after.execute("PRAGMA user_version").fetchone() != (0,)
        assert list(after.execute("SELECT * FROM continuation_checks WHERE kind<=5 ORDER BY kind,key,part")) == expected
        assert WorkLedger(after).awaiting_service()
        after.verify_ledger()
        after.execute("DELETE FROM visible_order")
        WorkLedger(after)
        with pytest.raises(ValueError, match="continuation"):
            after.verify_ledger()
    assert path.read_bytes() == original


@pytest.mark.parametrize("damage", [
    "UPDATE work_clock SET tick=tick+1",
    "UPDATE work_clock SET turn=turn-1",
    "UPDATE work_intake SET prior=prior+1",
    "UPDATE work_intake SET next_turn=next_turn+1",
    "DELETE FROM work_intake",
    "UPDATE work_repair SET through=through-1",
    "UPDATE work_repair SET visited=through",
    "UPDATE work_repair SET tiers=tiers-1",
    "DELETE FROM work_repair",
    "DELETE FROM work_gaps WHERE work='parked-1'",
    "DELETE FROM visible_order WHERE delta IS NOT NULL",
    "DROP TABLE work_flow",
    "DROP TABLE continuation_checks; DROP TRIGGER forget_continuation",
    """DROP TRIGGER release_delivery;
       CREATE TRIGGER release_delivery AFTER DELETE ON visible_order BEGIN SELECT 1; END""",
    "DROP TABLE work_flow; UPDATE work_pages SET data=x'6576696c'",
    """DROP TABLE continuation_checks; DROP TRIGGER forget_continuation;
       UPDATE visible_order SET request=zeroblob(length(request))""",
    "PRAGMA user_version=0",
])
def test_scheduler_and_outstanding_identities_survive_refused_save(catalog, tmp_path, damage):
    from fixtures.admission import proposal
    from fixtures.drivers import drain_checks
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({SHORT: [(n, n) for n in range(24)]})
    path = tmp_path / "pending"

    def resume(session):
        ledger = session.ledger
        ledger.max_pending = 2
        assert ledger.stats()["pending_repairs"] == 2 and ledger.awaiting_service()
        assert session.db.execute("SELECT cursor FROM work_gaps").fetchone() == (b"xy",)
        stats = session.stats()
        assert stats["pending_source_unavailable"] == stats["pending_fuel_exhausted"] == 1
        assert stats["pending_visible"] == 1
        delivery, = session.deliveries()
        assert delivery[1]["survivors"] == [SHORT]
        claims = []
        while lease := session.claim():
            claims.append((lease.work_id, lease.allowance, lease.epoch))
            if lease.work_id == "parked-1":
                ledger.update_load(lease.work_id, [], [SHORT], [], 1, 0, "{}")
            ledger.finish(lease)
        assert len(claims) == 4 and not ledger.pending()
        assert session.stats()["new_verdicts"] == 1
        session.db.verify_ledger()
        return delivery, claims

    with CurrentArchive(root, path) as session:
        # A completed real evaluation still owes the learner a visible result.
        session.enqueue([proposal(entry=SHORT)])
        drain_checks(session)
        ledger, db = session.ledger, session.db
        assert session.feedback_ready() and not ledger.pending()
        for i in range(3):
            ledger.submit(f"parked-{i}", b"inputs", [(0, 2)], queue="rare")
            ledger.yield_work(ledger.claim("test"), cursor=1, reason="paused")
        # The verifier owes a cursor. The blocked visible layout has a
        # separate aggregate count and no per-recipient verifier cursor.
        ledger.update_load("parked-1", [(1, b"page")], [], [(SHORT, 1, "source_unavailable", b"xy")],
                           1, 0, "{}")
        ledger.update_load("parked-2", [], [], [], 0, 1, '{"fuel_exhausted":1}')
        ledger.submit("fresh", b"inputs", [(0, 1)])
        ledger.record_intake(1)
        ledger.max_pending = 2
        assert ledger.request_repair(2) == 3
        session.publish({}, {}, lambda: 0)
        head = session.points.head
        db.execute("SAVEPOINT clean")
        expected = resume(session)
        db.execute("ROLLBACK TO clean")
        db.execute("RELEASE clean")
        db.executescript(damage)
        with pytest.raises(ValueError, match="continuation|ledger"):
            session.publish({}, {}, lambda: 1)
        assert session.points.head == head and len(session.points._records()) == 1
    with CurrentArchive(root, path) as session:
        assert session.points.head == head and resume(session) == expected
        session.publish({}, {}, lambda: 2)
    with CurrentArchive(root, path) as session:
        assert not list(session.deliveries()) and session.claim() is None
        assert session.stats()["new_verdicts"] == 1


def test_interruption_preserves_the_waiting_head_and_class_clock():
    with closing(_native.Store(":memory:")) as db:
        ledger = WorkLedger(db)
        for i in range(3):
            ledger.submit(str(i), b"v", [(0, 100)], queue="check")
        for failure in (ledger.interrupt, lambda _: ledger.recover()):
            head = ledger.claim("old")
            assert head.work_id == "0"
            before = ledger._clock()
            failure(head)
            assert ledger._clock()[1] == before[1]
        assert ledger.claim("new").work_id == "0"


def test_oldest_recipient_reaches_unopened_pages_and_survives_recovery(catalog, tmp_path):
    from fixtures.admission import proposal
    from fixtures.drivers import advance_check, drain_checks, FittedReplay

    entries = [f"A{i:06}" for i in range(1, 67)]
    data = {e: [(i, i) for i in range(512 if n < 64 else 24)] for n, e in enumerate(entries)}
    root = catalog(data)
    state = tmp_path / "pages"
    with FittedReplay(root, state, slice_limit=24) as arc:
        arc.enqueue([proposal()])
        while not arc.db.execute("SELECT 1 FROM work_items WHERE queue='check'").fetchone():
            assert advance_check(arc)
        assert advance_check(arc)
        assert not arc.publisher.training().entry_ids
        selected = arc.claim()
        assert selected.queue == "check"
        arc.save({})
    with FittedReplay(root, state, restore=True, slice_limit=24) as arc:
        # The second page is older than the 64 served continuations.
        for _ in range(2):
            assert advance_check(arc)
            if arc.publisher.training().entry_ids:
                break
        assert arc.publisher.training().entry_ids == entries[64:]
        assert arc.ledger.pending() == 1
        drain_checks(arc)
        assert arc.publisher.training().entry_ids == entries
        arc.db.verify_ledger()


def test_v1_upgrade_checks_source_and_requires_private_explicit_install(tmp_path):
    from fixtures.recovery_ranges import before_recipient_turns

    path = tmp_path / "v1"
    with closing(_native.Store(":memory:")) as db:
        ledger = WorkLedger(db)
        ledger.submit("unverified", b"binding", [(0, 60)], queue="check")
        ledger.claim("old")
        before_recipient_turns(db)
        db.execute("PRAGMA user_version=0x4f450001")
        db.execute("DELETE FROM continuation_checks WHERE kind>=9")
        digest = hashlib.sha256()
        for row in db.execute("""SELECT type,name,tbl_name,sql FROM sqlite_schema
                WHERE tbl_name IN ('work_items','work_gaps','work_load','work_pages','work_objects',
                    'work_clock','work_flow','work_intake','work_repair','visible_order',
                    'visible_load','continuation_checks') ORDER BY type,name"""):
            digest.update(len(row).to_bytes(8, "little"))
            for value in row:
                if value is None:
                    digest.update(b"n")
                else:
                    blob = value.encode()
                    digest.update(b"s" + len(blob).to_bytes(8, "little") + blob)
        db.execute("INSERT INTO continuation_checks VALUES(9,1,0,?)", (digest.digest(),))
        db.backup_to(path)
    original = path.read_bytes()
    tail = tmp_path / "current.sqlite"
    with (closing(_native.Store(path, readonly=True, immutable=True)) as before,
          closing(_native.Store(tail, restore=True)) as after):
        before.verify_ledger()
        with pytest.raises(ValueError, match="explicit consolidation"):
            after.restore_from(before)
        tail.write_bytes(b"unrelated")
        with pytest.raises(ValueError, match="unused private"):
            after.restore_from(before, consolidate=True)
        assert tail.read_bytes() == b"unrelated"
        tail.unlink()
        after.restore_from(before, consolidate=True)
        after.verify_ledger()
        assert after.execute("PRAGMA user_version").fetchone() == (0x4f450002,)
        assert list(after.execute("SELECT * FROM work_clock")) == list(before.execute("SELECT * FROM work_clock"))
        assert WorkLedger(after).recover() == 1
        after.verify_ledger()
    assert original == path.read_bytes()


def _recipient_work(db):
    from oeis_learn.compact import current_schema

    ledger = WorkLedger(db)
    current_schema(db, "fixture", 1)
    ledger._limits.service_start(db)

    def submit(key, entries):
        ledger.submit(key, b"binding", [(0, 1000)], queue="check")
        pages = [(i, [entry]) for i, entry in enumerate(entries)]
        ledger.update_load(key, [(i, b"page") for i, _ in pages], [], [], len(entries), 0, "{}")
        ledger._limits.service_open(db, key, key, False, pages, [])
    return ledger, submit


def test_successful_claim_rotation_across_programs_mixed_classes_and_hot_siblings():
    with closing(_native.Store(":memory:")) as db:
        ledger, submit = _recipient_work(db)
        classes = ["fresh", "group", "check", "rare", "maintenance"]
        for queue in classes:
            if queue != "check":
                ledger.submit(queue, b"binding", [(0, 1000)], queue=queue)
        ledger.submit("audit", b"binding", [(0, 1000)], queue="rare")
        ledger._limits.service_open(db, "audit", "audit", True, [], [])
        db.executescript("""CREATE TABLE review_runnable(id TEXT,work TEXT PRIMARY KEY);
                            INSERT INTO review_runnable VALUES('enabled','maintenance');""")
        # Every sixth oldest choice is independent of the priority index.
        # The first 9 recipients of this one evaluation precede the flood.
        entries = [f"A{i:06d}" for i in range(1, 10)]
        submit("a", entries)
        served, rare = set(), []
        for turn in range(6 * (len(entries) + 5)):
            submit(f"new{turn:04}", ["A000027"])
            lease = ledger.claim("turn", review=True)
            if turn % 6 < 5:
                assert lease.queue == classes[turn % 6]
            if turn % 6 == 3:
                rare.append(lease.work_id)
            if lease.queue == "check":
                entry, = db.execute("SELECT entry FROM service_assignment WHERE work=?", (lease.work_id,)).fetchone()
                served.add(entry)
                ledger._limits.service_commit(db, lease, 101, [entry], [], [(entry, 1, 1000, b"partial")])
            ledger.yield_work(lease, cursor=lease.cursor + 1)
        assert rare == ["rare", "audit"] * 7 and served.issuperset(entries)
        db.verify_ledger()


def test_small_budget_keeps_open_pages_moving_without_stealing_other_owners_turns():
    with closing(_native.Store(":memory:")) as db:
        ledger, submit = _recipient_work(db)
        ledger.max_bytes = 64 << 10
        submit("a", ["A000001", "A000002"])
        submit("b", ["A000003"])
        # A's first page has a live cursor. Its unopened page cannot
        # lend its earlier age to that cursor ahead of B.
        for key, entry in (("a", "A000001"), ("b", "A000003"), ("a", "A000001")):
            lease = ledger.claim("turn")
            assert lease.work_id == key
            assert db.execute("SELECT entry FROM service_assignment").fetchall() == [(entry,)]
            depth = lease.cursor + 1
            ledger._limits.service_commit(db, lease, 101, [entry], [], [(entry, depth, 1000, b"partial")])
            ledger.yield_work(lease, cursor=depth)
        ledger.max_bytes = 1 << 20
        # Releasing pressure makes the deferred page immediately eligible
        # at its original age.
        lease = ledger.claim("turn")
        assert lease.work_id == "a"
        assert db.execute("SELECT entry FROM service_assignment").fetchall() == [("A000002",)]
        db.verify_ledger()


def test_joint_interval_uses_one_charge_and_exact_fenced_recipient_set():
    with closing(_native.Store(":memory:")) as db:
        ledger, _ = _recipient_work(db)
        ledger.submit("joint", b"binding", [(0, 100)], queue="check")
        ledger.update_load("joint", [(0, b"membership")], [], [], 3, 0, "{}")
        entries = ["a", "b", "c"]
        ledger._limits.service_open(db, "joint", "candidate", False, [(0, entries)], [])
        lease = ledger.claim("one")
        pending = [(e, int(e != "c"), 100, b"position") for e in entries]
        ledger.interrupt(lease)
        replacement = ledger.claim("two")
        with pytest.raises(_native.StaleLease):
            ledger._limits.service_commit(db, lease, 7, entries, [], pending)
        ledger._limits.service_commit(db, replacement, 7, ["b", "a", "a"], [], pending)
        ledger.yield_work(replacement, cursor=1)
        assert list(db.execute("SELECT entry,charged_ns FROM service_effort ORDER BY entry")) == [("a", 4), ("b", 3)]
        assert db.execute("SELECT charged_ns FROM service_clock").fetchone() == (7,)
        db.verify_ledger()
        # Prioritize the equal-depth beneficiary with less effort, then
        # give the next reclaimed oldest turn to the untouched recipient.
        selected = "SELECT entry FROM service_assignment WHERE decision IS NOT NULL"
        lease = ledger.claim("three")
        assert db.execute(selected).fetchone() == ("b",)
        ledger.interrupt(lease)
        lease = ledger.claim("four")
        assert db.execute(selected).fetchone() == ("c",)
        for change in (
            "UPDATE service_assignment SET decision='{}'",
            "UPDATE service_effort SET turns=100",
            "UPDATE service_recipient SET depth=42",
            "UPDATE service_clock SET oldest=0",
            "DELETE FROM service_work",
        ):
            db.execute("SAVEPOINT damage")
            db.execute(change)
            with pytest.raises(ValueError, match="continuation"):
                db.verify_ledger()
            db.execute("ROLLBACK TO damage")
            db.execute("RELEASE damage")
        ledger.finish(lease)
        db.verify_ledger()


def test_ordered_prior_index_skips_own_aliases_and_repairs_without_rebuilding_work():
    with closing(_native.Store(":memory:")) as db:
        ledger, submit = _recipient_work(db)
        submit("candidate", ["A"])
        db.execute("INSERT INTO recipient_sources VALUES('A','prompt','src')")
        for key, binding, depth in (("candidate", "mine", 90), ("alias", "mine", 89),
                                    ("long", "other", 77), ("short", "different", 20)):
            db.execute("INSERT INTO fitted_evaluations VALUES(?, 'rev', ?, '[]', ?, 't')",
                       (key, json.dumps(["snapshot", "ordinary", [], "split"]),
                        json.dumps(dict(structure=binding, assignment=[]))))
            db.execute("INSERT INTO fitted_proposals VALUES(?,?,'{}')", (key, key))
            result = dict(source_id="src", matched=depth, coverage=dict(count=120, verified_end=True))
            db.execute("INSERT INTO recipient_verdicts VALUES(?,?,'A',?,?,'')",
                       (key, key, key, json.dumps(result)))

        def select():
            lease = ledger.claim("reader")
            decision, = db.execute("SELECT decision FROM service_assignment").fetchone()
            ledger.interrupt(lease)
            return json.loads(decision)["priority"]["prior"]

        assert select() == {"Known": dict(matched=77, extent=120, contributor="long")}
        assert db.execute("SELECT leader,alternate FROM service_leaders").fetchone() == ("candidate", "long")
        db.execute("INSERT INTO membership_events VALUES('long','withdrawal','long',1)")
        assert select()["Known"]["contributor"] == "short"
        db.execute("UPDATE recipient_sources SET source='changed'")
        assert select() == "Unknown"
        db.execute("UPDATE recipient_sources SET source='src'")
        assert select()["Known"]["matched"] == 20
        plan = list(db.execute("""EXPLAIN QUERY PLAN SELECT id FROM recipient_verdicts
            WHERE entry='A' ORDER BY json_extract(result,'$.matched') DESC,evaluation LIMIT 1"""))
        assert any("service_best" in row[-1] for row in plan)
        assert not any("TEMP B-TREE" in row[-1] for row in plan)
        db.verify_ledger()


def test_tied_claims_spread_ownership_but_do_not_idle_when_one_sequence_can_run():
    with closing(_native.Store(":memory:")) as db:
        ledger, submit = _recipient_work(db)
        for work in ("one", "two", "three"):
            submit(work, ["A000027"])
        for worker in range(3):
            lease = ledger.claim(str(worker))
            selected, = db.execute("SELECT decision FROM service_assignment WHERE work=?", (lease.work_id,)).fetchone()
            assert json.loads(selected)["owners"] == worker
        assert ledger.claim("no room") is None and ledger._clock()[1] == 3
        assert ledger.recover() == 3
        assert db.execute("SELECT count(*) FROM service_assignment").fetchone() == (0,)
        # Advance the three unfilled class slots without losing the original
        # age. Then offer an unclaimed peer next to a third hot execution.
        for _ in range(3):
            ledger.interrupt(ledger.claim("lost"))
        submit("peer", ["A001477"])
        assert ledger.claim("first").work_id == "one"
        assert ledger.claim("second").work_id == "two"
        assert ledger.claim("third").work_id == "peer"
        assert ledger.claim("borrow").work_id == "three"
        db.verify_ledger()
