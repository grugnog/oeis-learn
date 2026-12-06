import importlib.util
import json
import shutil
import subprocess
import sys
import tarfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location("sampler_trial", Path(__file__).parents[1] / "scripts/trial-program-sampling.py")
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


def test_live_masks_match_typed_prefixes_and_validate_destination():
    from assessment.replay_sampler import grammar_check
    from oeis_learn import _native

    grammar_check()
    batch = _native.GrammarBatch([4])
    width = len(_native.vocabulary())
    for bad in (bytearray(width - 1), bytearray(width + 1), memoryview(bytearray(2 * width))[::2]):
        with pytest.raises(ValueError, match="live row"):
            batch.fill_live_masks(bad)
    with pytest.raises(BufferError):
        batch.fill_live_masks(bytes(width))
    for token in json.loads(_native.tokens("(program (return $index))")):
        batch.step([token])
    batch.fill_live_masks(bytearray())
    assert batch.masks()[0][0]


def test_fixed_cpu_inputs_from_a_bundle_and_real_resume(catalog, tmp_path):
    from assessment.replay_sampler import prepare, replay
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({f"A{i:06d}": [(n, i + n) for n in range(6)] for i in range(1, 257)})
    source, work = tmp_path / "source", tmp_path / "inputs"
    with Run(root, source, "cpu", seed=42, fast_workers=1, solver_workers=1, check_workers=1):
        pass
    status = saved_status(source)
    db = work / "db"
    db.mkdir(parents=True)
    shutil.copyfile(source / "archive.sqlite", db / "archive.sqlite")
    bundles = tmp_path / "bundles"
    bundles.mkdir()
    generation, = source.glob("generation-*.pt")
    (bundles / generation.name).hardlink_to(generation)
    receipt = prepare(work, bundles, root, status["checkpoint_digest"], ["cpu"])
    assert receipt["publication"]["model_version"] == status["model_version"]
    checked = replay(work, root, "cpu", verify=True, candidate=True)
    assert len(checked["resume"]["buffered"]) == 56 and len(checked["resume"]["fresh"]) == 64
    assert checked["cases"] == replay(work, root, "cpu", verify=True)["cases"]
    timed = replay(work, root, "cpu", verify=False)
    for observed, expected in zip(timed["cases"], checked["cases"], strict=True):
        assert observed["wall_ns"] > 0 and observed["thread_cpu_ns"] > 0
        assert (observed["tokens"], observed["steps"]) == (expected["tokens"], expected["steps"])


def fixed_receipt(arm, action, *, faster=True):
    case = dict(kind="ordinary", tokens=19, steps=8)
    if action == "time":
        case.update(wall_ns=80 if faster and arm == "candidate" else 100, thread_cpu_ns=50)
    else:
        case.update(tokens_by_row=[[3, 7, 15, 2]], rng="same")
    return dict(cases=[case])


def test_failed_equivalence_and_flat_fixed_replay_stop_before_live(tmp_path):
    def worker(arm, action, device, path):
        rec = fixed_receipt(arm, action, faster=False)
        if arm == "candidate" and device == "hip" and broken:
            rec["cases"][0]["rng"] = "different"
        trial.profile.write(path, rec)
    broken = True
    with pytest.raises(ValueError, match="RNG or resume differ"):
        trial.fixed_trials(worker, tmp_path)
    assert not list(tmp_path.glob("time-*"))
    broken = False
    result = trial.fixed_trials(worker, tmp_path)
    assert not result["advance"] and len(result["rounds"]) == 5


def test_active_collector_prevents_a_competing_trial(tmp_path):
    lockfile = tmp_path / "writer.lock"
    lockfile.touch()
    with lockfile.open("rb") as other, ExitStack() as resources:
        trial.fcntl.flock(other, trial.fcntl.LOCK_SH | trial.fcntl.LOCK_NB)
        with pytest.raises(ValueError, match="another collector"):
            trial.run_trial(SimpleNamespace(state=tmp_path, catalog=tmp_path), tmp_path, tmp_path, resources)


def starting_save():
    return dict(save_generation=95, checkpoint_digest=trial.G95, model_version=15,
                run_id="g95", catalog_revision="catalog", discovery_policy="trial",
                decoded_tokens=0, training_metrics=dict(optimizer_steps=0), proposal_sources=dict(model=dict(submitted=0)),
                fast_workers=2, solver_workers=16, check_workers=8, solver_fit_seconds=30,
                proposal_batch_size=64, training_batch_size=32, independent_draw_rate=1,
                archive_transfer=True, cross_target_matching=True)


def live_report(parent, before, revision, image, rate, *, pause=False):
    report = parent / "oeis-perf-fake"
    report.mkdir(parents=True)
    write = trial.profile.write
    write(report / "environment.json", dict(revision=revision, image=image, collector_revision="collector",
          gpu_device="/sys/class/drm/writer.lock/device",
          options=dict(mode="system", warmup_seconds=300, system_seconds=1800)))
    write(report / "before.json", before)
    write(report / "result.json", dict(complete=True))
    rows = []
    for step in range(361):
        stalled = pause and step >= 2
        p = dict(before, source_revision=revision, elapsed_seconds=300 + step * 5 + int(stalled) * 45, decoded_tokens=rate * step,
                 decoder_steps=5 * step, training_metrics=dict(optimizer_steps=step),
                 proposal_sources=dict(model=dict(submitted=rate * step)), save_generation=95,
                 solved_full=step, worker_failures=0,
                 coordinator_timing=dict(phase_ns={"sample": [1000 * step, 500 * step]},
                     full_gc=dict(collections=int(stalled), wall_ns=int(stalled) * 45_000_000_000)))
        rows.append(dict(progress=p))
    write(report / "first-live.json", dict(progress=dict(rows[0]["progress"], elapsed_seconds=0)))
    write(report / "system-start.json", dict(rows[0], monotonic_ns=10))
    write(report / "system-end.json", dict(rows[-1], monotonic_ns=20))
    write(report / "after.json", dict(rows[-1]["progress"], save_generation=96))
    (report / "system-progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with tarfile.open(parent / "oeis-perf-fake.tar.gz", "w:gz") as f:
        f.add(report, arcname=report.name)
    return report


def mark_failed_stop(report, **status):
    error = "Workload exited with 139. See trainer.log."
    trial.profile.write(report / "result.json", dict(complete=False, error=error, **status))
    (report / "after.json").unlink(missing_ok=True)
    marks = [dict(phase="ordinary system measurements end", monotonic_ns=21),
             dict(phase="save and stop copied learner", monotonic_ns=22)]
    (report / "phases.jsonl").write_text("".join(json.dumps(p) + "\n" for p in marks))
    trial.profile.write(report / "system-summary.json", {"active_seconds": 1800})
    return error


def test_only_a_verified_window_survives_a_stop_failure(tmp_path, monkeypatch):
    before = starting_save()
    report = live_report(tmp_path, before, "ref", "image", 100)
    error = mark_failed_stop(report)
    monkeypatch.setattr(trial.profile, "system_summary", lambda p: {"active_seconds": 1800})
    assert trial.measured_window(report, before, "ref", "image")["shutdown_error"] == error
    with pytest.raises(ValueError, match="GPU"):
        trial.measured_window(report, before, "ref", "image", gpu_device="another GPU")
    trial.profile.write(report / "system-summary.json", {"active_seconds": 12})
    with pytest.raises(ValueError, match="raw system measurements"):
        trial.measured_window(report, before, "ref", "image")
    endpoint = trial.read(report / "system-end.json")
    endpoint["progress"]["elapsed_seconds"] -= 12
    trial.profile.write(report / "system-end.json", endpoint)
    with pytest.raises(trial.IncompleteWindow, match="ended early"):
        trial.measured_window(report, before, "ref", "image")
    for code, requested in ((139, False), (143, True)):
        mark_failed_stop(report, workload_exit_code=code, stop_requested=requested)
        with pytest.raises(trial.IncompleteWindow, match="Workload exited"):
            trial.shutdown_error(report)
    mark_failed_stop(report)
    (report / "phases.jsonl").unlink()
    with pytest.raises(trial.IncompleteWindow):
        trial.shutdown_error(report)


def test_pause_sensitive_gains_and_mismatched_save(tmp_path):
    rows = []
    before = starting_save()
    for n, arm in enumerate(("reference", "candidate", "candidate", "reference")):
        report = live_report(tmp_path / str(n), before, arm, arm, 101 if arm == "candidate" else 100, pause=n == 0)
        rows.append(dict(arm=arm, **trial.measured_window(report, before, arm, arm)))
    result = trial.verdict(rows)
    assert result["outcome"] == "inconclusive_pause_sensitive"
    assert result["whole_window"]["reference"]["full_gc_seconds"] == 45
    assert result["excluding_pause_intervals"]["gain"] == pytest.approx(.01)
    with pytest.raises(ValueError, match="starting save"):
        trial.measured_window(report, {}, arm, arm)


@pytest.mark.parametrize("faster", [True, False])
def test_one_command_orders_arms_and_bundles_receipts(tmp_path, monkeypatch, faster):
    source = tmp_path / "state"
    source.mkdir()
    for name in ("writer.lock", "archive.sqlite"):
        (source / name).touch()
    before = starting_save()
    out = tmp_path / "results"
    monkeypatch.setenv("OEIS_RUN", str(source))
    monkeypatch.setenv("OEIS_CATALOG", str(tmp_path / "catalog"))
    monkeypatch.setenv("OEIS_RENDER_NODE", str(source / "writer.lock"))
    monkeypatch.setattr(sys, "argv", ["trial-program-sampling.py", "--output-dir", str(out)])
    monkeypatch.setattr(trial.profile, "image_id", lambda revision, path: revision)
    monkeypatch.setattr(trial.profile, "tools_ready", lambda *a: None)
    calls = []
    def run(*cmd, **kwargs):
        if cmd[0] == "podman":
            dest = next(out.glob("oeis-sampler-*/fixed"))
            action = cmd[cmd.index("assessment.replay_sampler") + 1]
            arm = "candidate" if trial.BUILDS["compact"][1] in cmd else "reference"
            outfile = dest / Path(cmd[cmd.index("--output") + 1]).name
            if action == "prepare":
                data = Path(next(str(arg).split(":")[0] for arg in cmd if str(arg).endswith(":/inputs:rw")))
                trial.profile.write(data / "before.json", before)
                trial.profile.write(outfile, dict(publication=dict(before, generation=95)))
            else:
                device = cmd[cmd.index(action) + 1:]
                calls.append((action, arm, device[device.index("--device") + 1]))
                trial.profile.write(outfile, fixed_receipt(arm, action, faster=faster))
        elif cmd[0] == sys.executable:
            arm = Path(cmd[cmd.index("--learner-checkout") + 1]).name
            rev = trial.BUILDS["compact"][trial.ARMS.index(arm)]
            assert cmd[cmd.index("--mode") + 1] == "system"
            assert cmd[cmd.index("--system-seconds") + 1] == "1800"
            assert kwargs["env"]["OEIS_HIP_IMAGE"] == rev
            calls.append(("live", arm, "hip"))
            live_report(Path(cmd[cmd.index("--output-dir") + 1]), before, rev, rev, 110 if arm == "candidate" else 100)
    monkeypatch.setattr(trial.profile, "run", run)
    trial.main()
    result, = out.glob("*/result.json")
    assert trial.read(result)["outcome"] == ("met_target" if faster else "stopped_after_fixed_replay")
    assert calls[:6] == [("verify", arm, device) for device in ("cpu", "hip")
                         for arm in ("reference", "reference", "candidate")]
    assert [arm for action, arm, _ in calls if action == "time"] == [
        "reference", "candidate", "candidate", "reference", "reference", "candidate", "candidate", "reference",
        "reference", "candidate"]
    assert [arm for action, arm, _ in calls if action == "live"] == (
        ["reference", "candidate", "candidate", "reference"] if faster else [])
    bundle, = out.glob("*.tar.gz")
    with tarfile.open(bundle) as f:
        assert len([n for n in f.getnames() if n.endswith(".tar.gz")]) == (4 if faster else 0)
        assert any(n.endswith("fixed/verify-hip-candidate.json") for n in f.getnames())


def test_resume_imports_failed_reference_and_records_new_candidate_failure(tmp_path, monkeypatch):
    before = starting_save()
    state, old, out = (tmp_path / n for n in ("state", "prior", "results"))
    state.mkdir()
    (state / "writer.lock").touch()
    (state / "archive.sqlite").touch()
    fixed = old / "fixed"
    fixed.mkdir(parents=True)
    revisions = dict(zip(trial.ARMS, trial.BUILDS["compact"], strict=True))
    write = trial.profile.write
    write(old / "builds.json", dict(archive="compact", collector="old", revisions=revisions, images=revisions, checkpoint=trial.G95))
    write(old / "before.json", before)
    write(fixed / "inputs.json", dict(publication=dict(before, generation=95)))
    write(old / "fixed-summary.json", trial.fixed_trials(
        lambda arm, act, dev, path: write(path, fixed_receipt(arm, act)), fixed))
    ref = live_report(old / "live-1-reference", before, revisions["reference"], revisions["reference"], 100)
    error = mark_failed_stop(ref)
    with tarfile.open(ref.with_suffix(".tar.gz"), "w:gz") as f:
        f.add(ref, arcname=ref.name)
    original = old.with_suffix(".tar.gz")
    with tarfile.open(original, "w:gz") as f:
        for p in [*old.glob("*.json"), *fixed.glob("*.json"), ref.with_suffix(".tar.gz")]:
            f.add(p, arcname=p.relative_to(tmp_path))
    monkeypatch.setenv("OEIS_RUN", str(state))
    monkeypatch.setenv("OEIS_CATALOG", str(tmp_path / "catalog"))
    monkeypatch.setenv("OEIS_RENDER_NODE", str(state / "writer.lock"))
    monkeypatch.setattr(sys, "argv", ["trial", "--resume", str(original), "--output-dir", str(out)])
    monkeypatch.setattr(trial.profile, "inspect_image", lambda image, revision: image)
    monkeypatch.setattr(trial.profile, "status", lambda image, copy: before)
    monkeypatch.setattr(trial.profile, "system_summary", lambda p: {"active_seconds": 1800})
    monkeypatch.setattr(trial.profile, "tools_ready", lambda *a: None)
    live = []

    def run(*cmd, **kwargs):
        assert cmd[0] != "podman", "fixed checks should be imported"
        if cmd[0] == sys.executable:
            arm = Path(cmd[cmd.index("--learner-checkout") + 1]).name
            live.append(arm)
            dest = Path(cmd[cmd.index("--output-dir") + 1])
            report = live_report(dest, before, revisions[arm], revisions[arm], 110 if arm == "candidate" else 100)
            if len(live) == 1:
                mark_failed_stop(report, workload_exit_code=139, stop_requested=True)
                with tarfile.open(report.with_suffix(".tar.gz"), "w:gz") as f:
                    f.add(report, arcname=report.name)
                raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(trial.profile, "run", run)
    trial.main()
    assert live == ["candidate", "candidate", "reference"]
    result_file, = out.glob("*/result.json")
    result = trial.read(result_file)
    assert result["complete"] and result["throughput_outcome"] == "met_target"
    assert result["outcome"] == "inconclusive_shutdown"
    assert result["shutdown_failures"] == [dict(window=i, arm=a, error=error)
                                           for i, a in [(1, "reference"), (2, "candidate")]]
    assert (result_file.parent / "live-1-reference" / ref.with_suffix(".tar.gz").name).read_bytes() == ref.with_suffix(".tar.gz").read_bytes()
    assert trial.read(result_file.parent / "builds.json")["fixed_collector"] == "old"

    rows = trial.read(result_file.parent / "windows.json")
    rows[1]["shutdown_error"] = None
    assert trial.verdict(rows)["outcome"] == "met_target"
    rows[-1]["shutdown_error"] = error
    assert trial.verdict(rows)["outcome"] == "inconclusive_shutdown"

    live.clear()
    monkeypatch.setattr(sys, "argv", ["trial", "--resume", str(result_file.parent), "--output-dir", str(out)])
    trial.main()
    assert live == []
    monkeypatch.setattr(trial.profile, "status", lambda image, copy: dict(before, save_generation=96))
    with pytest.raises(ValueError, match="starting save differs"):
        trial.main()
    assert live == []
