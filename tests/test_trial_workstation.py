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


@pytest.mark.parametrize("damage", ["missing", "activation"])
def test_private_capture_refuses_fallback_before_work(trial_source, tmp_path, damage, monkeypatch):
    import sqlite3
    from contextlib import closing

    from assessment.trial_replay import capture
    from oeis_learn.run import Run
    from oeis_learn.state import Archive

    state = trial_source.clone(damage)
    if damage == "missing":
        from conftest import admit_identity

        with closing(Run(trial_source.catalog, state, "cpu")) as run:
            run.drain()
            admit_identity(run, "A000002")
            run.save()
        with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
            assert db.execute("DELETE FROM discovery_members WHERE generation=3").rowcount
    else:
        original = Archive.activate

        def activate(self, generation, recovery):
            if generation == 2:
                raise ValueError("fixture activation failed")
            return original(self, generation, recovery)

        monkeypatch.setattr(Archive, "activate", activate)
    monkeypatch.setattr(Run, "batch", lambda self: pytest.fail("used fallback generation"))
    with pytest.raises(ValueError, match="sealed"):
        capture(
            trial_source.catalog,
            state,
            "cpu",
            tmp_path / "cases",
            dict(schedule("screen"), split=[1, 1, 1]),
        )
    assert not (tmp_path / "cases").exists()


@pytest.mark.parametrize("file", ["failure.log", "receipt.json", "values.json", "verdict.json"])
def test_no_retry_after_lost_crash_artifact(tmp_path, file):
    from assessment.trial_workstation import Disrupted

    def measure(arm, path):
        if arm["name"] == "cached-0-c":
            raise RuntimeError("crash")
        return dict(ns=20, work=8, signature="b" * 64)

    plan = schedule("cpu")
    execute(tmp_path, plan, "a" * 64, measure)
    path = tmp_path / "attempts/cached-0-c/0001"
    (path / file).unlink()
    for _ in range(2):
        with pytest.raises(Disrupted):
            execute(tmp_path, plan, "a" * 64, measure)
    assert not path.with_name("0002").exists()


def test_changed_capture_preflight_stops_before_any_pair_replacements(tmp_path):
    from test_trial_screen import simulated

    from assessment.trial_workstation import Disrupted

    plan = schedule("screen")
    seen = []

    def run(arm, path):
        seen.append(arm["name"])
        data = simulated(arm, plan, 105)
        if len(seen) > 26 and arm["name"] == "capture":
            data["signature"] = "f" * 64
        return data

    execute(tmp_path, plan, "c" * 64, run)
    (tmp_path / "attempts/capture/0001/values.json").write_text("torn")
    for _ in range(2):
        with pytest.raises(Disrupted, match="fresh output"):
            execute(tmp_path, plan, "c" * 64, run)
    assert seen[26:] == ["capture"]


def test_failed_guard_is_not_a_disruption(tmp_path):
    from assessment.trial_workstation import Disrupted

    plan = schedule("cpu")

    def run(arm, path):
        return dict(ns=20, work=8, signature=("b" if arm["role"] == "c" else "a") * 64)

    execute(tmp_path, plan, "a" * 64, run)
    (tmp_path / "attempts/cached-0-c/0001/values.json").write_text("torn")
    with pytest.raises(Disrupted, match="failed candidate"):
        execute(tmp_path, plan, "a" * 64, run)


@pytest.mark.parametrize("panel", ["capture", "pressure"])
def test_identical_panel_recovery_preserves_independent_pairs(tmp_path, panel):
    from test_trial_screen import simulated

    plan = schedule("screen")
    called = []

    def measure(arm, path):
        called.append(arm["name"])
        return simulated(arm, plan, 106)

    execute(tmp_path, plan, "d" * 64, measure)
    (tmp_path / f"attempts/{panel}/0001/values.json").unlink()
    for _ in range(2):
        execute(tmp_path, plan, "d" * 64, measure)
    assert called[38:] == [panel]


def test_pressure_change_preflights_all_conditional_pairs(tmp_path):
    from test_trial_screen import simulated

    from assessment.trial_workstation import Disrupted

    plan = schedule("screen")
    called = []

    def measure(arm, path):
        called.append(arm["name"])
        return simulated(arm, plan, 107 if len(called) > 38 else 106)

    execute(tmp_path, plan, "d" * 64, measure)
    (tmp_path / "attempts/pressure/0001/values.json").unlink()
    for _ in range(2):
        with pytest.raises(Disrupted, match="fresh output"):
            execute(tmp_path, plan, "d" * 64, measure)
    assert called[38:] == ["pressure"]


def test_interrupted_workspace_before_manifest_and_owned_copy(trial_source, tmp_path):
    from assessment.sampler_files import write_json
    from assessment.trial_workstation import recover_workspace

    s = Source(trial_source.state, trial_source.catalog, tmp_path / "r")
    s.root.mkdir()
    with s.lock(), pytest.raises(KeyboardInterrupt):
        raise KeyboardInterrupt
    with s.lock():
        unowned = s.root / "copy-user"
        unowned.mkdir()
        owned = s.root / ("copy-" + "a" * 32)
        owned.mkdir()
        write_json(s.root / "workspace.json", dict(directory=owned.name, root=str(s.root)))
        recover_workspace(s.root)
        assert unowned.exists() and not owned.exists()
        write_json(s.root / "workspace.json", dict(directory="../catalog", root=str(s.root)))
        with pytest.raises(ValueError):
            recover_workspace(s.root)
        assert s.catalog.exists()


def test_recover_only_guests_with_both_receipt_and_label(tmp_path, monkeypatch):
    from assessment import trial_hip as h

    cid = tmp_path / "attempts/x/0001/guest.cid"
    cid.parent.mkdir(parents=True)
    cid.write_text("a" * 64)
    calls = []
    monkeypatch.setattr(h.subprocess, "check_output", lambda *a, **kw: "b" * 64)
    monkeypatch.setattr(h.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    monkeypatch.setattr(h.hip, "check_containers", lambda paths: None)
    with pytest.raises(h.Disrupted):
        h.recover_guests(tmp_path)
    assert calls == []
    monkeypatch.setattr(h.subprocess, "check_output", lambda *a, **kw: "a" * 64)
    h.recover_guests(tmp_path)
    assert len(calls) == 1 and calls[0][-1] == "a" * 64


def test_price_verified_copies_and_stop_before_closing_budget(tmp_path, monkeypatch):
    from assessment import trial_hip as h

    plan = schedule("screen")
    small = h.estimate(plan, 10 << 30, 1 << 30)
    large = h.estimate(plan, 20 << 30, 2 << 30)
    assert small["scratch"] < large["scratch"] and small["copy"] < large["copy"]
    assert large["copies"] == 52
    with pytest.raises(h.Disrupted):
        h.estimate(plan, 1024 << 30, 0)
    now = [1]
    monkeypatch.setattr(h.time, "monotonic", lambda: now[0])
    p = h.Progress(tmp_path, plan, now[0])
    p.reserve = 600
    assert p.allow(541) == 541
    now[0] += plan["wall"] - 650
    with pytest.raises(h.Disrupted):
        p.allow(540)
    now[0] += 80
    with pytest.raises(h.Disrupted):
        p.allow(1)
    p.scratch = 1
    (tmp_path / "growing").write_bytes(b"x" * 10000)
    with pytest.raises(h.Disrupted, match="scratch"):
        p.check_space()


@pytest.mark.parametrize("phase", ["opening", "closing"])
def test_slow_seal_leaves_compact_failure_receipt(trial_source, tmp_path, phase, monkeypatch):
    from contextlib import nullcontext

    from assessment import trial_hip as h
    from assessment.trial_review import read

    root = tmp_path / "budget"
    monkeypatch.setattr(h, "pins", lambda plan: "f" * 40)
    monkeypatch.setattr(h.hip, "device_available", lambda _: True)
    monkeypatch.setattr(h.hip, "device_lock", lambda _: nullcontext())
    monkeypatch.setattr(h.subprocess, "check_output", lambda *a, **kw: "fixture")
    monkeypatch.setattr(h.host, "space", lambda *args: None)
    monkeypatch.setattr(h, "prepare", lambda *a: (_ for _ in ()).throw(h.Disrupted("stop")))
    original = Source.seal
    seen = []

    def delayed(self):
        seen.append(1)
        if len(seen) == (1 if phase == "opening" else 2):
            raise h.hip.ValidationBudget("slow verification")
        return original(self)

    monkeypatch.setattr(Source, "seal", delayed)
    assert not h.screen(trial_source.state, trial_source.catalog, root, schedule("screen"))
    assert not read(root / "review.zip")["complete"]
    assert (root / "failure.log").is_file()


def test_slow_copy_stops_before_guest_and_cleans_owned_scratch(trial_source, tmp_path, monkeypatch):
    import subprocess

    from assessment.trial_workstation import Disrupted

    s = Source(trial_source.state, trial_source.catalog, tmp_path / "r")
    with s.lock():
        original = s.seal()

        def delayed(cmd, **kwargs):
            assert cmd[0] == "cp" and kwargs["timeout"] == 1
            raise subprocess.TimeoutExpired(cmd, 1)

        monkeypatch.setattr(subprocess, "run", delayed)
        with pytest.raises(Disrupted, match="copy exceeded"):
            with s.clone(original, timeout=1):
                pytest.fail("started guest")
        assert not list(s.root.glob("copy-*"))
        assert s.seal() == original
