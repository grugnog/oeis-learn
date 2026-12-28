"""Independent checks for compact reads, exact reporting and large runs."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from struct import pack

import pytest

from fixtures.format6 import SCHEMA
from fixtures.seals import format6_rows
from oeis_learn import _native, novelty
from oeis_learn.tested import encode


def test_stopped_native_seals_preserve_types_gaps_tails_and_admission_order(tmp_path):
    path = tmp_path / "space ? #.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO guests VALUES(?,?)", (b"\x00\xff", "☃"))
        db.execute("INSERT INTO rules VALUES(?,?,?)", ("snow", -(1 << 63), -0.25))
        db.executemany("INSERT INTO clean_objects VALUES(?,?,?)",
                       ((i*3 - 1, b"x", None) for i in range(16_384)))
        db.executemany("INSERT INTO clean_events(rowid,id,generation,representative) VALUES(?,?,?,?)",
                       [(50, "second", 1, 0), (-9, "first", 1, 1), (2, "future", 3, 1)])
        expected = format6_rows(db)
    order = sha256(b"/1/first/1").hexdigest()
    order = sha256(f"{order}/1/second/0".encode()).hexdigest()
    assert _native.legacy_seals(path, 1) == (expected, order)
    assert _native.legacy_seals(path, None) == (expected, None)
    assert list(tmp_path.iterdir()) == [path]
    path.with_name(path.name+"-wal").write_bytes(b"unfolded")
    with pytest.raises(ValueError, match="sidecar"):
        _native.legacy_seals(path, 1)


@pytest.mark.parametrize("compact", [False, True])
def test_exact_stream_above_spool_boundary_keeps_legacy_keys_and_seeds_atomically(compact):
    period = 'π"\n'
    keys = ["", "X"*64, '"\0\\\n', "Ω☃🜁", "\x7f", *(f"{i:064x}" for i in range(16_384))]
    total = sum(int.from_bytes(sha256(encode([period, key])).digest(), "big") for key in keys)
    expected = _native.TemplateVariety(period)
    for key in keys:
        expected.observe(key)
    saved = dict(template_period=period, template_count=len(keys),
                 template_digest=novelty.commitment(period, len(keys), total))
    with closing(_native.Store(":memory:")) as db:
        db.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        if compact:
            novelty.install_index(db)
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)", ((period, key) for key in keys))
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,?)", [(period, "future", 2), ("other", "key", 1)])
        seed = _native.TemplateVariety(period)
        db.trace(True)
        assert novelty.verify_templates(saved, db, 1, seed=seed) == (len(keys), total)
        scans = db.trace(False)
        assert len(scans) == 1 and seed.snapshot() == expected.snapshot()
        if compact:
            db.execute("UPDATE template_keys SET key='replacement' WHERE key=''")
        else:
            db.execute("UPDATE proposal_templates SET digest='replacement' WHERE digest=''")
        fresh = _native.TemplateVariety(period)
        empty = fresh.snapshot()
        with pytest.raises(ValueError, match="membership"):
            novelty.verify_templates(saved, db, 1, seed=fresh)
        assert fresh.snapshot() == empty


def test_exact_report_binds_counts_sample_version_and_method():
    observer = novelty.Novelty()
    saved, report = observer.snapshot(), observer.report()
    assert novelty.Novelty.restore(saved, report).snapshot() == saved
    assert novelty.Novelty.restore(saved, None).snapshot() == saved  # early producer
    for field, value in (("exact_repeats", 1), ("distinct_canonical_submissions", 1),
                         ("retained_contexts", 2), ("raw_draws", False), ("version", "later"),
                         ("estimated_canonical_submissions", 0), ("variety", {})):
        with pytest.raises(ValueError, match="proposal"):
            novelty.Novelty.restore(saved, dict(report, **{field: value}))
    del report["exact_repeats"]
    with pytest.raises(ValueError, match="proposal"):
        novelty.Novelty.restore(saved, report)


@pytest.mark.parametrize("count", [65_535, 65_536, 100_001])
def test_signed_position_runs_retain_small_tag_and_extend_long_tag(count):
    start = -32_768
    raw = encode(list(map(str, range(start, start+count))))
    packed = _native.pack_positions(raw)
    assert packed == (pack("<BqH", 1, start, count) if count <= 65_535 else pack("<BqI", 2, start, count))
    assert _native.position_run(packed) == (start, count)
    assert _native.unpack_positions(packed) == raw
    assert _native.unpack_positions(b"\0" + raw) == raw  # older large run


@pytest.mark.parametrize("start,count", [(0, 0), (0, 65_535), (2**63-1, 65_536), (0, 2**32-1)])
def test_bad_position_lengths_fail_before_materialization(start, count):
    for decoder in (_native.position_run, _native.unpack_positions):
        with pytest.raises(ValueError):
            decoder(pack("<BqI", 2, start, count))


def test_spill_remains_a_frozen_typed_snapshot_after_writes():
    with closing(_native.Store(":memory:")) as db:
        db.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, payload)")
        db.executemany("INSERT INTO items VALUES(?,?)",
                       ((i, "x"*2048 if i % 2 else b"x"*2048) for i in range(2400)))
        rows = db.execute("SELECT id,payload FROM items ORDER BY id")
        db.execute("DELETE FROM items")
        for i in range(2400):
            assert rows.fetchone() == (i, "x"*2048 if i % 2 else b"x"*2048)
        assert rows.fetchone() is None


def _publication(db, snapshot, compacted):
    from oeis_learn import compact, publication

    owner = publication.Publisher(db, snapshot)
    if compacted:
        with compact.publication_transaction(db):
            _native.create_evidence_store(db)
            db.execute("CREATE TABLE selection_history(proposal TEXT PRIMARY KEY,history TEXT)")
            compact.enable_active(db)
            _native.install_occurrences(db)
    db.execute("CREATE TABLE revoked_proposals(proposal TEXT PRIMARY KEY,witness TEXT)")
    return owner


@pytest.mark.parametrize("compacted", [False, True])
def test_listing_metadata_and_status_never_expand_unrelated_executables(catalog, tmp_path, compacted, monkeypatch):
    from types import SimpleNamespace
    from fixtures.publication import SHORT, LONG, evaluated
    from oeis_learn import listing, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = _publication(db, snapshot, compacted)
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
        _publication(db, "a"*64, False)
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
        _publication(db, "a"*64, True)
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


@pytest.mark.parametrize("independent", [False, True])
def test_many_rewrite_withdrawals_are_atomic_and_restores_skip_completed_repairs(
        catalog, tmp_path, monkeypatch, independent):
    from types import SimpleNamespace

    from fixtures.publication import SHORT, evaluated
    from oeis_learn import publication, rewrite_failures

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = _publication(db, snapshot, True)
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
    from fixtures.publication import SHORT, LONG, IDENTITY, evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = _publication(db, snapshot, True)
        group, checks = evaluate()
        group.proposals[0]["solver"] = "reattest"
        first = publication.prepare(group, checks)
        publisher.publish(first)
        # Projection fixture with 256 unrelated historical recipients
        # before LONG. Keep the actual verified recipient proofs.
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("UPDATE proposal_keys SET owner=1")
        db.executemany("""INSERT INTO proposal_keys(id,target,profile,generation,owner)
            SELECT ?,target,profile,generation,? FROM proposal_keys WHERE owner=1""",
                       [(f"p{i}", i) for i in range(2, 259)])
        entries = [SHORT] + [f"B{i:06d}" for i in range(256)] + [LONG]
        db.executemany("""INSERT INTO audit_events VALUES(?,?,1,?,0,'reusable',0,20,1,0,1,1,NULL,?,1,1)""",
                       [(i, i.to_bytes(32), entry, i) for i, entry in enumerate(entries, 1)])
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
        publisher = _publication(db, snapshot, False)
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
