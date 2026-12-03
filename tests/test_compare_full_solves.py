import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare-full-solves.py"


@pytest.fixture
def state(tmp_path):
    root = tmp_path / "state #1"
    root.mkdir()
    with sqlite3.connect(root / "archive.sqlite") as db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE info(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO info VALUES ('head','45'), ('revision','lab');
            CREATE TABLE generations(id INTEGER PRIMARY KEY, summary TEXT);
            CREATE TABLE discoveries(revision,entry,structure,generation,kind,
                                     PRIMARY KEY(revision,entry,structure));
            CREATE INDEX discovery_generation ON discoveries(generation);
        """)
        for gen, size, solved, seconds in [(41, 8, 2, 180), (42, 16, 4, 3780),
                                          (43, 32, 5, 7380), (44, 16, 6, 9180), (46, 16, 9, 9300)]:
            summary = dict(solved_full=solved, elapsed_seconds=seconds, training_batch_size=size,
                           solver_workers=16, check_workers=8, proposal_batch_size=64)
            if gen == 44:
                summary["fast_workers"] = 2
            db.execute("INSERT INTO generations VALUES (?,?)", (gen, json.dumps(summary)))
        db.execute("INSERT INTO generations VALUES (45,NULL)")
        entries = [
            (40, "A000001"), (41, "A000009"),                         # Known at baseline.
            (42, "A000001"), (42, "A000002"), (42, "A000002"), (42, "A000003"),
            (43, "A000009"), (43, "A000002"), (43, "A000002"), (43, "A000004"),
            (44, "A000003"), (44, "A000004"), (44, "A000005"),
        ]
        db.executemany("INSERT INTO discoveries VALUES ('lab',?,?,?,'full')",
                       [(entry, str(i), gen) for i, (gen, entry) in enumerate(entries)])
        db.execute("INSERT INTO discoveries VALUES ('lab','A000008','s',42,'short')")
        db.execute("INSERT INTO discoveries VALUES ('other','A000004','s',41,'full')")
        db.execute("INSERT INTO discoveries VALUES ('other','A000006','s',43,'full')")
    return root


def run(state, *args):
    return subprocess.run([sys.executable, SCRIPT, state, *map(str, args)], capture_output=True, text=True)


def test_full_id_overlap_on_continuing_state(state):
    with sqlite3.connect(state / "archive.sqlite") as writer:
        # A live save is partway through publication. The host reader uses only completed saves.
        writer.execute("UPDATE generations SET summary='{}' WHERE id=45")
        result = run(state, 41)
        writer.rollback()
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["baseline_generation"] == 41
    rows = report["windows"]
    assert [(r["start_generation"], r["end_generation"], r["training_batch_size"]) for r in rows] == [
        (41, 42, 16), (42, 43, 32), (43, 44, 16)]
    assert [(r["new_full"], r["full_ids_unsolved_at_baseline"], r["full_ids_with_new_structures"])
            for r in rows] == [(2, 2, 3), (1, 2, 3), (1, 3, 3)]
    assert [r["repeat_ids_from_prior_windows"] for r in rows] == [[], ["A000002"], ["A000003", "A000004"]]
    assert rows[-1]["full_per_hour"] == 2 and rows[-1]["minutes"] == 30
    assert rows[0]["search_settings"]["fast_workers"] == 1
    assert rows[-1]["search_settings"] == dict(fast_workers=2, solver_workers=16, check_workers=8, proposal_batch_size=64)
    bounded = run(state, 41, 43)
    assert bounded.returncode == 0, bounded.stderr
    assert json.loads(bounded.stdout)["windows"] == rows[:2]


def test_requires_completed_windows_and_matching_counters(state):
    for bounds in [(41, 45), (41, 46), (43, 42), (41, 41)]:
        result = run(state, *bounds)
        assert result.returncode and "completed generation" in result.stderr and not result.stdout
    with sqlite3.connect(state / "archive.sqlite") as db:
        db.execute("DELETE FROM discoveries WHERE entry='A000003' AND generation=42")
    result = run(state, 41, 43)
    assert result.returncode and "disagree with checkpoint 42" in result.stderr and not result.stdout
