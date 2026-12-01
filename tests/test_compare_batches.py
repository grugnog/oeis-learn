import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize(("change", "diagnostic"), [
    ({}, None),
    ({"elapsed_seconds": 159.5}, "before the requested"),
    ({"proposal_batch_size": 32}, "saved settings differ"),
    ({"solver_workers": 2}, "saved settings differ"),
    ({"save_generation": 1}, "later completed checkpoint"),
    ({"solved_full": 2}, "counters went backwards"),
])
def test_timed_comparison_accepts_only_a_matching_completed_interval(change, diagnostic):
    before = dict(save_generation=1, elapsed_seconds=100, solved_full=3)
    after = dict(save_generation=2, elapsed_seconds=160, solved_full=4, decoded_tokens=100,
                 decoder_steps=25, proposal_batch_size=16, solver_workers=8)
    after.update(change)
    args = ["jq", "-ces", "--arg", "seconds", "60", "--arg", "width", "16", "--arg", "workers", "8",
            "-f", str(SCRIPTS / "compare-status.jq")]
    result = subprocess.run(args, input=json.dumps(before) + "\n" + json.dumps(after),
                            text=True, capture_output=True)
    if diagnostic:
        assert result.returncode and diagnostic in result.stderr and not result.stdout
    else:
        assert result.returncode == 0, result.stderr
        row = json.loads(result.stdout)
        assert (row["full_per_hour"], row["mean_active_rows"]) == (60, 4)
        assert row["updates_per_1000_model_proposals"] is None


@pytest.fixture
def workstation(tmp_path):
    catalog, state = tmp_path / "my catalog", tmp_path / "my state"
    catalog.mkdir()
    state.mkdir()
    (state / "writer.lock").touch()
    (state / "checkpoint.json").write_text(json.dumps(dict(
        save_generation=7, elapsed_seconds=1000, solved_full=100, proposal_batch_size=32,
    )))
    # Substitute only the container transport. Bash, jq, locks, file copies
    # and the handoff command run exactly as on the workstation.
    podman = tmp_path / "podman"
    podman.write_text("""#!/usr/bin/env python3
import json, os, signal, sys
from pathlib import Path

args = sys.argv[1:]
if args == ["image", "inspect", "--format", "{{ .Id }}", "oeis-learn:hip"]:
    print("sha256:frozen")
    sys.exit()
image = args.index("sha256:frozen")
options, command = args[:image], args[image+1:]
assert options[:2] == ["--runtime=crun", "run"]
assert {"--rm", "--init", "--userns=keep-id", "--group-add=keep-groups"} <= set(options)
assert [options[i+1] for i, arg in enumerate(options) if arg == "--device"] == ["/dev/kfd", "/dev/dri/renderD130"]
assert f"type=bind,src={os.environ['OEIS_CATALOG']},dst=/catalog,readonly" in options
mount, = [m for m in options if m.endswith(",dst=/state")]
state = Path(mount.removeprefix("type=bind,src=").removesuffix(",dst=/state"))
path = state / "checkpoint.json"
saved = json.loads(path.read_text())
if command == ["status", "--state", "/state"]:
    print(json.dumps(saved))
    sys.exit()
assert command[:9] == ["run", "--catalog", "/catalog", "--state", "/state", "--device", "hip", "--solver-workers", "4"]
width = int(command[command.index("--proposal-batch-size")+1])
with open(os.environ["CALLS"], "a") as log:
    print(json.dumps([str(state), saved["save_generation"], width]), file=log)
if "--run-seconds" in command:
    assert "--name" not in options and state != Path(os.environ["OEIS_RUN"])
    seconds = int(command[command.index("--run-seconds")+1])
    settings = json.loads(os.environ["ARMS"])[str(width)]
    if settings.get("wait"):
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        Path(os.environ["READY"]).touch()
        signal.pause()
    if "exit" in settings:
        sys.exit(settings["exit"])
    saved.update(save_generation=saved["save_generation"]+1, proposal_batch_size=width, solver_workers=4,
                 elapsed_seconds=saved["elapsed_seconds"]+settings.get("seconds", seconds),
                 solved_full=saved["solved_full"]+settings.get("solves", 0),
                 decoded_tokens=settings.get("tokens", 120), decoder_steps=8)
    path.write_text(json.dumps(saved))
else:
    assert command[9:] == ["--proposal-batch-size", str(width)]
    assert options[options.index("--name")+1] == "lab-trainer"
    assert state == Path(os.environ["OEIS_RUN"])
    print("training stderr", file=sys.stderr)
    if os.getenv("TRAIN_EXIT"):
        sys.exit(int(os.environ["TRAIN_EXIT"]))
print(json.dumps(saved))
""")
    podman.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", OEIS_RUN=str(state),
               OEIS_CATALOG=str(catalog), OEIS_CONTAINER="lab-trainer", OEIS_SOLVER_WORKERS="4",
               OEIS_RENDER_NODE="/dev/dri/renderD130", CALLS=str(tmp_path / "calls"))

    def compare(arms, resume=True, background=False, **overrides):
        args = ["bash", str(SCRIPTS / "compare-batches.sh")]
        if resume:
            args.append("--resume-training")
        args.extend(["60", *map(str, arms)])
        child_env = dict(env, ARMS=json.dumps(arms), **overrides)
        if background:
            return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=child_env)
        return subprocess.run(args, capture_output=True, text=True, env=child_env, timeout=15)

    return compare, state, tmp_path / "my state-trials/latest", tmp_path / "calls"


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_overnight_ranks_complete_intervals_and_resumes_main_checkpoint(workstation):
    compare, state, latest, calls = workstation
    result = compare({8: {"solves": 1}, 16: {"solves": 6}, 32: {"solves": 8, "seconds": 120},
                      64: {"solves": 99, "seconds": 20}})
    assert result.returncode == 0, result.stderr
    rows = read_rows(latest / "results.jsonl")
    assert [r["outcome"] for r in rows] == ["completed"] * 3 + ["failed"]
    assert "before the requested" in (latest / rows[-1]["trial"] / "stderr.log").read_text()
    assert read_rows(latest / "selection.json") == [
        dict(proposal_batch_size=16, full_per_hour=360, new_full=6, reason="highest_full_per_hour")
    ]
    assert read_rows(calls)[-1] == [str(state), 7, 16]
    assert all(gen == 7 and path != str(state) for path, gen, _ in read_rows(calls)[:-1])
    assert read_rows(latest / "training.jsonl")[0]["solved_full"] == 100
    assert (latest / "training.stderr.log").read_text().strip() == "training stderr"


@pytest.mark.parametrize(("arms", "saved", "expected", "reason"), [
    ({16: {"solves": 1}, 32: {"solves": 1}}, 32, 32, "highest_full_per_hour"),
    ({32: {"solves": 1}, 16: {"solves": 1}}, 64, 16, "highest_full_per_hour"),
    ({8: {}, 16: {"solves": 1, "tokens": 0}}, 32, 32, "keep_checkpoint_width"),
    ({16: {"exit": 42}}, None, 8, "keep_checkpoint_width"),
])
def test_overnight_ties_and_fallback(workstation, arms, saved, expected, reason):
    compare, state, latest, calls = workstation
    checkpoint = state / "checkpoint.json"
    data = json.loads(checkpoint.read_text())
    if saved is None:
        del data["proposal_batch_size"]  # Older checkpoint.
    else:
        data["proposal_batch_size"] = saved
    checkpoint.write_text(json.dumps(data))
    result = compare(arms)
    assert result.returncode == 0, result.stderr
    decision, = read_rows(latest / "selection.json")
    assert (decision["proposal_batch_size"], decision["reason"]) == (expected, reason)
    assert read_rows(calls)[-1] == [str(state), 7, expected]


def test_comparison_only_history_and_conflicting_runs(workstation):
    compare, state, latest, calls = workstation
    assert compare({8: {"exit": 42}, 16: {}}, resume=False).returncode == 1
    first = latest.resolve()
    assert [r["outcome"] for r in read_rows(first / "results.jsonl")] == ["failed", "completed"]
    assert not (first / "training.jsonl").exists()
    for lock in (state / "writer.lock", latest.parent / "compare.lock"):
        with lock.open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            assert compare({8: {}}).returncode != 0 and latest.resolve() == first
    assert compare({8: {}}, resume=False).returncode == 0
    assert latest.resolve() != first and len(read_rows(first / "results.jsonl")) == 2
    assert len(read_rows(calls)) == 3 and all(row[0] != str(state) for row in read_rows(calls))


def test_interruption_and_failed_training_propagate(workstation):
    compare, state, latest, calls = workstation
    assert compare({8: {}, 16: {"exit": 130}, 32: {}}).returncode == 130
    assert len(read_rows(calls)) == 2 and not (latest / "selection.json").exists()
    result = compare({8: {}}, TRAIN_EXIT="27")
    assert result.returncode == 27 and "training.stderr.log" in result.stderr
    assert read_rows(calls)[-1] == [str(state), 7, 32]


def test_term_to_overnight_launcher_stops_active_client_before_handoff(workstation, tmp_path):
    compare, _, latest, calls = workstation
    ready = tmp_path / "ready"
    child = compare({16: {"wait": True}, 32: {}}, background=True, READY=str(ready))
    try:
        deadline = time.monotonic() + 8
        while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists()
        child.terminate()
        child.communicate(timeout=5)
        assert child.returncode == 143 and len(read_rows(calls)) == 1
        assert not (latest / "selection.json").exists()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
