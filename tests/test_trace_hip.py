import json
import os
from pathlib import Path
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
