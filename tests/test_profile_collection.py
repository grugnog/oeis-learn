import json

import pytest

from fixtures.profile import inventory


def test_profile_identity_and_attempt(tmp_path, profile_cli):
    import profile_capture as c

    run = c.manifest(dict(revision="a", options={"b": 1, "a": 0}))
    assert run["id"] == c.manifest(dict(options={"a": 0, "b": 1}, revision="a"))["id"]
    assert run["id"] != c.manifest(dict(revision="b"))["id"]
    attempt = c.Attempt(tmp_path, "system", run["id"])
    assert c.reusable(tmp_path, "system", run["id"]) is None
    attempt.stage("measure")
    with pytest.raises(ValueError):
        attempt.stage("restore")
    with pytest.raises(ValueError):
        attempt.finish("completed", {})
    attempt.finish("failed", {}, "test")
    assert c.reusable(tmp_path, "system", run["id"]) is None
    retry = c.Attempt(tmp_path, "system", run["id"])
    assert retry.number == 2
    retry.finish("limited", {}, "unavailable")
    assert c.reusable(tmp_path, "system", run["id"])["status"] == "limited"
    assert c.reusable(tmp_path, "system", "invalid") is None


def test_schedule_resume_partial_and_damage(tmp_path, profile_cli):
    from profile_capture import manifest, schedule, execute
    plan = schedule("full", "hip")
    assert plan == ["system", "python", "native", "rocm", "training", "calibration"]
    assert schedule("rocm", "hip") == ["rocm", "training"]
    assert schedule("python", "cpu") == ["python", "calibration"]
    calls = []
    tools = {}
    ident = manifest(dict(schedule=plan))

    def run(attempt, split, results):
        kind = attempt.record["kind"]
        calls.append(kind)
        if kind != "system":
            assert split == [2, 3, 4]
        (attempt.path / "raw").write_bytes(b"ok")
        if kind == "rocm" and calls.count(kind) == 1:
            raise KeyboardInterrupt
        return dict(split=[2, 3, 4], before={"generation": 2}, after={"generation": 3},
                    limitations=["missing sensor"] if kind == "native" else [])

    def resume():
        return execute(tmp_path, ident, tools, run)
    first = resume()
    assert first["cancelled"] and first["passes"]["rocm"]["status"] == "interrupted"
    full = resume()
    assert full["passes"]["native"]["status"] == "limited"
    assert len(full["history"]["rocm"]) == 2
    resume()
    assert calls == plan[:4] + plan[3:]
    (tmp_path / "attempts/rocm/0002/raw").write_bytes(b"changed")
    resume()
    assert calls[-1] == "rocm" and calls.count("system") == 1
    tools["native"] = "available"
    resume()
    assert calls[-1] == "native"
    with pytest.raises(ValueError, match="different"):
        execute(tmp_path, manifest(dict(schedule=plan, different=True)), tools, run)


@pytest.mark.parametrize("device", ["cpu", "hip"])
def test_direct_system_invocation_overrides_burn_in_and_maintenance(profile_cli, tmp_path, monkeypatch, device):
    from argparse import Namespace

    monkeypatch.setenv("OEIS_COMPARE_REWRITES", "1")
    monkeypatch.setenv("OEIS_MAINTENANCE", "follow")
    monkeypatch.setenv("OEIS_AUTO_WORKERS", "1")
    for lane in profile_cli.FIXED_WORKERS:
        monkeypatch.delenv("OEIS_" + lane.upper() + "_WORKERS", raising=False)
    for direct in (False, True):
        args = Namespace(device=device, output=tmp_path, render_node="/dev/dri/renderD128", system_seconds=360,
                         warmup_seconds=90, evaluation_study=True, direct_only=direct)
        command, _ = profile_cli.invocation(args, "system", tmp_path, tmp_path, "build", "image")
        assert "--auto-workers" in command and "--evaluation-study" in command
        assert ("--direct-only" in command) == direct
        assert ("--compare-rewrites" in command) != direct
        assert "--guard-rewrites" not in command
        assert command[command.index("--maintenance") + 1] == ("off" if direct else "follow")


def test_direct_clone_skips_only_execution_pages_and_sidecars(profile_cli):
    files = dict.fromkeys(["cache.sqlite", "requests.sqlite", "prompts/index", "recovery/executions.sqlite",
                           "executions.sqlite", "executions.sqlite-shm", "executions.sqlite-wal",
                           "executions.sqlite-journal"], {"size": 10})
    direct = profile_cli.clone_inventory(files, direct=True)
    assert set(direct) == {"cache.sqlite", "requests.sqlite", "prompts/index", "recovery/executions.sqlite"}
    assert len(profile_cli.clone_inventory(files, direct=False)) == len(files) == 8


def test_blocked_schedule_and_space(tmp_path, profile_cli, monkeypatch):
    import profile_capture as c

    def fail(*args):
        raise ValueError("missing publication")
    outcome = c.execute(tmp_path, c.manifest(dict(schedule=["system", "python"])), {}, fail)
    assert outcome["errors"] and not outcome["results"]
    assert outcome["passes"]["python"]["status"] == "limited"
    log = (tmp_path / "attempts/system/0001/supervisor.log").read_text()
    assert "Traceback" in log and "ValueError: missing publication" in log
    monkeypatch.setattr(c.shutil, "disk_usage", lambda p: type("Disk", (), dict(free=100)))
    with pytest.raises(OSError, match="space"):
        c.space(tmp_path, 1000)


def test_learner_traceback_only_for_profile(profile_cli, tmp_path, monkeypatch, capsys):
    from argparse import Namespace
    from oeis_learn import run

    def fail(*args):
        raise RuntimeError("private failure")

    monkeypatch.setattr(run, "saved_status", fail)
    monkeypatch.delenv("OEIS_PROFILE_TRACEBACK", raising=False)
    args = Namespace(command="status", state="unused", entry=None)
    assert run.dispatch_command(args) == 1
    assert capsys.readouterr().err == "private failure\n"
    _, env = profile_cli.command("system", tmp_path, 1, False, None)
    monkeypatch.setenv("OEIS_PROFILE_TRACEBACK", env["OEIS_PROFILE_TRACEBACK"])
    assert run.dispatch_command(args) == 1
    log = capsys.readouterr().err
    assert "Traceback" in log and "in fail" in log and "RuntimeError: private failure" in log


@pytest.fixture
def profile_inputs(tmp_path):
    state, catalog = tmp_path / "source", tmp_path / "catalog"
    (state / "recovery").mkdir(parents=True)
    catalog.mkdir()
    for path in ("publisher.lock", "cache.sqlite", "cache.sqlite-wal", "current.sqlite", "recovery/point"):
        (state / path).write_text(path)
    (catalog / "inventory.sqlite").write_bytes(b"fixed catalog")
    (state / "launch.json").write_text(json.dumps(dict(state=str(state), catalog=str(catalog),
                                                      history=str(state / "history"))))
    return state, catalog


def test_inventory_and_locking(profile_inputs, tmp_path, profile_cli):
    import profile_capture as c
    state, catalog = profile_inputs
    before = inventory(state, catalog)
    committed = ({"generation": 1}, [state / "recovery/point"])

    def seal():
        root, files = profile_cli.source_files(state, current=committed)
        assert set(files) == {state / p for p in ("recovery/point", "cache.sqlite", "cache.sqlite-wal")}
        return c.source_identity(state, root, files, current=committed)

    initial = seal()
    assert before == inventory(state, catalog)
    (state / "cache.sqlite-wal").write_bytes(b"changed")
    assert seal() != initial
    (catalog / "inventory.sqlite").write_bytes(b"changed")
    assert seal()["catalog"] != initial["catalog"]
    for invalid in (state, catalog/"nested", tmp_path):
        with pytest.raises(ValueError):
            with c.locked(state, catalog, invalid):
                pytest.fail()
    out = tmp_path / "out"
    with c.locked(state, catalog, out):
        pass  # cancelled during initial seals, before the first manifest
    with c.locked(state, catalog, out):
        with pytest.raises(ValueError, match="already running"):
            with c.locked(state, catalog, out):
                pytest.fail()
    (state / "cache.sqlite-shm").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="Indirect"):
        profile_cli.source_files(state, current=committed)
    (out / "unrelated").touch()
    with pytest.raises(ValueError, match="Unrelated"):
        with c.locked(state, catalog, out):
            pytest.fail()


def test_cli_rejects_unsafe_schedules(profile_cli, monkeypatch):
    import sys
    for flags in ("--mode training", "--mode native --native-seconds 0", "--mode full --bad",
                  "--device cpu --mode rocm", "--mode native --pmc BAD"):
        monkeypatch.setattr(sys, "argv", ["profile", "--output", "unused"]+flags.split())
        with pytest.raises(SystemExit) as error:
            profile_cli.main()
        assert error.value.code == 2


def test_native_failure_and_requested_interrupt(tmp_path, profile_cli, monkeypatch):
    import io
    import signal
    import profile_capture as capture
    import profile_review as review

    job = capture.Perf(tmp_path, io.StringIO())
    job.update("measure")
    result = dict(limitations=[])
    job.reduce(result)
    assert result["perf"]["reason"] == "targets"
    assert result["limitations"] == ["perf unavailable"]

    class Proc:
        returncode = None
        def poll(self):
            return self.returncode
        def send_signal(self, sig):
            self.returncode = -sig
        def wait(self, timeout):
            return self.returncode

    job = capture.Perf(tmp_path, io.StringIO())
    job.start, job.proc, job.roles = 42, Proc(), {"12":"solver"}
    job.data.write_bytes(b"data")
    def run(cmd, stdout, **kw):
        assert cmd[:4] == ["perf", "script", "-G", "--show-lost-events"]
        assert cmd[-2:] == ["-F", "pid,period,ip,sym,dso"]
        stdout.write(" 12/13 800 7b940223f982 oeis_core::fit::work (/private dir/_native.abi3.so)\n"
                     " 12 200 7faabb mpn_manager::mul(int, int) const (/private/libz3.so.5.4)\n"
                     " 12 100 7faabc [unknown] (/tmp/perf-12.map)\n")
    monkeypatch.setattr(capture.subprocess, "run", run)
    job.stop()
    result = dict(limitations=[])
    job.reduce(result)
    assert result["perf"]["record_exit"] == -signal.SIGINT
    assert result["native"]["by_role_ns"]["solver"] == {"fitting": 800, "z3_integer": 200, "anonymous": 100}
    assert result["native"]["sampled_ns"] == 1100
    assert "private" not in str(result)
    result["perf"]["secret"] = "secret"
    data = dict(modes=["native"], revision="a"*40, device="hip", source_verified=True,
                passes={"native": dict(status="completed",number=1)}, results={"native":result})
    m,t = review.portable(data)
    assert m["passes"]["native"]["perf"]["record_exit"] == -signal.SIGINT
    assert "secret" not in str(m)


def test_solver_deadline_and_rewrite_checks_follow_launch_settings(profile_cli, monkeypatch):
    import profile_capture

    for split in (None, [2, 12, 14]):
        keys = set()
        for seconds, compare in (("", "0"), ("30", "0"), ("30", "matches"), ("30", "1")):
            monkeypatch.setenv("OEIS_SOLVER_FIT_SECONDS", seconds)
            monkeypatch.setenv("OEIS_COMPARE_REWRITES", compare)
            options = profile_cli.learner_options("/state", "/catalog", "hip", split)
            assert ("--guard-rewrites" in options) == (compare == "matches")
            assert ("--compare-rewrites" in options) == (compare == "1")
            assert ("--solver-fit-seconds" in options) == bool(seconds)
            if seconds:
                assert options[options.index("--solver-fit-seconds") + 1] == seconds
            keys.add(profile_capture.manifest(dict(options=options))["id"])
        assert len(keys) == 4
    monkeypatch.setenv("OEIS_COMPARE_REWRITES", "unrecognized")
    with pytest.raises(ValueError, match="OEIS_COMPARE_REWRITES"):
        profile_cli.learner_options("/state", "/catalog", "cpu")


def test_profile_requires_verified_terminal_publication(profile_cli):
    head = dict(run_id="r", catalog_revision="c", generation=2, model_version=3, checkpoint_digest="d")
    first = dict(head, generation=1)
    saved = dict(head, save_generation=2)
    live = dict(saved, queued_by_stage={})
    profile_cli.verify_exit(first, head, live, saved)
    profile_cli.verify_exit(first, dict(head, generation=3), live, dict(saved, save_generation=3))
    for change in ({"run_id": "other"}, {"model_version": 4}, {"checkpoint_digest": "stale"},
                   {"save_generation": 1}):
        with pytest.raises(ValueError):
            profile_cli.verify_exit(first, head, live, dict(saved, **change))
    with pytest.raises(ValueError):
        profile_cli.verify_exit(first, head, live, None)
    with pytest.raises(ValueError):
        profile_cli.verify_exit(head, head, live, saved)
    rows = [dict(save_generation=g, training_metrics={"optimizer_steps": n})
            for g, n in [(1, 0), (2, 10), (2, 11)]]
    assert not profile_cli.continued(rows[:2])
    assert profile_cli.continued(rows)


def test_profile_selects_committed_current_inputs_and_lock(catalog, tmp_path, profile_cli):
    from contextlib import closing
    import fcntl
    import profile_capture as capture
    from oeis_learn.run import Run

    root = catalog({"A000001": [(x, x) for x in range(40)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu", seed=3, fast_workers=1,
                     solver_workers=1, check_workers=1)) as run:
        run.save()
        assert "evaluation_profile" not in run.progress()
    before = inventory(state, root)
    _, files = profile_cli.source_files(state)
    names = {p.relative_to(state).as_posix() for p in files}
    assert "prompts/projection.json" in names and "prompts/ranges.json" in names
    assert any(name.endswith(".commit") for name in names)
    assert "current.sqlite" not in names and "cache.sqlite" in names
    with (state / "publisher.lock").open("rb") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="Stop training"):
            with capture.locked(state, root, tmp_path / "profile"):
                pytest.fail()
    with capture.locked(state, root, tmp_path / "profile"):
        clone = tmp_path / "clone"
        clone.mkdir()
        profile_cli.prepare(state, files, clone)
        identity = profile_cli.checkpoint(state)
        assert profile_cli.checkpoint(clone) == identity and identity["generation"] == 1
        assert identity["policy_epoch"] == 1
        assert inventory(state, root) == before
        receipt = next((clone / "recovery").glob("*.commit"))
        receipt.write_text("{}")
        with pytest.raises(ValueError):
            profile_cli.checkpoint(clone)


@pytest.mark.parametrize("request_state", ["running", "submitted", "complete", "missing", "mismatch"])
def test_profile_clone_preserves_only_required_review_ancestry(profile_cli, catalog, tmp_path, request_state):
    from oeis_learn import checkpoint_pages, review
    from oeis_learn.compact import publication_transaction
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(i, i) for i in range(32)]})
    state, clone = tmp_path / "state", tmp_path / "clone"
    with CurrentArchive(root, state) as archive:
        progress = dict(catalog_snapshot=archive.snapshot["snapshot"], catalog_revision=archive.snapshot["revision"],
                        run_id="review", model_version=0, membership_generation=0,
                        policy_epoch=1, qualification_policy="current")
        archive.publish({"stamp": 1}, progress, lambda: 1)
        first = archive.points.head
        scope = "follow" if request_state == "submitted" else "once"
        job = review.command("start", state, catalog=root, operation="qualify", scope=scope)["id"]
        service = review.Service(archive)
        if request_state not in ("submitted", "mismatch"):
            row = service.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
            with publication_transaction(archive.db):
                service.enroll(row)
        if request_state == "complete":
            service.tick()
            assert service.report(job)["state"] == "complete"
        archive.publish({"stamp": 2}, progress, lambda: 2)
        middle = archive.points.head
        archive.publish({"stamp": 3}, progress, lambda: 3)
        if request_state == "mismatch":
            service.inbox.execute("UPDATE request_scope SET digest='invalid' WHERE id=?", (job,))
        latest_marker, middle_marker, first_marker = archive.points._records()

    directory = state / "recovery"
    ranges = set(checkpoint_pages.segments(directory / first["work"]))
    if request_state == "missing":
        (directory / "pages" / (first["work"] + ".json")).unlink()
    before = inventory(state)
    _, files = profile_cli.source_files(state)
    active = request_state in ("running", "submitted")
    assert {f for f in files if f.suffix == ".commit"} == (
        {latest_marker, middle_marker, first_marker} if active else {latest_marker})
    assert {f for f in files if f.parent.name == "pages"} == (ranges if active else set())
    assert not {directory / row["learner"] for row in (first, middle)}.intersection(files)
    assert directory / middle["work"] not in files
    assert len(set(files)) == len(files)
    clone.mkdir()
    profile_cli.prepare(state, files, clone)
    assert inventory(state) == before
    with CurrentArchive(root, clone) as resumed:
        assert resumed.generation == 3
        service = review.Service(resumed)
        service.tick()
        report = service.report(job)
        assert report["state"] == {"missing": "unavailable", "mismatch": "unavailable",
                                   "submitted": "following"}.get(request_state, "complete")
        assert report["input_generation"] == 1


def test_managed_current_profile_copies_verified_fallback_pages(profile_cli, catalog, tmp_path, monkeypatch):
    import hashlib
    import profile_capture as capture
    from oeis_learn import checkpoint_pages, state
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(i, i) for i in range(32)]})
    path = tmp_path / "managed"
    with CurrentArchive(root, path) as archive:
        progress = dict(catalog_snapshot=archive.snapshot["snapshot"], catalog_revision=archive.snapshot["revision"],
                        run_id="managed", model_version=0, membership_generation=0,
                        policy_epoch=1, qualification_policy="current")
        archive.publish({}, progress, lambda: 0)
        first, _ = archive.points.record()
        archive.publish({"changed": True}, progress, lambda: 1)
        latest, _ = archive.points.record()
        marker = archive.points._records()[0]
        marker.unlink()
        damaged = b"hash-valid but unreadable"
        latest["learner"] = hashlib.sha256(damaged).hexdigest()
        (marker.parent / latest["learner"]).write_bytes(damaged)
        data = json.dumps(latest).encode()
        (marker.parent / f"{2:016}-{hashlib.sha256(data).hexdigest()}.commit").write_bytes(data)
        checkpoint_pages.archive(marker.parent / first["work"])
    (path / "history/epoch-0/history").mkdir(parents=True)
    (path / "launch.json").write_text(json.dumps(dict(state=str(path), catalog=str(root),
                                                      history=str(path / "history"))))
    selected, files = profile_cli.source_files(path)
    assert selected == root
    assert any(p.parent.name == "pages" for p in files)
    assert (marker.parent / latest["learner"]) not in files
    source = capture.source_identity(path, root, files)
    assert source["publication"]["generation"] == 1
    assert source["publication"]["work_bytes"] > 0
    assert source["recovery_warnings"][0]["generation"] == 2
    assert str(path) not in json.dumps(source["recovery_warnings"])
    # On a stdlib-only HIP host, read the same validated inputs in the pinned
    # image without a writable state mount or a device.
    identity, required = capture.current_inputs(path)

    def simulate_image(cmd):
        assert "--network=none" in cmd and "--device" not in cmd
        assert f"type=bind,src={path},dst=/state,readonly" in cmd
        assert cmd[-3:-1] == ["test-image", "-c"]
        return json.dumps([identity, [str(p.relative_to(path)) for p in required]]).encode()

    with monkeypatch.context() as patch:
        patch.setattr(capture.subprocess, "check_output", simulate_image)
        assert capture.current_inputs(path, "test-image") == (identity, required)
    assert state.saved_status(path)["save_generation"] == 1
    with state.RecoveryPoints(path).publication() as (record, owner):
        assert record == first
    clone = tmp_path / "clone"
    clone.mkdir()
    profile_cli.prepare(path, files, clone)
    assert profile_cli.checkpoint(clone) == source["publication"]
    with CurrentArchive(root, clone) as archive:
        assert archive.generation == 1


@pytest.mark.parametrize("fault", ["roots", "parent", "version", "steps", "ranges", "missing",
                                    "duplicate", "format", "io", "projection"])
def test_shared_current_selection_distinguishes_damage_from_unavailability(
        profile_cli, catalog, tmp_path, monkeypatch, fault):
    import hashlib
    import profile_capture as capture
    from oeis_learn import state
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(n, n) for n in range(32)]})
    folder = tmp_path / "paired"
    with CurrentArchive(root, folder) as run:
        summary = dict(catalog_snapshot=run.snapshot["snapshot"], catalog_revision=run.snapshot["revision"],
                       run_id="selector", model_version=0, membership_generation=0,
                       policy_epoch=1, qualification_policy="current")
        for generation in (1, 2):
            run.publish({"version": generation}, summary, lambda: generation)
        marker = run.points._records()[0]

    row = json.loads(marker.read_bytes())
    if fault == "io":
        digest = state.RecoveryPoints.digest

        def transient(path):
            if path.name == row["work"]:
                raise PermissionError("temporary denial")
            return digest(path)

        monkeypatch.setattr(state.RecoveryPoints, "digest", staticmethod(transient))
        for select in (state.saved_status, capture.current_inputs):
            with pytest.raises(PermissionError, match="temporary denial"):
                select(folder)
        return
    if fault == "projection":
        (folder / "prompts" / row["inputs"]["configuration"]["visible"]["digest"]).unlink()
        for select in (state.saved_status, capture.current_inputs):
            with pytest.raises((ValueError, FileNotFoundError), match="projection|catalog|No such file"):
                select(folder)
        return
    if fault == "missing":
        for path in run.points._records():
            (marker.parent / json.loads(path.read_bytes())["learner"]).unlink(missing_ok=True)
        for select in (state.saved_status, capture.current_inputs):
            with pytest.raises(ValueError, match="no valid recovery point"):
                select(folder)
        return
    if fault != "duplicate":
        marker.unlink()
    if fault == "steps":
        row["step_history"] = dict(last=1000)
    elif fault == "ranges":
        from oeis_learn import checkpoint_pages
        work = marker.parent / row["work"]
        checkpoint_pages.archive(work)
        _, part, *_ = checkpoint_pages.segments(work)
        part.write_bytes(b"damaged range")
    elif fault == "roots":
        row["inputs"]["roots"]["membership"] = "0" * 64
    elif fault == "parent":
        row["parent"] = [1, "0" * 64]
    elif fault == "version":
        row["summary"]["model_version"] += 1
    elif fault == "format":
        row["format"] = 2
    data = json.dumps(row, indent=1).encode()
    (marker.parent / f"{2:016}-{hashlib.sha256(data).hexdigest()}.commit").write_bytes(data)
    if fault == "format":
        for select in (state.saved_status, capture.current_inputs):
            with pytest.raises(ValueError, match="unsupported recovery format"):
                select(folder)
        return
    status = state.saved_status(folder)
    profile, _ = capture.current_inputs(folder)
    with CurrentArchive(root, folder) as restored:
        assert status["save_generation"] == profile["generation"] == restored.generation == 1
        assert restored.rejected == status["recovery_warnings"]
        assert restored.rejected and len(restored.rejected) == 1
    with pytest.raises(ValueError, match="no valid recovery point"):
        state.RecoveryPoints(folder).record(2)


def test_profile_restore_and_status_share_semantic_learner_probe(profile_cli, catalog, tmp_path):
    """The newest files all hash correctly but the optimizer cannot resume."""
    import hashlib
    import random
    import torch
    from contextlib import closing
    import profile_capture as capture
    from fixtures.learner import admit_identity
    from oeis_learn import state
    from oeis_learn.run import Run

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    folder = tmp_path / "semantic"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, folder, "cpu", seed=9, **options)) as run:
        admit_identity(run, "A000001")
        run.update_learner(1)
        run.save()
        run.update_learner(1)
        run.save()
        marker = run.archive.points._records()[0]
    row = json.loads(marker.read_bytes())
    saved = torch.load(marker.parent / row["learner"], map_location="cpu", weights_only=True)
    saved["bundle"]["learner"]["optimizer"]["state"].clear()
    bad = marker.parent / "broken"
    torch.save(saved, bad)
    row["learner"] = hashlib.sha256(bad.read_bytes()).hexdigest()
    bad.rename(marker.parent / row["learner"])
    marker.unlink()
    data = json.dumps(row, indent=1).encode()
    (marker.parent / f"{2:016}-{hashlib.sha256(data).hexdigest()}.commit").write_bytes(data)
    cpu, rng = torch.get_rng_state(), random.getstate()
    status = state.saved_status(folder)
    identity, files = capture.current_inputs(folder)
    assert identity["generation"] == status["save_generation"] == 1
    assert all(p.name != row["learner"] for p in files)
    assert status["recovery_warnings"] and "optimizer" in status["recovery_warnings"][0][1]
    assert identity["recovery_warnings"] == [dict(generation=2, reason="optimizer")]
    assert torch.equal(cpu, torch.get_rng_state()) and random.getstate() == rng
    with closing(Run(root, folder, "cpu", **options)) as restored:
        assert restored.archive.generation == 1
        assert restored.archive.rejected == status["recovery_warnings"]
