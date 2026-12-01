"""Exercise the operator's launcher with local checkpoints and a substitute Podman client."""

import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

import pytest


LAUNCHER = Path(__file__).resolve().parents[1] / "scripts" / "compare-draw-rates.sh"


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
def lab(tmp_path):
    catalog, main = tmp_path / "my catalog", tmp_path / "main state"
    catalog.mkdir()
    (catalog / "snapshot.json").write_text('{"commit":"fixture-catalog"}')
    main.mkdir()
    (main / "writer.lock").touch()
    (main / "saved.json").write_text(json.dumps(dict(
        save_generation=7, elapsed_seconds=1000, solved_full=100, solved_short=0,
        sequences_solved=100, verified_structures=103,
    )))
    podman = tmp_path / "podman"
    podman.write_text("""#!/usr/bin/env python3
import json, os, signal, sys
from pathlib import Path

args = sys.argv[1:]
if args == ["image", "inspect", "--format", "{{ .Id }}", "oeis-learn:hip"]:
    print("sha256:frozen")
    sys.exit()
idx = args.index("sha256:frozen")
options, cmd = args[:idx], args[idx+1:]
assert options[:2] == ["--runtime=crun", "run"]
assert {"--rm", "--init", "--userns=keep-id", "--group-add=keep-groups"} <= set(options)
assert [options[i+1] for i, arg in enumerate(options) if arg == "--device"] == ["/dev/kfd", "/dev/dri/renderD130"]
assert f"type=bind,src={os.environ['OEIS_CATALOG']},dst=/catalog,readonly" in options
mount, = [s for s in options if s.endswith(",dst=/state")]
state = Path(mount.removeprefix("type=bind,src=").removesuffix(",dst=/state"))
saved_path = state / "saved.json"
saved = json.loads(saved_path.read_text())
if cmd == ["status", "--state", "/state"]:
    print(json.dumps(saved))
    sys.exit()
assert cmd[:11] == ["run","--catalog","/catalog","--state","/state","--device","hip","--proposal-batch-size","64","--solver-workers","8"]
assert cmd[11] == "--independent-draw-rate"
rate = float(cmd[12])
if state == Path(os.environ["OEIS_RUN"]):
    assert options[options.index("--name")+1] == "lab-trainer"
    step = "bridge" if "--run-seconds" in cmd else "training"
else:
    assert "--name" not in options and float(state.parent.name) == rate
    step = state.parent.parent.name + "/" + state.parent.name
start = saved["save_generation"]
with open(os.environ["CALLS"], "a") as log:
    print(json.dumps([step, start, rate, saved["solved_full"]]), file=log)
params = json.loads(os.environ["SCENARIO"]).get(step, {})
if params.get("wait"):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    Path(os.environ["READY"]).touch()
    signal.pause()
if "exit" in params:
    sys.exit(params["exit"])
if step != "training":
    assert cmd[13:] == ["--run-seconds", "60"]
    gain = params.get("solves", 12 if rate == 0.5 else 10)
    saved.update(save_generation=start+1, proposal_batch_size=64, solver_workers=8,
                 independent_draw_rate=rate, elapsed_seconds=saved["elapsed_seconds"]+params.get("seconds",60))
    for field in ("solved_full", "sequences_solved", "verified_structures"):
        saved[field] += gain
    sources = saved.setdefault("proposal_sources", {})
    for src in ("independent", "model", "edit"):
        row = sources.setdefault(src, {"submitted":0,"first_full_solves":0})
        row["submitted"] += int(rate*200) if src == "independent" else 200
    sources["model"]["first_full_solves"] += gain
    saved_path.write_text(json.dumps(saved))
else:
    assert len(cmd) == 13
print(json.dumps(saved))
""")
    podman.chmod(0o755)
    calls = tmp_path / "calls"
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", OEIS_RUN=str(main),
               OEIS_CATALOG=str(catalog), OEIS_CONTAINER="lab-trainer", OEIS_RENDER_NODE="/dev/dri/renderD130",
               CALLS=str(calls), READY=str(tmp_path / "ready"))

    def launch(scenario=None, background=False):
        args = [str(LAUNCHER), "60"]
        child_env = dict(env, SCENARIO=json.dumps(scenario or {}))
        if background:
            return subprocess.Popen(args, env=child_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return subprocess.run(args, env=child_env, capture_output=True, text=True, timeout=20)

    return launch, main, tmp_path / "main state-draw-rate-trials/latest", calls


def test_two_paired_checkpoints_and_original_state_handoff(lab):
    launch, main, latest, calls = lab
    result = launch()
    assert result.returncode == 0, result.stderr
    assert rows(calls) == [
        ["A/1.0", 7, 1, 100], ["A/0.5", 7, 0.5, 100], ["bridge", 7, 1, 100],
        ["B/0.5", 8, 0.5, 110], ["B/1.0", 8, 1, 110], ["training", 8, 0.5, 110],
    ]
    measured = rows(latest / "results.jsonl")
    assert len(measured) == 4 and all(r["outcome"] == "completed" for r in measured)
    assert all(r["catalog_revision"] == "fixture-catalog" and r["image_id"] == "sha256:frozen" for r in measured)
    assert all((r["device"], r["render_node"]) == ("hip", "/dev/dri/renderD130") for r in measured)
    assert [r["independent_per_model"] for r in measured] == [1, 0.5, 0.5, 1]
    assert rows(latest / "selection.json")[0]["half_rate"]["new_full"] == 24
    assert rows(latest / "training.jsonl")[0]["solved_full"] == 110
    assert json.loads((main / "saved.json").read_text())["solved_full"] == 110
    for r in measured:
        trial = latest / r["pair"] / format(r["independent_draw_rate"], ".1f")
        assert all((trial / f).is_file() for f in ("before.json", "after.json", "progress.jsonl", "stderr.log", "metrics.json"))


@pytest.mark.parametrize(("scenario", "outcomes", "generation"), [
    ({"A/1.0": {"exit": 1}}, ["failed", "completed", "completed", "completed"], 8),
    ({"B/0.5": {"seconds": 20}}, ["completed", "completed", "failed", "completed"], 8),
    ({"bridge": {"exit": 1}}, ["completed", "completed", "skipped", "skipped"], 7),
])
def test_failed_or_shortened_interval_falls_back_to_full(lab, scenario, outcomes, generation):
    launch, _, latest, calls = lab
    result = launch(scenario)
    assert result.returncode == 0, result.stderr
    assert [r["outcome"] for r in rows(latest / "results.jsonl")] == outcomes
    assert rows(latest / "selection.json") == [{"independent_draw_rate": 1, "reason": "incomplete_pair"}]
    assert rows(calls)[-1][:3] == ["training", generation, 1]
    failed_step, = scenario
    assert (latest / failed_step / "after.json").stat().st_size
    assert (latest / failed_step / "stderr.log").stat().st_size


def test_cancelled_launcher_and_writer_lock(lab, tmp_path):
    launch, main, latest, calls = lab
    with (main / "writer.lock").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert launch().returncode == 1
        assert not latest.exists() and not calls.exists()
    child = launch({"A/1.0": {"wait": True}}, background=True)
    try:
        ready = tmp_path / "ready"
        end = time.monotonic() + 6
        while not ready.exists() and time.monotonic() < end and child.poll() is None:
            time.sleep(0.02)
        assert ready.exists()
        first = latest.resolve()
        assert launch().returncode == 1 and latest.resolve() == first
        child.terminate()
        child.communicate(timeout=5)
        assert child.returncode == 143 and len(rows(calls)) == 1
        assert not (latest / "selection.json").exists()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
