"""Recover known successes without reading held-out answers or fitting the stored binding."""

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from assessment.solver.cases import archive_cases, capture_cases

SQUARE = "(program (return (mul (param.get p0) (param.get p0))))"
LINEAR = "(program (return (add $index (param.get p0))))"


def database(root):
    (root / "history").mkdir()
    with closing(sqlite3.connect(root / "history/lineage.sqlite")) as history:
        history.execute("CREATE TABLE rewrites(id PRIMARY KEY, data)")
        raw = json.dumps(dict(original=dict(structure=SQUARE, assignment=["-3"]))).encode()
        key = hashlib.sha256(raw).hexdigest()
        history.execute("INSERT INTO rewrites VALUES(?,?)", (key, raw))
        history.commit()
    with closing(sqlite3.connect(root / "archive.sqlite")) as db:
        db.executescript("""
            PRAGMA user_version=6;
            CREATE TABLE info(key, value);
            INSERT INTO info VALUES ('head',1),('revision','demo');
            CREATE TABLE generations(id, format, summary);
            INSERT INTO generations VALUES (1,1,'{}'), (2,1,NULL);
            CREATE TABLE discovery_members(generation,entry,structure,audit_id);
            CREATE TABLE clean_events(id PRIMARY KEY, entry, generation, result, extra);
            CREATE TABLE clean_results(id INTEGER PRIMARY KEY, entry, prompt, program);
            CREATE TABLE clean_programs(id INTEGER PRIMARY KEY, assignment);
            CREATE TABLE clean_objects(id INTEGER PRIMARY KEY, value);
        """)
        for i, (source, values, assignment) in enumerate(
            [
                ("(program (return (int 9)))", ["9", "9"], []),
                (LINEAR, ["-1", "0"], ["0"]),
                ("(program (return $index))", ["-1", "0"], []),
                (LINEAR, ["2", "3"], ["3"]),
            ],
            1,
        ):
            gen, entry = 1 + (i == 4), f"A{i:06d}"
            extra = dict(rewrite=dict(history_ref=key)) if i == 1 else {}
            db.execute("INSERT INTO discovery_members VALUES(?,?,?,?)", (gen, entry, source, i))
            db.execute(
                "INSERT INTO clean_events VALUES(?,?,?,?,?)", (i, entry, gen, i, json.dumps(extra))
            )
            db.execute("INSERT INTO clean_results VALUES(?,?,?,?)", (i, entry, i, i))
            db.execute("INSERT INTO clean_programs VALUES(?,?)", (i, 10 + i))
            terms = list(zip(["-1", "0"], values, strict=True))
            db.executemany(
                "INSERT INTO clean_objects VALUES(?,?)",
                [(i, json.dumps(terms)), (10 + i, json.dumps(assignment))],
            )
        db.commit()


def test_database_original_template_and_current_published_only(tmp_path):
    database(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.sqlite")}
    cases, summary = archive_cases(tmp_path, 10)
    assert {c["structure"] for c in cases} == {SQUARE, LINEAR}
    assert summary["without_parameters"] == 1
    assert summary["published"] == summary["sampled"] == 3
    assert all("assignment" not in c and c["subset"] == [0, 1] for c in cases)
    assert archive_cases(tmp_path, 2) == archive_cases(tmp_path, 2)
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*.sqlite")}


def test_bad_archive_binding_does_not_become_a_known_success(tmp_path):
    database(tmp_path)
    with closing(sqlite3.connect(tmp_path / "archive.sqlite")) as db:
        db.execute("UPDATE clean_objects SET value='[\"13\"]' WHERE id=12")
        db.commit()
    with pytest.raises(ValueError, match="binding"):
        archive_cases(tmp_path, 10)


def test_captured_natural_subset_retries_stay_separate():
    request = dict(
        terms=[["-1", "9"], ["0", "9"]],
        structure=SQUARE,
        entry="A000001",
        subset=[1],
        id=0,
        revision="demo",
        skipped=False,
    )
    data = dict(
        revision="demo",
        fitting=dict(
            requests=[
                request,
                dict(request, id=1),
                dict(request, id=2, structure="(program (return $index))"),
            ]
        ),
    )
    cases, counts = capture_cases(data, 3)
    assert len(cases) == len({c["id"] for c in cases}) == 2
    assert all(c["subset"] == [1] for c in cases)
    assert counts["without_parameters"] == 1
    with pytest.raises(ValueError, match="revision"):
        capture_cases(dict(data, revision="other"), 3)


def test_archive_screen_counts_real_z3_wins(tmp_path):
    from assessment.short import guest, report
    from oeis_learn import _native

    if not hasattr(_native, "trial_fit"):
        pytest.skip("requires trial wheel")
    pytest.importorskip("cvc5")
    database(tmp_path)
    result = guest.solver(tmp_path, "archive", 10, tmp_path / "out")
    report._check(result)
    metrics = result["result"]
    assert metrics["known"] == 2
    assert metrics["first_pass"]["shared_time_ns"]["fast"]["n"] == 1
    assert metrics["arms"]["challenger"]["z3_wins"]["matched"] == 1
    assert metrics["arms"]["no_z3"]["z3_wins"]["matched"] == 0
    assert metrics["arms"]["reference"]["known_coverage"] == 1.0
