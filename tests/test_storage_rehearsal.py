"""The workstation rehearsal operates only on disposable, closed format-6 cuts."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import zipfile

import pytest

from fixtures import format6_cut
from fixtures.format6 import stopped
from fixtures.storage_oracle import inventory
from oeis_learn import migration
from scripts import evidence_pilot, storage_workstation


def test_progress_is_readable_on_the_host_without_a_python_environment(tmp_path):
    detail = dict(phase="preparing_evidence", events=256, total_events=1024, phase_eta_s=90, raw="verbose")
    lines = "spread sqlite | preview\n" + json.dumps(detail) + "\nValueError: failed comparison\n"
    command = [sys.executable, "-BS", str(Path(storage_workstation.__file__)), str(tmp_path), "--display"]
    shown = subprocess.check_output(command, input=lines, text=True)
    assert "spread sqlite | preview | preparing_evidence 256/1,024" in shown
    assert "~90s left in phase" in shown and "verbose" not in shown
    assert "failed comparison" in shown and not list(tmp_path.iterdir())


def test_scattered_reads_are_exact_and_private(stopped_publication, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from scripts.storage_rehearsal import sample_reads

    old = stopped_publication
    samples = []
    for layout in ("sqlite", "parquet"):
        args = old.state, old.catalog, tmp_path/layout
        stage = tmp_path/(layout+"-stage")
        preview = migration.migrate(*args, stage=stage, layout=layout, rows=1, shard_groups=1)
        migration.migrate(*args, preview["digest"], stage=stage)
        with closing(migration.CurrentArchive(old.catalog, args[-1])) as session:
            stats, proof = sample_reads(session, 123, requests=4)
            samples.append(proof)
            assert proof["requests"] == 4 and 0 < proof["choices"] < 64
            assert stats.keys() == {"point", "donor_page", "refit"}
            for readings in stats.values():
                assert readings.keys() == {"fresh", "repeat", "scattered"}
                for row in readings.values():
                    assert len(row["wall_ns"]) == len(row["cpu_ns"]) == 4
                    assert row["p95_ns"] == max(row["wall_ns"]) >= row["median_ns"] > 0
            assert "A000" not in json.dumps([stats, proof])
            if layout == "parquet":
                monkeypatch.setattr(session, "donor_parent", lambda *_: {"wrong": "answer"})
                with pytest.raises(ValueError, match="scattered"):
                    sample_reads(session, 123, requests=2)
    assert samples[0] == samples[1]


def test_interruption_pressure_and_two_independent_saves(stopped_publication, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from scripts.storage_rehearsal import recover

    old = stopped_publication
    before = inventory(old.state)
    pins = evidence_pilot.streamed_control(old.state.parent, 5)
    observed, floors = [], []
    migrate = migration.migrate

    def trace(*args, **kwargs):
        floors.append(kwargs.get("reserve_bytes", 0))
        return migrate(*args, **kwargs)

    monkeypatch.setattr(migration, "migrate", trace)
    result = recover(old.state.parent, pins, dict(workers=1, rows=1, shard_groups=2),
                     commits=3, record=lambda row: observed.append(dict(row)), progress=False)
    assert len(floors) == 4 and floors[1] > max(floors[0], floors[2], floors[3])
    assert result["completed"] and result["pressure"] == "stopped safely"
    assert result["committed"] == 2 and result["resumed"] == 3
    assert result["copies"] == [2, 1] and result["rollback"]
    assert observed[0]["completed"] is False and observed[-1] == result
    assert inventory(old.state) == before
    assert not list(old.state.parent.glob("rehearse-*"))
    with pytest.raises(ValueError, match="control"):
        recover(old.state.parent, dict(pins, ordered="changed"), dict(workers=1, rows=1, shard_groups=2),
                commits=3, record=lambda _: None, progress=False)
    assert inventory(old.state) == before


def test_workstation_rehearses_largest_cut_and_packages_only_evidence(catalog, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from scripts import storage_rehearsal

    old = stopped(catalog, tmp_path, shared=130)
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db:
        db.execute("CREATE INDEX clean_event_result ON clean_events(result)")
    monkeypatch.setattr(format6_cut, "_PRIOR_SIZES", (4, 8))
    sample = storage_rehearsal.sample_reads
    monkeypatch.setattr(storage_rehearsal, "sample_reads", lambda s, seed: sample(s, seed, requests=2))
    before = inventory(old.state)
    folder = tmp_path/"review"
    folder.mkdir()
    result = storage_workstation.compare(folder/"comparison", old.state, old.catalog, size=16, rehearsal=True)
    assert inventory(old.state) == before
    assert result["matched"] and result["recovery"]["completed"] and result["recovery"]["rollback"]
    assert result["recovery"]["case"] == "reuse"
    assert result["recovery"]["committed"] == result["samples"]["reuse"]["events"]
    assert result["growth"]["additional_events"] > 0
    for layout, row in result["cases"]["reuse"]["arms"].items():
        assert row["work"]["scattered"]["requests"] == 2 and row["reads"]["point"]
        assert result["forecast"][layout]["target_events"] == 130
        scenario = result["capacity"][layout]["census"]
        assert scenario["status"] == "unknown" and scenario["results"] == 64
        assert scenario["through_save_bytes"] >= scenario["bytes"]["after_save"]
        assert result["capacity"][layout]["low_sharing"]["results"] == 130
    assert result["capacity"]["reserve_bytes"] > 0
    assert [p.name for p in (folder/"comparison").iterdir()] == ["storage.json"]
    storage_workstation.pack(folder, 0)
    with zipfile.ZipFile(folder/"review.zip") as archive:
        assert set(archive.namelist()) == {"status.json", "comparison/storage.json"}
        raw = archive.read("comparison/storage.json")
        assert json.loads(raw)["matched"]
        assert all(key not in raw for key in (b"A000001", b"private-period", b"(program", str(tmp_path).encode()))


def test_missing_template_count_never_becomes_zero(tmp_path):
    from scripts import storage_rehearsal

    report = storage_rehearsal.capacity(tmp_path, dict(events=5, results=3, templates=None,
                                                       rollback=1, learner=1, prompts=1))
    assert report["status"] == "unknown" and "templates" in report["missing"]
    assert "parquet" not in report


def test_recovery_failure_keeps_the_uninterrupted_comparison(stopped_publication, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from scripts import storage_rehearsal

    def interrupt(*args, record, **kwargs):
        record(dict(committed=1, completed=False))
        raise RuntimeError("private failure details")

    monkeypatch.setattr(format6_cut, "_PRIOR_SIZES", (1, 2))
    monkeypatch.setattr(storage_rehearsal, "recover", interrupt)
    sample = storage_rehearsal.sample_reads
    monkeypatch.setattr(storage_rehearsal, "sample_reads", lambda s, seed: sample(s, seed, requests=1))
    old = stopped_publication
    with pytest.raises(RuntimeError, match="private failure"):
        storage_workstation.compare(tmp_path/"comparison", old.state, old.catalog, rehearsal=True)
    storage_workstation.pack(tmp_path, 1)
    with zipfile.ZipFile(tmp_path/"review.zip") as review:
        assert b"private failure" not in review.read("comparison/error.json")
        assert json.loads(review.read("status.json"))["storage_exit"] == 1
        result = json.loads(review.read("comparison/storage.json"))
    assert not result["matched"] and result["cases"]["spread"]["matched"]
    assert result["recovery"] == dict(case="spread", committed=1, completed=False)
    assert result["growth"] is None


def test_installed_image_breakdown_keeps_payload_and_free_pages(tmp_path):
    path = tmp_path / "work.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA auto_vacuum = NONE;
            CREATE TABLE evidence_objects(kind TEXT, payload BLOB);
            CREATE INDEX by_kind ON evidence_objects(kind);
            INSERT INTO evidence_objects VALUES ('x', x'01'), ('x', x'0203'), ('y', x'04');
            CREATE TABLE scratch(b BLOB);
            INSERT INTO scratch VALUES (zeroblob(65536));
            DROP TABLE scratch;
        """)
        size = db.execute("PRAGMA page_size").fetchone()[0]
        free = db.execute("PRAGMA freelist_count").fetchone()[0]
    before = path.read_bytes()
    pages, indexes, objects, reusable = evidence_pilot._image_pages(path)
    assert objects == {"x": [2, 3], "y": [1, 1]}
    assert reusable == free * size > 0
    if pages is not None:
        assert pages["evidence_objects"] == 2 * size and indexes == {"by_kind": size}
        assert sum(pages.values()) + reusable == len(before)
    assert path.read_bytes() == before
