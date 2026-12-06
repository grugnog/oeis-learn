import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

import pytest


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
    from contextlib import ExitStack

    import torch
    from assessment.focused_replay import decoder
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
    with ExitStack() as stack:
        run = decoder(work, root, torch.device("cpu"), stack)
        cost, counters, checks = run(True)
    checked = checks["cpu"]
    assert cost > 0 and counters["ordinary_tokens"] > 0 and counters["forward_steps_1"] > 0
    assert len(checked["resume"]["buffered"]) == 56 and len(checked["resume"]["fresh"]) == 64
    assert checked["cases"] == replay(work, root, "cpu", verify=True)["cases"]
    timed = replay(work, root, "cpu", verify=False)
    for observed, expected in zip(timed["cases"], checked["cases"], strict=True):
        assert observed["wall_ns"] > 0 and observed["thread_cpu_ns"] > 0
        assert (observed["tokens"], observed["steps"]) == (expected["tokens"], expected["steps"])

    # A valid older compact file can still be placed under the new generation's name.
    shutil.copyfile(work / "model.pt", bundles / "model-00000002.pt")
    with Run(root, source, "cpu", seed=42, fast_workers=1, solver_workers=1, check_workers=1):
        pass
    shutil.copyfile(source / "archive.sqlite", db / "archive.sqlite")
    with pytest.raises(ValueError, match="different starting publication"):
        prepare(work, bundles, root, saved_status(source)["checkpoint_digest"], ["cpu"])


def test_archived_launcher_forwards_arguments_and_cleans_up_on_failure(tmp_path, monkeypatch, capsys):
    launcher = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/trial-program-sampling.py"))
    source = tmp_path / "source"
    script = source / "scripts/trial-program-sampling.py"
    script.parent.mkdir(parents=True)
    git = ["git", "-C", str(source), "-c", "user.name=Test", "-c", "user.email=test@example.org"]
    subprocess.run([*git, "init", "--quiet"], check=True)
    script.write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\nsys.exit(7)\n")
    subprocess.run([*git, "add", "scripts"], check=True)
    subprocess.run([*git, "commit", "--quiet", "-m", "Recorded collector"], check=True)
    recorded = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    script.write_text("raise AssertionError('ran the current checkout')\n")
    subprocess.run([*git, "commit", "--quiet", "-am", "New checkout"], check=True)

    repo = tmp_path / "shallow"
    subprocess.run(["git", "clone", "--quiet", "--depth=1", source.as_uri(), repo], check=True)
    worktrees = ["git", "-C", str(repo), "worktree", "list", "--porcelain"]
    before = subprocess.check_output(worktrees)
    args = ["--archive", "original", "--resume", "report with spaces.tar.gz"]
    monkeypatch.setattr(sys, "argv", [str(script), *args])
    with pytest.raises(SystemExit) as stopped:
        launcher["run_recorded_trial"](repo, recorded)
    assert stopped.value.code == 7
    assert json.loads(capsys.readouterr().out) == args
    assert subprocess.check_output(worktrees) == before
