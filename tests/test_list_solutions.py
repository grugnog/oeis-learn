"""Read the compact archive through the public listing commands."""

import io
import json
import sqlite3
import sys
from contextlib import closing

import pytest

from oeis_learn import compact, qualification
from oeis_learn.cli import main


STRUCTURE = "(program (return (select (lt $index (int 0)) $index (param.get p0))))"
PREDICTION = {"index": "0", "value": "-" + "9" * 120}


@pytest.fixture
def saved(tmp_path):
    with closing(sqlite3.connect(tmp_path / "archive.sqlite")) as db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA user_version=6;
            CREATE TABLE info(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE generations(id INTEGER PRIMARY KEY,format INTEGER,bundle TEXT,digest TEXT,summary TEXT);
            INSERT INTO info VALUES('head','2'),('revision','pinned');
        """ + compact.SCHEMA)
        for gen in range(1, 5):
            status = dict(save_generation=gen, catalog_revision="pinned", run_id="test", model_version=1)
            db.execute("INSERT INTO generations VALUES(?,1,'bundle',?,?)",
                       (gen, "c" * 64, None if gen == 4 else json.dumps(status)))

        def add(aid, gen, key, matched, *, value="1", stop="source_end", prediction=None, held=None, legacy=False):
            held = max(0, matched - 20) if held is None else held
            band = qualification.band_for(matched)
            q = dict(eligible=bool(band and held and stop in ("cap", "source_end")), matched=matched,
                     band=band, held_out=held, stop_reason=stop,
                     source_id="git:main" if stop == "source_limited" or legacy else "sha256:pinned")
            if prediction is not None:
                q["possible_extension"] = prediction
            data = dict(assignment=[value], literals=[value], target=[], prompt=[], qualification=q)
            compact.put(db, qualification.AuditRow(key, gen, aid, STRUCTURE, "rule", b"wasm",
                                                   qualification.encode(data), 0))

        # Two bindings of one structure. Many audits can refer to the same bound result.
        add("A000001", 1, "first", 234)
        add("A000001", 1, "repeat", 234)
        add("A000001", 2, "new-probe", 234, prediction={"index": "0", "value": "1"})
        add("A000001", 2, "other-binding", 234, value=PREDICTION["value"], prediction=PREDICTION)
        add("A000002", 1, "below-band", 19, prediction={"index": "-14", "value": "-14"})
        add("A000003", 1, "main", 100, stop="source_limited")
        add("A000004", 1, "capped", 10001, stop="cap")
        add("A000005", 1, "failed", 999, stop="mismatch")
        add("A000006", 2, "qualified-only", 24)
        add("A000006", 2, "prediction-only", 24, value="2", held=0, prediction={"index": "0", "value": "2"})
        add("A000007", 2, "legacy-main", 100, legacy=True)
        add("A000008", 3, "beyond-head", 44)
        add("A000009", 4, "unfinished", 50)
        add("A000010", 2, "orphan", 24)
        db.execute("DELETE FROM clean_events WHERE id='orphan'")
        db.commit()
    return tmp_path


def invoke(state, kind, *args):
    return main(["list", kind, "--state", str(state), *args])


def json_rows(capsys, state, kind, *args):
    assert invoke(state, kind, "--format", "jsonl", *args) == 0
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_sequence_filters_and_generations(saved, capsys):
    rows = json_rows(capsys, saved, "sequences")
    assert [(r["entry"], r["tier"], r["program_count"]) for r in rows] == [
        ("A000001", "100-999", 2), ("A000004", "1000-10001", 1), ("A000006", "20-99", 1)]
    assert rows[0] == dict(generation=2, entry="A000001", tier="100-999", matched=234,
                           program_count=2, full_match=True, possible_extension=True)
    historical = json_rows(capsys, saved, "sequences", "--generation", "1", "--limit", "1")
    assert historical == [dict(rows[0], generation=1, program_count=1, possible_extension=False)]
    full = json_rows(capsys, saved, "sequences", "--category", "full-match")
    assert [r["entry"] for r in full] == ["A000001", "A000002", "A000003", "A000004", "A000006", "A000007"]
    assert [r["entry"] for r in full if r["tier"] is None] == ["A000002", "A000003", "A000007"]
    assert [r["entry"] for r in full if r["possible_extension"]] == ["A000001", "A000002", "A000006"]
    assert not json_rows(capsys, saved, "sequences", "--entry", "A000006",
                         "--category", "possible-extension", "--tier", "20-99")
    assert invoke(saved, "sequences", "--tier", "20-99", "--tier", "1000-10001", "--format", "ids") == 0
    assert capsys.readouterr().out.splitlines() == ["A000004", "A000006"]
    for gen in ("3", "4", "42"):
        assert invoke(saved, "sequences", "--generation", gen) != 0
        captured = capsys.readouterr()
        assert not captured.out and "completed publication" in captured.err


def test_bound_programs_keep_distinct_predictions_and_receipts(saved, capsys):
    args = ("--entry", "A000001", "--category", "full-match")
    rows = json_rows(capsys, saved, "programs", *args)
    assert [r["audit_id"] for r in rows] == ["new-probe", "other-binding"]
    assert [r["possible_extension"] for r in rows] == [{"index": "0", "value": "1"}, PREDICTION]
    for row in rows:
        assert row["audit_generation"] == row["generation"] == 2
        assert row["matched"] == 234 and row["tier"] == "100-999"
        assert row["assignment"] == [row["possible_extension"]["value"]]
        assert row["program"] == STRUCTURE.replace("(param.get p0)", f"(int {row['assignment'][0]})")
    assert json_rows(capsys, saved, "programs", *args, "--limit", "1") == rows[:1]
    previous, = json_rows(capsys, saved, "programs", *args, "--generation", "1")
    assert previous["audit_id"] == "first" and previous["possible_extension"] is None
    assert invoke(saved, "programs", *args, "--limit", "1") == 0
    table = capsys.readouterr().out
    assert rows[0]["program"] in table and "new-probe" in table
    short, = json_rows(capsys, saved, "programs", "--entry", "A000002", "--category", "possible-extension")
    assert short["tier"] is None and short["possible_extension"] == {"index": "-14", "value": "-14"}


def test_id_sources_and_empty_results(saved, capsys, monkeypatch):
    path = saved / "ids.txt"
    path.write_text("A000006\n\n A000001 \nA000001\n")
    assert invoke(saved, "sequences", "--ids-file", str(path), "--entry", "A000004", "--format", "ids") == 0
    assert capsys.readouterr().out.splitlines() == ["A000001", "A000004", "A000006"]
    monkeypatch.setattr(sys, "stdin", io.StringIO("A000001\nA000004\n"))
    assert invoke(saved, "sequences", "--ids-file", "-", "--limit", "1", "--format", "ids") == 0
    assert capsys.readouterr().out == "A000001\n"
    path.write_text("")
    assert not json_rows(capsys, saved, "sequences", "--ids-file", str(path))
    assert not json_rows(capsys, saved, "sequences", "--entry", "A999999")
    path.write_text("A000001\nA１２３４５６\n")
    assert invoke(saved, "sequences", "--ids-file", str(path)) != 0
    captured = capsys.readouterr()
    assert not captured.out and "ids.txt:2" in captured.err
    assert invoke(saved, "sequences", "--entry", "A12") != 0
    assert "A12" in capsys.readouterr().err


def test_id_lookup_uses_archive_indexes_and_skips_unpublished_rows(saved, capsys):
    from oeis_learn.listing import WITNESS, result_query

    with closing(sqlite3.connect(saved / "archive.sqlite")) as db:
        sql, args = result_query(["A000001", "A000004"], ["100-999"])
        plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + sql, args)]
        assert any("SEARCH r USING INDEX" in step and "entry=?" in step for step in plan)
        assert all("TEMP B-TREE" not in step for step in plan)
        witness = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + WITNESS, (1, 2))]
        assert any("SEARCH e USING INDEX clean_event_result" in step for step in witness)
        assert all("TEMP B-TREE" not in step for step in witness)
        db.execute("UPDATE generations SET summary=NULL WHERE id=1")
        db.commit()
    result = json_rows(capsys, saved, "sequences", "--category", "full-match")
    assert [r["entry"] for r in result] == ["A000001", "A000006", "A000007"]
    assert invoke(saved, "sequences", "--generation", "1") != 0
    assert "completed publication" in capsys.readouterr().err


def test_open_listing_keeps_its_snapshot_during_another_publication(saved, capsys, monkeypatch):
    from oeis_learn import listing

    render = listing.print_rows

    def after_publication(*args):
        with closing(sqlite3.connect(saved / "archive.sqlite", timeout=0)) as writer:
            writer.execute("UPDATE info SET value='3' WHERE key='head'")
            writer.commit()
        render(*args)

    with monkeypatch.context() as m:
        m.setattr(listing, "print_rows", after_publication)
        rows = json_rows(capsys, saved, "sequences")
    assert all(row["generation"] == 2 for row in rows)
    assert "A000008" not in {row["entry"] for row in rows}
    current, = json_rows(capsys, saved, "sequences", "--entry", "A000008")
    assert current["generation"] == 3


def test_unavailable_state_and_invalid_arguments(saved, tmp_path, capsys):
    missing = tmp_path / "missing"
    assert invoke(missing, "sequences") != 0 and not missing.exists()
    assert "unable to open" in capsys.readouterr().err
    for args in (("programs", "--format", "ids"), ("sequences", "--limit", "0"),
                 ("sequences", "--tier", "100+"), ("programs", "--category", "solved")):
        with pytest.raises(SystemExit) as error:
            invoke(saved, *args)
        assert error.value.code == 2
    with closing(sqlite3.connect(saved / "archive.sqlite")) as db:
        db.execute("PRAGMA user_version=5")
    assert invoke(saved, "sequences") != 0
    assert "unsupported archive format 5" in capsys.readouterr().err


def test_limit_finishes_its_group_without_decoding_later_entries(saved, capsys, monkeypatch):
    from oeis_learn import listing

    with closing(sqlite3.connect(saved / "archive.sqlite")) as db:
        later, = db.execute("SELECT verdict FROM clean_results WHERE entry='A000002'").fetchone()
    open_reader = listing.open_reader
    statements = []

    def traced(state):
        db = open_reader(state)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(listing, "open_reader", traced)
    first, = json_rows(capsys, saved, "sequences", "--category", "possible-extension", "--limit", "1")
    assert first["entry"] == "A000001" and first["program_count"] == 2
    assert f"SELECT value FROM clean_objects WHERE id={later}" not in statements

    statements.clear()
    assert invoke(saved, "sequences", "--entry", "A000001", "--format", "ids") == 0
    assert capsys.readouterr().out == "A000001\n"
    assert sum("SELECT e.rowid FROM clean_events" in sql for sql in statements) == 1


def scored_event(db, aid, structure, data, label):
    from oeis_learn import _native
    package = json.loads(_native.frozen_package(structure, data["assignment"]))
    wasm = bytes(package["wasm"])
    payload = qualification.encode(dict(data, storage_format=6, literals=package["literals"],
                                        target=json.loads(_native.tokens(structure)), label=label))
    key = qualification.identifier(aid, structure, "rule", wasm, payload)
    compact.put(db, qualification.AuditRow(key, 1, aid, structure, "rule", wasm, payload, 0))
    return key


@pytest.fixture
def scored(saved, catalog):
    from oeis_learn import _native

    ids = ["A000011", "A000012", "A000013", "A000014"]
    root = catalog({aid: [(i, i) for i in range(-2, 24)] for aid in ids}, revision="pinned")
    with sqlite3.connect(root / "inventory.sqlite") as db:
        for aid in ids[:3]:
            meta = json.dumps(dict(offset=-2, keywords=["nonn", "easy" if aid == ids[1] else "tabl"]))
            db.execute("UPDATE entries SET metadata=? WHERE aid=?", (meta, aid))
        db.execute("""UPDATE processed SET result=json_set(result,'$.metadata.keywords',json_array('easy'))
                      WHERE aid='A000013'""")
    reader = _native.CatalogReader(str(root))
    structure = "(program (return $index))"
    exe = _native.frozen_package(structure, [])
    with sqlite3.connect(saved / "archive.sqlite") as db:
        for aid in ids:
            q = json.loads(reader.qualify(aid, "pinned", exe, _native.guest_bytes()))
            q["possible_extension"] = dict(PREDICTION, index="24")
            for label in ("z", "a"):
                data = dict(qualification=q, assignment=[], literals=[], target=[],
                            prompt=json.loads(reader.prompt(aid))["terms"])
                scored_event(db, aid, structure, data, label)
    return saved, str(root)


@pytest.mark.parametrize("kind", ["programs", "sequences"])
def test_enrichment_combines_predicates_and_limits_after_ties(scored, capsys, kind):
    state, root = scored
    plain = json_rows(capsys, state, kind)
    args = ("--catalog", root, "--rank", "ratio", "--tier", "20-99", "--category", "possible-extension")
    rows = json_rows(capsys, state, kind, *args)
    assert [r["entry"] for r in rows] == [f"A{i:06}" for i in range(11, 15)]
    witness = rows[0].get("best_program", rows[0])
    assert len(witness["audit_id"]) == 64 and witness["program_bits"] == 24
    assert witness["possible_extension"] == dict(PREDICTION,index="24")
    assert witness["ratio"] == witness["magnitude_bits"] / 24
    assert witness["cost_version"] == "oeis-writer-bits/v1"
    assert json_rows(capsys, state, kind, *args, "--limit", "1", "--min-ratio", str(witness["ratio"]),
                     "--min-savings", str(witness["savings"])) == rows[:1]
    assert invoke(state, kind, "--format", "jsonl", *args, "--include-keyword", "NONN",
                  "--exclude-keyword", "easy") == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == rows[0]
    counts = json.loads(captured.err)
    assert counts["unknown"] == counts["conflicting"] == counts["selected"] == 1
    assert json_rows(capsys, state, kind) == plain
    assert not json_rows(capsys, state, kind, *args, "--entry", "A000006")


def test_keyword_only_and_invalid_requests(scored, capsys, tmp_path):
    state, root = scored
    assert invoke(state, "sequences", "--catalog", root, "--exclude-keyword", "easy", "--format", "ids") == 0
    assert capsys.readouterr().out == "A000011\n"
    for options in [("--rank", "ratio"), ("--catalog", root, "--include-keyword", "easy", "--exclude-keyword", "EASY"),
                    ("--catalog", root, "--min-ratio", "-1"), ("--catalog", root, "--min-savings", "nan")]:
        assert invoke(state, "programs", *options) != 0
        assert not capsys.readouterr().out
    (tmp_path / "catalog/snapshot.json").write_text('{"commit":"other"}')
    assert invoke(state, "sequences", "--catalog", root, "--rank", "savings") != 0
    assert not capsys.readouterr().out


def test_authenticated_matched_values_and_unbounded_magnitude(scored):
    from oeis_learn import _native
    from oeis_learn.catalog_build import pinned_keywords
    from oeis_learn.listing import magnitude

    _, root = scored
    reader = _native.CatalogReader(root)
    assert pinned_keywords(reader, "A000013") == ("conflicting", None)
    assert pinned_keywords(reader, "A000014") == ("unknown", None)
    exe = _native.frozen_package("(program (return $index))", [])
    q = json.loads(reader.qualify("A000011", "pinned", exe, _native.guest_bytes()))
    assert reader.matched_values("A000011", json.dumps(q)) == list(map(str, range(-2, 24)))
    for change in [dict(matched=25), dict(source_id="bad"), dict(entry="A000012"),
                   dict(checked_indices=q["checked_indices"][::-1]), dict(policy="future")]:
        with pytest.raises(ValueError):
            reader.matched_values("A000011", json.dumps(dict(q, **change)))
    assert magnitude(["-" + "9"*5000]) > 16000


@pytest.mark.parametrize("kind", ["programs", "sequences"])
def test_quickstart_long_join(saved, catalog, capsys, kind):
    from oeis_learn import _native

    aid = "A000016"
    root = catalog({aid: [(i, i) for i in range(1000)]}, revision="pinned")
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("""UPDATE entries SET metadata=json_set(metadata,'$.keywords',json_array('nonn'))""")
    reader = _native.CatalogReader(str(root))
    with sqlite3.connect(saved / "archive.sqlite") as db:
        ids = []
        for label, structure in [("short", "(program (return $index))"),
                                 ("long", "(program (return (add $index (int 0))))")]:
            q = json.loads(reader.qualify(aid, "pinned", _native.frozen_package(structure, []),
                                          _native.guest_bytes()))
            if label == "long":
                q["possible_extension"] = dict(PREDICTION, index="1000")
            data = dict(qualification=q, assignment=[], prompt=json.loads(reader.prompt(aid))["terms"])
            ids.append(scored_event(db, aid, structure, data, label))
    args = ("--generation", "2", "--catalog", str(root), "--tier", "1000-10001",
            "--exclude-keyword", "easy", "--min-ratio", "1", "--rank", "ratio", "--limit", "10")
    rows = json_rows(capsys, saved, kind, *args)
    assert [r.get("best_program", r)["audit_id"] for r in rows] == (
        ids[:1] if kind == "sequences" else ids)
    if kind == "sequences":
        assert rows[0]["possible_extension"] and rows[0]["program_count"] == 2
        assert rows[0]["best_program"]["possible_extension"] is None
    ratio = rows[0].get("best_program", rows[0])["ratio"]
    assert not json_rows(capsys, saved, kind, *args, "--min-ratio", str(ratio),
                         "--category", "possible-extension")


@pytest.mark.parametrize("kind", ["programs", "sequences"])
def test_ranked_cli_agrees_with_independent_catalog_join(scored, capsys, kind):
    state, root = scored
    # All four entries share a single index-returning program and identical
    # signed terms, hence equal costs and scores. Resolve ties from raw events.
    with closing(sqlite3.connect(state / "archive.sqlite")) as db:
        db.execute("ATTACH ? AS catalog", (root + "/inventory.sqlite",))
        expected = db.execute("""
            SELECT r.entry,r.program,min(e.id)
            FROM clean_events e JOIN clean_results r ON r.id=e.result
            JOIN generations g ON g.id=e.generation
            JOIN catalog.entries c ON c.aid=r.entry JOIN catalog.processed p USING(aid)
            WHERE g.summary IS NOT NULL AND g.id<=2 AND r.band='20-99'
              AND 'nonn' IN (SELECT value FROM json_each(c.metadata,'$.keywords'))
              AND coalesce(json_extract(p.result,'$.metadata.keywords'),
                           json_extract(c.metadata,'$.keywords'))=json_extract(c.metadata,'$.keywords')
            GROUP BY r.entry,r.program ORDER BY r.entry,r.program,min(e.id)
        """).fetchall()
    assert len(expected) == 2
    for metric in ("savings", "ratio"):
        for limit in (1, 2, 10):
            rows = json_rows(capsys, state, kind, "--catalog", root, "--include-keyword", "nonn",
                             "--rank", metric, "--tier", "20-99", "--limit", str(limit))
            witnesses = [r.get("best_program", r) for r in rows]
            assert [(w["entry"], w["program_id"], w["audit_id"]) for w in witnesses] == expected[:limit]


def test_unscored_audits_and_empty_results(scored, capsys):
    state, root = scored
    assert invoke(state, "programs", "--catalog", root, "--rank", "savings",
                  "--entry", "A000001", "--format", "jsonl") == 0
    out, err = capsys.readouterr()
    counts = json.loads(err)
    assert not out and counts["selected"] == counts["aligned"] == 0
    assert counts["unscored"] == {"invalid_verdict": 4}


def test_sequence_table_uses_the_scored_witness_not_the_group_prediction(scored, capsys):
    state, root = scored
    with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
        aid = "A000011"
        record = db.execute("SELECT payload FROM qualification_audits WHERE entry=? ORDER BY id", (aid,)).fetchone()
        data = json.loads(record[0])
        data["qualification"].pop("possible_extension")
        first, = db.execute("SELECT min(id) FROM clean_events WHERE entry=?", (aid,)).fetchone()
        for i in range(1000):
            best = scored_event(db, aid, "(program (return $index))", data, i)
            if best < first:
                break
    options = ("--catalog", root, "--entry", aid, "--rank", "savings")
    row, = json_rows(capsys, state, "sequences", *options)
    assert row["possible_extension"] and row["best_program"]["possible_extension"] is None
    assert invoke(state, "sequences", *options) == 0
    lines = capsys.readouterr().out.splitlines()
    assert best in lines[-1] and "26 source_end - -" in lines[-1]
    assert invoke(state, "sequences", *options, "--format", "ids") == 0
    assert capsys.readouterr().out.strip() == aid


@pytest.mark.parametrize("kind", ["sequences", "programs"])
def test_unlimited_ranked_output_is_streamed_and_limits_are_prefixes(scored, kind, monkeypatch):
    import tracemalloc
    from oeis_learn import listing, _native
    state, root = scored
    # Give each row a distinct binding. A large rendered witness must not be
    # retained in memory while computing the ordering.
    with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
        aid = "A000011"
        data = json.loads(db.execute("SELECT payload FROM qualification_audits WHERE entry=? ORDER BY id", (aid,)).fetchone()[0])
        for i in range(500):
            data.update(assignment=[str(i)], literals=[str(i)])
            scored_event(db, aid, STRUCTURE, data, i)
    validate = _native.validate_assignment
    monkeypatch.setattr(_native, "validate_assignment", lambda s,a: validate(s,a)+" " * 16000)
    keys = []
    def collect(kind, rows, *args):
        keys.extend(listing.rank_key(r, "ratio") for r in rows)
    monkeypatch.setattr(listing, "print_rows", collect)
    args = ("--catalog", root, "--rank", "ratio", "--tier", "20-99")
    tracemalloc.start()
    assert invoke(state, kind, *args) == 0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 4 << 20
    ordered = list(keys)
    assert ordered == sorted(ordered) and len(keys) == (504 if kind == "programs" else 4)
    for limit in (1, 3, 7):
        keys.clear()
        assert invoke(state, kind, *args, "--limit", str(limit)) == 0
        assert keys == ordered[:limit]


@pytest.mark.parametrize("kind", ["sequences","programs"])
@pytest.mark.parametrize("fault", ["band","assignment","broken"])
def test_listing_rejects_inconsistent_index_or_binding(scored, capsys, kind, fault):
    state, root = scored
    aid = "A000011"
    with sqlite3.connect(state/"archive.sqlite") as db:
        if fault == "band":
            db.execute("UPDATE clean_results SET band='100-999' WHERE entry=?", (aid,))
        elif fault == "assignment":
            data = json.loads(db.execute("SELECT payload FROM qualification_audits WHERE entry=?", (aid,)).fetchone()[0])
            db.execute("DELETE FROM clean_events WHERE entry=?", (aid,))
            data.update(assignment=["3"])
            for label in ("a", "b"):
                scored_event(db, aid, STRUCTURE, data, label)
            db.execute("UPDATE clean_programs SET assignment=? WHERE id IN "
                       "(SELECT program FROM clean_results JOIN clean_events ON result=clean_results.id "
                       "WHERE clean_events.entry=?)", (compact.intern(db,'["4"]'), aid))
        else:
            db.execute("DELETE FROM clean_results WHERE entry=?", (aid,))
    options = ("--entry", aid, "--tier", "100-999" if fault == "band" else "20-99")
    if fault == "band":
        assert invoke(state, kind, *options) != 0
        assert "inconsistent" in capsys.readouterr().err
    assert invoke(state, kind, *options, "--catalog", root, "--rank", "ratio", "--limit","1",
                  "--min-savings","-1000","--format","jsonl") == 0
    out, err = capsys.readouterr()
    assert not out and sum(json.loads(err)["unscored"].values()) == 2


def test_current_listing_uses_sealed_support_and_counts_entries_once(catalog, tmp_path, capsys):
    from fixtures.publication import LONG, SHORT, evaluated
    from oeis_learn import publication
    from oeis_learn.state import RecoveryPoints

    snapshot, evaluate = evaluated(catalog, tmp_path)
    state = tmp_path / "current"
    points = RecoveryPoints(state)
    with closing(sqlite3.connect(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(*evaluate()))
        more = publisher.publish(publication.prepare(*evaluate(2, assignment=["80", "1"])))
        before = qualification.current_progress(db, {"pairs": 180, "pending": 2})
        assert before["qualified_entries_by_band"] == {
            "20-99": 2, "100-999": 0, "1000-9999": 0, "10000-99999": 0, "100000+": 0}
        assert before["verification"]["first_current"] == 2 and before["verification"]["pairs"] == 180
        assert before["verification"]["losses"] == 0 and before["sequences_solved"] == 2

        def save():
            points.save(db, dict(configuration=dict(snapshot=snapshot["snapshot"]), roots=publisher.roots()), {})

        save()
        publisher.publish(withdraw=[ids[LONG]])
        assert qualification.current_progress(db, {})["verification"]["losses"] == 0
        publisher.publish(withdraw=[more[LONG]])
        after = qualification.current_progress(db, {})
        assert after["qualified_entries_by_band"]["20-99"] == 1 and after["verification"]["losses"] == 1
        assert after["verification"]["withdrawal"] == 2
        save()
        publisher.publish(withdraw=[ids[SHORT], more[SHORT]])  # unpublished tail

    latest, = json_rows(capsys, state, "sequences", "--tier", "20-99")
    assert latest["generation"] == 2 and latest["entry"] == SHORT and latest["matched"] == 20
    assert latest["program_count"] == 2 and latest["tier"] == "20-99"
    rows = json_rows(capsys, state, "programs", "--generation", "1", "--entry", LONG)
    assert {row["audit_id"] for row in rows} == {ids[LONG], more[LONG]}
    assert all(row["matched"] == 40 and row["qualification_policy"] == "oeis-original-pairs/v4" for row in rows)
    assert not json_rows(capsys, state, "sequences", "--tier", "100000+")
    assert invoke(state, "sequences", "--tier", "1000-10001") != 0
    assert "tier" in capsys.readouterr().err


def test_legacy_listing_rejects_original_only_tiers(saved, capsys):
    assert invoke(saved, "sequences", "--tier", "10000-99999") != 0
    assert "tier" in capsys.readouterr().err
