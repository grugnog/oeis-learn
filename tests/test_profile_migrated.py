"""Review the same installed input after the automatic checkpoint trial."""

from contextlib import contextmanager
import gzip
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_checkpoint_profile_requires_success_and_can_resume_alone(tmp_path, monkeypatch):
    from scripts import verify_migrated_run as driver

    args = [str(tmp_path), "--approved-copy", "--device", "hip", "--checkpoint-series",
            "a"*40, "b"*64, "--overlap", "production"]
    calls = []

    def rejected(*args, **kwargs):
        raise ValueError("damaged backup")

    def operation(*args, **kwargs):
        calls.append("profile")

    monkeypatch.setattr(driver, "profile", operation)
    monkeypatch.setattr(driver, "verify", rejected)
    with pytest.raises(ValueError, match="damaged backup"):
        driver.main([*args, "--profile", str(tmp_path/"out")])
    assert not calls
    monkeypatch.setattr(driver, "verify", lambda *a, **k: calls.append("checked") or {"status": "complete"})
    driver.main([*args, "--profile", str(tmp_path/"out")])
    driver.main([*args, "--profile-only", str(tmp_path/"out")])
    assert calls == ["checked", "profile", "profile"]
    with pytest.raises(SystemExit):
        driver.main([*args[:-2], "--profile", str(tmp_path/"out")])


def test_profile_uses_approved_catalog_and_original_installation(tmp_path, monkeypatch):
    from scripts import verify_migrated_run as driver
    work = tmp_path/"work"
    new = work/"new"
    new.mkdir(parents=True)
    (new/"installation.json").write_text(json.dumps({"marker": "1"*16+"-"+"d"*64+".commit"}))
    calls = []

    @contextmanager
    def protected(root, parent):
        assert root == work and parent == tmp_path
        calls.append("locked")
        yield new, tmp_path/"catalog", dict(paths=[str(tmp_path/"old"), str(tmp_path/"catalog"), str(work)],
                 build=dict(image="sha256:"+"e"*64, build=dict(revision="f"*40))), 234567, "approval"
        calls.append("verified")

    def run(cmd, *, env, check):
        assert check and env["OEIS_HIP_IMAGE"] == "b"*64 and env["OEIS_RESERVE_BYTES"] == "234567"
        assert "OEIS_FAST_WORKERS" not in env
        assert Path(cmd[cmd.index("--state")+1]) == new
        assert Path(cmd[cmd.index("--catalog")+1]) == tmp_path/"catalog"
        assert cmd[cmd.index("--mode")+1] == "full"
        calls.append("profile")

    monkeypatch.setenv("OEIS_FAST_WORKERS", "12")
    monkeypatch.setattr(driver, "protected", protected)
    monkeypatch.setattr(driver, "inspect_image", lambda *a: None)
    monkeypatch.setattr(driver.overlap_tools(), "approved", lambda *a: calls.append("approved"))
    monkeypatch.setattr(driver.subprocess, "run", run)
    driver.profile(work, "hip", ["a"*40, "b"*64], tmp_path/"profile")
    assert calls == ["locked", "approved", "profile", "verified"]


def test_last_live_checkpoint_can_settle_during_exit(profile_cli):
    pending = dict(generation=2, trigger="periodic", start_ns=10, end_ns=14, outcome="pending")
    settled = dict(pending, settled_ns=24, settle_start_ns=19, settle_ns=5, outcome="complete",
                   counters={"background_publication_expand_ns": 9}, overlap_updates=3)
    final = dict(generation=3, start_ns=25, end_ns=41, trigger="exit", outcome="complete")
    result = dict(training=dict(publications=[pending]), end_ns=17)
    profile_cli.final_publications(result, [settled, final])
    assert result["training"]["publications"] == [settled]
    assert result["exit_saves"] == [final]
    import profile_workload
    cut = profile_workload.checkpoint(dict(settled, kind="publications"), {})
    assert (cut["capture_ns"], cut["settle_ns"], cut["overlap_updates"]) == (4, 5, 3)
    assert cut["counters"]["background_publication_expand_ns"] == 9


def test_sparse_inventory_keeps_root_wal_and_free_space(tmp_path, profile_cli):
    import profile_review
    nested = tmp_path/"recovery"/"shards"
    nested.mkdir(parents=True)
    (nested/"1.parquet").write_bytes(b"example")
    (tmp_path/"current.sqlite-wal").write_bytes(b"wal")
    seen = profile_cli.report.footprint(tmp_path)
    sparse = profile_cli.report.footprint(tmp_path, inventory=False)
    assert seen["state_bytes"] == 10 and seen["parquet_bytes"] == 7
    assert "state_bytes" not in sparse and "recovery_bytes" not in sparse
    assert sparse["wal_bytes"] == 3 and sparse["free_bytes"] > 0
    assert profile_review.counters(seen, profile_review.RESOURCE)["parquet_bytes"] == 7


def test_detailed_worker_slices_are_private_and_windowed(tmp_path, profile_cli):
    from oeis_learn.evaluation import CurrentArchive
    import profile_review

    path = tmp_path/"evaluation.csv.gz"
    item = SimpleNamespace(work_id="private-program", queue="check", cursor=2, epoch=3)
    with profile_cli.report.trace_evaluations(path):
        for at in (100, 200, 300):
            CurrentArchive.slice_observer(item, at-80, 10, 50, at)
    assert CurrentArchive.slice_observer is None
    with gzip.open(path, "rt") as src:
        data = src.read()
    assert len(data.splitlines()) == 4 and "private-program" not in data
    result = profile_cli.report.slice_costs(path, 100, 200)
    assert result["check"]["count"] == 1
    assert result["check"]["worker_ns"] == 50 and result["check"]["queue_ns"] == 10
    assert result["check"]["completion_to_commit_ns"] == 20
    assert result["check"]["continued"] == 1 and result["check"]["max_worker_ns"] == 50
    assert profile_review.slice_summary(dict(result, private={"worker_ns": 100})) == result


def test_sparse_sampling_by_phase_and_time(tmp_path, monkeypatch, profile_cli):
    from io import StringIO

    report = profile_cli.report
    folder = tmp_path/"recovery"
    folder.mkdir()
    (folder/"trial.pack").write_bytes(b"content")
    (folder/"trial.idx").write_bytes(b"index")
    times = iter([t+d for t in (1, 2, 62, 63) for d in (0, .01)])
    monkeypatch.setattr(report, "time", SimpleNamespace(monotonic_ns=lambda: round(next(times)*1e9),
                                                       time_ns=lambda: 1))
    monkeypatch.setattr(report, "capacity", lambda device: {})
    monkeypatch.setattr(report, "disks", lambda: {})
    samples = report.Samples(StringIO(), tmp_path, None)
    for stage in ("measure", "measure", "measure", "save"):
        samples.take(stage, {}, 0)
    rows = samples.rows["measure"] + samples.rows["save"]
    assert [r.get("packed_bytes") for r in rows] == [7, None, 7, 7]
    assert rows[0]["range_index_bytes"] == 5
    assert all(row["footprint_ns"] == 10_000_000 and row["free_bytes"] for row in rows)


def test_verification_intervals_survive_review(profile_cli):
    from fixtures.profile import published
    import profile_review

    left, right = published(), published(15, 3)
    left["verification"].update(sql_reply_ns=50, sql_reply_commit_ns=10, positions=8, pending_checks=6)
    right["verification"].update(sql_reply_ns=90, sql_reply_commit_ns=21, positions=15, pending_checks=4)
    right["pending_generation"] = 2
    right["profile_flow"]["evaluation.service_ns"] = 9
    training = profile_cli.report.training([left, right])
    training["evaluation_slices"] = {"check": {"count": 1, "max_worker_ns": 4, "private": 42}}
    data = dict(modes=["python"], revision="b"*40, device="cpu", source_verified=True, profile_id="a"*64,
                passes={"python": dict(status="completed", number=1)},
                results={"python": dict(training=training, start_ns=left["monotonic_ns"], end_ns=right["monotonic_ns"])})
    _, tables = profile_review.portable(data)
    assert tables["windows"][0]["evaluation_slices"] == {"check": {"count": 1, "max_worker_ns": 4}}
    row, = [event for event in tables["timeline"] if event["kind"] == "work"]
    assert row["pending_generation"] == 2 and row["flow"]["evaluation.service_ns"] == 9
    assert row["verification"].items() >= dict(positions=7, pending_checks=4, sql_reply_ns=40,
                                                sql_reply_commit_ns=11).items()


def test_trace_covers_committed_multi_recipient_work(tmp_path, profile_cli, catalog):
    import time
    from fixtures.admission import proposal
    from oeis_learn.evaluation import CurrentArchive, worker_slice

    root = catalog({entry: [(i, i) for i in range(33)] for entry in ("A000001", "A000002")})
    path = tmp_path/"slices.csv.gz"
    start = time.monotonic_ns()
    observed = 0
    with profile_cli.report.trace_evaluations(path), CurrentArchive(root, tmp_path/"state", detailed=True) as live:
        live.enqueue([proposal()])
        while (lease := live.claim()) is not None:
            job = live.job(lease)
            live.complete_batch([(job, worker_slice(live.worker, job))])
            observed += 1
        stats = live.stats()
        assert stats["slices"] and stats["positions"]
    rows = profile_cli.report.slice_costs(path, start, time.monotonic_ns())
    assert sum(r["count"] for r in rows.values()) == observed > 0
    assert sum(r["worker_ns"] for r in rows.values()) > 0


def test_training_gate_may_wait_for_first_update_after_deadline(profile_cli, tmp_path):
    (tmp_path/"target.pid").write_text("42")
    marker = tmp_path/"window.json"
    receipt = dict(pid=42, start_ns=0, end_ns=20_000_000_100, seconds=10, resume_status=0, pause_status=0,
                   updates=[{"end_ns": 9_000_000_000}, {"end_ns": 20_000_000_000}])
    marker.write_text(json.dumps(receipt))
    profile_cli.check_window(tmp_path, 10, training=True)
    with pytest.raises(ValueError):
        profile_cli.check_window(tmp_path, 10)
    receipt["updates"][0]["end_ns"] = 11_000_000_000
    marker.write_text(json.dumps(receipt))
    with pytest.raises(ValueError):
        profile_cli.check_window(tmp_path, 10, training=True)
