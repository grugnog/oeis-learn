"""Logical digests bind storage types, complete ordered blocks and the pinned transaction."""

from contextlib import closing

import pytest

from fixtures.publication import SHORT, evaluated
from fixtures.seals import current_roots
from oeis_learn import _native, publication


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
