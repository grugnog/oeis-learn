"""Browse supported witnesses through a single sealed publication."""

import io
import json
import sqlite3
import sys
from contextlib import closing

import pytest

from fixtures.drivers import drain_checks
from oeis_learn import qualification
from oeis_learn.cli import main


def invoke(state, kind, *args):
    return main(["list", kind, "--state", str(state), *args])


def json_rows(capsys, state, kind, *args):
    assert invoke(state, kind, "--format", "jsonl", *args) == 0
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_current_listing_uses_sealed_support_and_counts_entries_once(catalog, tmp_path, capsys):
    from fixtures.publication import LONG, SHORT, evaluated
    from oeis_learn import publication
    from oeis_learn.state import RecoveryPoints

    snapshot, evaluate = evaluated(catalog, tmp_path)
    state = tmp_path / "current"
    points = RecoveryPoints(state)
    from oeis_learn import _native
    with closing(_native.Store(":memory:")) as db:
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

    with pytest.raises(SystemExit) as error:
        invoke(state, "sequences", "--tier", "1000-10001")
    assert error.value.code == 2


@pytest.fixture
def saved(catalog, tmp_path):
    from fixtures.publication import BRANCH
    from oeis_learn import attribution
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({f"A{i:06}": [(j, j) for j in range(-24, 0)] for i in range(1, 5)})
    with closing(sqlite3.connect(root / "inventory.sqlite")) as db, db:
        for i, word in enumerate(("easy", "tabl", "easy"), 1):
            metadata = json.dumps(dict(offset=-24, keywords=["nonn", word]))
            db.execute("UPDATE entries SET metadata=? WHERE aid=?", (metadata, f"A{i:06}"))
        # Conflicting and absent keywords must never satisfy a filter.
        db.execute("""UPDATE processed SET result=json_set(result,'$.metadata.keywords',json_array('tabl'))
                      WHERE aid='A000003'""")
    state = tmp_path / "state"
    with CurrentArchive(root, state) as archive:
        for i, value in enumerate(("1", "-" + "9" * 120), 1):
            archive.enqueue([dict(run="fixture", cursor=i, entry="A000001", solver="fast", model_version=1,
                                  policy="fixed", origin=attribution.origin("model"), rng_ref=str(i),
                                  structure=BRANCH, assignment=["0", value])])
            drain_checks(archive)
            archive.refresh()
            archive.publish({}, {}, lambda: 0)
    return state, root


def test_distinct_bindings_keep_their_predictions_and_receipts(saved, capsys):
    state, _ = saved
    options = ("--entry", "A000001", "--category", "possible-extension")
    rows = json_rows(capsys, state, "programs", *options)
    assert len({r["audit_id"] for r in rows}) == 2
    assert {r["possible_extension"]["value"] for r in rows} == {"1", "-" + "9" * 120}
    for row in rows:
        assert row["matched"] == 24 and row["tier"] == "20-99"
        assert row["possible_extension"] == {"index": "0", "value": row["assignment"][1]}
        assert row["assignment"][1] in row["program"]
    assert json_rows(capsys, state, "programs", *options, "--limit", "1") == rows[:1]
    old, = json_rows(capsys, state, "programs", *options, "--generation", "1")
    assert old["generation"] == 1 and old["assignment"] == ["0", "1"]
    assert invoke(state, "programs", *options, "--limit", "1") == 0
    table = capsys.readouterr().out
    assert rows[0]["audit_id"] in table and rows[0]["program"] in table
    sequence, = json_rows(capsys, state, "sequences", *options)
    assert sequence["program_count"] == 2 and sequence["possible_extension"]


def test_id_sources_filters_and_empty_results(saved, capsys, monkeypatch, tmp_path):
    state, root = saved
    ids = tmp_path / "ids"
    ids.write_text("A000003\n\nA000001\nA000003\n")
    assert invoke(state, "sequences", "--format", "ids", "--ids-file", str(ids), "--entry", "A000002",
                  "--tier", "20-99", "--tier", "100-999", "--limit", "2") == 0
    assert capsys.readouterr().out.splitlines() == ["A000001", "A000002"]
    monkeypatch.setattr(sys, "stdin", io.StringIO("A000002\n"))
    assert invoke(state, "sequences", "--format", "ids", "--ids-file", "-") == 0
    assert capsys.readouterr().out == "A000002\n"
    assert not json_rows(capsys, state, "programs", "--entry", "A000099")
    args = ("--catalog", str(root), "--include-keyword", "NONN", "--exclude-keyword", "tabl")
    row, = json_rows(capsys, state, "sequences", *args)
    assert row["entry"] == "A000001"
    assert invoke(state, "programs", *args, "--exclude-keyword", "nonn") != 0
    assert "contradictory" in capsys.readouterr().err
    assert invoke(state, "programs", "--include-keyword", "easy") != 0
    assert "--catalog" in capsys.readouterr().err
    ids.write_text("A000001\nA42\n")
    assert invoke(state, "programs", "--ids-file", str(ids)) != 0
    assert f"{ids}:2" in capsys.readouterr().err
    assert invoke(state, "sequences", "--generation", "3") != 0
    assert not capsys.readouterr().out


def test_listing_rejects_missing_or_modified_work(tmp_path, saved, capsys):
    from oeis_learn.state import RecoveryPoints

    state, _ = saved
    missing = tmp_path / "missing"
    assert invoke(missing, "sequences") != 0 and not missing.exists()
    points = RecoveryPoints(state)
    record, _ = points.record(2)
    (points.root / record["work"]).write_bytes(b"torn")
    assert invoke(state, "programs", "--generation", "2") != 0
    assert "corrupt work segment" in capsys.readouterr().err
    assert all(r["generation"] == 1 for r in json_rows(capsys, state, "sequences"))
