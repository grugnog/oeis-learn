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
