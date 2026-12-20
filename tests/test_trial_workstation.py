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
    assert not report["complete"] and report["reason"] == "images"
    from zipfile import ZipFile

    with ZipFile(root / "review.zip") as archive:
        assert b"private monitor" not in b"".join(archive.read(name) for name in archive.namelist())


def test_multiple_manual_resumes_keep_contiguous_history(tmp_path):
    plan = schedule("cpu")

    from assessment.trial_review import read, write_archive
    from assessment.trial_workstation import resume_state

    stops = iter(["cached-0-c", "cached-0-c", "cached-1-r", None])
    calls = []

    def run(arm, path):
        calls.append(arm["name"])
        if arm["name"] == stop:
            raise KeyboardInterrupt
        return dict(ns=10, work=2, signature="a" * 64)

    for stop in stops:
        rows = []
        if stop:
            with pytest.raises(KeyboardInterrupt):
                execute(tmp_path, plan, "d" * 64, run, rows=rows)
        else:
            execute(tmp_path, plan, "d" * 64, run, rows=rows)
        assert not resume_state(tmp_path, plan)[1]
        write_archive(tmp_path, plan, rows, not stop, "d" * 64)
        report = read(tmp_path / "review.zip")
        assert report["complete"] == (not stop)
    assert calls[:6] == ["cached-0-r", "cached-0-c"] * 3
    assert calls.count("cached-0-r") == 3
    assert rows[0]["attempt"] == 3
    assert sum(r["status"] == "interrupted" for r in report["earlier_attempts"]) == 3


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


def test_image_preflight_checks_installed_files_and_refuses_changed_resume(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from test_trial_screen import simulated_builds

    from assessment import trial_hip as h

    plan = schedule("screen")
    source = SimpleNamespace(root=tmp_path, catalog=tmp_path / "catalog")
    progress = SimpleNamespace(show=lambda *a, **kw: None)
    names = {rev: name for name, rev in plan["builds"].items()}
    frozen = simulated_builds(plan)
    records = frozen["records"]
    observed = {}
    for name, r in records.items():
        observed[name] = {k: v for k, v in r.items() if k not in ("controller", "flags", "reader")}

    def probe(args, checkout, pin, image, rev, *, program, timeout):
        assert timeout is None and program == h.PROBE
        assert image == "sha256:" + frozen[names[rev]]
        return observed[names[rev]]

    def prepare():
        return h.prepare(source, None, plan, progress, "f" * 40)

    monkeypatch.setattr(h.hip, "require_idle", lambda *a, **kw: None)
    monkeypatch.setattr(h.hip, "probe_device", probe)
    monkeypatch.setattr(h, "checkout", lambda root, rev: nullcontext(root / names[rev]))
    monkeypatch.setattr(h, "recipe_id", lambda root: records[root.name]["flags"])
    monkeypatch.setattr(
        h, "package_id", lambda path: records[path.parents[1].name]["runtime"]["package"]
    )
    monkeypatch.setattr(h, "image_id", lambda rev, path: "sha256:" + frozen[path.name])
    with monkeypatch.context() as changed:
        changed.setitem(observed["KB"], "runtime", dict(observed["KB"]["runtime"], package="1" * 64))
        with pytest.raises(ValueError, match="installed Python"):
            prepare()
    with monkeypatch.context() as changed:
        changed.setitem(observed["K"], "solver", dict(observed["K"]["solver"], seconds=29))
        with pytest.raises(ValueError, match="factor"):
            prepare()
    assert not (tmp_path / "builds.json").exists()
    result = prepare()
    assert prepare() == result and result["records"] == records
    observed["B"]["binary"] = "8" * 64
    with pytest.raises(ValueError, match="incompatible"):
        prepare()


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


def test_changed_capture_repeats_all_dependents_only_once(tmp_path):
    from test_trial_screen import simulated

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
        execute(tmp_path, plan, "c" * 64, run)
    assert seen[26:] == seen[:26]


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

    plan = schedule("screen")
    called = []

    def measure(arm, path):
        called.append(arm["name"])
        return simulated(arm, plan, 107 if len(called) > 38 else 106)

    execute(tmp_path, plan, "d" * 64, measure)
    (tmp_path / "attempts/pressure/0001/values.json").unlink()
    for _ in range(2):
        execute(tmp_path, plan, "d" * 64, measure)
    assert called[38:] == ["pressure", *called[26:38]]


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
    monkeypatch.setattr(h.hip, "check_containers", lambda paths, **kw: None)
    with pytest.raises(h.Disrupted):
        h.recover_guests(tmp_path)
    assert calls == []
    monkeypatch.setattr(h.subprocess, "check_output", lambda *a, **kw: "a" * 64)
    h.recover_guests(tmp_path)
    assert len(calls) == 1 and calls[0][-1] == "a" * 64


def test_pending_screen_survives_slow_stages_and_reports_reuse(trial_source, tmp_path, monkeypatch):
    import time
    from contextlib import nullcontext
    from types import SimpleNamespace

    from test_trial_screen import simulated, simulated_builds

    from assessment import trial_hip as h
    from assessment.trial_review import read

    plan = schedule("screen")
    root = tmp_path / "screen"
    root.mkdir()
    (root / "manifest.json").write_text('{"pending":"screen"}')
    (root / "failure.log").write_text("private prior failure")
    now = [0]
    monkeypatch.setattr(
        h, "time", SimpleNamespace(monotonic=lambda: now[0], strftime=time.strftime, gmtime=time.gmtime)
    )
    monkeypatch.setattr(h, "pins", lambda p: "f" * 40)
    monkeypatch.setattr(h.hip, "device_available", lambda _: True)
    monkeypatch.setattr(h.hip, "device_lock", lambda _: nullcontext())
    monkeypatch.setattr(h.subprocess, "check_output", lambda *a, **kw: "fixture")
    original = Source.seal
    checks = []

    def slow_seal(self):
        checks.append(1)
        now[0] += 86400
        return original(self)

    def prepare(*args):
        return simulated_builds(plan)

    calls = []

    def measure(source, seal, render, images, plan, progress, rows, arm, path):
        import signal

        now[0] += 86400
        calls.append(arm["name"])
        progress.show()
        if arm["name"] == "K-0-c" and len(calls) == 4:
            signal.raise_signal(signal.SIGINT)
        return simulated(arm, plan, 105)

    monkeypatch.setattr(Source, "seal", slow_seal)
    monkeypatch.setattr(h, "prepare", prepare)
    monkeypatch.setattr(h, "guest", measure)
    with pytest.raises(KeyboardInterrupt):
        h.screen(trial_source.state, trial_source.catalog, root, plan)
    assert read(root / "review.zip")["reason"] == "interrupted"
    for _ in range(2):
        assert h.screen(trial_source.state, trial_source.catalog, root, plan)
    assert len(checks) == 6
    assert calls[:6] == ["capture", "pressure", "K-0-r", "K-0-c", "K-0-r", "K-0-c"]
    assert len(calls) == 28
    log = (root / "progress.log").read_text()
    for token in (
        "elapsed",
        "86400s",
        "free",
        "pair 1/3",
        "attempt 1",
        "26/26",
        "reusing",
        "rechecking stopped source",
        "review written",
    ):
        assert token in log
    assert "wall left" not in log and "private prior failure" not in log
    assert read(root / "review.zip")["complete"]


def test_copy_has_no_predicted_size_or_duration_gate(trial_source, tmp_path, monkeypatch):
    import subprocess

    s = Source(trial_source.state, trial_source.catalog, tmp_path / "r")
    original = subprocess.run
    calls = []

    def copy(cmd, **kwargs):
        if cmd[0] == "cp":
            calls.append(kwargs.get("timeout"))
        return original(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "run", copy)
    with s.lock():
        seal = s.seal()
        with s.clone(seal):
            pass
        assert calls == [None]

        def full_disk(cmd, **kwargs):
            raise subprocess.CalledProcessError(1, cmd)

        from assessment.trial_workstation import Disrupted

        monkeypatch.setattr(subprocess, "run", full_disk)
        with pytest.raises(Disrupted, match="private copy"):
            with s.clone(seal):
                pytest.fail("guest started after failed copy")
        assert not list(s.root.glob("copy-*"))
        assert s.seal() == seal


def test_screen_waits_through_busy_device_without_controller_timeout(tmp_path, monkeypatch):
    from pathlib import Path

    from assessment import trial_hip as h

    checks = []
    readings = iter([13] * 25 + [0, 0, 0])

    def podman(*args, **kwargs):
        assert kwargs.get("timeout") is None
        checks.append(True)
        return ""

    monkeypatch.setattr(h.hip.subprocess, "check_output", podman)
    monkeypatch.setattr(Path, "read_text", lambda p: str(next(readings)))
    monkeypatch.setattr(h.hip.time, "sleep", lambda _: None)
    messages = []
    h.hip.require_idle(Path("/dev/dri/renderD128"), tmp_path, wait=messages.append)
    assert len(checks) >= 2 and messages and "busy" in messages[0]


def test_guest_progress_and_private_stderr_are_separate(tmp_path):
    import sys
    import time

    from assessment import trial_hip as h

    progress = h.Progress(tmp_path, time.monotonic())
    cmd = [
        sys.executable,
        "-c",
        "import sys; print('007 | off replay', flush=True); print('private detail', file=sys.stderr)",
    ]
    assert h.run_guest(cmd, tmp_path, progress).returncode == 0
    assert "private detail" in (tmp_path / "guest.log").read_text()
    log = (tmp_path / "progress.log").read_text()
    assert "off replay" in log and "private detail" not in log


@pytest.mark.parametrize("first,second", [("K-0-r", "K-0-c"), ("K-1-c", "K-1-r")])
@pytest.mark.parametrize("lost", [None, "values.json"])
def test_failed_arm_before_interrupted_partner(tmp_path, first, second, lost):
    from test_trial_screen import simulated

    from assessment.trial_records import outcome
    from assessment.trial_workstation import Disrupted, resume_state

    plan = schedule("screen")
    calls = []

    def run(arm, path):
        calls.append(arm["name"])
        if arm["name"] == second:
            raise KeyboardInterrupt
        data = simulated(arm, plan, 105)
        if arm["name"] == first:
            data["metrics"]["errors"] = 1
        return data

    with pytest.raises(KeyboardInterrupt):
        execute(tmp_path, plan, "a" * 64, run)
    path = tmp_path / "attempts" / first / "0001"
    if lost:
        (path / lost).unlink()
    assert outcome(path) == "guard"
    assert resume_state(tmp_path, plan)[1]
    before = calls.copy()
    for _ in range(2):
        with pytest.raises(Disrupted, match="failed"):
            execute(tmp_path, plan, "a" * 64, run)
        assert calls == before


@pytest.mark.parametrize("case", ["digest", "missing", "pin", "interrupt", "read_error"])
def test_closing_verification_distinguishes_drift_from_interruption(tmp_path, monkeypatch, case):
    from contextlib import nullcontext

    from test_trial_screen import simulated, simulated_builds

    from assessment import trial_hip as h
    from assessment.trial_review import read
    from assessment.trial_workstation import resume_state

    plan = schedule("screen")
    root, state, catalog = (tmp_path / d for d in ("screen", "state", "catalog"))
    catalog.mkdir()
    state.mkdir()
    for name in ("writer.lock", "archive.sqlite", "generation-00000001.pt"):
        (state / name).touch()
    checks = []
    calls = []

    def seal(self):
        checks.append(self.root)
        if len(checks) == 2 and case != "pin":
            raise {
                "digest": ValueError("generation digest mismatch"),
                "missing": FileNotFoundError("lineage.sqlite"),
                "interrupt": KeyboardInterrupt(),
                "read_error": OSError("temporary read error"),
            }[case]
        return dict(identity=dict(files={}))

    def measure(source, opening, render, images, plan, progress, rows, arm, path):
        calls.append(arm["name"])
        return simulated(arm, plan, 105)

    monkeypatch.setattr(Source, "seal", seal)
    monkeypatch.setattr(h, "pins", lambda p: ("e" if case == "pin" and len(checks) == 2 else "f") * 40)
    monkeypatch.setattr(h.hip, "device_available", lambda _: True)
    monkeypatch.setattr(h.hip, "device_lock", lambda _: nullcontext())
    monkeypatch.setattr(h.subprocess, "check_output", lambda *a, **kw: "fixture")
    images = simulated_builds(plan)
    monkeypatch.setattr(h, "prepare", lambda *args: images)
    monkeypatch.setattr(h, "guest", measure)
    if case == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            h.screen(state, catalog, root, plan)
    else:
        assert not h.screen(state, catalog, root, plan)
    reason = {"interrupt": "interrupted", "read_error": "recheck"}.get(case, "drift")
    report = read(root / "review.zip")
    assert report["reason"] == reason and not report["complete"]
    assert resume_state(root, plan)[1] == (reason == "drift")
    for _ in range(2):
        if reason == "drift":
            with pytest.raises(ValueError, match="fresh output"):
                h.screen(state, catalog, root, plan)
            assert read(root / "review.zip") == report
        else:
            assert h.screen(state, catalog, root, plan)
    assert len(calls) == 26


def test_opening_reuses_only_verified_publication(tmp_path, monkeypatch):
    from assessment import sampler_files as files, trial_replay as replay

    head = dict(
        generation=3,
        digest="a" * 64,
        status=dict(
            run_id="run", model_version=5, compact_weights_sha256="b" * 64, catalog_revision="rev"
        ),
    )
    reads = []
    monkeypatch.setattr(files, "checkpoint", lambda _: head)
    monkeypatch.setattr(files, "file_digest", lambda f: reads.append(f) or head["digest"])
    host = replay.publication_identity(head)
    assert not reads
    assert replay.opening(tmp_path) == host
    assert reads == [tmp_path / "generation-00000003.pt"]
    monkeypatch.setattr(files, "file_digest", lambda _: "f" * 64)
    with pytest.raises(ValueError, match="mismatch"):
        replay.opening(tmp_path)
