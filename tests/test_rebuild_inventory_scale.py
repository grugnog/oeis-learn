import json
import os
import sqlite3
from contextlib import closing

from oeis_learn.rebuild_inventory import inventory, publish_inputs, publish_receipt


def test_publish_individual_rows_above_sqlite_value_limit():
    # The larger setting exercises the workstation cardinality using synthetic,
    # already evaluated decisions. The default keeps the regular CPU gate fast.
    size = int(os.getenv("OEIS_TEST_REBUILD_ORIGINALS", "4096"))
    with closing(sqlite3.connect(":memory:")) as journal, closing(sqlite3.connect(":memory:")) as archive:
        journal.execute("PRAGMA temp_store=MEMORY")
        archive.execute("PRAGMA temp_store=MEMORY")
        journal.executescript("""
            CREATE TABLE inputs(id TEXT PRIMARY KEY, entry TEXT, generation INTEGER, decision TEXT,
                                data TEXT, representative TEXT);
            CREATE TABLE retries(id TEXT, data TEXT);
            CREATE INDEX retries_by_input ON retries(id);
            CREATE TABLE comparison_retries(id TEXT PRIMARY KEY);
        """)
        archive.executescript("""
            CREATE TABLE rebuild_receipts(generation INTEGER PRIMARY KEY,receipt TEXT,report TEXT);
            CREATE TABLE rebuild_inputs(generation INTEGER,id TEXT,entry TEXT,decision TEXT,
                representative TEXT,data TEXT,PRIMARY KEY(generation,id));
        """)
        archive.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16_384)
        journal.execute("""WITH RECURSIVE seq(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM seq WHERE x+1<?)
            INSERT INTO inputs SELECT printf('%064x',x),'A055642',1+(x%3),
            CASE x%64 WHEN 0 THEN 'representative' WHEN 1 THEN 'alias' ELSE 'unresolved' END,
            CASE WHEN x%64 < 2 THEN json_object('rule','saved','evidence',json_object(
                'structure',printf('template-%d',x/64),'executable',json_array(x/64),
                'qualification',json_object('band','20-99','matched',24,'stop_reason','source_end'),
                'rewrite',json_object('disposition','identical')))
                ELSE '{"detail":"missing source original"}' END,
            CASE WHEN x%64 < 2 THEN printf('%064x',x-x%64) END FROM seq""", (size,))
        receipt = {"generation": 3}
        import tracemalloc
        tracemalloc.start()
        report = inventory(journal, receipt)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert peak < 4 << 20
        winners, aliases = (size + 63) // 64, (size + 62) // 64
        assert "inputs" not in report and report["original_rows"] == size
        assert report["canonical_templates"] == report["distinct_fitted_programs"] == winners
        assert report["by_entry"]["A055642"]["dispositions"] == {
            "unresolved": size-winners-aliases, "alias": aliases, "representative": winners}
        def audit(rule, discovery, representative):
            assert rule == "saved"
            return ("active_audit" if representative else "published_audit"), discovery["structure"]
        publish_inputs(archive, journal, 1, audit)
        publish_receipt(archive, 1, receipt, report)
        archive.commit()
        stored, = archive.execute("SELECT report FROM rebuild_receipts").fetchone()
        assert len(stored) < 2048 and json.loads(stored) == report
        assert archive.execute("SELECT count(*),min(json_extract(data,'$.source_generation')),"
                               "max(json_extract(data,'$.source_generation')) FROM rebuild_inputs").fetchone() == (size, 1, 3)


def test_rotation_during_wal_capture(catalog, tmp_path, monkeypatch):
    from oeis_learn import archive_reader as ar
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(23)]})
    source, stage = tmp_path / "source", tmp_path / "stage"
    stage.mkdir()
    with Run(root, source, "cpu") as run:
        run.save()
        real = ar.publication
        raced = []
        def rotate(db, generation):
            result = real(db, generation)
            if not raced:
                raced.append(generation)
                run.save()
                path = source / result[2]
                if path.exists():
                    path.rename(tmp_path / "retired")
            return result
        monkeypatch.setattr(ar, "publication", rotate)
        with closing(ar.open_reader(source)) as db:
            receipt = ar.capture(db, source, stage, None)
            assert not db.in_transaction
        assert receipt["generation"] == 2 and raced == [1]
        with closing(sqlite3.connect(stage / "source.sqlite")) as db:
            assert ar.latest(db)[0] == 2
        from oeis_learn.state import load_checkpoint
        assert load_checkpoint(stage / "checkpoint.pt", receipt["checkpoint_digest"])["generation"] == 2


def test_remounted_history_missing_busy_corrupt_and_duplicate(tmp_path):
    import pytest
    from oeis_learn import compact
    from oeis_learn.rebuild_inventory import resolve_history
    early, late = [tmp_path / n for n in ("earlier", "later")]
    with closing(compact.Lineage(early)) as store:
        original = dict(entry="A000982", generation=3, disposition="agreement")
        ref = store.store(original)
        store.flush()
    with closing(compact.Lineage(late)) as store:
        store.store(dict(original, generation=52))
        store.flush()
    moved = tmp_path / "remounted"
    early.rename(moved)
    with pytest.raises(ValueError, match="missing"):
        resolve_history(ref, [late])
    with closing(sqlite3.connect(moved / "lineage.sqlite")) as db:
        db.execute("BEGIN EXCLUSIVE")
        with pytest.raises(ValueError, match="busy"):
            resolve_history(ref, [late, moved])
        db.rollback()
        assert resolve_history(ref, [late, moved]) == original
        db.execute("UPDATE rewrites SET data=x'00'")
        db.commit()
        with pytest.raises(ValueError, match="corrupt"):
            resolve_history(ref, [late, moved])


def test_recursive_conversion_and_cycle(tmp_path):
    import pytest
    from oeis_learn.rebuild_inventory import conversion_chain

    def publication(n):
        return dict(run_id="run", generation=n, checkpoint_digest=str(n))

    links = {3: 2, 2: 1}
    def previous(pin):
        n = links.get(pin["generation"])
        return publication(n) if n else None
    assert [p["generation"] for p in conversion_chain(publication(3), previous)] == [1, 2, 3]
    links[1] = 3
    with pytest.raises(ValueError, match="cycle"):
        list(conversion_chain(publication(3), previous))


def test_second_conversion_keeps_earlier_origin_and_later_visit(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.rebuild import rebuild
    from oeis_learn.clean_state import clean_state

    root = catalog({"A000982": [(i, i) for i in range(24)]})
    state = tmp_path / "source"
    with Run(root, state, "cpu") as run:
        prompt, = run.page()
        run.submit(prompt, "(program (return (add $index (int 0))))")
        run.drain(learn=False)
    expected = set()
    for n in (1, 2):
        forensic, clean, cold = (tmp_path / f"{name}-{n}" for name in ("stage", "packed", "cold"))
        result = rebuild(root, state, destination=forensic)
        identities = {r["input"] for r in result["inputs"]}
        assert expected < identities and len(identities) == n
        clean_state(root, forensic, clean, cold, original_state=state)
        with Run(root, clean, "cpu") as run:
            if n == 1:
                run.submit(prompt, "(program (return (mul (int 1) $index)))")
                run.drain(learn=False)
        moved = tmp_path / f"moved-{n}"
        cold.rename(moved)
        report = rebuild(root, clean, history_roots=[moved])
        assert identities <= {r["input"] for r in report["inputs"]}
        assert not report["dispositions"].get("unresolved")
        moved.rename(cold)
        expected, state = identities, clean


def test_group_repair_moves_a_winner_and_preserves_first_provenance():
    from oeis_learn.rebuild import group, initialize_groups, save_evaluation

    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE inputs(id TEXT PRIMARY KEY,entry,generation,decision,data,representative);
            CREATE TABLE comparison_retries(id TEXT PRIMARY KEY);
            CREATE TABLE retries(id,data);
            CREATE TABLE progress(stage,last_id,attempts,originals,unresolved,pending);
        """)
        initialize_groups(db)
        def add(key, ordinal, template, matched, rewrite="identical"):
            d = dict(structure=template, target=[], assignment=["1"], executable={},
                     qualification=dict(matched=matched, eligible=matched>=20, band="20-99",
                                        stop_reason="source_end"), rewrite=dict(disposition=rewrite))
            data = json.dumps(dict(evidence=d, rule="r", source_ordinal=ordinal))
            save_evaluation(db, (key, "A000001", 1, "reviewed", data, False, []))

        add("a", 2, "left", 30)
        add("z", 1, "left", 30, "rejected")
        add("b", 3, "right", 24)
        add("c", 4, "right", 10)
        group(db)
        def results():
            return db.execute("SELECT id,decision,representative FROM inputs ORDER BY id").fetchall()
        assert results() == [("a", "alias", "z"), ("b", "representative", "b"),
                             ("c", "partial", None), ("z", "original_fallback", "z")]
        add("z", 1, "right", 30)
        group(db)
        assert results() == [("a", "representative", "a"), ("b", "alias", "z"),
                             ("c", "partial", None), ("z", "representative", "z")]
        report = inventory(db, {})
        assert report["eligible_representatives"] == 2
        assert report["donors"] == report["sequences_solved"] == 1


def test_report_only_details_stream_to_disk_in_identity_order(tmp_path):
    import hashlib
    import tracemalloc
    with closing(sqlite3.connect(tmp_path / "journal")) as db:
        db.executescript("""CREATE TABLE inputs(id TEXT PRIMARY KEY,entry,generation,decision,data,representative);
            CREATE TABLE retries(id,data);
            CREATE TABLE comparison_retries(id);""")
        for size in (1200, 3600):
            db.executemany("INSERT INTO inputs VALUES(?,'A123456',1,'partial',?,NULL)",
                ((f"{i:06}", json.dumps(dict(rule="r", evidence=dict(structure=str(i),
                   executable=[i], qualification=dict(matched=1, stop_reason="mismatch", band=None),
                   rewrite=dict(original=str(i)+"x"*4096, disposition="identical")))))
                 for i in range(size-1, -1, -1)))
            tracemalloc.start()
            report = inventory(db, {}, details=True)
            json.dumps(report)
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            assert peak < 3 << 20 and "inputs" not in report
            ref = report["details"]
            with open(ref["path"], "rb") as stream:
                checksum = hashlib.sha256()
                for n, line in enumerate(stream):
                    checksum.update(line)
                    assert json.loads(line)["input"] == f"{n:06}"
            assert n+1 == ref["count"] == size
            assert checksum.hexdigest() == ref["sha256"]
            os.unlink(ref["path"])
            db.execute("DELETE FROM inputs")


def test_large_sample_uses_disk_and_matches_small_selection(tmp_path, monkeypatch):
    import oeis_learn.rebuild as module
    from types import SimpleNamespace
    monkeypatch.setattr(module, "inputs", lambda *a: ((f"{i:06}", "A000001", 1, None) for i in range(3600)))
    sources = [(SimpleNamespace(source_depth=0), None, 1, 0)]
    with closing(sqlite3.connect(tmp_path/"journal")) as db:
        chosen, info = module.population(sources, None, 1200, 7, db)
        small, _ = module.population(sources, None, 10, 7, db)
        assert not isinstance(chosen, set) and info["total"] == 1200
        assert all(key in chosen for key in small)
        assert sum(f"{i:06}" in chosen for i in range(3600)) == 1200
