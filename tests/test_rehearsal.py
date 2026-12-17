import hashlib
import io
import json
import subprocess
import sys
import zipfile
from contextlib import closing
from pathlib import Path

import torch

from assessment.storage_study import fixture
from oeis_learn.state import open_reader, validate_model_publication

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/rehearse_004.py"


def test_short_rehearsal_from_previous_checkpoint(tmp_path, monkeypatch):
    catalog, source, output = (tmp_path / name for name in ("catalog", "source", "out"))
    monkeypatch.setenv("OEIS_TRAINING_SNAPSHOT", "0")
    fixture(catalog, source, 64)

    def source_files():
        return {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for root in (source, tmp_path / "source.history", catalog)
                for p in root.rglob("*") if p.is_file()}

    before = source_files()
    subprocess.run([sys.executable, SCRIPT, "--source", source, "--catalog", catalog,
                    "--output", output, "--device", "cpu", "--seconds", "6"], check=True, timeout=120)
    assert source_files() == before
    assert not list(output.glob("private-*"))
    with zipfile.ZipFile(output / "review.zip") as report:
        data = json.loads(report.read("summary.json"))
        model = torch.load(io.BytesIO(report.read("model.pt")), weights_only=True, map_location="cpu")
    assert data["status"] == "complete"
    assert data["source"]["generation"] == 1 and data["signature"]["generation"] == 2
    assert data["signature"] == data["restored_signature"]
    assert 0 < data["block_bytes"]["training_row_block_bytes"] < data["checkpoint_bytes"]
    assert data["bootstrap"]["path"] == "direct" and data["restart"]["path"] == "snapshot"
    assert data["launch_to_first_update_s"] > data["signature_seconds"]
    assert data["training"]["per_second"]["optimizer_steps"] > 0 and data["training"]["samples"]
    assert {"last_source_error", "last_worker_failure", "timeout_receipts"} <= data["training"].keys()
    startup = {s["phase"] for s in data["restart_timing"]["startup"]}
    assert {"deserialize_bundle", "unpack_parents", "restore_visible", "restore_loops",
            "recovery_worker_shutdown"} <= startup
    stages = {s["phase"] for s in data["save_timing"]["saves"][-1]["stages"]}
    assert {"capture_loops", "pack_parents", "serialize_bundle"} <= stages
    assert data["settings"]["new_program_fuel"] == 16_000_000 and len(data["settings"]["rewrite_rules"]) == 27
    assert set(data["audits"]["fuel"]) <= {"16000000"}
    assert set(data["audits"]["rates"]) <= {"100"}
    with closing(open_reader(source, immutable=True)) as db:
        assert validate_model_publication(db, model) == data["source"]


def test_rehearsal_packs_failure_without_mutating_source(tmp_path):
    catalog, source, output = (tmp_path / name for name in ("catalog", "source", "out"))
    source.mkdir()
    (source / "writer.lock").touch()
    (source / "archive.sqlite").write_bytes(b"corrupt")
    result = subprocess.run([sys.executable, SCRIPT, "--source", source, "--catalog", catalog,
                             "--output", output, "--device", "cpu"], timeout=60)
    assert result.returncode and not list(output.glob("private-*"))
    with zipfile.ZipFile(output / "review.zip") as report:
        data = json.loads(report.read("summary.json"))
    assert data["status"] == "failed" and data["failed_stage"] and data["error"]
    assert (source / "archive.sqlite").read_bytes() == b"corrupt"
