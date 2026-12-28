"""Check facts which must survive changes to the active publication."""

from contextlib import closing, ExitStack
from random import Random
from types import SimpleNamespace

import pytest

from fixtures.publication import BRANCH, LONG, SHORT, evaluated
from oeis_learn import _native, evidence_snapshots, migration, novelty, publication, review
from oeis_learn.obligations import WorkLedger
from test_native_convergence import _publication


def test_first_solve_is_independent_of_withdrawal_and_two_activations(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with ExitStack() as stack:
        def activate(epoch, source=None):
            db = stack.enter_context(closing(_native.Store(":memory:")))
            owner = publication.Publisher(db, snapshot, epoch=epoch)
            migration.create_history(db)
            if source:
                migration._historical_firsts(SimpleNamespace(db=source.db, publisher=source), db)
            return owner

        first = activate(1)
        winner, other = [first.publish(publication.prepare(*evaluate(i, assignment=["80", str(i)])))
                         for i in (1, 2)]
        first.publish(withdraw=winner.values())
        assert first.training().support[SHORT, BRANCH] == other[SHORT]
        first.publish(withdraw=other.values())
        assert not first.training().entry_ids
        second = activate(2, first)
        third = activate(3, second)
        assert set(third.db.execute("SELECT entry FROM historical_firsts")) == {(SHORT,), (LONG,)}
        third.publish(publication.prepare(*evaluate(3), epoch=3))
        for owner, historical, current in [(first, 2, 2), (second, 0, 0), (third, 0, 2)]:
            for kind, n in [("first_historical", historical), ("first_current", current)]:
                assert owner.db.execute("SELECT count(*) FROM membership_events WHERE kind=?", (kind,)).fetchone() == (n,)
        assert third.verify()
        prior = third.roots()
        third.db.execute("DELETE FROM historical_firsts")
        assert third.roots()["evidence"] != prior["evidence"]


def test_live_competition_and_withdrawals_seek_past_only_the_removed_winner(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = _publication(db, snapshot, True)
        db.trace(True)
        for i in range(10, 25):
            publisher.publish(publication.prepare(*evaluate(i, assignment=["80", str(i)])))
        admissions = db.trace(False)
        assert not any("ORDER BY c.assignment" in sql for sql in admissions)
        pairs = [sql for sql in admissions if "ORDER BY e.assignment" in sql]
        assert len(pairs) == 2*14 and all("v.id IN (+?,+?)" in sql for sql in pairs)
        keys = [key for key, in db.execute("""SELECT c.verdict FROM current_support c
            WHERE entry=? ORDER BY assignment""", (LONG,))]
        before = publisher.verify()
        db.execute("SAVEPOINT prefix")
        db.trace(True)
        _native.active_decodes(True)
        publisher.publish(withdraw=keys[10:])
        assert _native.active_decodes(False)[0] == 0
        assert not any("ORDER BY c.assignment" in sql for sql in db.trace(False))
        reselections = []
        for n in range(10):
            db.trace(True)
            _native.active_decodes(True)
            publisher.publish(withdraw=[keys[n]])
            decodes = _native.active_decodes(False)
            assert decodes[0] <= (9 if n == 0 else 0)
            reselections.extend(q for q in db.trace(False) if "ORDER BY c.assignment" in q)
            publisher.verify()
            assert publisher.training().support.get((LONG, BRANCH)) == (keys[n+1] if n < 9 else None)
        assert len(reselections) == 1
        db.execute("ROLLBACK TO prefix")
        db.execute("RELEASE prefix")
        assert publisher.verify() == before


def test_batch_freshness_groups_duplicate_draws_and_rechecks_revocations(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        owner = _publication(db, snapshot, True)
        from oeis_learn import compact
        from oeis_learn.tested import encode

        group, checks = evaluate()
        group.proposals[0]["solver"] = "reattest"
        predecessor = publication.prepare(group, checks)
        ids = owner.publish(predecessor)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("UPDATE proposal_keys SET owner=1")
        db.executemany("""INSERT INTO proposal_keys(id,target,profile,generation,owner)
            SELECT ?,target,profile,generation,? FROM proposal_keys WHERE owner=1""",
                       [(f"p{i}", i) for i in range(2, 259)])
        entries = [SHORT] + [f"B{i:06d}" for i in range(256)] + [LONG]
        db.executemany("""INSERT INTO audit_events VALUES(?,?,1,?,0,'reusable',0,20,1,0,1,1,NULL,?,1,1)""",
                       [(i, i.to_bytes(32), entry, i) for i, entry in enumerate(entries, 1)])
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
        _publication(db, "a"*64, True)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("""INSERT INTO audit_profiles VALUES(1,'legacy_cap','{"coverage":{"count":42}}')""")
        db.executemany("""INSERT INTO audit_events VALUES(?,?,1,?,1,'pending',0,20,1,0,1,1,NULL,NULL,1,1)""",
                       [(1, b"x"*32, SHORT), (2, b"y"*32, LONG)])
        review.index_history(db)
        db.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        novelty.install_index(db)
        novelty.import_templates(db, [("old", "a"*64, 8), ("live", "b"*64, 9)])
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


def test_packed_review_order_matches_both_modes_and_preserves_bounded_page_seeks():
    with closing(_native.Store(":memory:")) as db:
        _publication(db, "a"*64, True)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("""INSERT INTO audit_profiles VALUES(1,'legacy_cap','{"coverage":{"count":42}}'),
                     (2,'extension','{}'),(3,'short','{}')""")
        count = 8193
        data = [(i, ((47*i) % count).to_bytes(32), f"A{i%11:06d}", i%2, "reusable" if i%3 == 0 else "pending",
                 i if i%3 == 0 else None, 1+i%5%3) for i in range(1, count+1)]
        db.executemany("""INSERT INTO audit_events VALUES(?,?,1,?,?,?,0,20,1,0,1,1,NULL,?,?,1)""", data)
        db.trace(True)
        review.index_history(db)
        statements = db.trace(False)
        assert db.execute("SELECT count(*) FROM audit_order").fetchone()[0] <= (count*2)//128+2
        ranking, = [s for s in statements if "row_number() OVER" in s]
        plan = list(db.execute("EXPLAIN QUERY PLAN " + ranking))
        assert sum("USE TEMP B-TREE FOR ORDER BY" in r[-1] for r in plan) <= 2
        for operation in ("both", "qualify"):
            by_entry = {}
            for _, digest, entry, rep, status, _, profile in data:
                if operation == "qualify" and status == "reusable":
                    continue
                by_entry.setdefault(entry, []).append((profile, -rep, digest.hex()))
            expected = sorted((ordinal, priority, entry, digest) for entry, rows in by_entry.items()
                              for ordinal, (priority, _, digest) in enumerate(sorted(rows)))
            db.trace(True)
            first_page, _ = _native.review_page(db, operation, review.EMPTY, review.watermark(db), 64, None)
            queried = db.trace(False)
            assert [row[0] for row in first_page] == [row[-1] for row in expected[:64]]
            assert not any("row_number() OVER" in q or "json_array(rowid,id" in q for q in queried)
            assert [r[0] for r in review.sources(db, operation)] == [r[-1] for r in expected]


@pytest.mark.parametrize("rowid", [True, False])
def test_native_template_ranges_keep_exact_keys_and_resume_at_8192(rowid):
    import sqlite3

    key_rows = [("a", f"{i:064x}", 1+i%7) for i in range(8193)]
    key_rows.extend([("b", "a"*64+"\0extra", 1), ("c", "", 3), ("c", "b"*64, 9), ("c", "λ", 7)])
    with closing(_native.Store(":memory:")) as old, closing(_native.Store(":memory:")) as db:
        ddl = "" if rowid else ",PRIMARY KEY(period,digest)) WITHOUT ROWID"
        old.execute("CREATE TABLE proposal_templates(period TEXT,digest TEXT,generation INTEGER" + (ddl or ")"))
        old.executemany("INSERT INTO proposal_templates VALUES(?,?,?)", key_rows)
        old.execute("INSERT INTO proposal_templates VALUES('d','future',10)")
        old.trace(True)
        total = sum(novelty.template_term(period, key) for period, key, _ in key_rows if period == "a")
        saved = dict(template_period="a", template_count=8193, template_digest=novelty.commitment("a", 8193, total))
        result, coverage = novelty.verify_migration_templates(saved, old, 9)
        assert result == (8193, total)
        assert coverage == (len(key_rows), sum(len(p.encode())+len(k.encode()) for p, k, _ in key_rows))
        assert len([s for s in old.trace(False) if " FROM proposal_templates" in s]) == 1
        db.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        novelty.install_index(db)
        old.trace(True)
        pages = _native.TemplateRanges(old, 9)
        n, size = pages.read(8192)
        assert n == 8192 and size >= 32*8192
        db.execute("BEGIN")
        pages.write(db)
        db.execute("COMMIT")
        _native.verify_template_ranges(db, pages.summary())
        # On restart reauthenticate the durable prefix before any suffix writes.
        again = _native.TemplateRanges(old, 9)
        assert again.read(8192) == (n, size)
        _native.verify_template_ranges(db, again.summary())
        assert again.read(8192)[0] == len(key_rows)-8192
        db.execute("BEGIN")
        again.write(db)
        db.execute("COMMIT")
        assert again.read(8192) == (0, 0)
        _native.verify_template_ranges(db, again.summary())
        assert set(db.execute("SELECT period,digest,source_generation FROM template_history")) == set(key_rows)
        cuts = [s for s in old.trace(False) if " FROM proposal_templates" in s]
        assert 3 <= len(cuts) <= 4
        # A valid period id can span SQLite's entire signed rowid range.
        # Within a period, SQLite orders TEXT before BLOB keys.
        db.execute("PRAGMA foreign_keys=OFF")
        for period, replacement in (("a", 0), ("c", -(1 << 63))):
            key, = db.execute("SELECT id FROM template_periods WHERE name=?", (period,)).fetchone()
            db.execute("UPDATE template_keys SET period=? WHERE period=?", (replacement, key))
            db.execute("UPDATE template_periods SET id=? WHERE id=?", (replacement, key))
        db.execute("PRAGMA foreign_keys=ON")
        assert not list(db.execute("PRAGMA foreign_key_check"))
        assert {row for page in migration._key_pages(db, 1) for row in page} == set(key_rows)
        copied = _native.TemplateRanges(db, 1)
        while copied.read(128)[0]:
            pass
        assert copied.summary() == again.summary()
        if rowid:
            old.execute("INSERT INTO proposal_templates VALUES('c','λ',7)")
            duplicates = _native.TemplateRanges(old, 9)
            duplicates.read(8192)
            duplicates.read(8192)
            db.execute("BEGIN")
            db.execute("DELETE FROM template_keys")
            with pytest.raises(sqlite3.IntegrityError):
                duplicates.write(db)
            db.execute("ROLLBACK")


def test_changed_gap_before_save_keeps_the_previous_complete_continuation(catalog, tmp_path):
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({SHORT: [(n, n) for n in range(24)]})
    path = tmp_path/"resume"
    with CurrentArchive(root, path) as session:
        session.ledger.submit("work", b"version", [(0, 1)])
        session.ledger.update_load("work", [(0, b"page")], [], [(SHORT, 0, "blocked", b"xy")], 1, 1, "{}")
        session.db.execute("INSERT INTO visible_order(work,request,delta) VALUES('work',x'0102',x'0304')")
        session.publish({}, {}, lambda: 0)
        head = session.points.head
        session.db.execute("UPDATE work_gaps SET cursor=x'7878'")
        with pytest.raises(ValueError, match="continuation"):
            session.publish({}, {}, lambda: 1)
        assert session.points.head == head
    with CurrentArchive(root, path) as session:
        assert session.points.head == head
        assert session.db.execute("SELECT cursor FROM work_gaps").fetchone() == (b"xy",)
        lease = session.ledger.claim("retry")
        assert lease.work_id == "work"
        session.ledger.finish(lease)
        page = _native.delivery_page(session.db, 2)
        assert page.next(session.db) == (b"\1\2", b"\3\4")
        assert page.next(session.db) is None
        session.publish({}, {}, lambda: 2)
    with CurrentArchive(root, path) as session:
        assert session.ledger.claim("again") is None
        assert _native.delivery_page(session.db, 2).next(session.db) is None


def test_prepared_estimate_rejects_changed_ranks_and_prior_keys_before_successor(catalog, tmp_path):
    from fixtures.format6 import stopped

    old = stopped(catalog, tmp_path, optional=True)
    with migration._read(old.state) as source:
        traced = []
        source.db.set_trace_callback(traced.append)
        sample = migration.migration_capacity._sample(source, compact=True)
        assert (sample["templates"], sample["template_bytes"]) == source.template_census[-1]
        assert not any("proposal_templates" in q for q in traced)
    path = tmp_path/"installed"
    args = old.state, old.catalog, path
    options = dict(template_count="estimated", stage=tmp_path/"stage")
    prepared = migration.migrate(*args, **options)
    migration.migrate(*args, prepared["digest"], **options)
    for statement in ["UPDATE template_keys SET source_generation=33",
                      "UPDATE audit_order SET source=zeroblob(length(source)) WHERE qualify=0",
                      "DROP TABLE audit_rank_guard"]:
        with migration.CurrentArchive(old.catalog, path) as session:
            before = session.points.head
            session.db.execute(statement)
            summary = session.saved["summary"]
            with pytest.raises(ValueError, match="rank|template"):
                session.publish(session.saved["bundle"], summary, lambda: summary["elapsed_seconds"])
            assert session.points.head == before
    with migration.CurrentArchive(old.catalog, path) as session:
        assert session.generation == 1
        assert session.points.head["transition"] == prepared["storage"]["inventory"]["transition"]


def test_verified_projection_reuses_only_unchanged_expansions_on_the_same_cut(catalog, tmp_path):
    import sqlite3

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = _publication(db, snapshot, True)
        for cursor in range(1, 9):
            publisher.publish(publication.prepare(*evaluate(cursor)))
        db.trace(True)
        _native.active_decodes(True)
        roots = publisher.verify()
        wasm, offers, _, expanded = _native.active_decodes(False)
        statements = db.trace(False)
        assert wasm <= 1 and offers == 8 and expanded > 0
        assert sum("SELECT entry,structure,assignment,verdict FROM current_support" in q for q in statements) == 1
        assert roots == publisher.roots()
        # Cached object ids and unchanged digest columns do not prove bytes.
        db.execute("UPDATE evidence_objects SET payload=zeroblob(length(payload)) WHERE kind='wasm'")
        with pytest.raises((sqlite3.DatabaseError, ValueError)):
            publisher.verify()


def test_only_preguard_installations_can_reprove_legacy_review_orders():
    with closing(_native.Store(":memory:")) as db:
        _publication(db, "a"*64, True)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("""INSERT INTO audit_profiles VALUES(1,'legacy_cap','{"coverage":{"count":42}}')""")
        db.executemany("""INSERT INTO audit_events VALUES(?,?,1,?,1,'pending',0,20,1,0,1,1,NULL,NULL,1,1)""",
                       [(1, b"x"*32, SHORT), (2, b"y"*32, LONG)])
        review.index_history(db)
        for name, in db.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'invalidate_rank_*'"):
            db.execute(f'DROP TRIGGER "{name}"')
        db.executescript("""
            DROP TABLE audit_rank_guard;
            UPDATE audit_rank_cut SET version=1;
            DELETE FROM audit_order;
            INSERT INTO audit_order VALUES(0,1,1),(0,2,2),(1,1,1),(1,2,2);
            CREATE TABLE evidence_inventory(id INTEGER PRIMARY KEY, data BLOB);
            INSERT INTO evidence_inventory VALUES(1,CAST('{"imported":{}}' AS BLOB));
        """)
        with pytest.raises(ValueError, match="review ranks"):
            _native.transition_digest(db)
        db.execute("""UPDATE evidence_inventory SET data=CAST('{"events":2}' AS BLOB)""")
        assert _native.transition_digest(db)
        for mode in (0, 1):
            db.execute("SAVEPOINT corruption")
            db.execute("UPDATE audit_order SET source=3-source WHERE qualify=?", (mode,))
            with pytest.raises(ValueError, match="review ranks"):
                _native.transition_digest(db)
            db.execute("ROLLBACK TO corruption")
            db.execute("RELEASE corruption")
