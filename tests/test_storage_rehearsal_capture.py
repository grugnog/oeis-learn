"""Exercise private sampling without access to an operator archive or accelerator."""

from contextlib import closing
import json
import sqlite3

import pytest

from fixtures import format6_cut
from fixtures.format6 import digest, encode, stopped, template_sample_size
from fixtures.seals import format6_rows
from fixtures.storage_oracle import inventory
from oeis_learn import archive_reader, format6
from scripts import profile_storage


def _keys(root, sample):
    with closing(archive_reader.immutable_image(root/str(sample["events"])/"source/archive.sqlite")) as db:
        return [set(r for r, in db.execute(sql)) for sql in (
            "SELECT rowid FROM clean_events", "SELECT id FROM clean_results", "SELECT digest FROM proposal_templates")]


def test_rehearsal_replays_the_documented_balanced_control():
    # The 2,048-event local calibration and holdout, without payloads or learner files.
    period = digest("balanced")[:32]
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE clean_events(result);
            CREATE INDEX clean_event_result ON clean_events(result);
            CREATE TABLE proposal_templates(period,digest,generation,PRIMARY KEY(period,digest)) WITHOUT ROWID;
        """)
        db.executemany("INSERT INTO clean_events VALUES(?)", ((i%1069+1,) for i in range(2048)))
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)",
                       ((period, digest(f"{period}/{i}")) for i in range(template_sample_size(2048))))
        db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 64)
        first, templates, _ = format6_cut._exclusions(db, period, 45, 1)
        assert (len(first), len(templates)) == (245, 455)
        results, templates, prior = format6_cut._exclusions(db, period, 45, 2)
        assert (len(results), len(templates)) == (245+611, 1037)
        assert prior == [
            dict(spread="9bcf486edcecfa11d4f32413ea6eaab1392fc39e96beb23882b47da350a679a9",
                 reuse="6bca1e6da96fc152c78321f5a594b3cd14a9cf6f2f5f791294fc9e985981b320"),
            dict(spread="5eae7c51b92958596ed897c5f4069214d17cce5fa4deb4ad3578f3af4c3bcbe7",
                 reuse="b36bb81be8aa7f7c7f8c22b873790bd79b360444f4341c41b176ff6fe9f2335f"),
        ]


def test_rehearsal_excludes_both_controls_and_copies_closed_nested_samples(catalog, tmp_path, monkeypatch):
    old = stopped(catalog, tmp_path, shared=130)
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("CREATE INDEX clean_event_result ON clean_events(result)")
        db.execute("UPDATE clean_events SET rowid=-3*rowid")
        db.execute("UPDATE clean_events SET rowid=-rowid")
        db.execute("CREATE UNIQUE INDEX template_keys ON proposal_templates(period,digest)")
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)",
                       (("private-period", f"{i:03x}"+"0"*61) for i in range(4096)))
        for field in ("counts", "summary"):
            db.execute(f"""UPDATE generations SET {field}=json_set({field},
                '$.random_proposals.distinct_canonical_submissions',4096) WHERE id=2""")
    (old.state/"model-00000002.pt").write_bytes(b"unread")
    before = inventory(tmp_path)
    assert format6_cut._PRIOR_SIZES == (256, 1024)
    monkeypatch.setattr(format6_cut, "_PRIOR_SIZES", (4, 8))
    calibration = format6_cut.capture(old.state, old.catalog, tmp_path/"first", size=4)
    held_out = format6_cut.capture(old.state, old.catalog, tmp_path/"second", size=8, held_out=True)
    a = _keys(tmp_path/"first", calibration["reuse"])
    b = _keys(tmp_path/"second", held_out["reuse"])
    assert all(x and y and x.isdisjoint(y) for x, y in zip(a, b, strict=True))
    excluded = [x | y for x, y in zip(a, b, strict=True)]
    root = tmp_path/"third"
    cuts = format6_cut.capture(old.state, old.catalog, root, size=16, rehearsal=True)
    assert cuts == format6_cut.capture(old.state, old.catalog, tmp_path/"repeat", size=16, rehearsal=True)
    assert set(cuts) == {"spread", "reuse"}
    population = cuts["spread"]["population"]
    learner = (old.state/"generation-00000002.pt").stat().st_size
    rollback = learner + 6 + sum((old.state/p).stat().st_size for p in ("archive.sqlite", "history/lineage.sqlite"))
    assert population == dict(events=130, results=64, templates=4096, rollback=rollback, learner=learner,
                              prompts=(old.catalog/"inventory.sqlite").stat().st_size)
    assert not any(secret in encode(cuts) for secret in (str(tmp_path), "A000001", "private-period", "(program"))
    spread = _keys(root, cuts["spread"])
    reuse = _keys(root, cuts["reuse"])
    assert spread[0] < reuse[0] and len(reuse[0]) <= 2*len(spread[0])
    assert spread[1] == reuse[1] and spread[2] < reuse[2]
    # The two seeks at 99 and 116 hit results selected by the held-out control.
    assert spread[0] == {3*i for i in (8, 14, 19, 26, 39, 46, 50, 62, 71, 78, 85, 97, 112, 124)}
    for name, keys in (("spread", spread), ("reuse", reuse)):
        sample = cuts[name]
        assert sample["rehearsal"] and sample["seed"] == 10075 and sample["requested"] == 16
        assert sample["calibration_rows"] == {k: v["sampled_rows"] for k, v in calibration.items()}
        assert sample["held_out_rows"] == {k: v["sampled_rows"] for k, v in held_out.items()}
        assert sample["publication"] == calibration[name]["publication"] == held_out[name]["publication"]
        for field, actual, previous in zip(("rows", "results", "templates"), keys, excluded, strict=True):
            assert actual and actual.isdisjoint(previous)
            assert sample[f"sampled_{field}"] == digest(encode(sorted(actual)))
            if field != "rows":
                assert sample[field] == len(actual) and sample[f"excluded_{field}"] == len(previous)
                assert sample[f"excluded_{field}_digest"] == digest(encode(sorted(previous)))
        path = root/str(sample["events"])/"source"
        source = profile_storage.format6_inventory(path)
        assert not source["graph"]["unreferenced"] and not source["graph"]["missing"]
        with closing(archive_reader.immutable_image(path/"archive.sqlite")) as db:
            receipt, _, _ = format6.publication(db)
            seal = digest(f'{format6.TRAINING_VERSION}/{receipt["checkpoint_digest"]}/{format6_rows(db)}')
            assert seal == source["training_seal"]
    assert {p: v for p, v in inventory(tmp_path).items() if p.startswith(("source/", "catalog/"))} == before


def test_rehearsal_never_backfills_from_an_earlier_sample(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    with pytest.raises(ValueError, match="no unused results"):
        format6_cut.capture(old.state, old.catalog, tmp_path/"empty", rehearsal=True)
    assert not (tmp_path/"empty").exists()
    with pytest.raises(ValueError, match="mutually exclusive"):
        format6_cut.capture(old.state, old.catalog, tmp_path/"invalid", held_out=True, rehearsal=True)
    monkeypatch.setattr(format6_cut, "_PRIOR_SIZES", (1, 2))
    root = tmp_path/"distinct"
    samples = format6_cut.capture(old.state, old.catalog, root, size=16384, rehearsal=True)
    assert set(samples) == {"spread"}
    sample = samples["spread"]
    assert _keys(root, sample)[0] == {2, 4, 5}
    assert sample["excluded_results"] == 2 and sample["population"]["templates"] == 0
    assert sample["templates"] == 0 and sample["largest_result_group"] == 1
    (old.state/"model-00000002.pt").symlink_to(old.state/"generation-00000002.pt")
    with pytest.raises(ValueError, match="indirect sample input"):
        format6_cut.capture(old.state, old.catalog, tmp_path/"redirect", rehearsal=True)


def test_rehearsal_refuses_overlap_and_repeated_template_scans(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    monkeypatch.setattr(format6_cut, "_PRIOR_SIZES", (1, 2))
    for source in (old.state, old.catalog):
        with pytest.raises(ValueError, match="disjoint"):
            format6_cut.capture(old.state, old.catalog, source/"private", rehearsal=True)
        assert not (source/"private").exists()
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("INSERT INTO proposal_templates VALUES('x',?,1)", ("a"*64,))
        db.execute("CREATE INDEX wrong ON proposal_templates(period,generation)")
    with pytest.raises(ValueError, match="template index"):
        format6_cut.capture(old.state, old.catalog, tmp_path/"unindexed", rehearsal=True)
    assert not (tmp_path/"unindexed").exists()
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db:
        db.execute("CREATE UNIQUE INDEX template_keys ON proposal_templates(period,digest)")
    population = {}
    with format6_cut.pinned(old.state, old.catalog, population=population):
        # A real format-6 publication can lack the summary counter.
        assert population["templates"] == 1


def test_catalog_dependencies_fit_small_sqlite_parameter_limits(catalog, tmp_path):
    targets = {f"A{i:06d}": [(0, 0), (1, i)] for i in range(1, 51)}
    original = catalog(targets)
    copy = tmp_path/"private"
    with closing(archive_reader.immutable_image(original/"inventory.sqlite")) as db:
        db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 12)
        format6_cut._catalog(original, db, copy, targets)
    with closing(archive_reader.immutable_image(copy/"inventory.sqlite")) as db:
        for aid, raw in db.execute("SELECT aid,result FROM processed"):
            path = json.loads(raw)["raw_path"]
            assert aid in targets and (copy/path).read_bytes() == (original/path).read_bytes()
        assert db.execute("SELECT count(*) FROM entries").fetchone() == (50,)
        assert db.execute("SELECT count(*) FROM processed").fetchone() == (50,)
