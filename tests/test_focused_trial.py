import json
from contextlib import ExitStack
from pathlib import Path
import runpy
import shutil

import pytest

launcher = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/trial-focused.py"))


def test_four_blocks_share_work_resume_and_detect_regression(tmp_path):
    calls = []
    interrupted = True
    def execute(arm, action, name, *options):
        nonlocal interrupted
        calls.append((arm, action))
        if action == "time" and arm == "B" and interrupted:
            interrupted = False
            raise RuntimeError("workstation stopped")
        count = 3 if "--seconds" in options else int(options[options.index("--count") + 1]) if "--count" in options else 1
        data = dict(primary=8 if arm == "B" else 10, count=count, peak_rss_kib=12,
                    correctness="same", metrics=dict(tail_ns=30 if arm == "B" else 20, jobs_per_second=8 if arm == "B" else 10))
        (tmp_path / "child.json").write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match="stopped"):
        launcher["measure_fixture"]("decoder", tmp_path, execute, 20)
    calls.clear()
    result = launcher["measure_fixture"]("decoder", tmp_path, execute, 20)
    assert calls == [("B", "time"), ("B", "time"), ("A", "time")]
    assert result["outcome"] == "isolate_regression" and result["regressions"] == ["tail_ns", "jobs_per_second"]
    calls.clear()
    assert launcher["measure_fixture"]("decoder", tmp_path, execute, 20) == result and not calls


def test_mismatch_never_starts_timing(tmp_path):
    def execute(arm, action, *args):
        assert action == "verify"
        (tmp_path / "child.json").write_text(json.dumps(dict(correctness=arm)))
    with pytest.raises(ValueError, match="outputs differ"):
        launcher["measure_fixture"]("workers", tmp_path, execute, 20)


def test_cpu_archive_index_and_training_fixtures(catalog, tmp_path):
    import torch
    from assessment import focused_replay as replay
    from oeis_learn.run import Run
    from oeis_learn.matching import prepare_index
    from oeis_learn.state import saved_status

    root = catalog({f"A{i:06d}": [(n, n) for n in range(100)] for i in range(1, 5)})
    data = tmp_path / "inputs"
    data.mkdir()
    state = data / "db"
    with Run(root, state, "cpu", seed=95, fast_workers=1, solver_workers=1, check_workers=1) as run:
        prompt = json.loads(run.reader.prompt("A000001"))
        program = "(program (return $index))"
        run.submit(prompt, program)
        run.drain(learn=False)
        tokens = next(iter(run.archive.training_rows["A000001"]))[1]
    before = saved_status(state)
    shutil.copyfile(state / "model-00000001.pt", data / "model.pt")
    replay.save(data / "training.json", [["A000001", prompt["terms"], tokens, 80]] * 32)
    replay.save(data / "probes.json", [dict(cursor=1, complete=True, run_id=before["run_id"],
        replay=dict(source_entry="A000001", structure=program, assignment=[], revision=prompt["revision"]))])
    prepare_index(str(root), data, prompt["revision"], lambda: False)
    device = torch.device("cpu")
    with ExitStack() as stack:
        for fixture in (replay.archive(data, root, device, stack, limit=1),
                        replay.matching(data, root, device, stack, opening=1),
                        replay.training(data, root, device, stack)):
            first = fixture(True)
            assert first[0] > 0 and first[1] and first[2]
            assert first[2] == fixture(True)[2]


def test_worker_replay_returns_real_cursor_receipts(catalog, tmp_path, monkeypatch):
    import torch
    from assessment import focused_replay as replay
    pool = replay.replay_fast.TimedWorkers
    monkeypatch.setattr(replay.replay_fast, "TimedWorkers", lambda count, **kw: pool(count, timing=kw["timing"]))
    jobs = [dict(cursor=i, structure="(program (return $index))", prompt=dict(terms=[["0", "0"]]),
                 subset=[0]) for i in range(16)]
    fixed = dict(jobs=jobs, pauses=[0.0001], cadence=8)
    replay.save(tmp_path / "jobs.json", dict(endpoints=fixed, verified=fixed))
    with ExitStack() as stack:
        run = replay.workers(tmp_path, None, torch.device("cpu"), stack)
        ns, stats, observed = run(True)
        assert ns > 0 and observed == run(True)[2]
        assert stats["wakeups"] > 0 and stats["assignments"] > 0 and stats["worker_drain_wall_ns"] > 0
        assert stats["sparse_p99_refill_ms"] > 0


def test_controller_freezes_once_and_resumes_without_touching_source(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from contextlib import ExitStack
    import subprocess

    trial = launcher["trial"]
    root, out = tmp_path / "source", tmp_path / "report"
    root.mkdir()
    out.mkdir()
    (root / "archive.sqlite").write_bytes(b"stopped archive")
    args = SimpleNamespace(core=root, state=root, catalog=root, device="cpu", seconds=20,
                           fixtures=["workers"], candidate=launcher["CANDIDATE"])
    calls = []
    def run(*cmd, **opts):
        if cmd[0] != "podman":
            subprocess.run(cmd, check=True)
            return
        inputs = next(str(v).rsplit(":", 2) for v in cmd if ":/inputs:" in str(v))
        receipts = next(str(v).rsplit(":", 2) for v in cmd if ":/receipts:" in str(v))
        action = next(x for x in cmd if x in ("prepare", "verify", "time"))
        calls.append(action)
        if action == "prepare":
            assert inputs[-1] == "rw" and ":/source:ro" in " ".join(map(str, cmd))
            (Path(inputs[0]) / "publication.json").write_text("{}")
        else:
            assert inputs[-1] == "ro"
            (Path(receipts[0]) / "child.json").write_text(json.dumps(dict(
                primary=10, count=2, peak_rss_kib=12, correctness="same", metrics={})))
    monkeypatch.setitem(trial.__globals__, "images_for", lambda revs, work, stack: revs)
    monkeypatch.setattr(trial.__globals__["profile"], "run", run)
    with ExitStack() as stack:
        assert trial(args, out, stack)
    assert calls == ["prepare", "verify", "verify", "time", "time", "time", "time"]
    calls.clear()
    with ExitStack() as stack:
        assert trial(args, out, stack)
    assert calls == []
    (out / "inputs/publication.json").write_text("changed")
    with ExitStack() as stack, pytest.raises(ValueError, match="fixture files changed"):
        trial(args, out, stack)
    assert (root / "archive.sqlite").read_bytes() == b"stopped archive"
