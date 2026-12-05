import json
import os
from pathlib import Path
import runpy
import subprocess

import pytest


@pytest.mark.parametrize(("failure", "exit_code", "starts_training"), [
    ("", 0, True), ("abort", 134, False), ("preflight", 1, False), ("training", 1, True),
])
def test_trace_checks_preflight_and_training_separately(tmp_path, failure, exit_code, starts_training):
    state = tmp_path / "training state"
    catalog = tmp_path / "catalog"
    state.mkdir()
    catalog.mkdir()
    podman = tmp_path / "podman"
    podman.write_text('''#!/usr/bin/env python3
import json, os, sqlite3, sys
from pathlib import Path

args = sys.argv[1:]
state = Path(os.environ["OEIS_RUN"])
with (state / "calls.jsonl").open("a") as log:
    print(json.dumps(args), file=log)
dest = Path(args[args.index("--output-directory") + 1])
assert f"ROCPROF_TMPDIR={dest}" in args
writable = state / dest.relative_to("/state")
(writable / ".rocprofv3").mkdir()
if os.environ["FAILURE"] == "abort":
    sys.exit(134)
host = writable / "hostname"
host.mkdir()
with sqlite3.connect(host / "2_results.db") as db:
    db.execute("CREATE TABLE rocpd_kernel_dispatch (id INTEGER)")
    if os.environ["FAILURE"] != dest.name:
        db.execute("INSERT INTO rocpd_kernel_dispatch VALUES (1)")
''')
    podman.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / "scripts" / "trace-hip.sh"
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", OEIS_CATALOG=str(catalog),
               OEIS_RUN=str(state), OEIS_CHECK_WORKERS="4", FAILURE=failure)
    env.pop("OEIS_TRAINING_BATCH_SIZE", None)
    env.pop("OEIS_FAST_WORKERS", None)
    if failure == "training":
        env.update(OEIS_TRAINING_BATCH_SIZE="16", OEIS_FAST_WORKERS="4")
    result = subprocess.run([script, "720"], env=env, capture_output=True, text=True)
    assert result.returncode == exit_code, result.stderr
    calls = [json.loads(line) for line in (state / "calls.jsonl").read_text().splitlines()]
    assert [call[call.index("--") + 1] for call in calls] == (
        ["python3", "oeis-learn"] if starts_training else ["python3"])
    if starts_training:
        train = calls[1]
        assert train[train.index("--collection-period") + 1] == "720:8:1"
        assert train[train.index("--run-seconds") + 1] == "840"
        assert train[train.index("--check-workers") + 1] == "4"
        assert train[train.index("--training-batch-size") + 1] == ("16" if failure == "training" else "32")
        assert train[train.index("--fast-workers") + 1] == ("4" if failure == "training" else "2")
    if exit_code == 0:
        assert "/training/hostname/2_results.db  GPU kernel dispatches = 1" in result.stdout
    elif exit_code == 1:
        assert "No GPU kernel dispatches" in result.stderr.splitlines()[-1]
        assert result.stderr.rstrip().endswith("/" + failure)


@pytest.mark.parametrize(("pin_status", "cached", "wrong_revision"), [
    (None, False, False), (None, True, False),
    (1, False, False), (1, True, False), (1, True, True), (0, False, False),
    (0, True, True), (125, False, False),
])
def test_profile_resolves_local_image_before_building(monkeypatch, capsys, pin_status, cached, wrong_revision):
    revision = "a" * 40
    pin = "b" * 64
    tag = f"oeis-learn:perf-{revision[:12]}"
    installed = {tag} if cached else set()
    if pin_status == 0:
        installed.add(pin)
    builds, inspected = [], []

    def podman(args, **options):
        args = list(args)
        assert args[0] == "podman"
        code, result = 0, ""
        if args[1:3] == ["image", "exists"]:
            code = pin_status if args[3] == pin else int(args[3] not in installed)
        elif args[1] == "build":
            assert args[2:6] == ["--build-arg", f"OEIS_CODE_REVISION={revision}", "-t", tag]
            builds.append(tag)
            installed.add(tag)
        else:
            assert args[1:3] == ["image", "inspect"]
            ref = args[-1]
            inspected.append(ref)
            code = 0 if ref in installed else 125
            result = f"resolved-id {'older' if wrong_revision else revision}"
        proc = subprocess.CompletedProcess(args, code, stdout=result)
        if options.get("check"):
            proc.check_returncode()
        return proc

    image_id = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/profile-hip.py"))["image_id"]
    if pin_status is None:
        monkeypatch.delenv("OEIS_HIP_IMAGE", raising=False)
    else:
        monkeypatch.setenv("OEIS_HIP_IMAGE", pin)
    monkeypatch.setattr(subprocess, "run", podman)
    if pin_status == 125:
        with pytest.raises(subprocess.CalledProcessError) as exc:
            image_id(revision)
        assert exc.value.cmd[1:3] == ["image", "exists"]
    elif wrong_revision:
        with pytest.raises(ValueError, match=revision):
            image_id(revision)
    else:
        assert image_id(revision) == "resolved-id"
    assert builds == ([tag] if pin_status in (None, 1) and not cached else [])
    assert inspected == {None: [tag], 0: [pin], 1: [tag], 125: []}[pin_status]
    if pin_status == 1:
        assert tag in capsys.readouterr().err
