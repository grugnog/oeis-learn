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
    assert "clean archive format 6" in capsys.readouterr().err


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
