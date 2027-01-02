"""Exact template commitments, transition proofs and sampling after import."""

from contextlib import closing
from hashlib import sha256
from types import SimpleNamespace

import pytest

from fixtures.publication import SHORT
from fixtures.storage_variety import import_templates
from oeis_learn import _native, migration, novelty, migration_capacity, migration_source
from oeis_learn.tested import encode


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


def test_native_template_ranges_keep_exact_keys_and_resume_at_8192():
    import sqlite3

    key_rows = [("a", f"{i:064x}", 1+i%7) for i in range(8193)]
    key_rows.extend([("b", "a"*64+"\0extra", 1), ("c", "", 3), ("c", "b"*64, 9), ("c", "λ", 7)])
    with closing(_native.Store(":memory:")) as old, closing(_native.Store(":memory:")) as db:
        old.execute("CREATE TABLE proposal_templates(period TEXT,digest TEXT,generation INTEGER)")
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
        copied = _native.TemplateRanges(db, 1)
        while copied.read(128)[0]:
            pass
        assert copied.summary() == again.summary()
        old.execute("INSERT INTO proposal_templates VALUES('c','λ',7)")
        duplicates = _native.TemplateRanges(old, 9)
        duplicates.read(8192)
        duplicates.read(8192)
        db.execute("BEGIN")
        db.execute("DELETE FROM template_keys")
        with pytest.raises(sqlite3.IntegrityError):
            duplicates.write(db)
        db.execute("ROLLBACK")


def test_compact_template_transition_scans_once_and_reuses_only_the_same_cut():
    period = "π\0live"
    records = [(period, "f"*64, 7), (period, "AB\0cd", 2), ("older", "λ", 1)]
    with closing(_native.Store(":memory:")) as db:
        db.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        novelty.install_index(db)
        import_templates(db, records)
        baseline = _native.transition_digest(db)
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,?)",
                       [(period, "tail", 2), (period, "future", 3)])
        terms = ["f"*64, "AB\0cd", "tail"]
        total = sum(novelty.template_term(period, key) for key in terms)
        saved = dict(novelty.Novelty().snapshot(), template_period=period, template_count=3,
                     template_digest=novelty.commitment(period, 3, total))
        census = (4, sum(len(p.encode())+len(k.encode()) for p, k, _ in [*records, (period, "tail", 2)]))
        observer = novelty.Novelty(saved)
        db.trace(True)
        transition, proof = novelty.transition_templates(db, saved, 2)
        observer.attach(SimpleNamespace(db=db, generation=2), proof=proof)
        assert transition == baseline and proof[-1] == census
        assert (observer.template_count, observer.template_sum) == (3, total)
        statements = db.trace(False)
        scans = [q for q in statements if "FROM template_keys" in q]
        assert len(scans) == 1
        assert not any("proposal_templates" in q or "hex(" in q for q in statements)
        assert not any("TEMP B-TREE" in line for *_, line in db.execute("EXPLAIN QUERY PLAN "+scans[0]))
        db.trace(True)
        assert novelty.verify_migration_templates(saved, db, 2) == ((3, total), census)
        assert novelty.verify_templates(saved, db, 2) == (3, total)
        reads = db.trace(False)
        assert not any("proposal_templates" in q or "hex(" in q for q in reads)
        assert any("SEARCH" in r[-1] and "PRIMARY KEY (period=?)" in r[-1]
                   for r in db.execute("EXPLAIN QUERY PLAN "+reads[-1], (period, 2)))
        db.execute("UPDATE template_keys SET key='new' WHERE key='tail'")
        with pytest.raises(ValueError, match="membership"):
            observer.attach(SimpleNamespace(db=db, generation=2), proof=proof)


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
    from fixtures.activation import stopped

    old = stopped(catalog, tmp_path, templates=True)
    with migration_source.read(old.state, template_count="estimated") as source:
        source.db.trace(True)
        sample = migration_capacity._sample(source)
        assert sample["templates"] == 3
        assert (sample["templates"], sample["template_bytes"]) == source.template_census[-1]
        assert not any("proposal_templates" in q for q in source.db.trace(False))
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
