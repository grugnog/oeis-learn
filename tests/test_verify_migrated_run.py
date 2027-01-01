"""Only the separately approved first installation can seed a private exercise."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from scripts import verify_migrated_run as restart

DIGEST = "a" * 64


def put(path, data):
    path.write_bytes(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


def inventory(path):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in path.rglob("*") if p.is_file()}


def test_requires_explicit_copy_and_device(tmp_path):
    for args in ([str(tmp_path)], [str(tmp_path), "--device", "hip"],
                 [str(tmp_path), "--approved-copy"],
                 [str(tmp_path), "--approved-copy", DIGEST, "--device", "cpu"]):
        with pytest.raises(SystemExit) as error:
            restart.main(args)
        assert error.value.code == 2
    assert not list(tmp_path.iterdir())


@pytest.fixture
def protected(tmp_path, monkeypatch):
    old, catalog, work = [tmp_path / name for name in ("old", "catalog", "work")]
    new = work / "new"
    for folder in (old, catalog, work, new, new / "recovery", new / "prompts"):
        folder.mkdir(mode=0o700)
    for path in (old / "writer.lock", old / "archive.sqlite", catalog / "inventory.sqlite",
                 catalog / "snapshot.json", work / "operator.lock", new / "publisher.lock"):
        path.touch()
    marker = new / "recovery" / ("0000000000000001-" + sha256(b"first").hexdigest() + ".commit")
    marker.write_bytes(b"first")
    (new / "recovery-generation").write_bytes(b"published/v1 0000000000000001\n")
    put(new / "installation.json", dict(approval=DIGEST, marker=marker.name))
    request = dict(drivers={}, paths=list(map(str, (old, catalog, work))), device=work.stat().st_dev,
                   directory=work.stat().st_ino, build=dict(image="sha256:"+"c"*64, build=dict(revision="1"*40)))
    pins = dict(request=request, reserve=30, reserve_floors={str(work.stat().st_dev): 30})
    put(work / "preflight-pins.json", dict(pins, seal=restart.digest(pins)))

    def checked(path):
        assert path == work
        if json.loads((work / "preflight-pins.json").read_bytes()).get("seal") != restart.digest(pins):
            raise ValueError("unbound")
        return request, dict(digest=DIGEST, pending=dict(blockers={})), pins["reserve_floors"]

    monkeypatch.setattr(restart, "bindings", checked)
    return work


def test_private_copy_needs_no_digest_argument(protected, monkeypatch):
    calls = []
    monkeypatch.delenv("OEIS_STORAGE_ROOT", raising=False)
    monkeypatch.setattr(restart, "verify", lambda *args: calls.append(args))
    restart.main([str(protected), "--approved-copy", "--device", "hip"])
    assert calls == [(protected, protected.parent, "hip")]


@pytest.mark.parametrize("approval", [None, "x", "b"*64])
def test_rejects_mismatched_installation_receipts(protected, approval):
    path = protected / "new/installation.json"
    put(path, dict(json.loads(path.read_bytes()), approval=approval))
    with pytest.raises(ValueError, match="installation"):
        with restart.protected(protected, protected.parent):
            pytest.fail("accepted an inconsistent installation")


def test_private_copy_refuses_output_under_an_input(protected):
    for dest in (protected, protected / "new", protected.parent / "old", protected.parent / "catalog"):
        with pytest.raises(ValueError):
            with restart.protected(protected, dest):
                pytest.fail("accepted output under an input")


def test_holds_all_input_locks_and_rechecks_source(protected):
    new = protected / "new"
    locks = [protected / "operator.lock", new / "publisher.lock", protected.parent / "old/writer.lock",
             new, new / "recovery"]
    before = inventory(protected.parent)
    with restart.protected(protected, protected.parent):
        for path in locks:
            with pytest.raises(BlockingIOError), restart.lock(path, shared=False):
                pytest.fail("unlocked input")
    assert before == inventory(protected.parent)
    for path in locks:
        with restart.lock(path, shared=False), pytest.raises(BlockingIOError):
            with restart.protected(protected, protected.parent):
                pytest.fail("accepted active source")
    with pytest.raises(ValueError, match="changed"):
        with restart.protected(protected, protected.parent):
            (new / "publisher.lock").touch()


def test_refuses_indirect_unsettled_or_advanced_publications(protected):
    new = protected / "new"
    for relative in ("switch.pending", "current.sqlite-wal", "requests.sqlite-journal", "launch.json",
                     "recovery/0000000000000002-" + "b"*64 + ".commit"):
        path = new / relative
        path.write_bytes(b"unsettled")
        with pytest.raises(ValueError):
            with restart.protected(protected, protected.parent):
                pytest.fail("unsafe publication")
        path.unlink()
    path = new / "prompts/private"
    for link in (path.symlink_to, path.hardlink_to):
        link(new / "installation.json")
        with pytest.raises(ValueError):
            with restart.protected(protected, protected.parent):
                pytest.fail("indirect dependency")
        path.unlink()
    (protected / "preflight-pins.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        with restart.protected(protected, protected.parent):
            pytest.fail("unbound workspace")


def test_space_covers_copy_both_slots_restore_scratch_and_reserve(tmp_path, monkeypatch):
    volume = SimpleNamespace(f_bavail=10**10, f_frsize=4096, f_files=1, f_favail=100_000)
    monkeypatch.setattr(restart.os, "statvfs", lambda _: volume)
    budget = restart.budget(tmp_path, 3 << 30, 2 << 30, 20_000, 4 << 30)
    assert budget["additional_bytes"] >= 2*(3 << 30) + 2*(2 << 30)
    assert budget["reserve_bytes"] >= max(4 << 30, budget["free_bytes"] // 10)
    volume.f_favail = 25_000
    with pytest.raises(ValueError, match="inode"):
        restart.budget(tmp_path, 3 << 30, 2 << 30, 20_000, 4 << 30)
    volume.f_favail = 100_000
    volume.f_bavail = (budget["additional_bytes"] + (4 << 30) - 1) // 4096
    with pytest.raises(ValueError, match="space"):
        restart.budget(tmp_path, 3 << 30, 2 << 30, 20_000, 4 << 30)


def test_copy_is_independent_and_checks_individual_evidence(tmp_path):
    source = tmp_path/"source"
    (source/"recovery").mkdir(parents=True)
    shard = source/"recovery/object.0.parquet"
    shard.write_bytes(b"evidence")
    before = inventory(source)
    trial = tmp_path/"private"
    trial.mkdir()
    space = dict(additional_bytes=1 << 20, reserve_bytes=1 << 20, inodes=3)
    restart.copy_files(trial, source, {shard: sha256(b"evidence").hexdigest()}, space)
    copy = trial/"state/recovery/object.0.parquet"
    assert not copy.samefile(shard)
    copy.write_bytes(b"damaged")
    second = tmp_path/"second"
    second.mkdir()
    with pytest.raises(ValueError, match="changed checkpoint"):
        restart.copy_files(second, source, {shard: DIGEST}, space)
    assert inventory(source) == before


def checkpoints():
    before = dict(identity="e"*64, generation=1, model_version=7, optimizer_steps=6, learning_step=6,
                  examples=10, marker=sha256(b"first").hexdigest(), weights="2"*64, history="3"*64,
                  events=15, slot=0)
    after = dict(before, generation=2, model_version=8, optimizer_steps=7, learning_step=7, examples=18,
                 marker="4"*64, weights="5"*64, slot=1)
    return before, after


def test_rejects_partial_learning_progress_and_mixed_restart():
    before, after = checkpoints()
    completed = dict(fast=2, solver=0, evaluation=0)
    report = restart.progress(before, after, after, completed)
    assert report["optimizer_steps"] == 1 and report["examples"] == 8
    for key in ("model_version", "optimizer_steps", "learning_step", "examples", "weights", "marker", "slot"):
        missing = dict(after, **{key: before[key]})
        with pytest.raises(ValueError):
            restart.progress(before, missing, missing, completed)
    for key in ("identity", "history", "events"):
        changed = dict(after, **{key: before["events"] + 1 if key == "events" else "b"*64})
        with pytest.raises(ValueError):
            restart.progress(before, changed, changed, completed)
    with pytest.raises(ValueError):
        restart.progress(before, after, dict(after, marker=before["marker"]), completed)
    with pytest.raises(ValueError):
        restart.progress(before, after, after, dict.fromkeys(completed, 0))


def test_no_training_mount_of_originals_and_no_unrequested_devices(protected, tmp_path):
    script = Path(restart.__file__).resolve()
    args = (tmp_path / "trial", tmp_path / "catalog", "1"*40, "c"*64, script)
    cpu = restart.container(*args, device="cpu")
    hip = restart.container(*args, device="hip")
    assert "--device" not in cpu and "/dev/kfd" in hip
    assert all(x in hip for x in ("--pull=never", "--network=none", "--read-only"))
    assert all(str(protected) not in arg and str(tmp_path / "old") not in arg for arg in hip)
    assert any(f"src={tmp_path}/catalog,dst=/catalog,readonly" in part for part in hip)


def test_interruption_keeps_only_a_bounded_failure(protected, monkeypatch):
    before = inventory(protected)

    def interrupt(*args, **kw):
        raise KeyboardInterrupt("private details A000123")

    monkeypatch.setattr(restart, "inspect_image", lambda *_: None)
    monkeypatch.setattr(restart.subprocess, "run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        restart.verify(protected, protected.parent, "cpu")
    record, = protected.parent.glob("oeis-restart.*/restart.json")
    raw = record.read_bytes()
    assert json.loads(raw)["status"] == "interrupted"
    assert len(raw) < 4096 and all(s not in raw for s in (b"A000123", str(protected).encode()))
    assert before == inventory(protected)


def test_private_guest_exit_alone_cannot_certify_success(protected, monkeypatch):
    def incomplete(command, **kwargs):
        mount, = [value for value in command if value.endswith(",dst=/trial")]
        trial = Path(mount.split("src=")[1].split(",")[0])
        if command[-1].endswith("exercise()"):
            put(trial/"result.json", {"raw": "A000123"})
    monkeypatch.setattr(restart, "inspect_image", lambda *_: None)
    monkeypatch.setattr(restart.subprocess, "run", incomplete)
    with pytest.raises(ValueError):
        restart.verify(protected, protected.parent, "cpu")
    record, = protected.parent.glob("oeis-restart.*/restart.json")
    assert json.loads(record.read_bytes())["status"] == "failed"
    assert b"A000123" not in record.read_bytes()


@pytest.mark.parametrize("corrupt", [None, "raw", "oversized", "indirect", "invalid_count", "missing"])
def test_failed_overlap_preserves_only_bounded_diagnostics_before_cleanup(protected, monkeypatch, corrupt):
    before = inventory(protected)
    failure = dict(phase="verification", generation=2, verification="pending", execution_full=False,
                   changes={"unexpected_worker_failures": 1, "transport_timeout": 1},
                   worker_stage="evaluation", progress={"batches": 30117, "optimizer_steps": 89})

    def fail(command, **kwargs):
        if not command[-1].endswith("exercise()"):
            return
        mount, = [s for s in command if s.endswith(",dst=/trial")]
        path = Path(mount.split("src=")[1].split(",")[0])/"failure.json"
        if corrupt == "indirect":
            put(path.parent/"elsewhere", failure)
            path.symlink_to(path.parent/"elsewhere")
        elif corrupt == "oversized":
            path.write_text(" "*4096+json.dumps(failure))
        elif corrupt == "raw":
            put(path, dict(failure, status="complete", detail="A000123"))
        elif corrupt == "invalid_count":
            put(path, dict(failure, changes={"transport_timeout": True}))
        elif corrupt is None:
            put(path, failure)
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(restart, "inspect_image", lambda *_: None)
    monkeypatch.setattr(restart.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        restart.verify(protected, protected.parent, "cpu", candidate=("9"*40, "d"*64), overlap="full")
    record, = protected.parent.glob("oeis-restart.*/restart.json")
    assert list(record.parent.iterdir()) == [record] and before == inventory(protected)
    result = json.loads(record.read_bytes())
    assert result["status"] == "failed" and result["phase"] != "verified"
    assert result.get("failure") == (None if corrupt else failure)


def test_refuses_changed_image_or_late_pressure_and_accounts_for_largest_copy(tmp_path, monkeypatch):
    volume = SimpleNamespace(f_bavail=10**6, f_frsize=4096, f_files=1, f_favail=1000)
    monkeypatch.setattr(restart.os, "statvfs", lambda _: volume)
    budget = restart.budget(tmp_path, 350 << 20, 5 << 20, 12, 0, largest=300 << 20)
    assert budget["reserve_bytes"] == 600 << 20
    volume.f_bavail = 10
    with pytest.raises(ValueError):
        restart.check_space(tmp_path, 0, budget["reserve_bytes"])
    monkeypatch.setattr(restart.subprocess, "check_output", lambda *a, **k: json.dumps([
        dict(Id="f"*64, Config=dict(Labels={"org.opencontainers.image.revision": "0"*40}))]))
    with pytest.raises(ValueError):
        restart.inspect_image("f"*64, "1"*40)


def test_require_direct_catalog_and_distinct_work_dir(protected):
    catalog = protected.parent / "catalog"
    path = catalog / "snapshot.json"
    path.unlink()
    path.symlink_to(protected / "installation.json")
    with pytest.raises(ValueError):
        with restart.protected(protected, protected.parent):
            pytest.fail("indirect catalog")


def test_changed_inputs_hold_the_completed_receipt(protected, monkeypatch):
    before, after = checkpoints()
    report = restart.progress(before, after, after, dict(fast=2, solver=0, evaluation=0))
    observations = dict(first_open_ns=71, save_ns=32, fresh_process_ns=89, save_cpu_ns=27,
                        verify_publication_ns=21, verified_file_bytes=103)
    space = dict(additional_bytes=1000, after_copy=800, free_bytes=5000, image_bytes=50, inodes=300,
                 reserve_bytes=500, save_inodes=280)
    catalog = protected.parent / "catalog"
    change = False

    def guest(command, **kwargs):
        mount, = [value for value in command if value.endswith(",dst=/trial")]
        trial = Path(mount.split("src=")[1].split(",")[0])
        assert json.loads((trial/"inputs.json").read_bytes())["approval"] == DIGEST
        if command[-1].endswith("exercise()"):
            put(trial/"result.json", dict(space=space, observations=observations, **report))
            put(trial/"reopened.json", after)
            if change:
                (catalog/"snapshot.json").write_bytes(b"changed")
        else:
            put(trial/"space.json", space)

    monkeypatch.setattr(restart, "inspect_image", lambda *_: None)
    monkeypatch.setattr(restart.subprocess, "run", guest)
    result = restart.verify(protected, protected.parent, "cpu")
    assert result["status"] == "complete"
    assert result["observations"] == observations
    first, = protected.parent.glob("oeis-restart.*/restart.json")
    original = first.read_bytes()
    assert len(original) < 4096 and str(protected).encode() not in original and DIGEST.encode() not in original
    change = True
    with pytest.raises(ValueError, match="changed"):
        restart.verify(protected, protected.parent, "cpu")
    assert first.read_bytes() == original
    second, = [p for p in protected.parent.glob("oeis-restart.*/restart.json") if p != first]
    assert json.loads(second.read_bytes())["status"] == "failed"


def test_save_observations_expose_only_measured_phases():
    timing = SimpleNamespace(publications=[dict(
        generation=2, outcome="complete", phases={"verify_ledger": [92, 73], "other": [131, 20]})],
        counters={"verified_imported_events": 12, "verified_file_bytes": 24, "secret": 3})
    assert restart.save_observations(timing, {"verified_imported_events": 5}) == {
        "verify_ledger_ns": 92, "verified_imported_events": 7, "verified_file_bytes": 24}
    with pytest.raises(ValueError):
        restart.check_observations(dict(first_open_ns=1, save_ns=2, fresh_process_ns=3, save_cpu_ns=4, path=5))
    with pytest.raises(ValueError):
        restart.check_observations(dict(first_open_ns=True, save_ns=2, fresh_process_ns=3, save_cpu_ns=4))


def series():
    initial, _ = checkpoints()
    rows = []
    for n in range(1, 6):
        after = dict(initial, generation=n+1, slot=n%2, marker=f"{n:064x}", weights=f"{n+5:064x}")
        for k in ("examples", "model_version", "optimizer_steps", "learning_step"):
            after[k] += n
        observations = dict(save_ns=200, save_cpu_ns=170, publication_inputs_ns=10,
                            verified_integrity_ns=11, verify_ledger_ns=12, verify_references_ns=6,
                            verify_publication_ns=2, new_work_image_bytes=66,
                            evidence_written_bytes=45 if n == 1 else 0, evidence_reused_bytes=0 if n == 1 else 45,
                            verified_imported_events=initial["events"], publication_reuses=1)
        rows.append(dict(checkpoint=after, completed=dict(evaluation=0, solver=1, fast=4),
                         observations=observations, retired=n > 1))
    return initial, rows


def test_series_requires_each_learner_step_and_exact_reopened_checkpoint():
    import copy
    before, rows = series()
    end = rows[-1]["checkpoint"]
    report = restart.series_progress(before, rows, end)
    assert report["optimizer_steps"] == 5 and report["completed"]["fast"] == 20
    for path, value in ((("checkpoint", "learning_step"), 200), (("checkpoint", "slot"), 0),
                        (("observations", "verified_integrity_ns"), 30), (("observations", "save_ns"), -1),
                        (("observations", "verified_imported_events"), 0), (("observations", "private"), 9),
                        (("completed", "fast"), -2)):
        broken = copy.deepcopy(rows)
        broken[2][path[0]][path[1]] = value
        with pytest.raises(ValueError):
            restart.series_progress(before, broken, end)
    with pytest.raises(ValueError):
        restart.series_progress(before, rows[:-1], end)
    with pytest.raises(ValueError):
        restart.series_progress(before, rows, rows[-2]["checkpoint"])
    # A valid but costly repair or deferred retirement is an observation.
    rows[2]["retired"] = False
    rows[2]["observations"].update(evidence_written_bytes=45, evidence_reused_bytes=0)
    assert restart.series_progress(before, rows, end)["optimizer_steps"] == 5


def test_checkpoint_series_separates_candidate_from_approved_copy(protected, monkeypatch):
    candidate = ("9"*40, "d"*64)
    seen = []

    def guest(command, **kw):
        seen.append(command)
        if len(seen) == 2:
            raise KeyboardInterrupt()

    monkeypatch.setattr(restart, "inspect_image", lambda *_: None)
    monkeypatch.setattr(restart.subprocess, "run", guest)
    with pytest.raises(ValueError, match="candidate"):
        restart.verify(protected, protected.parent, "hip", candidate=("1"*40, "c"*64))
    assert not seen
    with pytest.raises(KeyboardInterrupt):
        restart.verify(protected, protected.parent, "hip", candidate=candidate)
    copy, run = seen
    assert "c"*64 in copy and "/dev/kfd" not in copy and any("dst=/installed,readonly" in x for x in copy)
    assert candidate[1] in run and "/dev/kfd" in run and not any("/installed" in x for x in run)


def test_checkpoint_space_allows_for_four_retired_packs(tmp_path, monkeypatch):
    fs = SimpleNamespace(f_bavail=10**10, f_frsize=4096, f_files=1, f_favail=100_000)
    monkeypatch.setattr(restart.os, "statvfs", lambda _: fs)
    args = tmp_path, 3 << 30, 2 << 30, 20_000, 0
    budget = restart.budget(*args)
    expanded = restart.budget(*args, saves=5)
    assert expanded["additional_bytes"] >= budget["additional_bytes"] + 4 * (2 << 30)
    assert expanded["inodes"] >= budget["inodes"]


def test_late_allocation_is_rebased_before_write(tmp_path, monkeypatch):
    root = tmp_path/"state"
    root.mkdir()
    (root/"current.sqlite").write_bytes(bytes(10000))
    volume = SimpleNamespace(f_bavail=101, f_frsize=1, f_files=500, f_favail=0)
    monkeypatch.setattr(restart.os, "statvfs", lambda _: volume)
    budget = dict(reserve_bytes=100, image_bytes=1, after_copy=500, save_inodes=300)
    with pytest.raises(ValueError, match="space"):
        restart.before_write(tmp_path, budget, 2, 1)
    volume.f_favail = 500
    volume.f_bavail = 2000
    with pytest.raises(ValueError, match="space"):
        restart.before_write(tmp_path, budget, 2, 1)


def test_final_sample_and_sampler_error_hold_success(protected, monkeypatch):
    from contextlib import contextmanager
    monkeypatch.setattr(restart, "inspect_image", lambda *_: None)
    monkeypatch.setattr(restart.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(restart, "checked_summary", lambda *a, **k: dict(space=dict(reserve_bytes=500)))

    @contextmanager
    def monitor(out, result):
        result["minimum_free_bytes"] = 501
        yield
        result["minimum_free_bytes"] = 499

    with monkeypatch.context() as patch:
        patch.setattr(restart, "monitor", monitor)
        with pytest.raises(ValueError, match="reserve"):
            restart.verify(protected, protected.parent, "cpu")
    first, = protected.parent.glob("oeis-restart.*/restart.json")
    assert json.loads(first.read_bytes())["status"] == "failed"

    import threading
    done = threading.Event()
    def volume(root):
        if threading.current_thread() is not threading.main_thread():
            done.set()
            raise OSError("lost sampler")
        return SimpleNamespace(f_bavail=500, f_frsize=1)
    monkeypatch.setattr(restart.os, "statvfs", volume)
    with pytest.raises(RuntimeError, match="sampler"):
        with restart.monitor(protected, {}):
            assert done.wait(10)


def test_swap_keeps_the_stopped_default_and_original_reversible(protected, monkeypatch):
    from scripts import swap_migrated_run as swap

    home = protected.parent
    default = home/"oeis-state"
    (home/"old").rename(default)
    monkeypatch.setenv("HOME", str(home))
    original_bindings = restart.bindings

    def relocated(path, *, installed=None):
        request, approval, floors = original_bindings(path)
        assert installed == (default if (default/"installation.json").exists() else None)
        return dict(request, paths=[str(default), *request["paths"][1:]]), approval, floors

    monkeypatch.setattr(restart, "bindings", relocated)
    new = protected/"new"
    original, installed = default.stat().st_ino, new.stat().st_ino
    monkeypatch.setattr(swap, "review", lambda *_: None)
    with restart.lock(default/"writer.lock", shared=False), pytest.raises(BlockingIOError):
        swap.exchange(protected)
    assert default.stat().st_ino == original
    guarded = swap.atomic
    def inspect(old, other):
        for path in (protected/"operator.lock", default/"writer.lock", new/"publisher.lock"):
            with pytest.raises(BlockingIOError), restart.lock(path, shared=False):
                pytest.fail("lost writer exclusion before the swap")
        guarded(old, other)

    monkeypatch.setattr(swap, "atomic", inspect)
    swap.exchange(protected)
    assert default.stat().st_ino == installed and new.stat().st_ino == original
    assert (default/"installation.json").exists() and (new/"archive.sqlite").exists()
    with pytest.raises(ValueError):
        swap.exchange(protected)
    with restart.protected(protected, home, exchanged=True) as (active, *_):
        assert active == default
    (default/".scratch").mkdir()
    with pytest.raises(ValueError):
        swap.exchange(protected, undo=True)
    (default/".scratch").rmdir()
    monkeypatch.setattr(swap, "atomic", guarded)
    swap.exchange(protected, undo=True)
    assert default.stat().st_ino == original and new.stat().st_ino == installed


def test_swap_refuses_unrelated_home(protected, monkeypatch):
    from scripts import swap_migrated_run as swap

    monkeypatch.setenv("HOME", str(protected.parent))
    (protected.parent/"oeis-state").mkdir()
    monkeypatch.setattr(swap, "atomic", lambda *_: pytest.fail("unrelated swap"))
    with pytest.raises(ValueError, match="default"):
        swap.exchange(protected)
