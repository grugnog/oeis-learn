"""Transactional withdrawals, freshness, training seeks and schema guards."""

import json
import sqlite3
from contextlib import closing
from random import Random

import pytest

from fixtures.publication import IDENTITY, LONG, SHORT, evaluated, indexed_publisher
from oeis_learn import _native, publication


def _shared_prefix(db):
    """Separate the first and last supplier with 256 unrelated recipients."""
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("UPDATE proposal_keys SET owner=1")
    db.executemany("""INSERT INTO proposal_keys(id,target,profile,generation,owner)
        SELECT ?,target,profile,generation,? FROM proposal_keys WHERE owner=1""",
                   [(f"p{i}", i) for i in range(2, 259)])
    entries = [SHORT] + [f"B{i:06d}" for i in range(256)] + [LONG]
    db.executemany("""INSERT INTO audit_events VALUES(?,?,1,?,0,'reusable',0,20,1,0,1,1,NULL,?,1,1)""",
                   [(i, i.to_bytes(32), entry, i) for i, entry in enumerate(entries, 1)])


def test_batch_freshness_groups_duplicate_draws_and_rechecks_revocations(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        owner = indexed_publisher(db, snapshot, True)
        from oeis_learn import compact
        from oeis_learn.tested import encode

        group, checks = evaluate()
        group.proposals[0]["solver"] = "reattest"
        predecessor = publication.prepare(group, checks)
        ids = owner.publish(predecessor)
        _shared_prefix(db)
        db.execute("INSERT INTO revoked_proposals SELECT id,'prior' FROM proposal_keys")
        with compact.publication_transaction(db):
            for entry in (SHORT, LONG):
                proof = compact.pack_object(encode(dict(coverage=checks[entry]["coverage"])))
                ref, = _native.intern_evidence(db, [("proof", proof)])
                db.execute("UPDATE recipient_verdicts SET result=json_set(result,'$.coverage',?) WHERE id=?",
                           (ref, ids[entry]))
        first = publication.prepare(*evaluate(2))
        owner.publish(first)
        owner.publish(publication.prepare(*evaluate(3)))
        index = owner.training()
        assert set(index.origins.values()) == {first["proposals"][0]["id"]}
        db.trace(True)
        _native.active_decodes(True)
        rng = Random(41)
        ticket, rows = index.sample_batch(rng, (2, 2), 0)
        assert len(rows) == 4
        db.execute("INSERT INTO revoked_proposals VALUES(?, 'witness')", (first["proposals"][0]["id"],))
        assert not index.apply(ticket, 0, lambda: pytest.fail("accepted revoked supplier"))
        checked = db.trace(False)
        assert _native.active_decodes(False)[:3] == (0, 0, 4)
        assert sum("LEFT JOIN audit_events o ON o.owner=p.owner" in sql for sql in checked) == 2
        assert db.execute("SELECT sampled,used FROM learning_state").fetchone() == (4, 0)
        # A fresh projection sees the next surviving supplier and consumes
        # precisely the same random choices, including the repeated draw.
        current = owner.training()
        expected = Random(41)
        ticket, again = current.sample_batch(expected, (2, 2), 0)
        assert again == rows and expected.getstate() == rng.getstate()
        assert current.apply(ticket, 0, lambda: None)
        assert db.execute("SELECT sampled,used FROM learning_state").fetchone() == (8, 4)


@pytest.mark.parametrize("independent", [False, True])
def test_many_rewrite_withdrawals_are_atomic_and_restores_skip_completed_repairs(
        catalog, tmp_path, monkeypatch, independent):
    from types import SimpleNamespace

    from fixtures.publication import SHORT, evaluated
    from oeis_learn import publication, rewrite_failures

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = indexed_publisher(db, snapshot, True)
        session = SimpleNamespace(db=db, configuration={"rules": []}, publisher=publisher)
        db.execute("CREATE TABLE comparison_log(key TEXT PRIMARY KEY,data BLOB)")
        rewrite_failures.restore_revocations(session)
        batch = publication.prepare(*evaluate())
        ids = publisher.publish(batch)
        if independent:
            publisher.publish(publication.prepare(*evaluate(2)))
        proposal = batch["proposals"][0]
        key = proposal["id"]
        selected = dict(proposal["rewrite"], version="v", trace=["add-zero"])
        db.execute("INSERT INTO selection_history VALUES(?,?)", (key, json.dumps(selected)))
        db.execute("INSERT INTO comparison_log VALUES('witness',NULL)")
        db.execute("""WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<160)
            INSERT INTO recipient_sources SELECT printf('B%06d',i),'[]','id' FROM n""")
        db.execute("""INSERT INTO recipient_verdicts SELECT s.entry,v.evaluation,s.entry,v.proposal,v.result,s.entry
            FROM recipient_sources s JOIN recipient_verdicts v ON v.id=? WHERE s.entry LIKE 'B%'""", (ids[SHORT],))
        db.execute("""INSERT INTO current_examples SELECT v.entry,e.structure,v.id FROM recipient_verdicts v
            JOIN fitted_evaluations e ON e.id=v.evaluation WHERE v.entry LIKE 'B%'""")
        witness = dict(key="witness", entry=SHORT, proposal=key, rules=["add-zero"], replay=selected,
                       evidence={"effects": {"numeric_disagreement": {"first": {}}}})
        monkeypatch.setattr(rewrite_failures, "full_replay", lambda *_: {"first_difference": [{"outcome": "value"}]*2})
        previous = publisher.generation
        if not independent:
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON membership_events
                WHEN new.kind='withdrawal' AND new.verdict='B000090'
                BEGIN SELECT raise(ABORT,'page fault'); END""")
            with pytest.raises(sqlite3.IntegrityError, match="page fault"):
                rewrite_failures.revoke_on_difference(session, witness)
            assert publisher.generation == previous
            for name in ("comparison_links", "revoked_proposals", "rewrite_revocations", "original_rechecks"):
                assert not db.execute(f"SELECT 1 FROM {name}").fetchone()
            db.execute("DROP TRIGGER fail")
        assert rewrite_failures.revoke_on_difference(session, witness) == (0 if independent else 162)
        assert publisher.generation == previous + int(not independent)
        assert db.execute("SELECT count(*) FROM current_examples").fetchone() == (162 if independent else 0,)
        assert db.execute("SELECT proposal FROM original_rechecks").fetchall() == [(key,)]
        db.execute("UPDATE original_rechecks SET completed=1")
        db.trace(True)
        rewrite_failures.restore_revocations(session)
        assert not any("oeis_offer(" in q for q in db.trace(False))
        assert db.execute("SELECT proposal,completed FROM original_rechecks").fetchall() == [(key, 1)]


def test_compact_training_seeks_suppliers_once_across_a_shared_prefix(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = indexed_publisher(db, snapshot, True)
        group, checks = evaluate()
        group.proposals[0]["solver"] = "reattest"
        first = publication.prepare(group, checks)
        publisher.publish(first)
        _shared_prefix(db)
        query = f"SELECT id FROM {publication.live_origins(db)} WHERE evaluation=? ORDER BY rowid LIMIT 1"
        assert not db.execute(query, (first["evaluation"],)).fetchone()
        assert any("live_proposals" in row[-1] for row in db.execute(
            "EXPLAIN QUERY PLAN "+query, (first["evaluation"],)))
        live = publication.prepare(*evaluate(2))
        publisher.publish(live)
        previous = publisher.training()
        assert previous.origins == {(SHORT, IDENTITY): first["proposals"][0]["id"], (LONG, IDENTITY): "p258"}
        db.execute("SAVEPOINT revoke")
        db.execute("INSERT INTO revoked_proposals SELECT id,'witness' FROM proposal_keys WHERE owner IS NOT NULL")
        db.trace(True)
        current = publisher.training()
        scans = [sql for sql in db.trace(False) if "LEFT JOIN audit_events o ON o.owner=p.owner" in sql]
        assert len(scans) == 1
        assert set(current.origins.values()) == {live["proposals"][0]["id"]}
        publisher.advance_training(previous)
        assert previous.origins == current.origins
        db.execute("ROLLBACK TO revoke")
        db.execute("RELEASE revoke")
        publisher.advance_training(previous)
        assert previous.origins == publisher.training().origins
        assert previous.origins[LONG, IDENTITY] == "p258"

        from oeis_learn import review
        db.execute("CREATE TABLE replay_inputs(id INTEGER PRIMARY KEY, config)")
        db.execute("""INSERT INTO replay_inputs VALUES(1,'{"rules":["new"]}')""")
        through = review.watermark(db)
        before = (through[0], 0, through[2], 0)
        db.trace(True)
        page = _native.review_page(db, "both", before, through, 64, None)
        query, = [q for q in db.trace(False) if "END AS eligible" in q]
        assert any("live_proposals" in row[-1] for row in db.execute(
            "EXPLAIN QUERY PLAN "+query, (1, 64, 0, 260, 64)))
        db.execute("DROP INDEX live_proposals")
        assert _native.review_page(db, "both", before, through, 64, None) == page


def test_repeated_reattestations_do_not_search_for_unrecorded_historical_membership(catalog, tmp_path):
    from fixtures.publication import evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = indexed_publisher(db, snapshot, False)
        db.trace(True)
        for cursor in range(1, 5):
            group, checks = evaluate(cursor, assignment=["80", str(cursor)])
            group.proposals[0]["solver"] = "reattest"
            publisher.publish(publication.prepare(group, checks))
        queries = db.trace(False)
        assert any("FROM learning_entries WHERE entry" in q for q in queries)
        assert not any("m.kind='first_historical'" in q for q in queries)
        assert db.execute("SELECT count(*) FROM membership_events WHERE kind='first_current'").fetchone() == (2,)
        publisher.publish(publication.prepare(*evaluate(5)))
        assert db.execute("SELECT count(*) FROM membership_events WHERE kind='first_historical'").fetchone() == (2,)


def test_publication_validates_selected_layout_once_per_delivery(catalog, tmp_path):
    from fixtures.publication import evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        owner = indexed_publisher(db, snapshot, True)
        batch = publication.prepare(*evaluate())
        for _ in range(2):
            db.trace(True)
            owner.publish(batch)
            checks = [sql for sql in db.trace(False) if "version FROM" in sql and "active_publication" in sql]
            assert len(checks) == 1
        before = owner.verify()
        for change in ("UPDATE active_publication SET version=1", "DROP TABLE active_publication"):
            db.execute("SAVEPOINT layout")
            db.execute(change)
            with pytest.raises((ValueError, sqlite3.DatabaseError)):
                owner.publish(batch)
            db.execute("ROLLBACK TO layout")
            db.execute("RELEASE layout")
            assert owner.verify() == before
