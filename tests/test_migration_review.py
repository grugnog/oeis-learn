"""Exercise the separate host reader against the real format-6 operator."""

from contextlib import redirect_stderr, redirect_stdout
import fcntl
from hashlib import sha256
import json
import os
import shutil
import subprocess
import sys
import zipfile

import pytest

from fixtures.format6 import stopped, waiting_probe
from oeis_learn import evidence
from oeis_learn.tested import encode
from scripts import collect_migration as review, migrate_storage as operator


@pytest.fixture
def workspace(catalog, tmp_path, request):
    pytest.importorskip("pyarrow.parquet")
    old = stopped(catalog, tmp_path, **getattr(request, "param", {}))
    parent = tmp_path/"private-personal-name"
    parent.mkdir()
    work = parent/"oeis-migration.12345678"
    work.mkdir()
    (work/"operator.lock").touch()
    (work/"tmp").mkdir()
    return old, work


@pytest.fixture
def sealed(workspace):
    from fixtures.format6_cut import pinned

    old, work = workspace
    population = {}
    with pinned(old.state, old.catalog, population=population) as inputs:
        publication = sha256(encode(inputs[-1])).hexdigest()
    rehearsal = sha256(encode(dict(publication=publication, population=population))).hexdigest()
    log = work/"prepare-if-ready.01234567.log"
    with log.open("w") as out, redirect_stderr(out), redirect_stdout(out):
        print("warning /home/private-personal-name")
        result = operator.run("prepare-if-ready", old.state, old.catalog, work, rehearsal=rehearsal,
                              progress=True, retire_loop_probes=True)
        print(json.dumps(result))
    return work, log, result


def snapshot(path):
    return {p: (p.stat().st_mtime_ns, p.stat().st_ino, sha256(p.read_bytes()).digest())
            for p in path.rglob("*") if p.is_file()}


def read_zip(path):
    assert path.stat().st_mode & 0o777 == 0o600
    with zipfile.ZipFile(path) as z:
        assert z.namelist() == ["migration.json"]
        raw = z.read("migration.json")
    assert len(raw) < 64 << 10
    return raw


def test_standalone_after_guarded_preparation(sealed, tmp_path):
    work, _, result = sealed
    script = tmp_path/"collect.py"
    shutil.copy(review.__file__, script)
    before = snapshot(tmp_path)
    output = tmp_path/"review.zip"
    child = subprocess.run([sys.executable, "-I", "-S", script, work, output], cwd=tmp_path,
                           capture_output=True, check=True)
    raw = read_zip(output)
    marker = json.loads((work/"stage/preview.json").read_bytes())
    for secret in (str(work), str(tmp_path), "private-personal-name", "run_id", "A000001", "(program",
                   "examples", "archive.sqlite", "checkpoint_digest", marker["digest"], "approval", "--apply"):
        assert secret.encode() not in raw + child.stdout + child.stderr
    report = json.loads(raw)
    assert report["format"] == "migration-review/v1"
    assert report["state"] == "sealed" and report["review_only"] is True
    assert report["identity"]["generation"] == 2 and report["identity"]["settings"]["workers"] == 1
    assert report["stage"]["historical"]["events"] == report["progress"]["last_committed_ordinal"] == 5
    assert report["stage"]["membership"]["winner"]["unavailable"]
    assert "support_check" not in report["stage"]
    assert report["stage"]["learner"]["model_version"] == 2
    assert report["stage"]["pending"]["jobs"] == report["preflight"]["mandatory"]["fast"] == 1
    assert report["stage"]["pending"]["blockers"] == {}
    assert report["progress"]["seconds"] == result["seconds"]
    assert report["progress"]["includes_preflight"]
    assert report["progress"]["phase_seconds"]["seal_stage"] > 0
    assert report["stage"]["footprint"]["logical"]["stage"] == marker["storage_components"]["stage"]
    assert report["stage"]["footprint"]["logical"]["image"] == (work/"stage/work.sqlite").stat().st_size
    assert report["stage"]["rollback"]["bytes"] == marker["storage_components"]["rollback"]
    device = report["devices"][str(work.stat().st_dev)]
    assert device["forecast"]["upper"]["through_save_margin_bytes"] > 0
    actual = report["stage"]["footprint"]["allocated"]
    for basis in ("central", "upper"):
        case = device["forecast"][basis]
        for field in ("stage", "image", "segments", "learner", "prompts"):
            assert case["components"][field] + case["allocated_minus_forecast"][field] == actual[field]
    assert device["remaining"]["measured"]["phases"]["rotation"]["additional_bytes"] > 0
    assert device["reserve_bytes"] >= json.loads((work/"preflight-pins.json").read_bytes())["reserve"]
    assert report["training"] == "unknown"
    after = snapshot(tmp_path)
    after.pop(output)
    assert before == after and not (work/"new").exists()

    checked = review.collect(work, tmp_path/"verified.zip", verify_support=True)["stage"]
    check = checked.pop("support_check")
    assert checked == report["stage"]
    assert check["verdicts"] == check["distinct_assignments"] == 4
    assert check["extra_verdicts"] == check["repeated_assignments"] == 0
    assert snapshot(work) == {p: info for p, info in before.items() if p.is_relative_to(work)}


@pytest.mark.parametrize("workspace", [dict(repeat_binding=True, loop=True, customize=waiting_probe)], indirect=True)
def test_support_recount_requires_both_verdicts_and_distinct_assignments(sealed, tmp_path):
    work, _, _ = sealed
    output = tmp_path/"recount.zip"
    before = snapshot(work)
    with pytest.raises(review.ReviewError, match="--verify-support"):
        review.collect(work, output)
    assert not output.exists()
    child = subprocess.run([sys.executable, "-I", "-S", review.__file__, "--verify-support", work, output],
                           capture_output=True, check=True)
    raw = read_zip(output)
    stage = json.loads(raw)["stage"]
    assert stage["current"] == dict(entries=1, programs=3, bindings=4)
    assert stage["membership"]["support"] == {"retained": 3}
    assert stage["membership"]["winner"] == {"retained": 3}
    assert stage["membership"]["supplier"] == dict(retained=2, withheld=1, newly_eligible=1)
    assert stage["support_check"] == dict(
        verdicts=4, distinct_assignments=3, repeated_assignments=1, extra_verdicts=1,
        differing_fuel=1, differing_memory=0, differing_policy=0, differing_revision=0, differing_held_out=0,
        new_suppliers_on_repeats=1)
    for secret in (b"A000001", b"(program", b"15999999", str(work).encode()):
        assert secret not in raw + child.stdout + child.stderr
    assert snapshot(work) == before

    marker = work/"stage/preview.json"
    original = marker.read_bytes()
    for field in ("bindings", "support", "credit", "supplier"):
        preview = json.loads(original)
        if field == "bindings":
            for owner in (preview, preview["expected"]):
                owner["current"]["bindings"] += 1
        elif field == "supplier":
            preview["impact"]["membership"]["supplier"]["newly_eligible"] += 1
        else:
            preview["impact"]["membership"][field]["retained"] += 1
        del preview["digest"]
        preview["digest"] = evidence.receipt_key("migration/staged/v2", encode(preview))
        marker.write_bytes(encode(preview))
        refused = tmp_path/"refused.zip"
        with pytest.raises(review.ReviewError, match="support|credit|supplier"):
            review.collect(work, refused, verify_support=True)
        assert not refused.exists()


def test_preflight_then_interruption_is_not_completion(workspace, tmp_path):
    old, work = workspace
    operator.run("preflight", old.state, old.catalog, work)
    report = review.collect(work, tmp_path/"preflight.zip")
    assert report["state"] == "preflight" and report["stage"] is None
    with pytest.raises(review.ReviewError, match="sealed stage"):
        review.collect(work, tmp_path/"premature.zip", verify_support=True)
    assert not (tmp_path/"premature.zip").exists()
    (work/".stage.preparing").mkdir()
    operator.failure_review(work, KeyboardInterrupt("secret"), "preparing_evidence")
    before = snapshot(work)
    report = review.collect(work, tmp_path/"partial.zip")
    assert report["state"] == "interrupted" and report["failure"]["exit"] == 130
    assert report["progress"] is None and report["missing"]
    assert all(v["remaining"] is None for v in report["devices"].values())
    assert b"secret" not in read_zip(tmp_path/"partial.zip")
    assert snapshot(work) == before


def test_refuse_busy_indirect_or_overlapping_workspace(sealed, workspace, tmp_path):
    work, _, _ = sealed
    old, _ = workspace
    output = tmp_path/"review.zip"
    with (work/"operator.lock").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises((BlockingIOError, ValueError)):
            review.collect(work, output)
    assert not output.exists()
    output.write_bytes(b"earlier")
    alias = tmp_path/"alias"
    alias.symlink_to(work/"stage", target_is_directory=True)
    before = snapshot(tmp_path)
    for forbidden in (output, work/"review.zip", work/"new.zip", alias/"report.zip",
                      old.catalog/"new.zip", old.state/"new.zip"):
        with pytest.raises((ValueError, FileExistsError)):
            review.collect(work, forbidden)
    assert snapshot(tmp_path) == before
    os.link(work/"stage/summary.json", tmp_path/"copy")
    with pytest.raises(ValueError):
        review.collect(work, tmp_path/"refused.zip")


def test_changed_stage_mixed_receipts_and_missing_log(sealed, tmp_path):
    work, log, _ = sealed
    output = tmp_path/"refused.zip"
    marker = work/"stage/preview.json"
    preview = json.loads(marker.read_bytes())
    shard, = (work/"stage/shards").iterdir()
    pins = work/"preflight-pins.json"
    changed = json.loads(pins.read_bytes())
    changed.pop("seal")
    changed["inputs"] = "0"*64
    changed["seal"] = sha256(encode(changed)).hexdigest()
    swapped = dict(preview)
    swapped.pop("digest")
    swapped["historical"] = dict(preview["historical"], events=6)
    swapped["digest"] = evidence.receipt_key("migration/staged/v2", encode(swapped))
    wrong_run = log.read_bytes().replace(preview["digest"].encode(), b"f"*64)
    mismatched = json.loads(marker.read_bytes())
    mismatched["impact"]["membership"]["training"]["retained"] += 1
    mismatched.pop("digest")
    mismatched["digest"] = evidence.receipt_key("migration/staged/v2", encode(mismatched))
    bad_progress = log.read_text().splitlines()
    last = json.loads(bad_progress[-2])
    next(iter(last["devices"].values()))["margin_bytes"] += 1
    bad_progress[-2] = json.dumps(last)
    reserve = work/".stage.reserve.json"
    for path, replacement in ((shard, b"x"*shard.stat().st_size), (pins, encode(changed)),
                              (marker, encode(swapped)), (marker, encode(mismatched)), (log, wrong_run),
                              (log, "\n".join(bad_progress).encode()), (marker, b"{}"),
                              (reserve, encode(dict(json.loads(reserve.read_bytes()), floors={})))):
        original, stamp = path.read_bytes(), path.stat()
        path.write_bytes(replacement)
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with pytest.raises(ValueError):
            review.collect(work, output)
        with pytest.raises(ValueError):
            review.collect(work, output, verify_support=True)
        assert not output.exists()
        path.write_bytes(original)
    log.unlink()
    report = review.collect(work, tmp_path/"missing.zip")
    assert report["progress"] is None and any("log" in reason for reason in report["missing"])
    (work/"new").mkdir()
    report = review.collect(work, tmp_path/"exists.zip")
    assert report["state"] == "destination_present"
    assert all(v["remaining"] is None for v in report["devices"].values())


def test_inconsistent_margin_and_unbound_preflight(sealed, tmp_path):
    work, _, _ = sealed
    path = work/"review.zip"
    with zipfile.ZipFile(path) as z:
        preflight = json.loads(z.read("preflight.json"))
    volume = preflight["capacity"]["volumes"][str(work.stat().st_dev)]
    volume["through_save_margin_bytes"]["upper"] += 1
    contents = {"preflight.json": encode(preflight)}
    for comment in (b"", operator._owner(work, contents)):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("preflight.json", contents["preflight.json"])
            z.comment = comment
        with pytest.raises(ValueError):
            review.collect(work, tmp_path/"invalid.zip")
        assert not (tmp_path/"invalid.zip").exists()


def test_progress_after_resume_includes_only_completed_attempt(sealed, tmp_path):
    work, log, result = sealed
    operator.failure_review(work, KeyboardInterrupt(), "seal_stage")
    rows = log.read_text().splitlines()
    log.write_text("\n".join(rows[:-3]))
    resumed = dict(result, resumed=True)
    (work/"prepare.00000000.log").write_text("\n".join([*rows[:-1], json.dumps(resumed)]))
    report = review.collect(work, tmp_path/"resumed.zip")
    assert report["state"] == "sealed" and report["failure"]["exit"] == 130
    progress = report["progress"]
    assert progress["resumed"] and not progress["includes_preflight"]
    assert progress["seconds"] == result["seconds"]
    assert any("Earlier" in note for note in report["missing"])


def test_remaining_bytes_by_device():
    # MiB units make block rounding exact. A source-only volume has no writes.
    m = 1 << 20
    sizes = dict(image=8*m, segments=5*m, learner=2*m, prompts=m, manifest=m,
                 rollback=10*m, journal=8*m, retirement_pack_limit=9*m)
    phases = review.lifecycle(sizes)
    working = 8*m + 98_304
    copy = 8*m + 5*m + 2*m + 8192
    installed = 10*m + working + m + (81_920 + m) + copy
    saved = installed + copy + 2*106_496 + 180_224
    rotation = saved + 8*m + 2*m + 8*m + 9*m
    single = review.project(phases, ["work", "stage", "temp", "python_temp"], installed+32*m, 16*m)
    assert single["phases"]["rollback_copy"]["additional_bytes"] == installed
    assert single["phases"]["restore"]["additional_bytes"] == installed+32*m
    assert single["phases"]["restore"]["margin_bytes"] == -16*m
    assert single["phases"]["next_save"]["additional_bytes"] == saved + 8*m
    assert single["phases"]["rotation"]["additional_bytes"] == rotation
    assert single["phases"]["maintenance"]["additional_bytes"] == rotation + 18*m
    assert single["extra_free_needed_bytes"] == rotation + 18*m - (installed + 16*m)
    split = review.project(phases, ["temp", "python_temp"], 64*m, 16*m)
    assert split["phases"]["restore"]["additional_bytes"] == 16*m
    assert split["extra_free_needed_bytes"] == 0
    unknown = review.project(phases, ["work"], None, 16*m)
    assert unknown["extra_free_needed_bytes"] is None and unknown["phases"]["restore"]["margin_bytes"] is None
    assert review.project(phases, ["source", "catalog"], 0, 16*m)["extra_free_needed_bytes"] == 0


def test_default_and_recount_share_membership_invariants():
    from copy import deepcopy

    known = dict(retained=3, withheld=1, newly_eligible=1)
    membership = dict(training=known, donor={"retained": 2}, winner=known,
                      credit=known, support=known, supplier=known)
    review.check_membership(membership, True)
    for key in ("support", "credit", "winner", "supplier"):
        invalid = {k: deepcopy(value) for k, value in membership.items()}
        invalid[key]["retained"] = 9
        with pytest.raises(review.ReviewError):
            review.check_membership(invalid, True)
    membership.update(winner=dict(unavailable=True), supplier=dict(unknown=5))
    review.check_membership(membership, False)
    with pytest.raises(review.ReviewError):
        review.check_membership(dict(membership, supplier=dict(unknown=9)), False)
