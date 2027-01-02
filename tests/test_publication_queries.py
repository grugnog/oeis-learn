"""Projection, review ordering and occurrence seeks across publication layouts."""

import json
import sqlite3
from contextlib import closing, ExitStack
from types import SimpleNamespace

import pytest

from fixtures.publication import BRANCH, LONG, SHORT, evaluated, create_history, indexed_publisher
from oeis_learn import _native, migration, publication, review


@pytest.mark.parametrize("layout", ["plain", "compact", "without_partial_index"])
def test_live_occurrences_match_emitted_history_including_withdrawals(catalog, tmp_path, layout):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        owner = indexed_publisher(db, snapshot, layout != "plain")
        if layout == "without_partial_index":
            db.execute("DROP INDEX live_proposals")
        source = SimpleNamespace(db=db, publisher=owner)
        if layout != "plain":
            with pytest.raises(ValueError, match="missing installed evidence reader"):
                list(migration._active_events(source))
            # This fixture publishes only live proposals. Its sealed prefix is empty.
            source.evidence = SimpleNamespace(envelopes=lambda: iter(()))

        def check(n):
            emitted = list(migration._active_events(source))
            db.trace(True)
            assert _native.live_occurrences(db) == len(emitted) == n
            scanned, = [q for q in db.trace(False) if "recipient_verdicts" in q]
            plan = [row[-1] for row in db.execute("EXPLAIN QUERY PLAN " + scanned)]
            if layout != "plain":
                seek = "live_proposals" if layout == "compact" else "proposal_owner"
                assert any(seek in line for line in plan), plan
                assert "origin_summary" not in scanned and "fitted_proposals" not in scanned
            return emitted

        check(0)
        group, checks = evaluate()
        group.proposals[0]["solver"] = "reattest"
        ids = owner.publish(publication.prepare(group, checks))
        check(0)
        # Many live siblings share a verdict set. Re-attestation has no live
        # occurrence even when the historical owner column happens to be NULL.
        for i in range(2, 10):
            owner.publish(publication.prepare(*evaluate(i)))
        owner.publish(publication.prepare(*evaluate(10, assignment=["80", "1"])))
        check(9*len(ids))
        owner.publish(withdraw=[ids[SHORT]])
        assert sum(revoked for *_, revoked in check(9*len(ids))) == 8


def test_first_solve_is_independent_of_withdrawal_and_two_activations(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with ExitStack() as stack:
        def activate(epoch, source=None):
            db = stack.enter_context(closing(_native.Store(":memory:")))
            owner = publication.Publisher(db, snapshot, epoch=epoch)
            create_history(db)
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
        publisher = indexed_publisher(db, snapshot, True)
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


def test_packed_review_order_matches_both_modes_and_preserves_bounded_page_seeks():
    with closing(_native.Store(":memory:")) as db:
        indexed_publisher(db, "a"*64, True)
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


@pytest.mark.parametrize("compacted", [False, True])
def test_listing_metadata_and_status_never_expand_unrelated_executables(catalog, tmp_path, compacted, monkeypatch):
    from types import SimpleNamespace
    from fixtures.publication import SHORT, LONG, evaluated
    from oeis_learn import listing, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = indexed_publisher(db, snapshot, compacted)
        ids = publisher.publish(publication.prepare(*evaluate()))
        publisher.publish(publication.prepare(*evaluate(2, origin=LONG)))
        publisher.publish(publication.prepare(*evaluate(3, assignment=["80", "1"])))
        expected = publisher.verdict(ids[SHORT])
        args = SimpleNamespace(kind="sequences", format="jsonl", category="qualified", tier=None,
                               catalog=None, include_keyword=None, exclude_keyword=None, limit=1)
        calls = []
        original = _native.validate_assignment

        def counted(*values):
            calls.append(values)
            return original(*values)

        monkeypatch.setattr(_native, "validate_assignment", counted)
        db.trace(True)
        assert next(listing.sequence_rows(listing.program_rows(db, 1, args, None)))["program_count"] == 2
        assert list(listing.program_rows(db, 1, args, ["A999998"])) == []
        args.kind, args.format = "programs", "ids"
        assert [r["entry"] for r in listing.program_rows(db, 1, args, [SHORT])] == [SHORT, SHORT]
        assert not calls
        status = publisher.status_verdict(ids[SHORT])
        assert status["check"] == expected["check"]
        assert status["supporting_proposal"]["origin"] == expected["supporting_proposal"]["origin"]
        assert status["binding"] == {k: expected["binding"][k] for k in ("structure", "assignment")}
        queries = db.trace(False)
        assert not any("oeis_binding(" in q or "oeis_offer(" in q for q in queries)
        args.format = "jsonl"
        cursor = type(db.execute("SELECT 1"))
        fetchall = cursor.fetchall
        rows = []
        def count_page(page):
            result = fetchall(page)
            rows.append(len(result))
            return result

        monkeypatch.setattr(cursor, "fetchall", count_page)
        next(listing.program_rows(db, 1, args, None))
        assert len(calls) == 1
        assert rows == [1]


@pytest.mark.parametrize("page_size", [1, 64])
def test_review_pages_seek_partial_and_whole_origins_at_a_frozen_cut(page_size):
    from oeis_learn import review

    with closing(_native.Store(":memory:")) as db:
        indexed_publisher(db, "a"*64, False)
        db.executescript("""
            CREATE TABLE replay_inputs(id INTEGER PRIMARY KEY, config);
            INSERT INTO replay_inputs VALUES(1,'{"rules":["new"]}');
            INSERT INTO fitted_evaluations(id,revision,policy,rules,binding,target)
                VALUES('eval','rev','[]','[1,["old"]]','{"structure":"s","assignment":[]}', '[]');
        """)
        for n in range(75):
            solver = "reattest" if n < 72 else "fast"
            data = json.dumps(dict(solver=solver, rewrite=dict(original=True)))
            db.execute("INSERT INTO fitted_proposals VALUES(?,'eval',?)", (f"p{n}", data))
            db.execute("INSERT INTO origin_summary VALUES(?,?,?,'{}',0)", (f"p{n}", solver, "entry"))
        for n in range(70):
            db.execute("INSERT INTO recipient_sources VALUES(?,'[]','id')", (f"e{n}",))
            db.execute("""INSERT INTO recipient_verdicts VALUES(?,'eval',?,'p72','{"eligible":true}','sig')""",
                       (f"v{n}", f"e{n}"))
        through = review.watermark(db)
        db.execute("INSERT INTO fitted_proposals VALUES('late','eval',?)", (data,))
        db.execute("INSERT INTO origin_summary VALUES('late','fast','entry','{}',0)")
        for previous in [review.EMPTY, (0, 70, 0, 72)]:
            expected = [(x, y) for x in range(70) for y in (72, 73, 74)]
            if previous != review.EMPTY:
                expected.sort(key=lambda pair: pair[::-1])
            got, cursor = [], None
            for _ in range(1 + (len(expected) + 75) // page_size + 4):
                page, cursor = _native.review_page(db, "both", previous, through, page_size, cursor)
                got.extend(key for key, _, _ in page)
                if cursor is None:
                    break
            assert cursor is None and got == [f"current/v{x}/p{y}" for x, y in expected]


def test_preindexed_immutable_rank_cut_skips_view_rescan_and_detects_changes():
    from oeis_learn import review

    with closing(_native.Store(":memory:")) as db:
        indexed_publisher(db, "a"*64, True)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("""INSERT INTO audit_profiles VALUES(1,'legacy_cap','{"coverage":{"count":42}}')""")
        db.execute("""INSERT INTO audit_events VALUES(1,zeroblob(32),1,'A000001',1,
            'pending',0,20,1,0,1,1,NULL,NULL,1,1)""")
        review.index_history(db)
        db.trace(True)
        for _ in range(2):
            assert list(review.sources(db, "qualify")) == [("0"*64, "A000001", "pending")]
        assert not any("json_array(rowid,id" in sql for sql in db.trace(False))
        for table, change in (("audit_events", "matched=55"), ("audit_profiles", "reason='other'"),
                              ("audit_order", "source=67"), ("audit_rank_cut", "root=zeroblob(32)")):
            db.execute("SAVEPOINT damage")
            db.execute(f"UPDATE {table} SET {change}")
            with pytest.raises(sqlite3.DatabaseError):
                list(review.sources(db, "qualify"))
            db.execute("ROLLBACK TO damage")
            db.execute("RELEASE damage")


def test_cold_discovery_counts_seek_membership_without_a_full_spool():
    from oeis_learn.attribution import CurrentDiscovery

    with closing(_native.Store(":memory:")) as db:
        db.executescript("""
            CREATE TABLE recipient_verdicts(id PRIMARY KEY,entry,result);
            CREATE TABLE membership_events(verdict,kind,proposal);
            CREATE TABLE origin_summary(proposal PRIMARY KEY,solver,entry,tags);
            CREATE TABLE qualification_changes(key,n);
            CREATE TABLE discovery_totals(shapes,repeats);
            INSERT INTO discovery_totals VALUES(1,0);
            INSERT INTO recipient_verdicts VALUES(1,'A000001','{}');
            INSERT INTO origin_summary VALUES(1,'reattest','A000001','{}');
            INSERT INTO membership_events VALUES(1,'first_current',1);
            WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<8192)
                INSERT INTO membership_events SELECT 1,'alternative',1 FROM seq;
        """)
        reporter = CurrentDiscovery(db)
        db.trace(True)
        initial = reporter.report()
        reads = [q for q in db.trace(False) if "FROM membership_events m" in q]
        assert len(reads) == 34 and all("LIMIT 256" in q for q in reads)
        assert initial["inherited"] == 1 and initial["alternative"] == 8192
        assert reporter.report() == initial
        db.execute("INSERT INTO membership_events VALUES(1,'withdrawal',1)")
        assert reporter.report()["withdrawal"] == 1
