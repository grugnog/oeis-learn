import fcntl
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import tarfile

import pytest

from assessment.collector import compare_status, publication_key, read, save
from assessment.export_stopped import export, payload


@pytest.fixture
def stopped_windows(tmp_path):
    report, state = tmp_path / "report", tmp_path / "main"
    anchor = report / "pre-trial-state"
    for path in (state, anchor):
        path.mkdir(parents=True)
        (path / "writer.lock").touch()
    db = sqlite3.connect(state / "archive.sqlite")
    db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA wal_autocheckpoint=0;
        CREATE TABLE info(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE generations(id INTEGER PRIMARY KEY,digest TEXT,summary TEXT);
        CREATE TABLE discovery_members(generation INTEGER,entry TEXT,structure TEXT,PRIMARY KEY(generation,entry,structure));
        CREATE TABLE discoveries(generation INTEGER,revision TEXT,entry TEXT,structure TEXT,kind TEXT,reserved INTEGER,
                                 literals TEXT,prompt TEXT,target TEXT,checked TEXT,PRIMARY KEY(revision,entry,structure));
        CREATE TABLE solution_tags(revision TEXT,entry TEXT,structure TEXT,first_solution INTEGER,record TEXT,
                                   PRIMARY KEY(revision,entry,structure));
        INSERT INTO info VALUES('head','0');
    """)
    statuses = []
    for i, arm in enumerate(("baseline", "baseline", "trial")):
        gen = 81 + i
        status = dict(save_generation=gen, model_version=gen, elapsed_seconds=100 * gen, run_id="run",
                      catalog_revision="catalog", source_revision="trainer", discovery_policy=arm,
                      solved_full=i, solved_short=0, sequences_solved=i, verified_structures=2*i,
                      reserved_terms_verified=80*i, strategy_metrics=dict(start_generation=1,
                      first_full_by_route=dict(original=i, cross_target=0, unknown=0)), matching_metrics=dict(checks_completed=i),
                      settings_history=[dict(from_generation=81, settings={"discovery_policy": "baseline"})])
        if i == 2:
            status["settings_history"].append(dict(from_generation=83, settings={"discovery_policy": "trial"}))
        digest = f"{gen:064x}"
        db.execute("INSERT INTO generations VALUES(?,?,?)", (gen, digest, json.dumps(status)))
        db.execute("UPDATE info SET value=?", (str(gen),))
        if i:
            for structure, first in (("z-first", 1), ("a-alternative", 0)):
                entry = f"A{i:06d}"
                db.execute("INSERT INTO discovery_members VALUES(?,?,?)", (gen, entry, structure))
                db.execute("INSERT INTO discoveries VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (gen, "catalog", entry, structure, "full", 80, "[]", '[["0","0"]]', '["return"]', '["0"]'))
                db.execute("INSERT INTO solution_tags VALUES(?,?,?,?,?)",
                           ("catalog", entry, structure, first, '{"operation":"expression_mutation","route":"original"}'))
        db.commit()
        status["checkpoint_digest"] = digest
        statuses.append(status)
        weight = (anchor if i < 2 else state) / f"model-{gen:08d}.pt"
        weight.write_bytes(f"validated model {gen}".encode())
        label = ("maintenance", "baseline", "trial")[i]
        save(report / f"{label}-model.json", dict(publication_key(status), precision="float32",
                                                   snapshot_sha256=hashlib.sha256(weight.read_bytes()).hexdigest()))
        if i == 1:
            with sqlite3.connect(anchor / "archive.sqlite") as target:
                db.backup(target)
    op, base, trial = statuses
    for name, status in (("baseline-start", op), ("baseline-opening", op), ("baseline-end", base),
                         ("trial-opening", base), ("trial-end", trial)):
        save(report / f"{name}.json", status)
    save(report / "panel.json", dict(publication=publication_key(op), older=[dict(entry="A000001")]))
    panel_digest = hashlib.sha256((report / "panel.json").read_bytes()).hexdigest()
    save(report / "panel-receipt.json", dict(opening=publication_key(op), panel_sha256=panel_digest))
    for arm in ("baseline", "trial"):
        save(report / f"{arm}-rates.json", compare_status(report / f"{arm}-opening.json", report / f"{arm}-end.json"))
        save(report / f"{arm}-timing.json", dict(unprofiled=True, image="pinned", interruptions=0))
        endpoint = read(report / f"{arm}-end.json")
        live = dict(endpoint, elapsed_seconds=endpoint["elapsed_seconds"]-99)
        save(report / f"{arm}-first-live.json", live)
        save(report / f"{arm}-stop-trigger.json", endpoint)
        (report / f"{arm}.log").write_text(json.dumps(live)+"\n"+json.dumps(endpoint)+"\n")
        (report / f"{arm}.log-exit").write_text("0")
        save(report / f"{arm}-conditioning.json",
             dict(publication=publication_key(endpoint), panel_sha256=panel_digest,
                  precision="float32", rows=[dict(target_entry="A000001", prompt_entry="A000001", pairing="matched")],
                  snapshot_sha256=read(report / f"{arm}-model.json")["snapshot_sha256"]))
    save(report / "trial-end.json.container", dict(Mounts=[dict(Destination="/catalog", Source=str(tmp_path / "catalog"))]))
    save(report / "criteria.json", dict(after_trial="stop_and_export", active_seconds=100, tolerance_seconds=5,
                                         source_revision="trainer", handoff_revision="tools"))
    (anchor / "private-full-checkpoint.pt").write_bytes(b"large recovery bundle")
    yield report, state
    db.close()


def unpack(directory, stream):
    compressed = b"".join((directory / part["name"]).read_bytes() for part in stream["parts"])
    return subprocess.check_output(["zstd", "-dqc"], input=compressed)


def test_stopped_export_round_trips_models_wal_snapshot_and_true_first_programs(stopped_windows, tmp_path):
    report, state = stopped_windows
    destination = export(report, state, report, part_limit=300)
    manifest = read(destination / "manifest.json")
    assert manifest["status"] == "complete_with_notes" and manifest["training"] == "stopped"
    assert len(manifest["issues"]) == 2 and all("frozen probe" in s for s in manifest["issues"])
    assert manifest["logs"]["trial"]["records"] == 2
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=destination, check=True)
    core, archive = manifest["payloads"]
    assert len(core["parts"]) > 1 and all(p["bytes"] <= 300 for s in (core, archive) for p in s["parts"])
    with tarfile.open(fileobj=io.BytesIO(unpack(destination, core))) as bundle:
        assert all("pre-trial-state" not in name for name in bundle.getnames())
        assert bundle.extractfile("evidence/models/model-00000083.pt").read() == b"validated model 83"
        assert [json.loads(line)["structure"] for line in bundle.extractfile("evidence/first-solutions.jsonl")] == ["z-first"]*2
        comparison = json.load(bundle.extractfile("evidence/window-comparison.json"))
        assert comparison["comparable"] and "resume_policy" not in comparison and comparison["old_target_loss"] is None
    snapshot = unpack(destination, archive)
    assert hashlib.sha256(snapshot).hexdigest() == archive["uncompressed_sha256"]
    restored = tmp_path / "restored.sqlite"
    restored.write_bytes(snapshot)
    with sqlite3.connect(restored) as db:
        assert db.execute("SELECT max(id) FROM generations").fetchone() == (83,)
        assert db.execute("SELECT count(*) FROM discoveries").fetchone() == (4,)
    assert manifest["archive_counts"]["solved_full"] == 2


def test_stopped_export_rejects_writer_and_stale_endpoint(stopped_windows):
    report, state = stopped_windows
    with (state / "writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            export(report, state, report, 1024)
    file = report / "trial-end.json"
    save(file, dict(read(file), checkpoint_digest="d" * 64))
    with pytest.raises(ValueError, match="source publication"):
        export(report, state, report, 1024)
    assert not list(report.glob("oeis-evidence-*"))


def test_compression_failure_does_not_publish_partial_parts(tmp_path):
    with pytest.raises(RuntimeError, match="compression failed"):
        payload(tmp_path, "failed", ["sh", "-c", "echo partial; exit 1"], limit=2)
    assert not list(tmp_path.iterdir())


def test_changed_weights_and_short_log_remain_unavailable_in_the_export(stopped_windows):
    report, state = stopped_windows
    (state / "model-00000083.pt").write_bytes(b"wrong weights")
    save(report / "trial.log", read(report / "trial-first-live.json"))
    baseline_scores = report / "baseline-conditioning.json"
    save(baseline_scores, dict(read(baseline_scores), rows=[]))
    destination = export(report, state, report, part_limit=10_000)
    manifest = read(destination / "manifest.json")
    assert "trial" not in manifest["models"] and not manifest["logs"]["trial"]["includes_trigger"]
    assert any("validated SHA-256" in issue for issue in manifest["issues"])
    assert any("baseline matched/shuffled" in issue for issue in manifest["issues"])
    with tarfile.open(fileobj=io.BytesIO(unpack(destination, manifest["payloads"][0]))) as core:
        assert "evidence/models/model-00000083.pt" not in core.getnames()
    assert [item["stream"] for item in manifest["payloads"]] == ["core.tar.zst", "archive.sqlite.zst"]


def test_failed_database_backup_keeps_core_and_allows_stopped_retry(stopped_windows, monkeypatch):
    report, state = stopped_windows

    def fail(*args):
        raise OSError("out of space")

    with monkeypatch.context() as patch:
        patch.setattr("assessment.export_stopped.sqlite_copy", fail)
        with pytest.raises(OSError, match="out of space"):
            export(report, state, report, 10_000)
    failed, = report.glob("oeis-evidence-*")
    partial = read(failed / "manifest.json")
    assert partial["status"] == "incomplete" and [s["stream"] for s in partial["payloads"]] == ["core.tar.zst"]
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=failed, check=True)
    retried = export(report, state, report, 10_000)
    assert retried != failed and read(retried / "manifest.json")["publications"] == partial["publications"]
    assert (retried / "archive.sqlite.zst").is_file()
