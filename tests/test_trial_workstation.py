import fcntl

import pytest

from assessment.trial_workstation import Source, check_paths, execute, schedule


def test_lock_before_capture_and_independent_clone(trial_source, tmp_path):
    s = trial_source
    source = Source(s.state, s.catalog, tmp_path / "round")
    with (s.state / "writer.lock").open("rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        with pytest.raises(ValueError):
            with source.lock():
                pass
    with source.lock():
        identity = source.seal()
        with source.clone(identity) as clone:
            assert (clone / "archive.sqlite").read_bytes() == (s.state / "archive.sqlite").read_bytes()
            assert not (clone / "archive.sqlite").samefile(s.state / "archive.sqlite")
        assert source.seal() == identity
    for dest in (s.state, s.catalog / "trial"):
        with pytest.raises(ValueError):
            check_paths(s.state, s.catalog, dest)
    redirected = tmp_path / "redirected"
    redirected.symlink_to(s.state)
    with pytest.raises(ValueError):
        check_paths(redirected, s.catalog, tmp_path / "x")
    for corrupt in ("switch.pending", "archive.sqlite-journal"):
        broken = s.clone("corrupt-" + corrupt)
        (broken / corrupt).write_bytes(b"uncommitted")
        with pytest.raises(ValueError):
            Source(broken, s.catalog, tmp_path / "broken").seal()


def test_crash_is_a_result_and_interruption_repeats_whole_pair(tmp_path):
    seen = []

    def run(arm, path):
        seen.append(arm)
        if len(seen) == 2:
            raise KeyboardInterrupt
        if len(seen) == 5:
            raise RuntimeError("private crash detail")
        return dict(ns=123, work=8, signature="a" * 64)

    plan = schedule("cpu")
    with pytest.raises(KeyboardInterrupt):
        execute(tmp_path, plan, "e" * 64, run)
    rows = execute(tmp_path, plan, "e" * 64, run)
    assert seen[:2] == seen[2:4]
    assert any(r["status"] == "crash" for r in rows)
    for _ in range(2):
        assert execute(tmp_path, plan, "e" * 64, run) == rows
    n = len(seen)
    data = tmp_path / "attempts/combined-0-r/0001/values.json"
    data.write_text("torn")
    execute(tmp_path, plan, "e" * 64, run)
    assert len(seen) == n + 2
    from assessment.trial_review import read, write_archive

    final = execute(tmp_path, plan, "e" * 64, run)
    write_archive(tmp_path, plan, final, True, "e" * 64)
    report = read(tmp_path / "review.zip")
    assert {item["status"] for item in report["earlier_attempts"]} == {"interrupted", "superseded"}


def test_failure_rechecks_source_and_writes_offline_receipt(trial_source, tmp_path, monkeypatch):
    from contextlib import nullcontext

    from assessment import trial_hip as runner
    from assessment.trial_review import read

    s = trial_source
    root = tmp_path / "collection"
    monkeypatch.setattr(runner, "pins", lambda p: "f" * 40)
    monkeypatch.setattr(runner.hip, "device_available", lambda r: True)
    monkeypatch.setattr(runner.hip, "device_lock", lambda r: nullcontext())
    monkeypatch.setattr(runner.subprocess, "check_output", lambda *a, **k: "fixture")
    monkeypatch.setattr(runner.host, "space", lambda *a: None)

    def interrupted(*args):
        raise RuntimeError("private monitor exception")

    monkeypatch.setattr(runner, "prepare", interrupted)
    checks = []
    original = Source.seal

    def observe(self):
        checks.append(self.root)
        return original(self)

    monkeypatch.setattr(Source, "seal", observe)
    assert not runner.screen(s.state, s.catalog, root, schedule("screen"))
    assert checks == [root] * 2 and (root / "failure.log").is_file()
    report = read(root / "review.zip")
    assert not report["complete"] and report["reason"] == "collection"
    assert b"private monitor" not in (root / "review.zip").read_bytes()


def test_frozen_pair_replacement_limit_and_failure(tmp_path):
    plan = schedule("cpu")

    def stop(*a):
        raise KeyboardInterrupt

    for _ in range(2):
        with pytest.raises(KeyboardInterrupt):
            execute(tmp_path, plan, "d" * 64, stop)
    from assessment.trial_workstation import Disrupted

    with pytest.raises(Disrupted):
        execute(tmp_path, plan, "d" * 64, stop)


def test_early_validation_blocks_bad_measurements():
    from assessment.trial_hip import validate_measurement

    with pytest.raises(ValueError):
        validate_measurement(
            {"work": 0, "signature": "a" * 64, "ns": 1}, {"name": "pressure"}, schedule("screen")
        )
    with pytest.raises(ValueError):
        validate_measurement(
            {"work": 22, "signature": "b" * 64, "ns": 1, "brackets": []},
            {"name": "pressure"},
            schedule("screen"),
        )


def test_damaged_crash_log_does_not_enable_a_retrial(tmp_path):
    from assessment.trial_workstation import Disrupted

    plan = schedule("cpu")

    def run(arm, path):
        if arm["name"] == "cached-0-c":
            raise RuntimeError("measured failure")
        return dict(work=1, signature="a" * 64, ns=100)

    execute(tmp_path, plan, "a" * 64, run)
    failure = tmp_path / "attempts/cached-0-c/0001/failure.log"
    failure.write_bytes(b"")
    with pytest.raises(Disrupted, match="failed candidate"):
        execute(tmp_path, plan, "a" * 64, run)
    assert not failure.parent.with_name("0002").exists()
