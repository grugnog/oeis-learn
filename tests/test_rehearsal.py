import hashlib
import io
import json
import subprocess
import sys
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
import torch

from assessment.storage_study import fixture
from oeis_learn.state import open_reader, validate_model_publication

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/rehearse_004.py"


@pytest.mark.parametrize("combined", [False, True])
def test_short_rehearsal_from_previous_checkpoint(tmp_path, monkeypatch, combined):
    catalog, source, output = (tmp_path / name for name in ("catalog", "source", "out"))
    monkeypatch.setenv("OEIS_TRAINING_SNAPSHOT", "0")
    fixture(catalog, source, 64)

    def source_files():
        return {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for root in (source, tmp_path / "source.history", catalog)
                for p in root.rglob("*") if p.is_file()}

    before = source_files()
    mode = ["--combined", "--seconds", "1"] if combined else ["--seconds", "6"]
    subprocess.run([sys.executable, SCRIPT, "--source", source, "--catalog", catalog,
                    "--output", output, "--device", "cpu", *mode], check=True, timeout=300)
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
    if combined:
        from assessment.worker_scale import fixed

        study = data["worker_study"]
        assert study["startup"]["settled"] and study["startup"]["windows"]
        assert study["order"] == ["fixed", "auto", "auto", "fixed", "fixed", "auto"]
        assert study["cap"] == 8 and len(study["pairs"]) == 3
        assert study["restored_drain"]["seconds"] >= 0 and study["restored_drain"]["pending"] == 0
        assert data["settings"]["auto_workers"] and data["training"]["samples"]
        prior = None
        for i, arm in enumerate(study["order"]):
            row = study["pairs"][i // 2][arm]
            assert (row["warmup"] is not None) == (prior != row["split"])
            prior = row["split"]
        for pair in study["pairs"]:
            assert pair["auto"]["split"] == study["startup"]["split"]
            assert pair["fixed"]["split"] == fixed(study["budget"])
            for row in pair.values():
                assert not row["pending"] and row["seconds"] >= 1 and row["drain_s"] >= 0
                assert row["samples"] and row["resources"]["peak_rss"] > 0
                assert {"gpu_busy_percent", "worker_causes", "timeout_receipts"} <= row.keys()
                assert len(row["replay"]["streams"]) == 3
        assert study["summary"]["checks"]["outcomes"]
        assert study["summary"]["checks"]["settled"]
        assert (output / "review.zip").stat().st_size < 30 * 1024**2


def test_rehearsal_packs_failure_without_mutating_source(tmp_path):
    catalog, source, output = (tmp_path / name for name in ("catalog", "source", "out"))
    source.mkdir()
    (source / "writer.lock").touch()
    (source / "archive.sqlite").write_bytes(b"corrupt")
    result = subprocess.run([sys.executable, SCRIPT, "--source", source, "--catalog", catalog,
                             "--output", output, "--device", "cpu", "--combined"], timeout=60)
    assert result.returncode and not list(output.glob("private-*"))
    with zipfile.ZipFile(output / "review.zip") as report:
        data = json.loads(report.read("summary.json"))
    assert data["status"] == "failed" and data["failed_stage"] and "DatabaseError" in data["error"]
    assert (source / "archive.sqlite").read_bytes() == b"corrupt"
