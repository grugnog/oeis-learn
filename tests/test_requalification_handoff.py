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
if args[0] == "ps":
    print("monitor writer unrelated")
    sys.exit()
if args[:2] == ["container", "inspect"]:
    output = os.environ["STOP_OUTPUT"]
    print(json.dumps([{"Id":name, "Args":argv, "Mounts":[{"Source":path,"Destination":"/output"}]}
        for name, argv, path in [
            ("monitor", ["-u", "-"], output),
            ("writer", ["requalify", "--destination", "/output/rebuilt"], output),
            ("unrelated", ["requalify", "--destination", "/output/rebuilt"], output+"-other")]]))
    sys.exit()
if args[0] == "stop":
    assert args[-1] == "writer", args
    import signal
    os.kill(int(os.environ["STOP_PID"]), signal.SIGTERM)
    sys.exit()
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
    if "EXPECT_WORKERS" in os.environ:
        assert args[args.index("--rebuild-workers") + 1] == os.environ["EXPECT_WORKERS"]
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
    if os.getenv("COMPACT"):
        journal = output / ".rebuilt.requalify"
        journal.mkdir(exist_ok=True)
        with sqlite3.connect(journal / "journal.sqlite") as db:
            db.execute("CREATE TABLE IF NOT EXISTS inputs(id PRIMARY KEY, entry, decision, data, representative)")
            db.execute("INSERT OR REPLACE INTO inputs VALUES(?,?,?,?,?)", (row["input"],row["entry"],row["disposition"],
                json.dumps({"detail":row.get("detail"), "evidence":{"qualification":{"matched":24,"stop_reason":"source_end"}}}),row["representative"]))
        totals = {"original_rows":1, "dispositions":{row["disposition"]:1}}
        print(json.dumps(dict(totals, by_entry={"A055642":totals})))
    else:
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
    env.pop("OEIS_CHECK_WORKERS", None)
    output = tmp_path / "output"
    before = {path.name: path.read_bytes() for path in source.iterdir()}
    code, failed = call(catalog, source, output, dict(env, FAIL_STAGE="redraw"))
    assert code == 23 and failed["stages"]["redraw"]["status"] == "failed"
    code, report = call(catalog, source, output, env)
    assert code == 0, report
    assert report["identity"]["options"]["--check-workers"] == "12"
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


@pytest.mark.parametrize("compact", ["", "1"])
def test_handoff_retries_restored_source(tmp_path, compact):
    catalog, source, env = inputs(tmp_path)
    env["COMPACT"] = compact
    output = tmp_path / "output"
    code, first = call(catalog, source, output, dict(env, UNAVAILABLE="1"))
    assert code == 0
    assert first["rebuild"]["unresolved_inputs"] == [
        {"input": "old-1", "entry": "A055642", "detail": "missing object"}]
    code, repaired = call(catalog, source, output, env)
    assert code == 0 and repaired["rebuild"]["unresolved_inputs"] == []
    assert (output / "podman.log").read_text().splitlines().count("rebuild") == 2

def test_stop_and_upgrade_the_serial_workstation_journal(tmp_path):
    import shutil

    catalog, source, env = inputs(tmp_path)
    output = tmp_path / "output"
    code, _ = call(catalog, source, output, dict(env, FAIL_STAGE="rebuild", OEIS_CHECK_WORKERS="8"))
    assert code == 23
    script = str(REPO / "scripts/validate-requalification-hip.sh")
    persisted = output / "identity.json"
    old = json.loads(persisted.read_text())
    assert old["options"]["--check-workers"] == "8"
    del old["evaluator"]
    old.update(revision="68a6a7e0af1f6f4a669636d36b8c577a6168f6d8", image="sha256:legacy")
    persisted.write_text(json.dumps(old))
    directory = output / ".rebuilt.requalify"
    directory.mkdir()
    (directory / "lock").touch()
    shutil.copyfile(source / "generation-00000003.pt", directory / "checkpoint.pt")
    shutil.copyfile(source / "archive.sqlite", directory / "source.sqlite")
    with sqlite3.connect(directory / "source.sqlite") as db:
        db.execute("INSERT INTO info VALUES('revision','catalog-revision')")
    with sqlite3.connect(directory / "journal.sqlite") as db:
        db.executescript("""CREATE TABLE inputs(id PRIMARY KEY,data); INSERT INTO inputs VALUES(1,'committed');
            CREATE TABLE publication_state(status,generation); INSERT INTO publication_state VALUES('staging',NULL);
            CREATE TABLE destination(path); INSERT INTO destination VALUES('/output/rebuilt');
            CREATE TABLE receipt(value);""")
        db.execute("INSERT INTO receipt VALUES(?)", (json.dumps(dict(source="/source",generation=3,
                   catalog_revision="catalog-revision",checkpoint_digest=old["source_digest"])),))
    writer_code = """import fcntl,sqlite3,sys,time
from pathlib import Path
out=Path(sys.argv[1]); staging=out/'.rebuilt.requalify'
a=(out/'handoff.lock').open('rb'); b=(staging/'lock').open('rb')
for f in (a,b): fcntl.flock(f,fcntl.LOCK_EX)
db=sqlite3.connect(staging/'journal.sqlite')
db.execute("insert into inputs values(2,'uncommitted')")
print('writing',flush=True); time.sleep(60)
"""
    proc = subprocess.Popen([sys.executable, "-c", writer_code, str(output)], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "writing"
        stop = subprocess.run([script, "--stop-rebuild", str(output)], capture_output=True, text=True,
                              env=dict(env, STOP_PID=str(proc.pid), STOP_OUTPUT=str(output)), timeout=15)
        assert stop.returncode == 0 and "1 committed" in stop.stdout, stop
        proc.wait(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    resume = [script, "--resume-from", str(output), "--rebuild-workers", "8"]
    (directory / "checkpoint.pt").write_bytes(b"wrong checkpoint")
    failed = subprocess.run(resume, env=env, capture_output=True, text=True)
    assert failed.returncode and "staging journal differs" in failed.stdout
    assert json.loads(persisted.read_text()) == old
    shutil.copyfile(source / "generation-00000003.pt", directory / "checkpoint.pt")
    completed = subprocess.run(resume, env=dict(env, EXPECT_WORKERS="8", OEIS_SOLVER_WORKERS="99", OEIS_CHECK_WORKERS="12"),
                               text=True, capture_output=True)
    assert completed.returncode == 0, completed
    report = json.loads(completed.stdout)
    assert report["resume"] == {"committed_inputs":1, "previous_revision":old["revision"]}
    assert report["identity"]["options"] == old["options"]
    assert report["identity"]["journal_origin"]["image"] == old["image"]
    with sqlite3.connect(directory / "journal.sqlite") as db:
        assert db.execute("SELECT * FROM inputs").fetchall() == [(1,"committed")]
