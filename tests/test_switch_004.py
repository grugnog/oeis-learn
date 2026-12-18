"""Stopped G2 selection, rollback and resume in a private directory."""
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from oeis_learn import compact
from oeis_learn.clean_state import selected
from scripts import maintain_004, switch_004 as host, switch_004_check as checks


@pytest.fixture
def installation(stopped_publication, tmp_path, monkeypatch):
    case = stopped_publication
    state = case.state.rename(tmp_path / "oeis-state")
    hist = (tmp_path / "source.history").rename(tmp_path / "oeis-state.history")
    work = tmp_path / "operation"
    work.mkdir(mode=0o700)
    (work / "command.lock").touch()
    image = "sha256:" + "a" * 64
    revision = "b" * 40
    (work / ".maintenance").write_text(revision)
    (work / "image.id").write_text(image)
    monkeypatch.setenv("OEIS_CODE_REVISION", revision)
    monkeypatch.setenv("OEIS_IMAGE_DIGEST", image)
    earlier = tmp_path / "oeis-state.old"
    shutil.copytree(state, earlier)
    with closing(sqlite3.connect(earlier / "archive.sqlite")) as db, db:
        db.execute("UPDATE generations SET summary=json_remove(summary,'$.compact_weights_sha256')")
    (earlier / "generation-00000001.pt").unlink()
    clean = tmp_path / "oeis-clean-105"
    clean.mkdir()
    (clean / "history").mkdir()
    roots = [state, hist, case.catalog]
    listing = dict(work=str(work), dependencies=list(map(str, roots)),
                   items=maintain_004.inventory([*roots, earlier, clean], roots))
    (work / "inventory.json").write_text(json.dumps(listing))
    args = ["--catalog", str(case.catalog), "--device", "cpu", "--reserve-gib", "0", "--output", str(work)]
    assert maintain_004.main(["build", "--source", str(state), *args, "--workers", "1"]) == 0
    assert maintain_004.main(["verify", *args]) == 0
    approval = hashlib.sha256((work / "review.zip").read_bytes()).hexdigest()
    monkeypatch.setattr(host, "verify_image", lambda *args: None)
    def execute(phase, paths, report):
        return checks.run(phase, paths, report, device="cpu")
    monkeypatch.setattr(host, "invoke", execute)
    return state, work, approval


def test_separate_approval_stale_heads_and_busy_writer(installation):
    state, work, approval = installation
    candidate = work / "active"
    source = selected(state, None)[0]
    with pytest.raises(ValueError, match="approval"):
        host.switch(work, None)
    with pytest.raises(ValueError, match="approval"):
        host.switch(work, "0" * 64)
    with (state / "writer.lock").open("rb") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            host.switch(work, approval)
    for root in (state, candidate):
        with closing(sqlite3.connect(root / "archive.sqlite")) as db:
            digest, = db.execute("SELECT digest FROM generations WHERE id=2").fetchone()
            with db:
                db.execute("UPDATE generations SET digest=? WHERE id=2", ("a" * 64,))
            with pytest.raises(ValueError, match="head|pin|checkpoint"):
                host.switch(work, approval)
            with db:
                db.execute("UPDATE generations SET digest=? WHERE id=2", (digest,))
    assert selected(state, None)[0] == source
    assert not (state / "launch.json").exists()


def test_switch_rolls_back_before_save_and_preserves_advanced_head(installation, monkeypatch):
    state, work, approval = installation
    before = selected(state, None)[0]
    target = selected(work / "active", None)[0]
    invoke = host.invoke
    failure = "learn"

    def inject(phase, paths, report):
        if phase == failure:
            raise RuntimeError(f"failed {phase}")
        return invoke(phase, paths, report)

    monkeypatch.setattr(host, "invoke", inject)
    with pytest.raises(RuntimeError, match="failed learn"):
        host.switch(work, approval)
    assert selected(state, None)[0] == before
    assert selected(work / "active", None)[0] == target
    assert (state.parent / "oeis-state.history/lineage.sqlite").is_file()
    assert not (state / "launch.json").exists()

    failure = "reopen"
    with pytest.raises(RuntimeError, match="failed reopen"):
        host.switch(work, approval)
    advanced = selected(state, None)[0]
    assert advanced["generation"] == 3 and advanced["model_version"] > target["model_version"]
    assert selected(work / "active", None)[0] == before
    assert (state / "switch.pending").exists()

    monkeypatch.setattr(host, "invoke", invoke)
    # Stop on a new inode even if the archive still advertises the approved digest.
    receipt = work / "switch/rollback.json"
    saved = json.loads(receipt.read_bytes())
    receipt.write_text(json.dumps(dict(saved, source_files=[])))
    with pytest.raises(ValueError, match="rollback files"):
        host.switch(work, approval)
    assert selected(state, None)[0] == advanced
    receipt.write_text(json.dumps(saved))
    result = host.switch(work, approval)
    assert result["stage"] == "verified"
    assert result["reopen"]["publication"] == advanced
    assert selected(state / "rollback/g84", None)[0] == before
    assert (state / "history/lineage.sqlite").is_file()
    assert (state.parent / "oeis-state.history").resolve() == state / "history"
    assert (state / "rollback/g84/history/lineage.sqlite").is_file()
    for name in ("oeis-clean-105", "oeis-state.old"):
        assert (state.parent / name).resolve() == state / "rollback" / name
    assert (state / "cold/manifest.json").is_file() and (state / "models.json").is_file()
    assert (state / "records/legacy.json").is_file()
    legacy = json.loads((state / "records/legacy.json").read_bytes())
    assert legacy["old"]["outcomes"] == {"unconfirmed": 2}
    assert legacy["old"]["rows"][0]["model_file"]["score"]["tokens"] == 4
    assert not legacy["old"]["rows"][0]["generation_file"]["present"]
    assert result["rollback"]["restored"] and result["rollback"]["checked"]["inputs"] == 3
    assert result["rollback"]["checked"]["model"]["checkpoint_digest"] == target["checkpoint_digest"]
    assert result["reopen"]["model"]["checkpoint_digest"] == advanced["checkpoint_digest"]
    assert compact.history_directory(state) == state / "history"
    assert compact.history_directory(state / "rollback/g84") == state / "rollback/g84/history"
    assert (state / "operations/src/oeis_learn/discovery_windows.py").is_file()
    assert os.access(state / "operations/scripts/run-hip.sh", os.X_OK)
    with zipfile.ZipFile(work / "switch/review.zip") as review:
        assert review.testzip() is None and json.loads(review.read("summary.json")) == result
    assert not (state / "switch.pending").exists()
    assert host.switch(work, approval)["reopen"]["publication"] == advanced
    assert selected(state, None)[0] == advanced


def test_recheck_after_preflight_and_resume_interrupted_exchange(installation, monkeypatch):
    state, work, approval = installation
    candidate = work / "active"
    checkpoint = candidate / "generation-00000002.pt"
    invoke, exchange = host.invoke, host.exchange
    before = selected(state, None)[0]
    pristine = checkpoint.read_bytes()

    def tamper(phase, paths, report):
        result = invoke(phase, paths, report)
        if phase == "preflight":
            checkpoint.write_bytes(pristine + b"changed")
        return result

    monkeypatch.setattr(host, "invoke", tamper)
    with pytest.raises(ValueError, match="changed"):
        host.switch(work, approval)
    assert selected(state, None)[0] == before
    assert not (state / "launch.json").exists()
    with zipfile.ZipFile(work / "switch/review.zip") as review:
        assert json.loads(review.read("summary.json"))["stage"] == "stopped"
    checkpoint.write_bytes(pristine)
    monkeypatch.setattr(host, "invoke", invoke)

    def interrupted(a, b):
        exchange(a, b)
        if a == state and b == candidate:
            raise RuntimeError("interrupted after exchange")

    monkeypatch.setattr(host, "exchange", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        host.switch(work, approval)
    assert (state / "switch.pending").is_file()
    assert selected(candidate, None)[0] == before
    monkeypatch.setattr(host, "exchange", exchange)
    (state.parent / "oeis-state.old/unreviewed").touch()
    result = host.switch(work, approval)
    assert result["stage"] == "verified"
    assert "oeis-state.old" in result["left_in_place"]
    assert not (state.parent / "oeis-state.old").is_symlink()
    assert selected(state / "rollback/g84", None)[0] == before


def test_older_models_distinguish_snapshot_and_tensor_evidence(installation):
    state, work, _ = installation
    older = state.parent / "oeis-state.old"
    filename = "model-00000001.pt"
    digest = hashlib.sha256((older / filename).read_bytes()).hexdigest()
    snapshot = older / "snapshot.json"
    snapshot.write_text(json.dumps(dict(sha256={filename: digest, "model-00000002.pt": "0" * 64})))
    manifest = [hashlib.sha256(snapshot.read_bytes()).hexdigest()]
    data = checks.legacy_inventory(older, manifest)
    assert data["snapshot_anchored"] and data["outcomes"] == {"snapshot only": 1, "mismatch": 1}
    assert data["rows"][1]["generation_file"]["checkpoint_match"]
    with pytest.raises(ValueError, match="changed"):
        checks.legacy_inventory(older, ["0" * 64])
    archive = older / "archive.sqlite"
    archive.rename(older / "stored.sqlite")
    assert len(checks.legacy_inventory(older, manifest)["rows"]) == 2


def test_managed_launcher_selects_both_mounts_and_the_served_image(tmp_path):
    state = tmp_path / "oeis-state"
    history = state / "history"
    catalog = tmp_path / "catalog"
    history.mkdir(parents=True)
    catalog.mkdir()
    image, revision = "sha256:" + "1" * 64, "2" * 40
    config = dict(state=str(state), history=str(history), catalog=str(catalog),
                  image=image, revision=revision, history_roots=[])
    (state / "launch.json").write_text(json.dumps(config))
    (state / "archive.sqlite").touch()
    (state / "rollback").mkdir()
    (history / "lineage.sqlite").touch()
    stub = tmp_path / "podman"
    stub.write_text("""#!/bin/bash
if [[ $1 == image ]]; then
  if [[ $4 == '{{.Id}}' ]]; then echo "$IMAGE"; else echo "$REVISION"; fi
elif [[ $1 == --runtime=crun ]]; then printf '%s\\n' "$@"
else exit 77; fi
""")
    stub.chmod(0o755)
    def launch():
        return subprocess.run(["scripts/run-hip.sh", "--detach"], text=True, capture_output=True,
                              env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}",
                                       OEIS_RUN=str(state), IMAGE=image, REVISION=revision))
    first = launch()
    assert first.returncode == 0, first.stderr
    assert f"src={state},dst=/state" in first.stdout and f"src={history},dst=/history" in first.stdout
    assert "--auto-workers" in first.stdout and image in first.stdout
    assert f"src={state}/rollback,dst=/state/rollback,readonly" in first.stdout
    with (tmp_path / "oeis-state.launch.lock").open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert launch().returncode != 0
    (state / "switch.pending").touch()
    assert launch().returncode != 0
    (state / "switch.pending").unlink()
    (history / "lineage.sqlite").unlink()
    assert launch().returncode != 0
