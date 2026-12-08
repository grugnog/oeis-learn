import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FAKE_PODMAN = """
import json, os, sqlite3, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if args[0] == "image":
    if "Labels" in args[3]:
        result = subprocess.check_output(["git", "-C", os.environ["TEST_REPO"], "rev-parse", "HEAD"], text=True)
        print(os.environ.get("WRONG_IMAGE", result.strip()))
    else:
        print("sha256:fake")
    sys.exit()
output = Path(next(a[14:].split(",")[0] for a in args if a.startswith("type=bind,src=") and ",dst=/output" in a))
assert any(",dst=/source,readonly" in a for a in args)
assert any(",dst=/catalog,readonly" in a for a in args)
if "requalify" in args:
    stage = "rebuild"
elif "--random-proposal-policy" in args:
    stage = args[args.index("--random-proposal-policy") + 1]
elif "/validation/compare-random-proposals.py" in args:
    stage = "comparison"
elif "/validation/requalification_hip_fixture.py" in args:
    stage = "device_rng" if "--rng" in args else "hip_training"
elif "--device" in args:
    stage = "rocm"
else:
    stage = "source_replay" if "/source" in args else "rebuilt_replay"
with (output / "podman.log").open("a") as f:
    print(stage, file=f)
if stage == os.environ.get("FAIL_STAGE"):
    sys.exit(23)

def save(state, policy=None):
    import hashlib
    state.mkdir(exist_ok=True)
    generation = 1 if policy is None else 2
    bundle = f"generation-{generation:08d}.pt"
    (state / bundle).write_text(policy or "rebuilt")
    digest = hashlib.sha256((state / bundle).read_bytes()).hexdigest()
    status = {} if policy is None else {"random_proposals": {"policy": policy, "active_seconds": 30}}
    with sqlite3.connect(state / "archive.sqlite") as db:
        db.execute("CREATE TABLE IF NOT EXISTS info(key,value)")
        db.execute("CREATE TABLE IF NOT EXISTS generations(id,bundle,digest,summary)")
        db.execute("DELETE FROM info")
        db.execute("INSERT INTO info VALUES ('head',?)", (generation,))
        db.execute("INSERT INTO generations VALUES (?,?,?,?)", (generation,bundle,digest,json.dumps(status)))

if stage == "rebuild":
    save(output / "rebuilt")
    row = {"input": "old-1", "entry": "A055642", "disposition": "representative", "representative": "old-1", "matched": 24, "stop_reason": "source_end"}
    if os.getenv("UNAVAILABLE"):
        row.update(disposition="unresolved", representative=None, detail="missing object")
    print(json.dumps({"inputs": [row], "original_rows": 1}))
elif stage in ("observe", "redraw"):
    target = output / stage
    assert (target / "generation-00000001.pt").read_text() == "rebuilt"
    assert (target / "generation-00000001.pt").stat().st_ino != (output / "rebuilt/generation-00000001.pt").stat().st_ino
    save(target, stage)
elif stage == "rebuilt_replay":
    reps = {} if os.getenv("UNAVAILABLE") else {"old-1": {"audit_id":"audit-1", "matched":24,
            "stop_reason":"source_end", "outcome":os.getenv("REPLAY_OUTCOME","pass"), "agrees":True}}
    print(json.dumps({"A055642":{"representatives":reps}, "A004925":{"representatives":{}}}))
elif stage == "device_rng":
    print(json.dumps({"first_draw_parity":{"cpu":True,"hip":True}}))
elif stage == "comparison":
    print(json.dumps({"comparable": False, "arms": {k: {"model_steps": 0} for k in ("observe", "redraw")}}))
else:
    print(json.dumps({"stage": stage}))
"""


def inputs(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "writer.lock").touch()
    bundle = source / "generation-00000003.pt"
    bundle.write_bytes(b"source bundle")
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    with sqlite3.connect(source / "archive.sqlite") as db:
        db.executescript("CREATE TABLE generations(id,bundle,digest,summary); CREATE TABLE info(key,value);")
        db.execute("INSERT INTO generations VALUES (3,?,?,'{}')", (bundle.name, digest))
        db.execute("INSERT INTO info VALUES ('head','3')")
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    (catalog / "snapshot.json").write_text("{}")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    podman = bin_dir / "podman"
    podman.write_text(f"#!{sys.executable}\n" + FAKE_PODMAN)
    podman.chmod(0o755)
    env = dict(
        os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", TEST_REPO=str(REPO), OEIS_HIP_IMAGE="fixture"
    )
    return catalog, source, env


def call(catalog, source, output, env, *, seconds=30):
    result = subprocess.run(
        [
            str(REPO / "scripts/validate-requalification-hip.sh"),
            "--catalog",
            str(catalog),
            "--source",
            str(source),
            "--generation",
            "3",
            "--output",
            str(output),
            "--run-seconds",
            str(seconds),
        ],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    lines = result.stdout.splitlines()
    assert len(lines) == 1, (result.stdout, result.stderr)
    report = json.loads(lines[0])
    if (output / "summary.json").exists():
        assert report == json.loads((output / "summary.json").read_text())
    return result.returncode, report


def test_handoff_failure_resume_and_independent_trials(tmp_path):
    catalog, source, env = inputs(tmp_path)
    output = tmp_path / "output"
    before = {path.name: path.read_bytes() for path in source.iterdir()}
    code, failed = call(catalog, source, output, dict(env, FAIL_STAGE="redraw"))
    assert code == 23 and failed["stages"]["redraw"]["status"] == "failed"
    code, report = call(catalog, source, output, env)
    assert code == 0, report
    assert report["entries"]["A055642"]["original_rows"] == 1
    assert report["entries"]["A004925"]["outcome"] == "absent"
    assert all(report["stages"][stage]["reused"] for stage in ("rebuild", "source_replay", "observe"))
    assert report["stages"]["hip_training"]["status"] == "passed"
    assert (output / "podman.log").read_text().splitlines().count("rebuild") == 1
    assert before == {path.name: path.read_bytes() for path in source.iterdir()}
    code, changed = call(catalog, source, output, env, seconds=31)
    assert code == 1 and "identity changed" in changed["detail"]


@pytest.mark.parametrize("where", ["source", "catalog"])
def test_unsafe_output_rejected_before_writes(tmp_path, where):
    catalog, source, env = inputs(tmp_path)
    root = source if where == "source" else catalog
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    code, report = call(catalog, source, alias / "nested", env)
    assert code == 1 and "separate" in report["detail"]
    assert not (root / "nested").exists()


def test_mismatched_image_has_actionable_summary(tmp_path):
    catalog, source, env = inputs(tmp_path)
    code, report = call(catalog, source, tmp_path / "output", dict(env, WRONG_IMAGE="wrong"))
    assert code == 1 and "rebuild the image" in report["detail"]
    assert report["stages"]["preflight"]["status"] == "failed"


def test_active_archive_is_left_under_the_trainers_control(tmp_path):
    import fcntl

    catalog, source, env = inputs(tmp_path)
    output = tmp_path / "output"
    with (source / "writer.lock").open("r+b") as active:
        fcntl.flock(active, fcntl.LOCK_EX)
        code, report = call(catalog, source, output, env)
        assert code == 1 and "trainer is active" in report["detail"]
        assert not (output / "podman.log").exists()


def test_fresh_replay_and_device_rng_must_pass_before_trials(tmp_path):
    catalog, source, env = inputs(tmp_path)
    output = tmp_path / "output"
    code, failed = call(catalog, source, output, dict(env, REPLAY_OUTCOME="unavailable"))
    assert code and "old-1" in failed["stages"]["rebuilt_replay"]["detail"]
    assert "unavailable" in failed["stages"]["rebuilt_replay"]["detail"]
    code, failed = call(catalog, source, output, dict(env, FAIL_STAGE="device_rng"))
    assert code and failed["stages"]["device_rng"]["status"] == "failed"
    code, repaired = call(catalog, source, output, env)
    assert code == 0 and repaired["stages"]["rebuilt_replay"]["reused"]
    assert repaired["stages"]["device_rng"]["result"]["first_draw_parity"] == {"cpu": True, "hip": True}


def test_handoff_retries_restored_source(tmp_path):
    catalog, source, env = inputs(tmp_path)
    output = tmp_path / "output"
    code, first = call(catalog, source, output, dict(env, UNAVAILABLE="1"))
    assert code == 0
    assert first["rebuild"]["unresolved_inputs"] == [
        {"input": "old-1", "entry": "A055642", "detail": "missing object"}]
    code, repaired = call(catalog, source, output, env)
    assert code == 0 and repaired["rebuild"]["unresolved_inputs"] == []
    assert (output / "podman.log").read_text().splitlines().count("rebuild") == 2
