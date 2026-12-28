"""Admission, interruption, order and proof boundaries for the workstation screen."""
import json
import zipfile

import pytest

from scripts import storage_checkers as study


def test_positions_are_paired_and_exclude_startup_and_flush():
    assert study.ORDER == (1, 2, 4, 8, 8, 4, 2, 1)
    commits = [dict(events=n, seconds=t) for n, t in [(10, 11), (10, 1), (10, 1), (4, 4)]]
    assert study.rates(commits) == dict(interior=10, early=10, late=10, events=20)
    assert study.rates(commits[:2])["interior"] is None
    with pytest.raises(ValueError):
        study.rates([dict(events=0, seconds=1)])
    arms = [dict(workers=n, work="a", rates=dict(interior=100*n), preview_s=5/n) for n in study.ORDER]
    assert study.compare(arms)["fastest_interior"] == 8
    arms[-1]["work"] = "wrong"
    with pytest.raises(ValueError, match="unmatched"):
        study.compare(arms)


def test_checkers_resume_is_bound_to_cut_and_workspace(tmp_path):
    path = tmp_path/"review.zip"
    pins = dict(build="a", source="b")
    result = study.start(tmp_path, pins, False)
    result["phase"] = "full read-only preflight"
    study.save(tmp_path, result)
    assert study.start(tmp_path, pins, True) == result
    with pytest.raises(ValueError, match="changed"):
        study.start(tmp_path, dict(pins, build="different"), True)
    with zipfile.ZipFile(path) as z:
        assert json.loads(z.read("checks.json"))["status"] == "running"
    path.write_bytes(b"unrelated")
    with pytest.raises(ValueError, match="review"):
        study.save(tmp_path, result)
    assert path.read_bytes() == b"unrelated"


@pytest.mark.parametrize("workers", [1, 2])
def test_actual_checker_preview(stopped_publication, tmp_path, workers):
    pytest.importorskip("pyarrow")
    old = stopped_publication
    count = 5
    control = study.pilot.streamed_control(old.state.parent, count)
    row = study.preview(old.state.parent, count, workers, control)
    assert row["workers"] == workers and row["work"] == study.fingerprint(control)
    usage = row["concurrency"]
    assert 1 <= usage["peak_active"] <= workers
    assert usage["requests"] == count and usage["submitted"] >= usage["peak_active"]
    assert row["peak_parent_kib"] > 0 and usage["peak_credit_bytes"] <= 256 << 20
    assert sum(c["events"] for c in row["commits"]) == count
    assert row["preview_s"] > 0
    assert not (old.state.parent/"new").exists()


def test_checker_study_reports_both_margins_and_honors_integrity_refusals(capsys):
    volume = dict(roles=["work"], through_save_margin_bytes={"upper": -(2**30)},
                  maintenance_margin_bytes=-4*2**30)
    probes = dict(live=12, waiting=101, dispatched=6, consumed=2)
    capacity = dict(mandatory={"fast": 3}, volumes={"one": volume}, sample=dict(events=100),
                    loop_probes=probes)
    scan = dict(generation=48, capacity=capacity, refusals=["insufficient capacity"])
    report = dict(preflight=scan, matches_prior_rehearsal=True)
    study.check_preflight(report)
    text = capsys.readouterr().out
    assert "107 (previously 107)" in text and "101 waiting" in text and "6 dispatched" in text
    assert "-1.0 GiB" in text and "-4.0 GiB" in text and '"fast": 3' in text
    for refusal in ("outstanding work", "incomplete layout or history sample", "unexpected prerequisite"):
        scan["refusals"] = [refusal]
        with pytest.raises(ValueError, match="preflight refused"):
            study.check_preflight(report)


def test_checker_resume_never_overwrites_unbound_or_missing_private_evidence(tmp_path):
    pins = dict(build="a", reserve=0)
    (tmp_path/"checkers.lock").touch()
    (tmp_path/"tmp").mkdir()
    (tmp_path/"checkers.Ab41Pq1s.log").touch()
    assert not study.start(tmp_path, pins, True)["arms"]  # host failed before the first record
    for path in (tmp_path/"cut-old", tmp_path/"tmp"/"scratch", tmp_path/"foreign"):
        path.write_text("preserve")
        for resume in (False, True):
            with pytest.raises(ValueError, match="fresh workspace"):
                study.start(tmp_path, pins, resume)
            assert path.read_text() == "preserve"
        path.unlink()
    report = study.start(tmp_path, pins, False)
    study.save(tmp_path, report)
    review = tmp_path/"review.zip"
    review.rename(tmp_path/"earlier.zip")
    with pytest.raises(ValueError, match="review"):
        study.save(tmp_path, report)
    assert not review.exists()


def test_checker_review_bounds_and_schema_precede_resume(tmp_path, monkeypatch):
    pins = dict(build="a", reserve=0)
    path = tmp_path/"review.zip"

    def bomb(*args, **kw):
        pytest.fail("inflated unchecked input")

    for payload, compression in ((b"z"*(9<<20), zipfile.ZIP_DEFLATED), (b"z"*(9<<20), zipfile.ZIP_STORED)):
        with zipfile.ZipFile(path, "w", compression=compression) as archive:
            archive.writestr("checks.json",payload)
        with monkeypatch.context() as m:
            m.setattr(zipfile.ZipFile, "read", bomb)
            with pytest.raises(ValueError, match="review"):
                study.start(tmp_path, pins, True)
    path.write_bytes(path.read_bytes()[:1000])
    with pytest.raises(ValueError, match="review"):
        study.start(tmp_path, pins, True)
    path.unlink()
    report = study.start(tmp_path, pins, False)
    report["sequence"] = 1
    for change in (dict(status="complete"), dict(arms=[{"workers":1}]), dict(sample_root="../other"),
                   dict(failures="lost evidence"), dict(phase=None)):
        contents = {"checks.json":study.encode(dict(report, **change))}
        study.operator._write_review(tmp_path,contents)
        with pytest.raises(ValueError, match="review"):
            study.start(tmp_path, pins, True)
        path.unlink()


@pytest.fixture
def checker_cut(stopped_publication, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from fixtures import format6_cut
    old = stopped_publication
    root = tmp_path/"checker"
    root.mkdir()
    monkeypatch.setattr(study.operator, "_build", lambda: {"build":"fixture"})
    monkeypatch.setattr(study, "checked_build", lambda: {"build":"fixture"})
    monkeypatch.setattr(format6_cut, "_PRIOR_SIZES", (1, 2))
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr(study, "exercise", interrupt)
    return old, root


def test_checker_reserve_stops_before_capture_and_survives_retry(checker_cut, monkeypatch):
    from oeis_learn import migration_capacity
    old, root = checker_cut
    monkeypatch.setenv("OEIS_RESERVE_BYTES", str(2**30))
    monkeypatch.setattr(migration_capacity, "available", lambda p:2**30-1)
    for retry in (False, True):
        with pytest.raises(ValueError, match="insufficient space"):
            study.study(old.state,old.catalog,root,resume=retry,size=5)
        result = study._previous(root)[1]
        assert result["status"] == "incomplete" and not result["arms"] and "sample_seal" not in result
        assert result["failures"][-1]["phase"] == "full read-only preflight"
        assert all(v["reserve_bytes"] >= 2**30 for v in result["allowance"].values())


def test_checker_keeps_smaller_guarded_sample_and_resumes_before_any_position(checker_cut,monkeypatch):
    from fixtures import format6_cut
    old, root = checker_cut
    monkeypatch.setenv("OEIS_RESERVE_BYTES", str(2**30))
    from oeis_learn import migration_capacity
    monkeypatch.setattr(migration_capacity, "available", lambda path: 2**31)
    run = study.operator.run
    def full_refused(*args, **kwargs):
        return dict(run(*args, **kwargs), refusals=["insufficient capacity"])
    monkeypatch.setattr(study.operator, "run", full_refused)
    for retry in (False, True):
        with pytest.raises(KeyboardInterrupt):
            study.study(old.state,old.catalog,root,resume=retry,size=5)
        result = study._previous(root)[1]
        assert result["sample"]["events"] == 3
        assert all(v["reserve_bytes"] >= 2**30 for v in result["allowance"].values())
        assert result["simulation_only"] is True and result["census"]
        assert not result["arms"]
        monkeypatch.setattr(format6_cut, "capture", lambda *a,**kw: pytest.fail("recaptured"))
    assert "storage_checker_records.py" in result["pins"]["study"]
    # A syntactically valid review cannot drop the earlier allowance or report
    # a control against a different number of events.
    from copy import deepcopy
    for damage in (lambda r: r.pop("allowance"), lambda r: r["allowance"].clear(),
                   lambda r: next(iter(r["allowance"].values())).update(reserve_bytes=0),
                   lambda r: r.update(control={"historical": {"events": 0}}),
                   lambda r: r["sample"].update(requested=1)):
        changed = deepcopy(result)
        damage(changed)
        with pytest.raises(ValueError):
            study.save(root, changed)
        assert study._previous(root)[1] == result
    folder = root/result["sample_root"]/str(result["sample"]["events"])
    (folder/"catalog"/"snapshot.json").write_text("{}")
    with pytest.raises(ValueError, match="sample"):
        study.start(root, result["pins"], True)


@pytest.mark.parametrize("boundary,kind", [("gap","lineage"), ("gap","inventory"), ("copy","raw"), ("copy","absence")])
def test_checker_requires_identical_preflight_and_capture_assets(checker_cut, monkeypatch, boundary, kind):
    from contextlib import closing
    import sqlite3
    from fixtures import format6_cut
    old,root = checker_cut
    with closing(sqlite3.connect(old.catalog/"inventory.sqlite")) as db:
        row, = db.execute("SELECT result FROM processed WHERE result IS NOT NULL").fetchone()
    raw = old.catalog/json.loads(row)["raw_path"]
    paths = dict(lineage=old.state/"history"/"lineage.sqlite", inventory=old.catalog/"inventory.sqlite",
                 raw=raw, absence=old.state/"model-00000002.pt")
    target = paths[kind]
    if kind == "absence":
        assert not target.exists()
    def swap():
        other = root/"other"
        other.write_bytes(target.read_bytes() if target.exists() else b"new")
        other.replace(target)

    if boundary == "gap":
        original = study.operator.run
        def replaced(*args,**kwargs):
            report = original(*args,**kwargs)
            swap()
            return report
        monkeypatch.setattr(study.operator,"run",replaced)
    else:
        original = format6_cut._catalog
        def copied(*args,**kwargs):
            result = original(*args,**kwargs)
            swap()
            return result
        monkeypatch.setattr(format6_cut,"_catalog",copied)
    with pytest.raises(ValueError, match="changed"):
        study.study(old.state, old.catalog, root, size=5)
    result = study._previous(root)[1]
    assert "sample_seal" not in result and not result["arms"] and result["status"] == "incomplete"


def test_checker_space_rechecked_for_copies_and_next_save(tmp_path, monkeypatch):
    from oeis_learn import migration_capacity

    free = 2<<30
    monkeypatch.setattr(migration_capacity, "available", lambda path: free)
    report = dict(pins=dict(reserve=1<<30))
    space = study._Space(tmp_path, report)
    stage = tmp_path/"stage"
    (stage/"shards").mkdir(parents=True)
    (stage/"work.sqlite").write_bytes(b"1")
    (stage/"bundle.pt").write_bytes(b"2")
    (stage/"shards"/"events.parquet").write_bytes(b"12345")
    space.checkpoint("sample restore", stage)
    free = (1<<30) + (4<<20) + 2
    with pytest.raises(ValueError, match="sample next save"):
        space.checkpoint("sample next save", stage)
    assert report["space_phase"] == "sample next save"
    assert min(v["margin_bytes"] for v in report["allowance"].values()) == (4<<20)+2


def test_checker_limits_in_flight_capture(checker_cut, monkeypatch):
    from oeis_learn import migration_capacity
    from fixtures import format6_cut

    old,root = checker_cut
    monkeypatch.setenv("OEIS_RESERVE_BYTES", str(2**30))
    monkeypatch.setattr(migration_capacity, "available", lambda path: 2**31)
    original = format6_cut._catalog
    def pressured(*args, **kwargs):
        monkeypatch.setattr(migration_capacity,"available",lambda path: 2**30+1)
        return original(*args, **kwargs)
    monkeypatch.setattr(format6_cut, "_catalog", pressured)
    with pytest.raises(ValueError, match="insufficient space.*capture catalog"):
        study.study(old.state, old.catalog, root, size=5)
    report = study._previous(root)[1]
    assert report["space_phase"] == "capture catalog" and "sample_seal" not in report
