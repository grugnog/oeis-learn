"""Live length summaries must agree with all surviving qualification evidence."""

import json
from contextlib import closing

from fixtures.publication import LONG, SHORT, evaluated
from oeis_learn import _native, compact, evaluation, publication, qualification


def test_lengths_follow_nonwinning_supports_and_atomic_band_changes():
    # Isolate reporting from verification. Exercise different extrema for one
    # entry even when the winning structure and its evidence never change.
    with closing(_native.Store(":memory:")) as db:
        db.executescript(compact.CURRENT_SCHEMA)
        db.executemany("INSERT INTO recipient_sources VALUES(?,'[]','{}')", [("A",), ("B",)])

        def add(entry, verdict, matched, held, *, eligible=True):
            binding = json.dumps(dict(structure="s", assignment=verdict))
            result = json.dumps(dict(matched=matched, held_out=held, eligible=eligible))
            db.execute("""INSERT INTO fitted_evaluations(id,revision,policy,rules,binding,target)
                          VALUES(?,'v','p','r',?,'t')""", (verdict, binding))
            db.execute("INSERT INTO fitted_proposals VALUES(?,?,'{}')", (verdict, verdict))
            db.execute("INSERT INTO recipient_verdicts VALUES(?,?,?,?,?,'d')",
                       (verdict, verdict, entry, verdict, result))
            if eligible:
                first = db.execute("INSERT OR IGNORE INTO current_examples VALUES(?,'s',?)",
                                   (entry, verdict)).rowcount
                db.execute("INSERT INTO membership_events VALUES(?,?,?,1)",
                           (verdict, "first_current" if first else "alternative", verdict))

        def withdraw(*ids):
            for verdict in ids:
                db.execute("INSERT INTO membership_events VALUES(?,'withdrawal',?,1)", (verdict, verdict))
                db.execute("DELETE FROM current_examples WHERE verdict=?", (verdict,))

        def check(lengths, **changes):
            oracle = {}
            for entry, raw in db.execute("""SELECT c.entry,v.result FROM current_support c
                                             JOIN recipient_verdicts v ON v.id=c.verdict"""):
                row = json.loads(raw)
                n, h = oracle.get(entry, (0, 0))
                oracle[entry] = max(n, row["matched"]), max(h, row["held_out"])
            assert {e: (n, h) for e, n, h in qualification.current_lengths(db, ["A", "B"])} == lengths == oracle
            assert dict(db.execute("SELECT * FROM qualification_changes")) == changes

        add("A", "a", 99, 72)
        add("A", "b", 10000, 1)
        add("A", "c", 80, 73)
        add("B", "d", 20, 1)
        check({"A": (10000, 73), "B": (20, 1)})
        with compact.publication_transaction(db), qualification.track_bands(db, ["A", "A", "B"]):
            withdraw("b")
            add("B", "e", 10000, 2)
            add("A", "x", 100000, 90000, eligible=False)
        check({"A": (99, 73), "B": (10000, 2)}, reclassifications=2)
        db.execute("BEGIN")
        with compact.publication_transaction(db), qualification.track_bands(db, ["A", "B"]):
            withdraw("c", "e", "d")
        check({"A": (99, 72)}, losses=1, reclassifications=2)
        db.execute("ROLLBACK")
        check({"A": (99, 73), "B": (10000, 2)}, reclassifications=2)
        with compact.publication_transaction(db), qualification.track_bands(db, ["A", "B"]):
            withdraw("c", "e", "d")
            add("B", "f", 10001, 5)
        check({"A": (99, 72), "B": (10001, 5)}, reclassifications=2)
        moves = 2
        for n in (100, 999, 1000, 9999, 10000, 99999, 100000):
            with compact.publication_transaction(db), qualification.track_bands(db, ["A"]):
                add("A", str(n), n, n - 20)
            moves += n in (100, 1000, 10000, 100000)
            check({"A": (n, n - 20), "B": (10001, 5)}, reclassifications=moves)


def test_archive_reuses_lengths_across_publishers_and_rebuilds_after_install(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    batch = publication.prepare(group, checks)
    branch = publication.prepare(*evaluate(2, assignment=["80", "2"]))
    replay = tmp_path / "saved.sqlite"
    with closing(_native.Store(":memory:")) as db:
        owner = publication.Publisher(db, snapshot)
        archive = evaluation.CurrentArchive.__new__(evaluation.CurrentArchive)
        archive.db, archive.publisher, archive.view = db, owner, None
        archive.refresh()
        ids = owner.publish(batch)
        archive.refresh()
        prior = archive.lengths.copy()
        second = publication.Publisher(db, snapshot)
        db.trace(True)
        second.publish(branch)
        archive.refresh()
        assert second.publish(batch) == ids
        sql = " ".join(db.trace(False)).lower()
        assert "max(json_extract(v.result" not in sql
        assert archive.lengths == prior and archive.verified_structures == 4
        assert archive.reserved == sum(held for _, held in prior.values())
        second.publish(withdraw=[ids[SHORT]])
        archive.refresh()
        assert archive.lengths == prior
        with closing(_native.Store(":memory:")) as replacement:
            copy = publication.Publisher(replacement, snapshot)
            other = copy.publish(batch)
            others = copy.publish(branch)
            copy.publish(withdraw=[other[SHORT], others[SHORT]])
            assert copy.generation == owner.generation
            db.restore_from(replacement)
        assert list(qualification.current_lengths(db, [SHORT, LONG])) == [(LONG, *prior[LONG])]
        archive.view = None
        archive.refresh()
        assert archive.lengths == {LONG: prior[LONG]}
        assert archive.short == 1 and archive.full == 0 and archive.reserved == prior[LONG][1]
        assert owner.verify() == owner.roots()
        saved_bands = archive.bands.copy()
        db.backup_to(replay)
        # A contradictory report withdraws the last active support just once.
        owner.publish(withdraw=[others[LONG]])
        contrary = dict(checks[LONG], source_end=False, eligible=False, weight=0.0,
                        matched=21, held_out=1, executed=22, stop_reason="mismatch",
                        first_failure=dict(ordinal=21, index="21", expected="21", actual="-1", error=None))
        qualification.attest(group, LONG, contrary)
        conflict = publication.prepare(group, {LONG: contrary})
        owner.publish(conflict)
        owner.publish(conflict)
        archive.refresh()
        assert archive.lengths == {} and archive.reserved == 0
        assert dict(db.execute("SELECT * FROM qualification_changes")) == {"losses": 2}
    with closing(_native.Store(replay, readonly=True, immutable=True)) as db:
        assert qualification.current_progress(db, {})["qualified_entries_by_band"] == saved_bands
        assert not db.execute("SELECT 1 FROM sqlite_temp_schema").fetchone()
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='qualification_lengths'").fetchone()
    with closing(_native.Store(replay)) as db:
        restored = publication.Publisher(db, snapshot)
        assert list(qualification.current_lengths(db, [SHORT, LONG])) == [(LONG, *prior[LONG])]
        restored.publish(withdraw=[ids[LONG], others[LONG]])
        assert not list(qualification.current_lengths(db, [SHORT, LONG]))
        assert dict(db.execute("SELECT * FROM qualification_changes")) == {"losses": 2}
