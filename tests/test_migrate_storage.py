"""Exercise the operator boundary on stopped disposable format-6 saves."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import zipfile
from contextlib import closing

import pytest

from oeis_learn import migration, migration_capacity
from oeis_learn.tested import encode
from scripts import migrate_storage as operator


@pytest.fixture
def run(stopped_publication, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    work = tmp_path/"work"
    work.mkdir()
    monkeypatch.setattr(operator, "_build", lambda: dict(build=dict(revision="test"), image="sha256:test",
                                                         pyarrow="27"))

    def call(action="preflight", digest=None, **options):
        return operator.run(action, old.state, old.catalog, work, digest=digest, **options)

    return call


def snapshot(path):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in path.rglob("*") if p.is_file()}


def test_read_only_preflight(run, stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    before = snapshot(old.state), snapshot(old.catalog)
    monkeypatch.setattr(migration, "CurrentArchive", lambda *a, **kw: pytest.fail("created target"))
    monkeypatch.setattr(migration, "_prepare", lambda *a, **kw: pytest.fail("started conversion"))
    report = run()
    assert report["operation"] == "preflight" and "digest" not in report
    assert report["capacity"]["sample"]["events"] == 5
    assert sum(report["capacity"]["source_bytes"].values()) == report["capacity"]["rollback_bytes"]
    assert report["capacity"]["conversion"] == "unknown"
    assert report["capacity"]["training"]["status"] == "unknown"
    assert report["settings"] == dict(layout="parquet", rows=128, shard_groups=8, workers=1)
    assert len(report["publication"]) == 64
    assert report["files"]["shards"] == 1
    assert report["duration"]["upper_bound_hours"] is None
    work = tmp_path/"work"
    assert {f.name for f in work.iterdir()} == {"preflight-pins.json", "review.zip"}
    with zipfile.ZipFile(work/"review.zip") as review:
        assert review.namelist() == ["preflight.json"]
        data = review.read("preflight.json")
        assert json.loads(data) == report
        for private in (str(old.state), str(old.catalog), "checkpoint_digest", "run_id", "source_revision"):
            assert private.encode() not in data
    assert before == (snapshot(old.state), snapshot(old.catalog))
    with pytest.raises(ValueError, match="fresh"):
        run()


@pytest.fixture
def rehearsal(stopped_publication):
    from fixtures.format6_cut import pinned

    population = {}
    with pinned(stopped_publication.state, stopped_publication.catalog, population=population) as inputs:
        publication = hashlib.sha256(encode(inputs[-1])).hexdigest()
    return hashlib.sha256(encode(dict(publication=publication, population=population))).hexdigest()


def test_guarded_start_only_prepares(run, rehearsal, stopped_publication, tmp_path, monkeypatch):
    work = tmp_path/"work"
    old = stopped_publication
    before = snapshot(old.state), snapshot(old.catalog)
    monkeypatch.setattr(migration, "_install", lambda *a, **kw: pytest.fail("installed"))
    with pytest.raises(ValueError, match="rehearsal"):
        run("prepare-if-ready")
    with pytest.raises(ValueError, match="digest"):
        run("prepare-if-ready", digest=rehearsal)
    result = run("prepare-if-ready", rehearsal=rehearsal)
    assert result["operation"] == "prepared"
    with zipfile.ZipFile(work/"review.zip") as archive:
        report = json.loads(archive.read("preflight.json"))
    assert report["capacity"]["conversion"] == "unknown"
    assert report["rehearsal"] == rehearsal and report["automatic_preparation"]["allowed"]
    assert run("prepare")["digest"] == result["digest"]
    assert not (work/"new").exists()
    assert before == (snapshot(old.state), snapshot(old.catalog))


@pytest.mark.parametrize("reason", ["rehearsal", "blockers", "unknown_layouts", "missing_history",
                                    "stress", "live space", "inodes"])
def test_guarded_start_refuses_before_staging(run, rehearsal, tmp_path, monkeypatch, reason):
    assess = migration_capacity.assess
    work = tmp_path/"work"

    def limited(source, catalog, guard, **kw):
        forecast = assess(source, catalog, guard, **kw)
        device = forecast["volumes"][guard.devices["work"]]
        if reason == "rehearsal":
            forecast["rollback_bytes"] += 1
        elif reason == "blockers":
            forecast["blockers"] = {"drain_loop_probes": 1}
        elif reason in ("unknown_layouts", "missing_history"):
            forecast["sample"][reason] = 1
        elif reason == "stress":
            device["through_save_margin_bytes"]["upper"] = -1
        elif reason == "live space":
            free = device["reserve"] + device["through_save_bytes"]["upper"] - 1
            monkeypatch.setattr(migration_capacity, "available", lambda path: free)
        elif reason == "inodes":
            forecast["scenarios"]["upper"]["shards"] = 2**60
        return forecast

    monkeypatch.setattr(migration_capacity, "assess", limited)
    monkeypatch.setattr(migration, "CurrentArchive", lambda *a, **kw: pytest.fail("created target"))
    with pytest.raises(ValueError, match="guarded preparation"):
        run("prepare-if-ready", rehearsal=rehearsal)
    assert {p.name for p in work.iterdir()} == {"review.zip"}
    with zipfile.ZipFile(work/"review.zip") as archive:
        decision = json.loads(archive.read("preflight.json"))["automatic_preparation"]
    assert not decision["allowed"] and decision["reasons"]


def test_resumable_preparation_and_separate_install(run, stopped_publication, tmp_path, monkeypatch, capsys):
    old = stopped_publication
    before = snapshot(old.state), snapshot(old.catalog)
    work = tmp_path/"work"
    stage, new = work/"stage", work/"new"
    with pytest.raises(ValueError, match="preflight"):
        run("prepare")
    report = run()
    device, = (v for v in report["capacity"]["volumes"].values() if "work" in v["roles"])
    reserve = device["reserve"]
    # Retry after a near-full disk must preserve the original absolute reserve.
    with monkeypatch.context() as m:
        m.setattr(migration_capacity, "available", lambda path: reserve+1)
        with pytest.raises(ValueError, match="insufficient space"):
            run("prepare")
    assert not stage.exists() and not new.exists()

    original = migration.migrate

    def interrupt(point):
        if point == "committed":
            raise InterruptedError("cut after commit")

    with monkeypatch.context() as m:
        m.setattr(migration, "migrate", lambda *a, **k: original(*a, fault=interrupt, **k))
        with pytest.raises(InterruptedError, match="cut after commit"):
            run("prepare")
    assert (work/".stage.preparing"/"owner").is_file()
    assert not new.exists()
    with monkeypatch.context() as m:
        m.setattr(operator, "_build", lambda: dict(build=dict(revision="changed"), image="sha256:test",
                                                  pyarrow="27"))
        with pytest.raises(ValueError, match="preflight"):
            run("prepare")
    prepared = run("prepare", progress=True)
    rows = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")]
    for phase in ("checking_committed_blocks", "verify_publication"):
        assert any(r["phase"] == phase and r.get("events") == r.get("total_events") == 5 for r in rows)
    assert prepared["resumed"] and not new.exists()
    digest = prepared["digest"]
    assert digest == json.loads((stage/"preview.json").read_bytes())["digest"]
    assert run("prepare")["digest"] == digest
    assert not new.exists()
    for wrong in (None, "", "0"*64):
        with pytest.raises(ValueError, match="digest"):
            run("apply", wrong)
    shard, = (stage/"shards").glob("*.parquet")
    data = shard.read_bytes()
    shard.write_bytes(data[:-1])
    for action, arg in (("prepare", None), ("apply", digest)):
        with pytest.raises(ValueError, match="damaged"):
            run(action, arg)
    assert not new.exists()
    shard.write_bytes(data)
    assert run("apply", digest)["operation"] == "installed"
    assert run("apply", digest)["digest"] == digest
    rollback = new/"history"/"epoch-0"/"archive.sqlite"
    assert rollback.read_bytes() == (old.state/"archive.sqlite").read_bytes()
    assert not rollback.samefile(old.state/"archive.sqlite")
    assert before == (snapshot(old.state), snapshot(old.catalog))


def test_migration_requires_unchanged_inputs(run, stopped_publication, tmp_path):
    old = stopped_publication
    work = tmp_path/"work"
    with (old.state/"writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="stopped"):
            run()
    assert not (work/"preflight-pins.json").exists()
    run()
    (work/"stage").symlink_to(old.state)
    with pytest.raises(ValueError, match="indirect"):
        run("prepare")
    (work/"stage").unlink()
    (work/"new").mkdir()
    with pytest.raises(ValueError, match="destination"):
        run("prepare")
    (work/"new").rmdir()
    # Harmless whitespace changes the authenticated bytes of the catalog.
    with (old.catalog/"snapshot.json").open("a") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="preflight"):
        run("prepare")
    assert not (work/".stage.preparing").exists()


def test_operator_pressure_is_reported_without_authority(run, monkeypatch, tmp_path):
    monkeypatch.setattr(migration_capacity, "blockers", lambda source: {"drain_loop_probes": 1})
    report = run()
    assert report["capacity"]["blockers"] == {"drain_loop_probes": 1}
    assert not (tmp_path/"work"/"preflight-pins.json").exists()
    with pytest.raises(ValueError, match="preflight"):
        run("prepare")


def test_operator_rejects_changed_rollback_even_with_matching_receipt(run, stopped_publication, tmp_path):
    run()
    # Changing user metadata in a valid database keeps the publication identity.
    # The independent archive digest must still prevent reusing the preflight.
    with closing(sqlite3.connect(stopped_publication.state/"archive.sqlite")) as db:
        db.execute("PRAGMA application_id=37")
    with pytest.raises(ValueError, match="preflight"):
        run("prepare")
    assert not (tmp_path/"work"/".stage.preparing").exists()


def test_failed_preflight_keeps_only_aggregate_failure_context(tmp_path):
    try:
        raise ValueError("private raw evidence")
    except ValueError as error:
        operator.failure_review(tmp_path, error, "validate_membership")
    with zipfile.ZipFile(tmp_path/"review.zip") as archive:
        data = archive.read("status.json")
        assert b"private raw evidence" not in data
        assert json.loads(data)["phase"] == "validate_membership"
        assert json.loads(data)["error"] == "ValueError"


def test_launcher_uses_private_cpu_volume_and_read_only_inputs(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    state, catalog = tmp_path/"oeis-state", tmp_path/"managed catalog"
    for folder, names in ((state, ["archive.sqlite", "writer.lock"]),
                          (catalog, ["inventory.sqlite", "snapshot.json"])):
        folder.mkdir()
        for name in names:
            (folder/name).touch()
    (state/"launch.json").write_text(json.dumps(dict(state=str(state), history=str(state/"history"),
                                                     catalog=str(catalog))))
    podman = tmp_path/"podman"
    podman.write_text("""#!/bin/bash
echo "$*" >> "$HOME/calls"
case "$1" in
  image) if [[ $4 == *Id* ]]; then echo sha256:abc; else echo "$REV"; fi ;;
  run) echo '{"phase":"validate_source"}'; exit 17 ;;
  *) exit 2 ;;
esac
""")
    podman.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path), PATH=f"{tmp_path}:{os.environ['PATH']}",
               REV=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=repo).strip())
    env = {k: v for k, v in env.items() if not k.startswith("OEIS_")}

    def invoke(*args, **updates):
        return subprocess.run(["bash", str(repo/"scripts/migrate-storage.sh"), *args], cwd=tmp_path,
                              capture_output=True, text=True, env={**env, **updates}, timeout=15)

    assert invoke("--apply", str(tmp_path)).returncode
    assert invoke("--prepare-if-ready").returncode == 2
    assert invoke("--prepare-if-ready", "bad").returncode == 2
    assert invoke("--prepare-if-ready", "a"*64, OEIS_CHECKERS="0").returncode == 2
    assert invoke("--preflight", OEIS_STORAGE_ROOT=str(state)).returncode
    assert invoke("--prepare", str(state)).returncode
    with (state/"writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert invoke("--preflight").returncode
    assert not (tmp_path/"calls").exists()
    proc = invoke("--preflight")
    assert proc.returncode == 17, proc.stderr
    work, = tmp_path.glob("oeis-migration.*")
    cmd, = (s for s in (tmp_path/"calls").read_text().splitlines() if s.startswith("run "))
    assert "--network=none" in cmd and "--device" not in cmd
    assert f"src={state},dst=/source,readonly" in cmd and f"src={catalog},dst=/catalog,readonly" in cmd
    assert "dst=/state" not in cmd and f"src={work},dst=/out" in cmd
    assert "scripts.migrate_storage" in cmd and "preflight" in cmd and "apply" not in cmd
    assert "TMPDIR=/out" in cmd and "SQLITE_TMPDIR=/out" in cmd
    assert "validate_source" in proc.stdout
    assert (work/"review.zip").is_file()
    with zipfile.ZipFile(work/"review.zip") as archive:
        assert json.loads(archive.read("status.json"))["exit"] == 17
    # Only the real guest authenticates the pins. Exercise host routing
    # with a stand-in marker and a digest supplied by the operator.
    assert invoke("--prepare", str(work)).returncode == 2
    (work/"preflight-pins.json").write_text("{}")
    with (work/"operator.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert invoke("--prepare", str(work)).returncode == 1
    assert invoke("--apply", str(work), "no").returncode == 2
    assert invoke("--prepare", str(work)).returncode == 17
    assert invoke("--apply", str(work), "b"*64).returncode == 17
    runs = [line for line in (tmp_path/"calls").read_text().splitlines() if line.startswith("run ")]
    assert len(runs) == 3 and runs[1].endswith("scripts.migrate_storage prepare")
    assert runs[2].endswith("scripts.migrate_storage apply " + "b"*64)
    assert invoke("--prepare-if-ready", "a"*64).returncode == 17
    assert (tmp_path/"calls").read_text().splitlines()[-1].endswith("scripts.migrate_storage prepare-if-ready " + "a"*64)
    assert invoke("--retire-loop-probes", "--prepare-if-ready", "a"*64, OEIS_CHECKERS="4").returncode == 17
    assert (tmp_path/"calls").read_text().splitlines()[-1].endswith(
        "scripts.migrate_storage prepare-if-ready " + "a"*64 + " --retire-loop-probes --workers 4")
    assert invoke("--retire-loop-probes", "--prepare-if-ready", "a"*64).returncode == 17
    assert (tmp_path/"calls").read_text().splitlines()[-1].endswith(
        "scripts.migrate_storage prepare-if-ready " + "a"*64 + " --retire-loop-probes")
    assert invoke("--preflight", "--retire-loop-probes").returncode == 17
    assert invoke("--prepare-if-ready", "a"*64, "--retire-loop-probes").returncode == 17
    assert invoke("--retire-loop-probes", "--preflight", "--retire-loop-probes").returncode == 2
    assert invoke("--retire-loop-probes", "--apply", str(work), "b"*64).returncode == 2

    # Simulate git status so local changes outside this test do not change
    # the clean-checkout check. The revision still comes from the repository.
    import shutil
    git = tmp_path/"git"
    git.write_text('#!/bin/bash\nif [[ "$3" == status ]]; then exit 0; fi\nexec "$GIT_EXE" "$@"\n')
    git.chmod(0o755)
    env["GIT_EXE"] = shutil.which("git")

    def study(*args):
        return subprocess.run([str(repo/"scripts/check-storage-hip.sh"), *args], cwd=tmp_path,
                              capture_output=True, text=True, env=env, timeout=15)

    assert study().returncode == 2
    assert study("--prepare").returncode == 2
    assert study("--retire-loop-probes").returncode == 17
    private, = tmp_path.glob("oeis-checkers.*")
    assert study("--resume", str(work)).returncode == 2
    assert study("--resume", str(private)).returncode == 17
    calls = [cmd for cmd in (tmp_path/"calls").read_text().splitlines()
             if cmd.startswith("run ") and "scripts.storage_checkers" in cmd]
    assert [cmd.split()[-1] for cmd in calls] == ["fresh", "resume"]
    for cmd in calls:
        assert "--network=none" in cmd and "--device" not in cmd
        assert f"src={state},dst=/source,readonly" in cmd and f"src={catalog},dst=/catalog,readonly" in cmd
        assert f"src={private},dst=/out" in cmd and "dst=/opt/oeis-learn/tests,readonly" in cmd
        assert "scripts.migrate_storage" not in cmd and "prepare" not in cmd



@pytest.mark.parametrize("signal_name", ["SIGTERM", "SIGINT"])
@pytest.mark.parametrize(("phase", "expected"), [("validate_source", "no_authority"),
        ("audit_order", "incomplete_indexes"), ("proposal_templates", "verified_publication"),
        ("seal_stage", "sealed_with_scratch"), ("fresh_restore", "private_restore"), ("installed", "check_installed")])
def test_cancel_keeps_review_and_only_safe_retry(tmp_path, phase, expected, signal_name):
    import signal
    from oeis_learn.migration_io import Progress

    progress = Progress()
    progress.committed = 81
    if phase != "validate_source":
        (tmp_path/"preflight-pins.json").touch()
        (tmp_path/".stage.preparing").mkdir()
        (tmp_path/".stage.preparing"/"ready").touch()
    if phase == "seal_stage":
        (tmp_path/"stage").mkdir()
        (tmp_path/"stage"/"preview.json").touch()
    if phase in ("fresh_restore", "installed"):
        (tmp_path/("new" if phase == "installed" else ".new.migrating")).mkdir()
    operator._write_review(tmp_path, {"preflight.json": b"{}"})
    with pytest.raises(KeyboardInterrupt) as interrupt:
        operator._cancel(getattr(signal, signal_name), None)
    operator.failure_review(tmp_path, interrupt.value, phase, progress)
    with zipfile.ZipFile(tmp_path/"review.zip") as archive:
        assert archive.read("preflight.json") == b"{}"
        result = json.loads(archive.read("status.json"))
    assert result["last_committed_ordinal"] == 81
    assert result["state"] == expected
    assert ("--apply" in result["next_command"]) == (phase in ("fresh_restore", "installed"))


def test_driver_and_dependency_fail_closed(monkeypatch):
    from oeis_learn import evidence_parquet, cli
    monkeypatch.setenv("OEIS_DRIVER_DIGEST", "a"*64)
    with pytest.raises(ValueError, match="drivers"):
        operator.drivers()
    pa = pytest.importorskip("pyarrow")
    monkeypatch.setattr(pa, "__version__", "unexpected")
    monkeypatch.setattr(cli, "_dispatch", lambda args: evidence_parquet.backend())
    assert cli.main([]) == 2


@pytest.mark.parametrize("signum", ["SIGTERM", "SIGINT"])
def test_operator_signal_after_committed_shard_resumes(signum, stopped_publication, run, tmp_path):
    import sys

    old = stopped_publication
    work = tmp_path/"work"
    run()
    environment = dict(os.environ, OEIS_SOURCE_PATH=str(old.state), OEIS_CATALOG_PATH=str(old.catalog),
                       OEIS_WORK_PATH=str(work))
    # Remap the three container mount points onto the disposable publication.
    # The handler, actual SQL commits and shard renames all run in the child.
    driver = """
from pathlib import Path
import os, signal
from scripts import migrate_storage as operator
mounts = {k: Path(os.environ['OEIS_'+v+'_PATH'])
          for k,v in [('/source','SOURCE'),('/catalog','CATALOG'),('/out','WORK')]}
operator.Path = lambda name: mounts.get(name, Path(name))
operator._build = lambda: dict(build=dict(revision='test'), image='sha256:test', pyarrow='27')
begin = operator.migration_io.Progress.begin
def pause(self, phase, **kw):
    begin(self, phase, **kw)
    if phase == 'final_copy':
        signal.raise_signal(signal.SIGNAL)
operator.migration_io.Progress.begin = pause
operator.main()
"""
    result = subprocess.run([sys.executable, "-c", driver.replace("SIGNAL", signum), "prepare"],
                            capture_output=True, text=True, env=environment)
    assert result.returncode == 130, result.stderr
    with zipfile.ZipFile(work/"review.zip") as archive:
        status = json.loads(archive.read("status.json"))
        assert status["phase"] == "final_copy" and status["last_committed_ordinal"] == 5
    assert not (work/"new").exists()
    resumed = run("prepare")
    assert resumed["resumed"] and resumed["events"] == 5


@pytest.mark.parametrize("change", ["unknown_layouts", "missing_history", "inodes", "stress"])
def test_preflight_does_not_grant_unsafe_restart(run, tmp_path, monkeypatch, change):
    assess = migration_capacity.assess

    def alter(*args, **kw):
        data = assess(*args, **kw)
        if change == "stress":
            data["volumes"][args[2].devices["work"]]["through_save_margin_bytes"]["upper"] = -1
        elif change == "inodes":
            data["scenarios"]["upper"]["shards"] = 2**60
        else:
            data["sample"][change] = 1
        return data

    monkeypatch.setattr(migration_capacity, "assess", alter)
    result = run()
    assert result["refusals"] and not (tmp_path/"work/preflight-pins.json").exists()


@pytest.mark.parametrize("key,value", [("retire_loop_probes", True), ("retire_loop_probes", 0), ("reserve", 0)])
def test_pin_choices_cannot_be_edited(run, tmp_path, key, value):
    run()
    pins = tmp_path/"work/preflight-pins.json"
    original = json.loads(pins.read_bytes())
    original[key] = value
    pins.write_text(json.dumps(original))
    with pytest.raises(ValueError, match="preflight"):
        run("prepare")
    assert not (pins.parent/".stage.preparing").exists()


def test_failure_review_preserves_unknown_file_and_prior_status(tmp_path):
    path = tmp_path/"review.zip"
    path.write_bytes(b"unrelated")
    result = operator.failure_review(tmp_path, ValueError("secret"), "validate_membership")
    assert path.read_bytes() == b"unrelated" and result != path
    with zipfile.ZipFile(result) as z:
        assert b"secret" not in z.read("status.json")
    work = tmp_path/"two"
    work.mkdir()
    for i in range(11):
        operator.failure_review(work, OSError("raw"), f"phase{i}")
    with zipfile.ZipFile(work/"review.zip") as z:
        assert [x["phase"] for x in json.loads(z.read("failures.json"))] == [f"phase{i}" for i in range(3, 11)]


def test_disk_error_recording_failure_keeps_original(tmp_path, monkeypatch):
    original = ValueError("primary")
    def fail(*a):
        raise OSError("disk full")
    monkeypatch.setattr(operator.state, "fsync_directory", fail)
    operator.report_error(tmp_path, original, operator.migration_io.Progress(False))
    assert original.__notes__ == ["Could not record migration status (OSError)"]


def test_exact_stress_margin_through_sealed_apply(run, tmp_path, monkeypatch, stopped_publication):
    old = stopped_publication
    work = tmp_path/"work"
    options = dict(layout="parquet", rows=128, shard_groups=8, estimate=True, stage=work/"stage",
                   previous_catalog=old.catalog)
    # Set the smallest passing free reading, including the ratcheting 10%
    # and per-image floors on the single-device operator arrangement.
    monkeypatch.setattr(migration_capacity, "available", lambda _: 128 << 20)
    report = migration.migrate(old.state, old.catalog, work/"new", **options)
    volume, = report["volumes"].values()
    required = volume["through_save_bytes"]["upper"]
    floor = max((required+8)//9, 2*volume["outstanding"], 2*migration_capacity.CHUNK)
    monkeypatch.setattr(migration_capacity, "available", lambda _: required+floor)
    forecast = run()
    volume, = forecast["capacity"]["volumes"].values()
    assert volume["through_save_margin_bytes"]["upper"] == 0
    assert not forecast["refusals"]
    # Spend the actual work allocation as the stage and destination grow.
    # Preflight pins and the review already exist at this starting cut.
    def allocated():
        return sum(p.stat().st_blocks*512 for p in work.rglob("*"))
    initial = allocated()
    monkeypatch.setattr(migration_capacity, "available", lambda _: required+floor+initial-allocated())
    preview = run("prepare")
    assert run("apply", preview["digest"])["operation"] == "installed"


def swap_inode(path):
    before = path.stat()
    other = path.with_name(path.name + ".other")
    other.write_bytes(path.read_bytes())
    os.utime(other, ns=(before.st_atime_ns, before.st_mtime_ns))
    other.replace(path)


@pytest.mark.parametrize("phase", ["receipt", "bundle", "estimate", "pins"])
def test_no_preflight_pins_on_changed_first_reads(run, stopped_publication, tmp_path, monkeypatch, phase):
    old = stopped_publication
    obj, name = {"receipt": (migration.format6, "publication"), "bundle": (migration.format6, "load_checkpoint"),
                 "estimate": (migration_capacity, "assess"), "pins": (operator, "_write_review")}[phase]
    original = getattr(obj, name)

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        if phase == "pins":
            swap_inode(old.catalog/"inventory.sqlite")
        else:
            swap_inode(args[0] if phase == "bundle" else old.state/"archive.sqlite")
        return result

    monkeypatch.setattr(obj, name, changed)
    with pytest.raises(ValueError, match="changed"):
        run()
    assert not (tmp_path/"work/preflight-pins.json").exists()


@pytest.mark.parametrize("gap", ["copy", "partial", "complete"])
def test_installed_retry_keeps_rollback_and_catalog_pins(run, stopped_publication, tmp_path, monkeypatch, gap):
    run()
    key = run("prepare")["digest"]
    if gap == "partial":
        with monkeypatch.context() as ctx:
            def crash(*args):
                raise InterruptedError
            ctx.setattr(migration, "_verify", crash)
            with pytest.raises(InterruptedError):
                run("apply", key)
    if gap == "complete":
        run("apply", key)
    name = "_retained" if gap == "copy" else "_compatible"
    original = getattr(migration, name)

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        if gap == "complete":
            swap_inode(stopped_publication.catalog/"inventory.sqlite")
        else:
            root = args[1] if gap == "copy" else args[0]
            swap_inode(next((root/"history/epoch-0").glob("*.pt")))
        return result

    monkeypatch.setattr(migration, name, changed)
    with pytest.raises(ValueError, match="changed"):
        run("apply", key)
    assert (tmp_path/"work/new").exists() == (gap == "complete")
    assert (tmp_path/"work/stage").exists()


def test_worker_choice_pinned_and_reused(run):
    assert run(workers=4)["settings"]["workers"] == 4
    with pytest.raises(ValueError, match="changed"):
        run("prepare", workers=2)
    ready = run("prepare")
    assert ready["operation"] == "prepared"
    assert run("prepare")["digest"] == ready["digest"]
