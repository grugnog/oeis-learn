"""Training policy, continuation safety and private profile capture."""

import io
import json
import time
import zipfile

import pytest

from fixtures.admission import proposal
from fixtures.drivers import FittedReplay, drain_checks


PADDED = "(program (return (add $index (int 0))))"


def test_direct_training_qualifies_the_rewrite_for_each_target(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(40)],
                    "A000002": [(i, i + (i == 22)) for i in range(40)]})
    with FittedReplay(root, tmp_path / "state", slice_limit=8) as archive:
        archive.guard_rewrites = False
        archive.enqueue([proposal(1, PADDED)])
        archive.guard_rewrites = True
        drain_checks(archive)
        assert archive.stats()["checked"] == 2
        assert not archive.stats().get("comparison_guest_calls")
        assert not archive.db.execute("SELECT 1 FROM comparison_log").fetchone()
        assert archive.publisher.training().entry_ids == ["A000001"]
        assert archive.db.execute("SELECT structure FROM current_examples").fetchone()[0] == "(program (return $index))"


def test_inherited_guard_and_forced_comparison_survive_direct_mode(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    with FittedReplay(root, tmp_path / "state", slice_limit=8) as archive:
        archive.enqueue([proposal(1, PADDED)])
        archive.guard_rewrites = False
        drain_checks(archive)
        assert archive.stats()["comparison_guest_calls"]
        assert archive.rewrite_settings()["rewrite_guard"] == "direct"
        archive.compare_rewrites = True
        assert archive.rewrite_settings()["rewrite_guard"] == "validation"
        archive.enqueue([proposal(2, "(program (return (add (int 1) (int 0))))")])
        drain_checks(archive)
        assert archive.db.execute("SELECT count(*) FROM comparison_log").fetchone()[0] >= 2


def test_private_study_keeps_inherited_work_separate_from_new_fits(catalog, tmp_path):
    import csv
    from scripts import profile_evaluation as study

    root = catalog({"A000001": [(i, i) for i in range(41)], "A000002": [(i, 1) for i in range(40)]})
    state = tmp_path / "state"
    out = tmp_path / "attempts/system/0001/system"
    out.mkdir(parents=True)
    with FittedReplay(root, state, slice_limit=8) as live:
        live.enqueue([proposal(1, PADDED)])
        first = live.claim()
        live.receive(first, live.worker.advance(first))
        live.save({})
    with (
        FittedReplay(root, state, restore=True, slice_limit=8) as live,
        (out / "slices.csv").open("w") as stream,
        (out / "outcomes.csv").open("w") as outcomes,
    ):
        live.guard_rewrites = False
        live.study = study.Study(out, stream, outcomes)
        live.study.start(live)
        live.enqueue([proposal(2, "(program (return (add (int 1) (int 0))))")])
        while lease := live.claim():
            live.receive(lease, live.worker.advance(lease), service_ns=37)
        live.study.save(live.db)
    info = dict(training=dict(segments=[dict(selected=True, start_ns=0, end_ns=time.monotonic_ns())]))
    study.finish(out, state, root, info)
    meta = json.loads((out / "study.json").read_text())
    assert not meta["errors"]
    old, new = (meta["costs"][k] for k in ("inherited_guarded", "new_direct"))
    assert old["comparison_guest_calls"] and not new["comparison_guest_calls"]
    assert new["service_ns"] == new["slices"] * 37
    assert not new["missing"]
    slices = {(r["observed_ns"], r["work"]) for r in csv.DictReader((out / "slices.csv").read_text().splitlines())}
    rows = list(csv.DictReader((out / "outcomes.csv").read_text().splitlines()))
    assert {row["entry"] for row in rows} == {"A000001", "A000002"}
    assert len(rows) == old["checked"] + new["checked"]
    assert all((row["observed_ns"], row["work"]) in slices for row in rows)
    assert json.loads((out / "closing.json").read_text())["structures"] == {"A000001": 1, "A000002": 1}
    replay = json.loads((out / "direct.json").read_text())["rows"]
    assert len(replay) == 2
    for job in replay:
        cold, warm = job["runs"]
        assert cold["checks"] == warm["checks"] == 1
        assert cold["visible_calls"] and warm["reused"] and not warm["visible_calls"]
    with zipfile.ZipFile(out / "sources.zip") as sources:
        assert "A000001.txt" in sources.namelist()


def test_direct_study_suspends_work_and_keeps_feedback(catalog, tmp_path):
    import shutil
    from oeis_learn.review import Service
    from scripts import profile_evaluation as study

    root = catalog({"A000001": [(i, i) for i in range(41)], "A000002": [(i, 1) for i in range(40)]})
    source = tmp_path / "source"
    with FittedReplay(root, source, slice_limit=8) as live:
        live.enqueue([proposal(1, PADDED)])
        drain_checks(live)
        assert live.feedback_ready()
        live.enqueue([proposal(2, PADDED)])
        lease = live.claim()
        live.receive(lease, live.worker.advance(lease))
        live.enqueue([proposal(3, PADDED)])
        live.save({})

    state = shutil.copytree(source, tmp_path / "clone", ignore=shutil.ignore_patterns("executions.sqlite*"))
    with FittedReplay(root, state, restore=True, slice_limit=8) as live:
        Service(live)
        live.guard_rewrites = False
        initial = study.comparison_counts(live.db)
        assert initial["comparison_guest_calls"] > 0
        with pytest.raises(ValueError, match="clone"):
            study.pause_backlog(live)
        (state / ".profile-clone").touch()
        live.compare_rewrites = True
        with pytest.raises(ValueError, match="guard"):
            study.pause_backlog(live)
        live.compare_rewrites = False
        live.study = study.Study(tmp_path, io.StringIO(), io.StringIO(), direct=True)
        live.study.start(live)
        assert live.study.scenario["inherited"]["runnable"] == 2
        assert live.study.scenario["opening"]["parked"] == 2
        assert live.study.scenario["released_reservations"] >= 1
        assert live.claim() is None
        assert list(live.deliveries())
        live.enqueue([proposal(4, "(program (return (add (int 1) (int 0))))")])
        drain_checks(live)
        assert list(live.deliveries())
        live.study.save(live.db)
        assert study.comparison_counts(live.db) == initial
        assert not any(live.study.scenario["comparison_deltas"].values())
        live.save({})
    with FittedReplay(root, state, restore=True) as live:
        assert live.publisher.training().entry_ids == ["A000001", "A000002"]
        assert live.ledger.stats()["parked"] == 2
        assert live.claim() is None
    with FittedReplay(root, source, restore=True) as live:
        assert live.publisher.training().entry_ids == ["A000001"]
        assert live.ledger.stats()["runnable"] == 2


def test_direct_study_rejects_comparison_even_outside_the_interval(catalog, tmp_path):
    from oeis_learn.review import Service
    from scripts import profile_evaluation as study

    root = catalog({"A000001": [(i, i) for i in range(40)]})
    with FittedReplay(root, tmp_path / "clone") as live:
        (live.root / ".profile-clone").touch()
        Service(live)
        live.guard_rewrites = False
        observed = study.Study(tmp_path, io.StringIO(), io.StringIO(), direct=True)
        observed.start(live)
        live.count(comparison_guest_calls=1)
        with pytest.raises(ValueError, match="counters changed"):
            observed.save(live.db)


def test_study_bundle_keeps_scenarios_separate_and_never_reuses_failed_evidence(tmp_path):
    from scripts import profile_evaluation as study

    captures = {}
    for name, root in (("backlog", tmp_path), ("direct", tmp_path / "direct")):
        out = root / "attempts/system/0002/system"
        out.mkdir(parents=True)
        study.write(out.parent.parent / "selected.json", {"number": 2})
        (root / "review.zip").write_bytes(b"redacted")
        (out / "stderr.log").write_text("private")
        (out / "study.json").write_text(name)
        result = dict(before=dict(generation=2, model_version=42),
                      scenario=dict(name=name, comparison_deltas={}, initial_execution_bytes=0),
                      resources={}, training=dict(active_seconds=7, proposals=0, proposals_per_second=0,
                                                  steps_per_second=0, occupancy={}), split=[2, 12, 16])
        summary = dict(passes=dict(system=dict(status="limited")), source_verified=True, results=dict(system=result))
        captures[name] = root, summary
    study.bundle(tmp_path, captures)
    with zipfile.ZipFile(tmp_path / "evaluation.zip") as archive:
        assert set(json.loads(archive.read("comparison.json"))) == set(captures)
        for name in captures:
            assert archive.read(f"{name}/study.json").decode() == name
            assert archive.read(f"{name}/review.zip") == b"redacted"
        assert not any("stderr" in f for f in archive.namelist())
    result["before"]["generation"] += 1
    with pytest.raises(ValueError, match="different checkpoints"):
        study.bundle(tmp_path, captures)
    summary["results"].clear()
    summary["passes"]["system"]["status"] = "failed"
    study.bundle(tmp_path, captures)
    with zipfile.ZipFile(tmp_path / "evaluation.zip") as archive:
        assert "backlog/study.json" in archive.namelist()
        assert "direct/study.json" not in archive.namelist()
        assert json.loads(archive.read("comparison.json"))["direct"]["status"] == "failed"


def test_witness_replay_reports_numeric_mismatch_and_deduplicates_cases():
    import hashlib
    import sqlite3
    from contextlib import closing
    from scripts.profile_evaluation import replay_witnesses
    from oeis_learn import _native
    from oeis_learn.evaluation import pack

    def program(n):
        source = f"(program (return (int {n})))"
        exe = json.loads(_native.frozen_package(source, []))
        return dict(structure=source, assignment=[], executable=exe)

    guest = _native.guest_bytes()
    replay = dict(original=program(1), proposed=program(0), guest_sha256=hashlib.sha256(guest).hexdigest())
    first = {k: json.loads(_native.execute_frozen(json.dumps(replay[p]["executable"]), guest, ["1"]))[0]
             for k, p in (("original", "original"), ("replacement", "proposed"))}
    row = dict(replay=replay, entry="A000001", evidence=dict(effects=dict(numeric_disagreement=dict(first=first))))
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE comparison_log(data)")
        db.executemany("INSERT INTO comparison_log VALUES(?)", [(pack(row),)] * 2)
        summary = replay_witnesses(db)
        assert summary["windows"]["numeric_disagreement"] == 2
        case, = summary["cases"]
        assert case["status"] == "mismatch"
