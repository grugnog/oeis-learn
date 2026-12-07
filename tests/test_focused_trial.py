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
    # Exercise the actual report->workload path with both original and exported evidence.
    from assessment.collector import file_digest, pinned_archive, publication_key
    from assessment.export_stopped import first_solutions, write_line
    core = tmp_path / "core"
    (core / "capture").mkdir(parents=True)
    publication = publication_key(before)
    replay.save(core / "trial-model.json", publication)
    replay.save(core / "panel.json", {"fresh": [{"entry": prompt["entry"], "visible": prompt["terms"]}]})
    arm = dict(publication=publication, fresh={"rows": [dict(complete=True, entry=prompt["entry"], structure=program)]})
    replay.save(core / "frozen.json", dict(panel_sha256=file_digest(core / "panel.json"), arms=dict(baseline=arm, trial=arm)))
    with (core / "capture/trace.jsonl").open("w") as events:
        write_line(events, dict(event="coordinator", activity="training", ns=1000, start_ns=0))
        write_line(events, dict(event="collected"))
    (core / "capture/hits.jsonl").touch()
    probes = replay.freeze_workloads(data, core, root, publication)
    jobs = replay.read(data / "jobs.json")
    assert len(probes) == 8 and jobs["verified"]["jobs"]
    (core / "evidence").mkdir()
    with pinned_archive(state) as db, (core / "evidence/first-solutions.jsonl").open("w") as stream:
        for row in first_solutions(db, publication["catalog_revision"], 1):
            write_line(stream, row)
    assert probes == replay.freeze_workloads(data, core, root, publication)
    assert jobs == replay.read(data / "jobs.json")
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


def test_copyable_command_discovers_export_and_resumes_after_it_moves(tmp_path, monkeypatch):
    import fcntl
    import os
    import subprocess
    import sys
    from assessment import export_stopped
    from assessment.focused_inputs import CHECKPOINT, REPORT_FILES

    # Use the exporter's actual split format and tar member spelling.
    home = tmp_path / "lab home"
    report = home / "oeis-policy-older"
    export = report / "oeis-evidence-test"
    export.mkdir(parents=True)
    raw = tmp_path / "original"
    (raw / "capture").mkdir(parents=True)
    for name in REPORT_FILES:
        (raw / name).write_text("data\n")
    (raw / "trial-model.json").write_text(json.dumps(dict(generation=95, checkpoint_digest=CHECKPOINT)))
    (raw / "not-needed").write_bytes(os.urandom(2048))
    core = export_stopped.payload(export, "core.tar.zst",
        ["tar", "--zstd", "-cf", "-", "-C", str(raw), "."], 400)
    assert len(core["parts"]) > 1
    (export / "manifest.json").write_text(json.dumps(dict(
        publications={"trial": dict(generation=95, checkpoint_digest=CHECKPOINT)}, payloads=[core])))
    src = tmp_path / "state"
    catalog = tmp_path / "catalog"
    src.mkdir()
    catalog.mkdir()
    (src / "archive.sqlite").write_bytes(b"immutable test source")
    (src / "writer.lock").touch()
    (catalog / "inventory.sqlite").touch()
    (catalog / "snapshot.json").write_text("{}")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("OEIS_RUN", str(src))
    monkeypatch.setenv("OEIS_CATALOG", str(catalog))
    for key in ("OEIS_G95_CORE", "OEIS_REPORT_PARENT", "OEIS_EVIDENCE_PARENT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(sys, "argv", ["trial-focused.py", "--device", "cpu", "--fixtures", "workers"])
    main = launcher["main"]
    calls = []

    def podman(*cmd, **opts):
        if cmd[0] != "podman":
            return subprocess.run(cmd, check=True)
        mounts = {parts[1]: Path(parts[0]) for arg in cmd
                  if len(parts := str(arg).rsplit(":", 2)) == 3}
        action = next(a for a in cmd if a in ("prepare", "verify", "time"))
        calls.append(action)
        if action == "prepare":
            assert (mounts["/core"] / "panel.json").read_text() == "data\n"
            assert not (mounts["/core"] / "not-needed").exists()
            (mounts["/inputs"] / "publication.json").write_text("{}")
        else:
            (mounts["/receipts"] / "child.json").write_text(json.dumps(dict(
                correctness="digest", count=1, primary=1, metrics={}, peak_rss_kib=1)))

    monkeypatch.setitem(main.__globals__, "images_for", lambda revs, *_: revs)
    monkeypatch.setattr(main.__globals__["profile"], "run", podman)
    with (src / "writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="busy"):
            main()
    assert not calls
    assert main()
    assert calls == ["prepare", "verify", "verify", "time", "time", "time", "time"]
    export.rename(tmp_path / "moved export")
    calls.clear()
    assert main() and not calls
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--core", str(export)])
    assert main() and not calls
    assert (home / "oeis-g95-focused/report.tar.gz").is_file()
    assert (src / "archive.sqlite").read_bytes() == b"immutable test source"

    # Reuse the same frozen input directory and historical verification, including after the export moved.
    original = home / "oeis-g95-focused"
    monkeypatch.setattr(sys, "argv", ["trial-focused.py", "--device", "cpu", "--fixtures", "matching", "training"])
    assert main()
    first_bundle = (original / "report.tar.gz").read_bytes()
    monkeypatch.setattr(sys, "argv", ["trial-focused.py", "--device", "cpu", "--followup"])
    calls.clear()
    assert main()
    assert calls == ["verify"] * 2 + ["time"] * 4 + ["verify"] * 3 + ["time"] * 6
    followup = home / "oeis-g95-focused-followup"
    results = json.loads((followup / "results.json").read_text())
    assert results["matching"]["order"] == list("ATTA")
    assert results["training"]["order"] == list("ATBBTA")
    assert set(results["training"]["comparisons"]) == {"T_vs_A", "B_vs_A", "B_vs_T"}
    assert (original / "report.tar.gz").read_bytes() == first_bundle and not (followup / "inputs").exists()
    calls.clear()
    assert main() and not calls
    bad = original / "receipts/training-verify-A.json"
    bad.write_text(json.dumps({"correctness": "wrong"}))
    assert not main() and not calls


def test_wrong_generation_missing_and_corrupt_exports_fail_before_timing(tmp_path, monkeypatch):
    import subprocess
    from assessment.focused_inputs import CHECKPOINT, REPORT_FILES, core_parts, find_core, unpack_core

    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("OEIS_REPORT_PARENT", "OEIS_EVIDENCE_PARENT"):
        monkeypatch.delenv(key, raising=False)
    report = tmp_path / "oeis-policy-first"
    (report / "capture").mkdir(parents=True)
    for name in REPORT_FILES:
        (report / name).touch()
    marker = report / "trial-model.json"
    marker.write_text(json.dumps(dict(generation=58, checkpoint_digest="other")))
    with pytest.raises(ValueError, match="No usable G95"):
        find_core()
    marker.write_text(json.dumps(dict(generation=95, checkpoint_digest=CHECKPOINT)))
    assert find_core() == report
    with pytest.raises(ValueError, match="Omit --core"):
        find_core(tmp_path / "does-not-exist")
    export = tmp_path / "export"
    export.mkdir()
    part = dict(name="core.tar.zst", bytes=8, sha256="0" * 64)
    manifest = export / "manifest.json"
    manifest.write_text(json.dumps(dict(publications={"trial": json.loads(marker.read_text())},
        payloads=[dict(stream="core.tar.zst", parts=[part])])))
    with pytest.raises(ValueError, match="missing or incomplete"):
        core_parts(manifest)
    (export / "core.tar.zst").write_bytes(b"bad data")
    with pytest.raises(ValueError, match="checksum"):
        unpack_core(manifest, tmp_path / "stage")
    cli = subprocess.run([str(Path(launcher["REPO"]) / "scripts/trial-focused.py"),
                          "--core", "/path/to/extracted-g95-core"], capture_output=True, text=True)
    assert cli.returncode and "Omit --core" in cli.stderr and "Traceback" not in cli.stderr


def test_rejected_timed_output_is_retryable(tmp_path):
    def execute(arm, action, *args):
        (tmp_path / "child.json").write_text(json.dumps(dict(
            correctness="digest", count=2 if arm == "A" else 1, primary=10, metrics={}, peak_rss_kib=1)))
    with pytest.raises(ValueError, match="different work count"):
        launcher["measure_fixture"]("workers", tmp_path, execute, 20)
    assert (tmp_path / "workers-1-A.json").is_file() and not (tmp_path / "workers-2-B.json").exists()


def test_first_timing_block_excludes_slow_worker_startup(tmp_path, monkeypatch):
    from assessment import focused_replay as replay
    from types import SimpleNamespace

    clock = 0
    calls = 0

    def run(verify):
        nonlocal clock, calls
        clock += 100 if calls == 0 else 1
        calls += 1
        return 1, {}, None

    monkeypatch.setitem(replay.FIXTURES, "workers", lambda *_: run)
    monkeypatch.setattr(replay, "time", SimpleNamespace(monotonic=lambda: clock))
    row = replay.block("workers", tmp_path, tmp_path, None, False, 1, seconds=5)
    assert row["count"] == 5 and row["elapsed_seconds"] == 5 and calls == 6
