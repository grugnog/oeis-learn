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
if os.getenv("TEST_CANDIDATE"):
    import hashlib, time
    assert output.resolve() == Path(os.environ["TEST_CANDIDATE"])
    for mount in (a for a in args if a.startswith("type=bind,")):
        src = Path(mount.split("src=")[1].split(",")[0]).resolve()
        assert "readonly" in mount.split(",") or src.is_relative_to(output), mount
    with (output / "commands.jsonl").open("a") as log:
        print(json.dumps(args), file=log)
    policy = {}
    if "--all-rules" in args:
        sys.path.insert(0, os.environ["TEST_REPO"])
        from assessment.rewrite_validation import ALL_RULES
        if "--recovery" in args:
            policy["trials"] = [dict(rewrite_rules=ALL_RULES["rules"])] * 12
        else:
            stage = args[args.index("--candidate-stage")+1]
            policy["rewrite_policy"] = {} if os.getenv("DROP_POLICY") == stage else ALL_RULES
            if stage == "parity":
                policy["rule_checks"] = dict(targeted=ALL_RULES["rules"])
            if stage in ("history", "workers"):
                assert "--failure-output" in args
                policy["measured_rewrites"] = dict(audits=4, unchecked=0, rejected=0, inconclusive=0,
                                                    positions=45, alerts=dict(numeric_disagreement=0))
    if os.getenv("BULKY_LOG") and not (output / "trace.log").exists():
        (output / "trace.log").write_bytes(os.urandom(31 << 20))
    if os.getenv("STALL_CONTAINER"):
        time.sleep(20)
    if "--run-seconds" in args and "--state" in args:
        assert 0 < int(args[args.index("--run-seconds") + 1]) <= 3
        state = output / Path(args[args.index("--state") + 1]).relative_to("/output")
        assert state.resolve().is_relative_to(output)
        bundles = sorted(state.glob("generation-*.pt"))
        before = hashlib.sha256(bundles[-1].read_bytes()).hexdigest()
        trials = output / "trials.log"
        with trials.open("a") as log:
            print(before, file=log)
        if os.getenv("STALL_ARM"):
            (output / "tmp/arm.running").touch()
            time.sleep(20)
        # Leave an advanced copy behind even when the arm was interrupted.
        (state / "generation-99999999.pt").write_text("advanced")
        if os.getenv("INTERRUPT_PAIR") and len(trials.read_text().splitlines()) == 2:
            sys.exit(23)
        if os.getenv("WORKER_FAULT"):
            print(json.dumps(dict(status="failed", workload="mixed", split=[2,16,12], cap=8,
                                  pools=dict(check=dict(pending=3, failures=dict(handler_error=1))))))
            sys.exit(1)
        settings = json.loads((output / "worker-settings.json").read_text())
        split = [2, int(args[args.index("--solver-workers")+1]), int(args[args.index("--check-workers")+1])]
        size = settings["proposals_per_stream"]
        streams = []
        for name in ("solver-heavy", "check-heavy", "mixed"):
            pools = {k:dict(pending=0, failures={}) for k in ("fast", "solver", "check")}
            streams.append(dict(workload=name, split=split, proposals=size, completed=size, pending=0,
                          outcomes="equal", inputs=before, solver_proposals=size*settings["solver_per_eight"][name]//8,
                          required=0, attempted=0, visible_hits=0, skipped={}, new_ids=0, failures=0, timeouts=0,
                          fanout=4, cap=8, seconds=1, check_busy_s=.5, direct_p95_ms=4, peak_rss=10, save_pause_ms=1,
                          pools=pools, windows=[]))
        if os.getenv("DIVERGE_PAIR") and len(trials.read_text().splitlines()) == int(os.environ["DIVERGE_PAIR"]):
            streams[1].update(outcomes="different", visible_hits=23, skipped=dict(capacity_skips=23))
        print(json.dumps(dict(status="passed", streams=streams, settings=settings,
                              submitted=size*3, pending=0, startup_s=.1, **policy)))
        sys.exit()
    print(json.dumps(dict(status="passed", **policy)))
    sys.exit()
assert any(",dst=/source,readonly" in a for a in args)
assert any(",dst=/catalog,readonly" in a for a in args)
if "requalify" in args:
    stage = "rebuild"
    if "EXPECT_WORKERS" in os.environ:
        assert args[args.index("--rebuild-workers") + 1] == os.environ["EXPECT_WORKERS"]
elif "run" in args[args.index("--init")+1:]:
    stage = "continuation"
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
elif stage == "continuation":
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


def test_handoff_failure_resume_and_continuation(tmp_path):
    catalog, source, env = inputs(tmp_path)
    env.pop("OEIS_CHECK_WORKERS", None)
    output = tmp_path / "output"
    before = {path.name: path.read_bytes() for path in source.iterdir()}
    code, failed = call(catalog, source, output, dict(env, FAIL_STAGE="continuation"))
    assert code == 23 and failed["stages"]["continuation"]["status"] == "failed"
    code, report = call(catalog, source, output, env)
    assert code == 0, report
    assert report["identity"]["options"]["--check-workers"] == "12"
    assert report["entries"]["A055642"]["original_rows"] == 1
    assert report["entries"]["A004925"]["outcome"] == "absent"
    assert all(report["stages"][stage]["reused"] for stage in ("rebuild", "source_replay", "device_rng"))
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


def tree_identity(*roots):
    return {file: (file.stat().st_ino, file.stat().st_mtime_ns,
                   hashlib.sha256(file.read_bytes()).digest() if file.is_file() else None)
            for root in roots for file in [root, *root.rglob("*")]}


@pytest.fixture
def candidate(catalog, tmp_path):
    from contextlib import closing
    from conftest import admit_identity
    from oeis_learn.run import Run

    _, _, env = inputs(tmp_path)
    root = catalog({"A000001": [(i, i) for i in range(24)]}, name="pinned")
    live, output = tmp_path / "live", tmp_path / "candidate"
    history = tmp_path / "live.history"
    with closing(Run(root, live, "cpu", seed=18)) as run:
        admit_identity(run, "A000001")
        run.save()

    def invoke(*, generation=1, wall=120, space=2**30, extra=(), first=None, checkout=REPO, **flags):
        before = tree_identity(root, live, history)
        result = subprocess.run([
            checkout / "scripts/validate-requalification-hip.sh", "--candidate",
            "--catalog", root, "--source", live, "--history-root", first or history,
            "--generation", str(generation), "--output", output, "--run-seconds", "3",
            "--max-seconds", str(wall), "--max-extra-bytes", str(space), *extra],
            text=True, capture_output=True, timeout=min(wall + 6, 30),
            env=dict(env, TEST_REPO=str(checkout), TEST_CANDIDATE=str(output), **flags))
        assert tree_identity(root, live, history) == before
        assert (output / "summary.json").is_file(), result.stderr
        return result.returncode, json.loads((output / "summary.json").read_text())

    return invoke, live, history, output


@pytest.mark.parametrize("options,reason", [
    (dict(WRONG_IMAGE="wrong"), "image"), (dict(generation=9), "generation"),
    (dict(space=1), "space"), (dict(wall=1, STALL_CONTAINER="1"), "time"),
])
def test_candidate_preflight_and_budgets(candidate, options, reason):
    invoke, _, _, output = candidate
    code, report = invoke(**options)
    assert code and reason in json.dumps(report).lower()
    assert not (output / "trials.log").exists()


def test_candidate_live_mounts_and_bounded_return(candidate):
    import fcntl
    import zipfile

    invoke, live, _, output = candidate
    with (live / "writer.lock").open("r+b") as writer:
        fcntl.flock(writer, fcntl.LOCK_EX)
        code, report = invoke(BULKY_LOG="1")
        assert code == 0 and "defer" in json.dumps(report).lower()
        with (live / "writer.lock").open("rb") as other:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    commands = [json.loads(row) for row in (output / "commands.jsonl").read_text().splitlines()]
    assert commands and not any("--run-seconds" in args and "--device" in args for args in commands)
    for args in commands:
        for arg in args:
            if arg.startswith("type=bind,"):
                src = Path(arg.split("src=")[1].split(",")[0]).resolve()
                assert src.is_relative_to(output) or "readonly" in arg.split(",")
    assert report["uploads"] == 0 and report["manual_commands"] == 1
    assert report["retries"] == 0 and report["peak_bytes"] >= 31 << 20
    assert report["status"] == "deferred" and report["cutover"] is False
    packages = list(output.glob("*.zip"))
    assert len(packages) == 1
    if packages:
        package, = packages
        assert package.name == "review.zip" and package.stat().st_size <= 30 << 20
        with zipfile.ZipFile(package) as review:
            assert review.testzip() is None
            assert not any(n.endswith((".sqlite", ".pt", ".zip")) for n in review.namelist())


def test_candidate_restarts_timed_pair_and_rechecks_repaired_history(candidate):
    invoke, _, history, output = candidate
    code, _ = invoke(INTERRUPT_PAIR="1")
    log = output / "trials.log"
    first = log.read_text().splitlines()
    assert code and len(first) == 2 and first[0] == first[1]
    code, resumed = invoke()
    assert code == 0 and log.read_text().splitlines()[2:4] == first
    assert resumed["manual_commands"] == 2 and resumed["retries"] == 1 and resumed["uploads"] == 0
    first_try, second_try = resumed["attempts"]
    assert first_try["status"] == "failed" and first_try["stage"] == "pair1"
    assert first_try["arm"] and first_try["reason"] and first_try["peak_bytes"] > 0
    assert second_try["status"] == "passed" and "parity" in second_try["reused"]
    assert resumed["peak_bytes"] >= first_try["peak_bytes"]
    assert resumed["stages"]["parity"]["reused"] and resumed["stages"]["recovery"]["reused"]
    assert not resumed["stages"]["pair1"]["reused"]
    assert resumed["worker_settings"]["regression"] == .05
    assert resumed["worker_settings"]["margin"] == .03
    assert resumed["worker_decision"]["decision"] == "keep" and not resumed["allocation"]["triggered"]
    assert resumed["worker_failures_by_pool"] == {"check": {}, "fast": {}, "solver": {}}
    for i, solvers in enumerate(([16, 12], [12, 16], [16, 12]), 1):
        arms = resumed["stages"][f"pair{i}"]["result"]["arms"]
        assert [arm["streams"][0]["split"][1] for arm in arms] == solvers
    assert (output / "review.zip").stat().st_size < 30 << 20
    assert (output / "progress.jsonl").is_file()
    (output / "continuation.jsonl").write_text("corrupt")
    code, repaired_log = invoke()
    assert code == 0 and not repaired_log["stages"]["continuation"]["reused"]
    assert "continuation" in repaired_log["attempts"][-1]["invalidated"]
    assert repaired_log["stages"]["pair1"]["reused"]
    dependency = history / "lineage.sqlite"
    saved = dependency.read_bytes()
    dependency.write_bytes(b"damaged")
    code, broken = invoke()
    assert code and "lineage" in json.dumps(broken).lower()
    dependency.write_bytes(saved)
    code, repaired = invoke()
    assert code == 0
    assert any(s["status"] == "failed" for s in broken["stages"].values())
    import zipfile
    with zipfile.ZipFile(output/"review.zip") as z:
        returned = json.loads(z.read("summary.json"))
    assert returned["manual_commands"] == 5 and returned["retries"] == 4
    assert "lineage" in returned["attempts"][-2]["reason"].lower()
    assert returned["attempts"][-1]["status"] == "passed"
    for name, stage in broken["stages"].items():
        if stage["status"] == "failed":
            assert not repaired["stages"][name]["reused"]


def test_candidate_mount_guard_exercises_real_wrapper_commands(tmp_path):
    catalog, source, env = inputs(tmp_path)
    history = tmp_path / "source.history"
    history.mkdir()
    output = tmp_path / "output"
    output.mkdir()
    # Exercise the shim independently while candidate mode is under development.
    import runpy
    handoff = runpy.run_path(str(REPO / "scripts/validate_requalification_hip.py"))["Handoff"](output, {})
    handoff.catalog, handoff.source = catalog, source
    handoff.image, handoff.revision = "fixture", "fixture"
    args = handoff.command("requalify")
    env["TEST_CANDIDATE"] = str(output)
    before = tree_identity(catalog, source, history)
    subprocess.run(args, env=env, check=True, capture_output=True)
    for root in (source, catalog, history):
        writable = [a.removesuffix(",readonly") if f"src={root}," in a else a for a in args]
        assert writable != args
        assert subprocess.run(writable, env=env, capture_output=True).returncode != 0
    assert tree_identity(catalog, source, history) == before


@pytest.mark.parametrize("all_rules", [False, True])
def test_candidate_canary_advances_arbitrary_generation_on_cpu(tmp_path, catalog, all_rules):
    import shutil
    from contextlib import closing
    from conftest import admit_identity
    from oeis_learn.run import Run

    root = catalog({"A000001": [(j, j) for j in range(24)]})
    source = tmp_path / "baseline"
    with closing(Run(root, source, "cpu")) as run:
        admit_identity(run, "A000001")
        run.save()
        run.save()
    history = tmp_path / "baseline.history"
    before = tree_identity(source, history)
    clone = tmp_path / "scratch/state"
    shutil.copytree(source, clone)
    (clone.parent / "disposable").touch()
    for stage in ("history", "parity", "continue"):
        command = [sys.executable, REPO / "scripts/clean-state-canary.py", "--candidate-stage", stage,
                   "--catalog", root, "--state", clone if stage == "continue" else source,
                   "--history-root", history]
        if all_rules:
            command.append("--all-rules")
        result = json.loads(subprocess.check_output(command, text=True, env=dict(os.environ, PYTHONPATH=str(REPO))))
        assert result["status"] == "passed"
        if all_rules:
            from assessment.rewrite_validation import ALL_RULES
            assert result["rewrite_policy"] == ALL_RULES
            if stage == "history":
                assert result["measured_rewrites"]["audits"] == result["checked"] == 1
            if stage == "parity":
                probes = result["rule_checks"]
                assert probes["targeted"] == ALL_RULES["rules"]
                assert probes["combined_without_trace"] == ["literal-neutral", "strict-cost"]
                assert probes["strict_cost_tokens"] == {"baseline": 13, "unrestricted": 14, "guarded": 13}
    assert result["before"]["pin"]["generation"] == 2 and result["after"]["pin"]["generation"] == 3
    assert result["after"]["pin"]["model_version"] == 1
    assert tree_identity(source, history) == before


def test_candidate_captures_committed_wal_when_writer_active(candidate):
    import fcntl
    from contextlib import closing
    invoke, live, _, output = candidate
    with (live / "writer.lock").open("rb") as writer, closing(sqlite3.connect(live / "archive.sqlite")) as db:
        fcntl.flock(writer, fcntl.LOCK_EX)
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("INSERT INTO info VALUES('wal-test','committed')")
        db.commit()
        db.execute("UPDATE info SET value='private' WHERE key='wal-test'")
        code, report = invoke()
        assert code == 0 and report["status"] == "deferred"
        assert not (output / "trials.log").exists()
        with closing(sqlite3.connect(output / "pin/archive.sqlite")) as copy:
            assert copy.execute("SELECT value FROM info WHERE key='wal-test'").fetchone() == ("committed",)
        db.rollback()


def test_candidate_arm_timeout_leaves_no_completed_pair(candidate):
    invoke, _, _, output = candidate
    code, report = invoke(STALL_ARM="1")
    assert code and "arm time" in report["detail"]
    assert report["stages"]["pair1"]["status"] == "failed"
    assert not (output / "pair1.receipt.json").exists()


@pytest.mark.parametrize("all_rules", [False, True])
def test_candidate_worker_canary_drains_and_reports_on_cpu(tmp_path, catalog, all_rules):
    from contextlib import closing
    from conftest import admit_identity
    from oeis_learn.run import Run

    # The first nonlinear fit on the identity prompt at index 0 has slope
    # two and zero intercept. It must enter the writer through cross_admit.
    root = catalog({"A000001": [(j, j) for j in range(24)],
                    "A000002": [(j, 2 * j) for j in range(24)]})
    state = tmp_path / "scratch/state"
    with closing(Run(root, state, "cpu")) as run:
        admit_identity(run, "A000001")
        from oeis_learn import _native
        from oeis_learn.rewrite import review
        loop = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
                "(set $b (add (get $b) (int 1)))) (return (get $b)))")
        run.verified(review(run.reader, run.page()[0], loop, [],
                            json.loads(_native.frozen_package(loop, [])), _native.guest_bytes(), rules=[]))
        for _ in range(3):
            run.submit(json.loads(run.reader.prompt("A000001")), "(program (return $index))", source="independent")
        run.save()
    (state.parent / "disposable").touch()
    env = dict(os.environ, PYTHONPATH=str(REPO))
    env.pop("OEIS_PHASE_TIMING", None)
    result = json.loads(subprocess.check_output([
        sys.executable, REPO / "scripts/clean-state-canary.py", "--candidate-stage", "workers",
        "--catalog", root, "--state", state, "--run-seconds", "10",
        "--solver-workers", "1", "--check-workers", "1", *(["--all-rules"] if all_rules else [])],
        text=True, env=env, timeout=90))
    if all_rules:
        from assessment.rewrite_validation import ALL_RULES
        assert result["rewrite_policy"] == ALL_RULES
        assert result["measured_rewrites"]["audits"] > 0
        assert result["measured_rewrites"]["unchecked"] == result["saved_rewrites"]["unchecked"] == 0
    restored = result["restored"]
    assert restored["pending"] == restored["outcomes"]["delivered"] == 3
    assert restored["grounded"] - restored["grounded_before"] == 3
    assert result["pending"] == 0 and result["submitted"] > 0
    assert result["handoffs"]["counts"]["fast.completed"] > 0
    assert result["streams"][0]["counts"]["cross_admit.completed"] > 0
    assert result["streams"][0]["new_ids"] == 1
    assert result["stateful_probes"] == result["streams"][0]["stateful_probes"] == 1
    assert result["growth"]["proposals"] == result["submitted"]
    assert [row["workload"] for row in result["streams"]] == ["solver-heavy", "check-heavy", "mixed"]
    for row in result["streams"]:
        assert row["proposals"] == row["completed"] > 0 and row["pending"] == 0
        assert row["split"] == [2, 1, 1] and row["cap"] == 8
        assert row["waves"][0]["start"] == 0
        assert sum(w["matching"].get("exact_hits", 0) for w in row["waves"]) == row["visible_hits"]
        assert row["save_pause_ms"] > 0 and row["peak_rss"] > 0
        assert row["timeouts"] == row["failures"] == 0
        assert row["direct_p95_ms"] > 0 and row["check_busy_s"] > 0
        assert row["pools"]["solver"]["completed"] >= row["solver_proposals"]


def test_review_trims_trace_but_retains_error_and_worker_counts(tmp_path):
    import runpy
    import zipfile

    package = runpy.run_path(str(REPO / "scripts/validate_requalification_hip.py"))["package"]
    result = dict(repeat=1, arms=[dict(submitted=90, pending=0, elapsed=1.5, workers=[2, 16, 12],
                                      handoffs=dict(counts={"admit.completed": 18}, recent=["x" * (300 << 10)]))])
    row = dict(status="passed", result=result)
    receipt = tmp_path / "pair1.receipt.json"
    receipt.write_text(json.dumps(row))
    package(tmp_path, dict(status="failed", detail="interrupted downstream", stages=dict(pair1=row)))
    with zipfile.ZipFile(tmp_path / "review.zip") as review:
        report = json.loads(review.read("summary.json"))
    assert report["detail"] == "interrupted downstream"
    stage = report["stages"]["pair1"]
    assert stage["omitted"] == dict(local=receipt.name, sha256=hashlib.sha256(receipt.read_bytes()).hexdigest())
    arm, = stage["result"]["arms"]
    assert arm["submitted"] == 90 and arm["handoffs"]["counts"]["admit.completed"] == 18
    assert "recent" not in arm["handoffs"]


def test_resume_rechecks_the_source_checkpoint_even_with_a_good_copy(candidate):
    invoke, live, _, _ = candidate
    code, _ = invoke()
    assert code == 0
    bundle = live / "generation-00000001.pt"
    previous = bundle.stat()
    with bundle.open("r+b") as stream:
        stream.write(b"damaged")
    os.utime(bundle, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    code, report = invoke()
    assert code and "checkpoint" in report["detail"]
    assert "pair1" not in report["stages"]


def test_failed_worker_arm_keeps_pool_breakdown_in_review(candidate):
    import zipfile

    invoke, _, _, output = candidate
    code, summary = invoke(WORKER_FAULT="1")
    assert code and summary["stages"]["pair1"]["status"] == "failed"
    with zipfile.ZipFile(output / "review.zip") as review:
        report = json.loads(review.read("summary.json"))
    lane = report["failed_worker_arm"]["pools"]["check"]
    assert lane == dict(pending=3, failures=dict(handler_error=1))
    assert not (output / "pair1.receipt.json").exists()


@pytest.mark.parametrize("arm,failed", [(2, "pair1"), (3, "pair2"), (6, "pair3")])
def test_mismatched_work_is_never_sealed_as_a_completed_pair(candidate, arm, failed):
    import zipfile

    invoke, _, _, output = candidate
    code, report = invoke(DIVERGE_PAIR=str(arm))
    assert code and report["stages"][failed]["status"] == "failed"
    assert "unmatched" in report["detail"]
    assert not (output / f"{failed}.receipt.json").exists()
    with zipfile.ZipFile(output / "review.zip") as review:
        mismatch = json.loads(review.read("summary.json"))["worker_mismatch"]
        assert mismatch["differences"] == {"check-heavy": {
            "visible_hits": [0, 23], "skipped": [{}, {"capacity_skips": 23}], "outcomes": ["equal", "different"]}}
        assert mismatch["reports"] == ["pair1-16.jsonl", f"{failed}-12.jsonl"]
        for name in mismatch["reports"]:
            assert review.read(name) == (output / name).read_bytes()
    code, report = invoke()
    assert not code and report["stages"]["recovery"]["reused"] and not report["stages"][failed]["reused"]
    assert report["stages"]["pair1"]["reused"] == (failed != "pair1")
    with zipfile.ZipFile(output / "review.zip") as review:
        assert not any(name.endswith(".jsonl") for name in review.namelist())


def test_candidate_progress_covers_blind_spots_and_matched_arms(candidate):
    invoke, _, _, output = candidate
    code, summary = invoke()
    assert code == 0
    rows = [json.loads(line) for line in (output / "progress.jsonl").read_text().splitlines()]
    assert rows[0]["stage"] == "preflight" and rows[0]["wall_left_s"] <= 120
    assert rows[-1]["status"] == "passed" and "review.zip" in rows[-1]["message"]
    assert all(0 <= row["step"] <= row["steps"] and row["elapsed_s"] >= 0 for row in rows)
    assert any("hash" in row["message"] for row in rows)
    assert sum("worker arm" in row["message"] for row in rows) == 6
    assert sum("work digest" in row["message"] for row in rows) == 6
    assert any(row.get("eta_s", 0) > 0 for row in rows if row["stage"] == "pair1")
    assert all("stage_s" in row for row in rows)
    assert summary["stages"]["continuation"]["elapsed_s"] > 0


def test_candidate_heartbeat_during_blocking_work(tmp_path):
    import runpy
    import time

    progress = runpy.run_path(str(REPO / "scripts/validate_requalification_hip.py"))["Progress"]
    with progress(tmp_path, 60, {}, interval=.02) as log:
        log.note("history", "checking history", eta_s=10)
        time.sleep(.12)
    rows = [json.loads(line) for line in (tmp_path / "progress.jsonl").read_text().splitlines()]
    assert any(r["status"] == "running" and 0 < r["eta_s"] <= 10 for r in rows)


def test_history_counts_reference_free_interruptions_only(tmp_path):
    from contextlib import closing
    import runpy
    from oeis_learn import compact

    check = runpy.run_path(str(REPO / "scripts/clean-state-canary.py"))["check_history"]
    root = tmp_path / "earlier"
    with closing(compact.Lineage(root)) as history:
        ref = history.store(dict(original="original", disposition="equivalent"))
        history.flush()
    with closing(sqlite3.connect(tmp_path / "archive.sqlite")) as db:
        db.executescript("""CREATE TABLE clean_events(id, extra, result, representative);
            CREATE TABLE clean_results(id, stop_reason);
            INSERT INTO clean_results VALUES(1, 'source_end'), (2, 'worker_interrupted');
            INSERT INTO clean_events VALUES('g31', '{}', 2, 0);""")
        db.execute("INSERT INTO clean_events VALUES(?,?,1,1)", ("g3", json.dumps(dict(rewrite=ref))))
        db.commit()
        assert check(tmp_path, [root]) == {"checked": 1, "interrupted_without_reference": 1, "total": 2}
        db.execute("UPDATE clean_events SET result=1 WHERE id='g31'")
        db.commit()
        with pytest.raises(ValueError, match="g31"):
            check(tmp_path, [root])
        db.execute("DELETE FROM clean_events WHERE id='g31'")
        db.commit()
        with pytest.raises(ValueError, match=ref["history_ref"]):
            check(tmp_path, [])

@pytest.mark.parametrize("warm,expected", [(None, "unmeasured"), (300000, "missed"), (299999, "met")])
def test_recovery_target_requires_two_verified_medians(warm, expected):
    import runpy
    check = runpy.run_path(str(REPO / "scripts/validate_requalification_hip.py"))["recovery_target"]
    medians = {"direct-cold": {"launch_to_update": 150000}, "exhaustive-warm": {"launch_to_update": 1}}
    if warm is not None:
        medians["direct-warm"] = {"launch_to_update": warm}
    assert check({"medians_ms": medians})["status"] == "unmeasured"
    settings = dict(fast_workers=2, solver_workers=16, check_workers=12,
                    proposal_batch_size=64, training_batch_size=32,
                    cross_target_matching=True, archive_transfer=True)
    trials = [dict(reader="direct", cache=dict(requested=cache, verified=True),
                   timing=dict(launch_to_update_ns=int(ms*1e6)), settings=settings,
                   index_reused=True, examples=32, pending_dispatched=True)
              for cache, ms in (("cold",150000), ("warm",warm)) if ms is not None for _ in range(3)]
    result = dict(medians_ms=medians, trials=trials, device="hip", fixture=False)
    assert check(result)["status"] == expected
    for change in (dict(examples=2), dict(index_reused=False), dict(pending_dispatched=False),
                   dict(settings=dict(settings, solver_workers=2))):
        trials[0] = dict(trials[0], **change)
        assert check(result)["status"] == "unmeasured"


def test_candidate_authenticates_raw_objects_wal_and_selected_cache(candidate):
    from contextlib import closing
    invoke, live, history, output = candidate
    root = live.parent / "pinned"
    cache = live.parent / "other"
    cache.mkdir()
    for i, path in enumerate((history, cache)):
        (path / "tested.sqlite").write_bytes(bytes([i]))
    extra = ["--history-root", cache]
    assert invoke(extra=extra)[0] == 0
    raw = next((root / "git-bfiles").iterdir())
    metadata = raw.stat()
    before = raw.read_bytes()
    raw.write_bytes(before[:-1]+bytes([before[-1]^1]))
    os.utime(raw, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
    code, changed = invoke(extra=extra)
    assert not code and not changed["stages"]["parity"]["reused"]
    assert changed["stages"]["capture"]["reused"]
    raw.write_bytes(before)
    with closing(sqlite3.connect(root / "inventory.sqlite")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        assert invoke(extra=extra)[0] == 0
        db.execute("UPDATE entries SET metadata=json_set(metadata,'$.test',1)")
        db.commit()
        code, changed = invoke(extra=extra)
        assert not code and not changed["stages"]["recovery"]["reused"]
        assert changed["stages"]["capture"]["reused"]
    assert invoke(extra=extra)[0] == 0
    code, switched = invoke(first=cache, extra=["--history-root", history])
    assert not code and switched["stages"]["parity"]["reused"]
    assert not switched["stages"]["storage"]["reused"] and switched["stages"]["pair1"]["reused"]
    assert switched["storage_cache"] == str(cache / "tested.sqlite")


@pytest.mark.parametrize("rules", ["", "add-zero", "unknown"])
def test_candidate_rejects_rule_overrides_before_receipts(candidate, rules):
    invoke, _, _, output = candidate
    code, summary = invoke(extra=["--rules", rules])
    assert code and "rules" in summary["detail"]
    assert not list(output.glob("*.receipt.json"))


def test_all_rules_runs_in_one_handoff_and_rejects_mixed_receipts(candidate):
    from assessment.rewrite_validation import ALL_RULES

    invoke, _, _, output = candidate
    options = ["--all-rules"]
    code, report = invoke(extra=options, DROP_POLICY="workers")
    assert code and "complete rewrite policy" in report["detail"]
    assert not (output / "pair1.receipt.json").exists()
    code, report = invoke(extra=options)
    assert code == 0 and report["status"] == "passed", report.get("detail")
    assert report["identity"]["rules"] == report["rewrite_policy"] == ALL_RULES
    assert report["cutover"] is False and report["stages"]["history"]["reused"]
    calls = [json.loads(row) for row in (output / "commands.jsonl").read_text().splitlines()]
    applicable = [args for args in calls if "--recovery" in args or "--candidate-stage" in args]
    assert len(applicable) == 11  # parity, history, recovery, interrupted arm, six arms, continuation
    assert all("--all-rules" in args and "--rules" not in args for args in applicable)
    assert invoke()[0] != 0
    assert json.loads((output / "candidate.json").read_bytes())["all_rules"] is True


def test_default_candidate_cannot_be_reused_for_all_rules(candidate):
    invoke, _, _, output = candidate
    assert invoke()[0] == 0
    before = (output / "summary.json").read_bytes()
    assert invoke(extra=["--all-rules"])[0] != 0
    assert (output / "summary.json").read_bytes() == before


def test_all_rules_does_not_override_withdrawal_or_a_different_native_build(monkeypatch):
    from types import SimpleNamespace
    from assessment.rewrite_validation import configure
    from oeis_learn import _native

    run = SimpleNamespace(workers=SimpleNamespace(rewrite_rules=None), withdrawal={"rules": ["compact"]})
    with pytest.raises(ValueError, match="default-policy"):
        configure(run)
    run.withdrawal = None
    monkeypatch.setattr(_native, "REWRITE_RULES", [*_native.REWRITE_RULES, "unknown"])
    with pytest.raises(ValueError, match="registry"):
        configure(run)
    assert run.workers.rewrite_rules is None


def test_worker_only_repair_reuses_completed_trials_and_checks_engine(candidate, tmp_path):
    import shutil

    invoke, _, history, output = candidate
    (history / "tested.sqlite").touch()
    repo = tmp_path / "validator"
    for path in ("scripts/validate-requalification-hip.sh", "scripts/validate_requalification_hip.py",
                 "scripts/clean-state-canary.py", "src/oeis_learn/archive_reader.py", ".gitignore"):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / path, repo / path)
    shutil.copytree(REPO / "assessment", repo / "assessment", ignore=shutil.ignore_patterns("__pycache__"))

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), "-c", "user.name=Fixture",
            "-c", "user.email=test@example.org", *args], text=True).strip()

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "starting engine")
    engine = git("rev-parse", "HEAD")
    code, stopped = invoke(checkout=repo, extra=["--all-rules"], WORKER_FAULT="1")
    assert code and stopped["failed_stage"] == "pair1" and stopped["last_passed"] == "storage"
    completed = ["capture", "parity", "history", "recovery", "storage"]
    saved = {k: (output / f"{k}.receipt.json").read_bytes() for k in completed}
    study = repo / "assessment/recipient_study.py"
    study.write_text(study.read_text() + "\n# corrected proposals\n")
    git("commit", "-qam", "change worker generator")
    options = dict(checkout=repo, extra=["--all-rules", "--worker-fix-for", engine], WRONG_IMAGE=engine)
    code, resumed = invoke(**options)
    assert code == 0, resumed.get("detail")
    assert resumed["identity"] == stopped["identity"]
    assert resumed["worker_study_revision"] == git("rev-parse", "HEAD") != engine
    assert all(resumed["stages"][k]["reused"] for k in completed)
    assert all((output / f"{k}.receipt.json").read_bytes() == saved[k] for k in completed)
    pair = resumed["stages"]["pair1"]
    assert not pair["reused"] and len(pair["result"]["arms"]) == 2
    assert pair["postcondition"]["inputs"]["implementation"] == hashlib.sha256(study.read_bytes()).hexdigest()
    # Even a committed change to another validation stage rules out this repair path.
    canary = repo / "scripts/clean-state-canary.py"
    canary.write_text(canary.read_text() + "\n# changed\n")
    git("commit", "-qam", "change canary")
    code, refused = invoke(**options)
    assert code and "outside the benchmark" in refused["detail"]
    assert all((output / f"{k}.receipt.json").read_bytes() == saved[k] for k in completed)

    # A separate, unchanged checkout lets only the workers see the new canary.
    original = tmp_path / "original"
    git("worktree", "add", "-q", "--detach", str(original), engine)
    options["extra"].extend(["--engine-checkout", str(original)])
    commands = output / "commands.jsonl"
    previous = len(commands.read_text().splitlines())
    (output / "continuation.jsonl").write_text("invalidate continuation")
    code, resumed = invoke(**options)
    assert not code, resumed.get("detail")
    assert resumed["identity"] == stopped["identity"]
    assert all(resumed["stages"][k]["reused"] for k in completed)
    assert all((output / f"{k}.receipt.json").read_bytes() == saved[k] for k in completed)
    assert not any(resumed["stages"][k]["reused"] for k in ("pair1", "pair2", "pair3", "continuation"))
    inputs = resumed["stages"]["pair1"]["postcondition"]["inputs"]
    assert inputs["canary"] == hashlib.sha256(canary.read_bytes()).hexdigest() != resumed["identity"]["canary"]
    for line in commands.read_text().splitlines()[previous:]:
        args = json.loads(line)
        code_root = repo if "--run-seconds" in args else original
        assert f"type=bind,src={code_root}/scripts,dst=/validation,readonly" in args
        assert f"type=bind,src={code_root}/assessment,dst=/assessment,readonly" in args
    (original / "scripts/clean-state-canary.py").write_text("# locally changed")
    code, refused = invoke(**options)
    assert code and "clean checkout of the original engine" in refused["detail"]
    options["extra"][-1] = str(repo)
    code, refused = invoke(**options)
    assert code and "clean checkout of the original engine" in refused["detail"]
