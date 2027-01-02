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
