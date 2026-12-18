"""T234. Separate disposable verification from the paths proposed for removal."""
import fcntl
import hashlib
import json
import os
import zipfile
from contextlib import closing
from types import SimpleNamespace

import pytest

from oeis_learn.run import Run
from scripts import maintain_004, review_004 as host, switch_004, switch_004_check
from test_rewrite_failures import PROGRAM
from test_switch_004 import installation


@pytest.fixture
def stopped_publication(catalog, tmp_path):
    # Keep a real historical value-to-fuel rejection in the cold archive.
    root = catalog({"A361374": [(i, i) for i in range(24)] + [(1979, 1979)]})
    state = tmp_path / "source"
    with closing(Run(root, state, "cpu", seed=321)) as run:
        prompt, = run.page()
        for program in ("(program (return $index))", PROGRAM):
            run.submit(prompt, program)
            run.drain()
            run.update_learner(1)
            run.save()
    return SimpleNamespace(catalog=root, state=state)


def fingerprint(path):
    return {str(p.relative_to(path)): (p.stat().st_ino, p.stat().st_size, p.stat().st_mtime_ns)
            for p in path.rglob("*") if p.is_file()}


def test_retirement_verifies_copy_without_old_mounts_and_never_deletes(installation, monkeypatch):
    state, build, approval = installation
    switch_004.switch(build, approval)
    with closing(switch_004.open_reader(state / "rollback/g84", immutable=True)) as db:
        audit, = db.execute("""SELECT id FROM clean_events WHERE generation=2
            AND json_extract(extra, '$.rewrite.disposition')='rejected'""").fetchone()
    monkeypatch.setattr(host, "FAILURE", audit)
    # A stopped cache can still have a WAL. Training must use a fresh cache.
    (state / "history/tested-v2.sqlite-wal").write_bytes(b"disposable")
    before = fingerprint(state)
    receipt = hashlib.sha256((state / "records/switch.json").read_bytes()).hexdigest()
    monkeypatch.setattr(host, "resources", lambda image: dict(images=[], containers=[]))
    phases = []

    def invoke(phase, paths, report):
        phases.append(phase)
        clone = paths["candidate"]
        assert clone != state and not (clone / "rollback").exists()
        assert all("rollback" not in p.parts and p != state for p in paths.values())
        assert not os.path.samefile(state / "archive.sqlite", clone / "archive.sqlite")
        assert not os.path.samefile(state / "history/lineage.sqlite", paths["history"] / "lineage.sqlite")
        if phase == "retained":
            assert not (paths["history"] / "tested-v2.sqlite-wal").exists()
        return switch_004_check.run(phase, paths, report, device="cpu")

    monkeypatch.setattr(switch_004, "invoke", invoke)
    out = state.parent / "verification"
    out.mkdir()
    result = host.review(state, out, approval, receipt)
    assert phases == ["retained", "learn", "reopen"]
    assert result["stage"] == "verified" and result["removed_bytes"] == 0
    assert result["retained"]["historical"]["reproduced"] == 1
    assert result["retained"]["historical"]["audit"] == audit
    assert len(result["retained"]["scores"]) == 2
    assert result["retained"]["listing"]["entry"] == "A361374"
    assert result["retained"]["models"] == 3 and result["retained"]["preserved"] == 2
    assert result["reopen"]["publication"]["generation"] == 4
    assert result["publication"]["generation"] == 3 and result["reopen"]["replay"] == "pass"
    assert result["retained"]["recovery_points"] == [2, 3]
    assert fingerprint(state) == before and (state / "rollback/g84").is_dir()
    assert not list(out.rglob("*.sqlite")) and not list(out.rglob("*.pt"))
    with zipfile.ZipFile(out / "review.zip") as z:
        assert z.testzip() is None
        assert json.loads(z.read("summary.json")) == result
        listing = json.loads(z.read("inventory.json"))
        assert listing["review_only"] and str(state / "history") in listing["dependencies"]
        assert str(state / "rollback/g84") in {p["path"] for p in listing["proposals"]}
        assert all(not p.endswith((".pt", ".sqlite")) for p in z.namelist())

    def blocked(name, error):
        path = out.parent / name
        path.mkdir()
        with pytest.raises(error):
            host.review(state, path, approval, receipt)
        with zipfile.ZipFile(path / "review.zip") as z:
            assert json.loads(z.read("summary.json"))["stage"] == "blocked"
            assert not json.loads(z.read("inventory.json"))["proposals"]

    with monkeypatch.context() as patch:
        def restart_failure(phase, paths, report):
            if phase == "reopen":
                raise RuntimeError("forced fresh restart failure")
            return invoke(phase, paths, report)
        patch.setattr(switch_004, "invoke", restart_failure)
        blocked("failed-restart", RuntimeError)
        assert fingerprint(state) == before
    with monkeypatch.context() as patch:
        def missing_inventory(image):
            raise OSError("Podman unavailable")
        patch.setattr(host, "resources", missing_inventory)
        blocked("no-runtime-inventory", OSError)
        with zipfile.ZipFile(state.parent / "no-runtime-inventory/review.zip") as z:
            listing = json.loads(z.read("inventory.json"))
            assert listing["items"] and not any(i["proposed_bytes"] for i in listing["items"])
    (state / "rollback/g84/model-00000099.pt").write_bytes(b"unexpected")
    installed = switch_004.read(state / "records/switch.json")
    prior = dict(items=[], predecessor=installed["predecessor"], source_generation=2,
                 source_files=installed["rollback"]["source_files"])
    inv = host.inventory(state, prior, dict(images=[], containers=[]), set())
    row = next(i for i in inv["items"] if i["path"] == installed["predecessor"])
    assert "unverified model or checkpoint" in row["protected"] and not row["proposed_bytes"]

    with (state / "writer.lock").open("rb") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        blocked("busy", BlockingIOError)
    (state / "switch.pending").touch()
    blocked("pending", ValueError)
    (state / "switch.pending").unlink()
    (state / "history/lineage.sqlite-journal").write_bytes(b"dirty")
    blocked("dirty", ValueError)
    (state / "history/lineage.sqlite-journal").unlink()
    model = next((state / "models").glob("*.pt"))
    saved = model.read_bytes()
    model.write_bytes(saved + b"changed")
    blocked("damaged-model", ValueError)
    model.write_bytes(saved)
    with monkeypatch.context() as patch:
        patch.setattr(host, "FAILURE", "f" * 64)
        blocked("wrong-case", ValueError)
    next((state / "cold").glob("*.z")).write_bytes(b"corrupt")
    blocked("damaged-history", ValueError)
    assert switch_004.head(state) == result["publication"]


def test_inventory_requires_reviewed_owned_inactive_paths(tmp_path):
    state = tmp_path / "oeis-state"
    state.mkdir()
    old = state / "rollback/g84"
    old.mkdir(parents=True)
    (old / "unexpected.pt").write_bytes(b"unique")
    runs = []
    for number in range(6):
        path = tmp_path / f"oeis-004-rehearsal-sample-{number}"
        path.mkdir()
        (path / "run.log").write_bytes(b"x" * 4500)
        runs.append(path)
    alias = tmp_path / "oeis-state.history"
    alias.symlink_to(state)
    os.link(runs[2] / "run.log", runs[3] / "extra")
    prior = maintain_004.inventory(runs[:5], [])
    (runs[1] / "new").touch()
    containers = [dict(id="busy", mounts=[str(runs[4])])]
    info = host.inventory(state, dict(items=prior), dict(images=[], containers=containers), set())
    rows = {item["path"]: item for item in info["items"]}
    assert rows[str(runs[0])]["proposed_bytes"] > 0
    for protected in (*runs[1:], old, alias, state):
        assert not rows[str(protected)]["proposed_bytes"]
    assert rows[str(alias)]["alias"] == str(state)
    assert rows[str(runs[2])]["shared"] and rows[str(runs[3])]["shared"]
    assert info["expected_bytes"] == rows[str(runs[0])]["proposed_bytes"]
    assert all(p.exists() for p in [state, alias, old, *runs])
    assert host.inventory(state, dict(items=prior), dict(images=[], containers=containers), set()) == info


def test_inventory_withholds_substituted_or_busy_rollback(tmp_path):
    state = tmp_path / "oeis-state"
    old = state / "rollback/oeis-state.old"
    old.mkdir(parents=True)
    (old / "archive.sqlite").write_bytes(b"earlier")
    (old / "writer.lock").touch()
    prior = dict(items=[], moved={"oeis-state.old": str(old)})
    runtime = dict(images=[], containers=[])
    assert not host.inventory(state, prior, runtime, set())["proposals"]
    original = maintain_004.inspect_item(old, [])
    prior["items"] = [dict(original, path=str(tmp_path / old.name))]
    assert host.inventory(state, prior, runtime, set())["proposals"]
    with (old / "writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert not host.inventory(state, prior, runtime, set())["proposals"]
    (old / "extra").write_bytes(b"not inventoried")
    assert not host.inventory(state, prior, runtime, set())["proposals"]


def test_image_proposals_are_deduplicated_and_exclude_pins_and_shared_tags():
    a, b, c = ["sha256:" + x * 64 for x in "abc"]
    images = [dict(Id=ident[7:], Names=["localhost/oeis-learn:requalification-123456789abc"],
                   Size=150, Containers=0) for ident in (a, b, c)]
    images[2]["Names"].append("localhost/oeis-learn:hip")
    result = host.image_inventory([*images, images[1]], [], a)
    assert len(result) == 3
    assert [r["id"] for r in result if r["propose"]] == [b]
    assert not any(r["propose"] for r in host.image_inventory(images, [{"ImageID": b}], a))
