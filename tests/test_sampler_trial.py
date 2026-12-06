import importlib.util
import json
import shutil
import sys
import tarfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

from assessment.replay_sampler import grammar_check, prepare, replay
from oeis_learn import _native
from oeis_learn.run import Run
from oeis_learn.state import saved_status


spec = importlib.util.spec_from_file_location("sampler_trial", Path(__file__).parents[1] / "scripts/trial-program-sampling.py")
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


def test_live_masks_match_typed_prefixes_and_validate_destination():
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


def live_report(parent, before, revision, image, rate, *, pause=False):
    report = parent / "oeis-perf-fake"
    report.mkdir(parents=True)
    write = trial.profile.write
    write(report / "environment.json", dict(revision=revision, image=image, options=dict(mode="system")))
    write(report / "before.json", before)
    write(report / "result.json", dict(complete=True))
    rows = []
    for step in range(5):
        stalled = pause and step >= 2
        p = dict(elapsed_seconds=step * 5 + int(stalled) * 27, decoded_tokens=rate * step,
                 decoder_steps=5 * step, training_metrics=dict(optimizer_steps=step),
                 proposal_sources=dict(model=dict(submitted=rate * step)), save_generation=95,
                 solved_full=step, worker_failures=0,
                 coordinator_timing=dict(phase_ns={"sample": [1000 * step, 500 * step]},
                     full_gc=dict(collections=int(stalled), wall_ns=int(stalled) * 27_000_000_000)))
        rows.append(dict(progress=p))
    write(report / "system-start.json", rows[0])
    write(report / "system-end.json", rows[-1])
    (report / "system-progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with tarfile.open(parent / "oeis-perf-fake.tar.gz", "w:gz") as f:
        f.add(report / "result.json", arcname="result.json")
    return report


def test_pause_sensitive_gains_and_mismatched_save(tmp_path):
    rows = []
    before = {"checkpoint_digest": "test"}
    for n, arm in enumerate(("reference", "candidate", "candidate", "reference")):
        report = live_report(tmp_path / str(n), before, arm, arm, 101 if arm == "candidate" else 100, pause=n == 0)
        rows.append(dict(arm=arm, **trial.measured_window(report, before, arm, arm)))
    result = trial.verdict(rows)
    assert result["outcome"] == "inconclusive_pause_sensitive"
    assert result["whole_window"]["reference"]["full_gc_seconds"] == 27
    assert result["excluding_pause_intervals"]["gain"] == pytest.approx(.01)
    with pytest.raises(ValueError, match="starting save"):
        trial.measured_window(report, {}, arm, arm)


@pytest.mark.parametrize("faster", [True, False])
def test_one_command_orders_arms_and_bundles_receipts(tmp_path, monkeypatch, faster):
    source = tmp_path / "state"
    source.mkdir()
    for name in ("writer.lock", "archive.sqlite"):
        (source / name).touch()
    before = dict(save_generation=95, checkpoint_digest=trial.G95)
    out = tmp_path / "results"
    monkeypatch.setenv("OEIS_RUN", str(source))
    monkeypatch.setenv("OEIS_CATALOG", str(tmp_path / "catalog"))
    monkeypatch.setenv("OEIS_RENDER_NODE", str(source / "writer.lock"))
    monkeypatch.setattr(sys, "argv", ["trial-program-sampling.py", "--output-dir", str(out)])
    monkeypatch.setattr(trial.profile, "image_id", lambda revision, path: revision)
    monkeypatch.setattr(trial.profile, "tools_ready", lambda *a: None)
    calls = []
    def run(*cmd):
        if cmd[0] == "podman":
            dest = next(out.glob("oeis-sampler-*/fixed"))
            action = cmd[cmd.index("assessment.replay_sampler") + 1]
            arm = "candidate" if trial.BUILDS["compact"][1] in cmd else "reference"
            outfile = dest / Path(cmd[cmd.index("--output") + 1]).name
            if action == "prepare":
                data = Path(next(str(arg).split(":")[0] for arg in cmd if str(arg).endswith(":/inputs:rw")))
                trial.profile.write(data / "before.json", before)
                trial.profile.write(outfile, dict(publication=before))
            else:
                device = cmd[cmd.index(action) + 1:]
                calls.append((action, arm, device[device.index("--device") + 1]))
                trial.profile.write(outfile, fixed_receipt(arm, action, faster=faster))
        elif cmd[0] == sys.executable:
            arm = Path(cmd[cmd.index("--learner-checkout") + 1]).name
            rev = trial.BUILDS["compact"][trial.ARMS.index(arm)]
            assert cmd[cmd.index("--mode") + 1] == "system"
            assert cmd[cmd.index("--system-seconds") + 1] == "1800"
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
