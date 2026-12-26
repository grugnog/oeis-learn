"""Logical digests bind storage types, complete ordered blocks and the pinned transaction."""

from contextlib import closing
import json
import sqlite3

import pytest

from fixtures.format6 import SCHEMA
from fixtures.publication import SHORT, evaluated
from fixtures.seals import current_roots, format6_rows
from oeis_learn import _native, publication


def test_stopped_format6_seal_preserves_partial_and_complete_blocks():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        # Include row IDs outside the dense positive range and the same bytes as TEXT and BLOB.
        db.execute("INSERT INTO guests VALUES(?,?)", (b"snow", "☃"))
        db.execute("INSERT INTO rules VALUES(?,?,?)", ("snow", -(1 << 63), -0.25))
        previous = 0
        for size in (16_383, 16_384, 16_385, 32_769):
            db.executemany("INSERT INTO clean_objects VALUES(?,?,?)",
                           ((3*i+1, b"\x00\xff", None) for i in range(previous, size)))
            actual = _native.training_seal(db)
            assert actual == format6_rows(db)
            through = json.loads(actual)["clean_objects"]["through"]
            complete = size // 16_384 * 16_384
            assert through == (3*(complete-1)+1 if complete else -(1 << 63))
            assert db.in_transaction
            previous = size


def test_current_seals_match_typed_rows_and_independent_winners(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        owner = publication.Publisher(db, snapshot)
        assert owner.verify() == current_roots(db)
        proofs = owner.publish(publication.prepare(*evaluate()))
        before = owner.verify()
        assert before == current_roots(db)
        db.execute("SAVEPOINT edits")
        db.execute("UPDATE learning_use SET sampled_generation=?, applied_generation=?", (-(1 << 63), -0.25))
        assert owner.roots() == current_roots(db)
        assert owner.roots()["learning"] != before["learning"]
        db.execute("CREATE TABLE IF NOT EXISTS extension_observations(verdict TEXT PRIMARY KEY, observation TEXT)")
        db.execute("INSERT INTO extension_observations VALUES(?,?)", (proofs[SHORT], "snow ☃"))
        text = current_roots(db)
        assert owner.roots() == text
        db.execute("UPDATE extension_observations SET observation=?", ("snow ☃".encode(),))
        blob = current_roots(db)
        assert owner.roots() == blob and blob["evidence"] != text["evidence"]
        db.execute("CREATE TABLE verdict_supplements(verdict TEXT, digest TEXT, result TEXT)")
        assert owner.roots() == current_roots(db)
        assert owner.roots()["evidence"] != blob["evidence"]
        db.executemany("INSERT INTO verdict_supplements VALUES(?,?,?)",
                       [(proofs[SHORT], "z", b"\xff"), (proofs[SHORT], "a", "é")])
        assert owner.roots() == current_roots(db)
        db.execute("DELETE FROM current_examples WHERE entry=?", (SHORT,))
        assert owner.roots() == current_roots(db)
        assert _native.training_seal(db, scope="rebuild") == before["membership"]
        with pytest.raises(ValueError, match="rebuilt evidence"):
            owner.verify()
        assert db.in_transaction
        db.execute("ROLLBACK TO edits")
        db.execute("RELEASE edits")
        assert owner.verify() == before
