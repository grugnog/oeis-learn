"""Recover an interval from the original Spec 006 failure format, without a learner."""

import json
import subprocess
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from fixtures.profile import inventory


NS = 10**9
REVISION = "a" * 40


def live(t, n, generation=7):
    return dict(monotonic_ns=t*NS, run_id="private-run", catalog_revision="private-revision",
                source_revision=REVISION, save_generation=generation, elapsed_seconds=t,
                fast_workers=2, check_workers=4, solver_workers=3,
                worker_occupancy=dict(session_start_ns=2*NS, pools={}),
                training_metrics=dict(optimizer_steps=n), decoded_tokens=n*20, decoder_steps=n*2,
                proposal_sources={"model": {"submitted": n*10}}, pending_by_stage={"fast": 2},
                queued_by_stage={"fast": 1}, profile_flow={"fast.entered": n, "fast.exited": n},
                settings_history=[{}], worker_failures=0, proposal_deferral_seconds=0,
                proposal_deferral_depths={"samples": 0}, tested_signatures={},
                discovery_clock=dict(from_generation=7, active_seconds=t, save_stalls=generation-7,
                                     scope="active"),
                discovery_events=dict(first_ids=0, first_by_band={}, first_by_route={}, first_by_source={}),
                example_ids=["private-example"])


@pytest.fixture
def failed_profile(tmp_path, monkeypatch, profile_cli):
    import profile_capture as c

    root = tmp_path / "profile"
    root.mkdir()
    plan = c.schedule("full", "hip")
    profile = c.manifest(dict(schedule=plan, revision=REVISION, image="b"*64, source={
        "state": str(tmp_path/"state"), "root": str(tmp_path/"catalog"),
        "files": {"generation-00000007.pt": {}}}, options=["--device", "hip"]))
    now = NS
    monkeypatch.setattr(c, "time", SimpleNamespace(monotonic_ns=lambda: now))

    def fail(attempt, *_):
        nonlocal now
        folder = attempt.path / "system"
        folder.mkdir()
        now = 3*NS
        attempt.stage("warmup")
        now = 10*NS + 2
        attempt.stage("measure")
        with (folder/"samples.jsonl").open("w") as stream:
            for t, stage in [(2, "recovery"), (4, "warmup"), (10, "measure"),
                             (15, "measure"), (4010, "measure"), (4011, "save")]:
                print(json.dumps(dict(monotonic_ns=t*NS+1, stage=stage, report_gap_s=0,
                                      metrics={"cores": 5, "private-field": 77},
                                      processes={"private-process": {}})), file=stream)
        with (folder/"progress.jsonl").open("w") as stream:
            for row in (live(3, 5), live(10, 100), live(15, 200, 8), live(4010, 400, 8),
                        dict(monotonic_ns=4012*NS, save_generation=9)):
                print(json.dumps(row), file=stream)
        now = 4015*NS
        raise RuntimeError("private-traceback")

    summary = c.execute(root, profile, {}, fail)
    summary.update(source_verified=True, revision=REVISION, device="hip", image="b"*64)
    c.write(root/"summary.json", summary)
    return root


def test_recover_old_capture_without_installed_learner(failed_profile, tmp_path, profile_cli):
    import profile_capture as c
    import profile_review as review

    raw = failed_profile / "attempts/system/0001/system"
    for name in ("progress", "samples"):
        with (raw / f"{name}.jsonl").open("ab") as stream:
            stream.write(b'{"incomplete":')
    before = inventory(failed_profile)
    dest = tmp_path / "recovered"
    args = [sys.executable, "-I", "-S", profile_cli.__file__, "--recover", str(failed_profile),
            "--output", str(dest)]
    result = subprocess.run(args, cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert inventory(failed_profile) == before
    key = json.loads((raw.parent / "receipt.json").read_text())["key"]
    assert c.reusable(failed_profile, "system", key) is None
    archive = dest / "review.zip"
    manifest, tables = review.read(archive)
    assert manifest["revision"] == REVISION and manifest["source_verified"]
    entry = manifest["passes"]["system"]
    assert entry["status"] == "failed" and entry["recovered"] and not entry["representative"]
    assert entry["start_ns"] == 10*NS and entry["end_ns"] == 4010*NS
    assert len(entry["raw"]) == 2 and "truncated final record" in entry["limitations"]
    assert manifest["passes"]["rocm"]["limitations"] == ["dependency unavailable"]
    assert [r["start_ns"] for r in tables["timeline"] if r["kind"] == "sample" and
            r["stage"] == "measure"] == [t*NS+1 for t in (10, 15, 4010)]
    with ZipFile(archive) as z:
        assert all(b"private-" not in z.read(member) for member in z.namelist())
    report = review.rebuild(archive, tmp_path/"offline")
    assert report == json.loads((dest / "summary.json").read_text())
    w = report["windows"]["system"]
    assert w["active_seconds"] == 4000 and w["proposals"] == 3000 and w["optimizer_steps"] == 300
    assert w["save_stalls"] == 1 and not report["ranking"]
    assert "Recovered" in (dest/"review.md").read_text()
    assert (dest/"system.svg").is_file()
    assert subprocess.run(args, capture_output=True).returncode != 0
    entry["representative"] = True
    with pytest.raises(ValueError):
        review.validate(manifest, tables)
    entry["representative"] = False
    del entry["recovered"]
    with pytest.raises(ValueError):
        review.validate(manifest, tables)


@pytest.mark.parametrize("bad", ["source", "receipt", "selection", "mismatch", "reset", "rows", "generation",
                                 "stage", "corrupt", "symlink", "nested", "active", "options", "clock"])
def test_recovery_rejects_inconsistent_evidence(failed_profile, tmp_path, profile_cli, bad, monkeypatch):
    import fcntl
    import os

    root = failed_profile
    attempt = root / "attempts/system/0001"
    raw = attempt / "system"
    dest = root/"nested" if bad == "nested" else tmp_path/"fresh"
    progress = raw / "progress.jsonl"
    rows = list(map(json.loads, progress.read_text().splitlines()))
    if bad in ("source", "receipt", "selection"):
        path, key, value = {"source": (root/"summary.json", "source_verified", False),
                            "receipt": (attempt/"receipt.json", "status", "completed"),
                            "selection": (attempt.parent/"selected.json", "number", 2)}[bad]
        path.write_text(json.dumps({**json.loads(path.read_text()), key: value}))
    if bad in ("mismatch", "reset", "rows", "corrupt", "generation", "clock"):
        if bad == "mismatch":
            rows[2]["run_id"] = "different"
        if bad == "reset":
            rows[2]["decoded_tokens"] = 0
        if bad == "generation":
            rows[2]["save_generation"] = 6
        if bad == "clock":
            rows[2]["monotonic_ns"] = rows[1]["monotonic_ns"]
        if bad == "rows":
            rows = rows[:2]
        progress.write_text("".join(json.dumps(r)+"\n" for r in rows) + ("{\n" if bad == "corrupt" else ""))
    if bad == "stage":
        samples = raw/"samples.jsonl"
        samples.write_text(samples.read_text().replace("measure", "warmup"))
    if bad == "symlink":
        progress.symlink_to(progress.rename(tmp_path/"external"))
    before = inventory(root)
    monkeypatch.setattr(sys, "argv", ["profile", "--recover", str(root), "--output", str(dest)]
                        + (["--mode", "full"] if bad == "options" else []))
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        if bad == "active":
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(SystemExit) as error:
            profile_cli.main()
        assert error.value.code == (2 if bad == "options" else 1)
    finally:
        os.close(fd)
    assert inventory(root) == before and not dest.exists()


def test_regroup_existing_traces_without_restarting(profile_cli, tmp_path):
    import profile_capture as capture
    import profile_review as review
    root = tmp_path / "profile"
    root.mkdir()
    profile = capture.manifest(dict(schedule=["training"], revision=REVISION, image="b"*64,
        source={"state":str(tmp_path/"state"), "root":str(tmp_path/"catalog")}, options=["--device","hip"]))

    def traced(attempt, *_):
        folder = attempt.path / "training"
        folder.mkdir()
        events = [dict(cat="user_annotation", name=f"oeis.anchor.{n}", ph="X", ts=n*50000, dur=1, tid=7)
                  for n in range(3)]
        for cat, name, t, elapsed in [("user_annotation","oeis.backward",10000,30000),
                                      ("cpu_op","aten::addmm",11000,25000),
                                      ("hip_runtime","hipLaunchKernel",12000,1),
                                      ("kernel","gemm_private-kernel",22000,30000)]:
            events.append(dict(cat=cat, name=name, ph="X", ts=t, dur=elapsed, tid=7, args={"correlation":123}))
        path = folder / "activity.json"
        path.write_text(json.dumps({"traceEvents":events}))
        window = dict(start_ns=0, end_ns=100000000, anchors=[[k,k] for k in (0,50000000,100000000)],
                      updates=[dict(batch=42,start_ns=0,end_ns=40000000)],partial=False)
        capture.write(folder / "window.json", window)
        gpu = profile_cli.report.kineto(path, window)
        gpu.pop("kernel_symbols_ns", None)
        gpu.pop("kernel_summed_ns", None)
        return dict(gpu=gpu, start_ns=0, end_ns=100000000)

    summary = capture.execute(root, profile, {}, traced)
    summary.update(source_verified=True, revision=REVISION, device="hip", image="b"*64)
    capture.write(root/"summary.json", summary)
    review.export(root, summary)
    before = inventory(root)
    dest = tmp_path / "new"
    cmd = [sys.executable,"-IS",profile_cli.__file__,"--regroup",str(root),"--output",str(dest)]
    result = subprocess.run(cmd, cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert inventory(root) == before
    manifest, tables = review.read(dest / "review.zip")
    assert manifest["passes"]["training"]["regrouped"]
    gpu = tables["diagnostics"][0]
    assert gpu["phase_summed_ns"]["backward"] == gpu["kernel_summed_ns"]["gemm"] == 30000000
    assert gpu["operator_summed_ns"]["gemm"] == 30000000
    update, = [r for r in tables["timeline"] if r["kind"] == "update"]
    assert update["busy_overlap_ns"] == 18000000
    assert "private-kernel" not in str(tables)
    assert subprocess.run(cmd, capture_output=True).returncode
    (root/"attempts/training/0001/training/activity.json").write_text("changed")
    cmd[-1] = str(tmp_path / "other")
    assert subprocess.run(cmd, capture_output=True).returncode and not (tmp_path/"other").exists()
