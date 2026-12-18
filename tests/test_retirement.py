"""Model retention and explicit cleanup of disposable copies."""
import os
import shutil
from contextlib import closing

import pytest

from assessment.collector import preserve_models, verify_preserved
from oeis_learn.run import Run
from scripts.maintain_004 import inventory, remove_reviewed


def test_recover_missing_model_and_verify_offline(stopped_publication, tmp_path):
    case = stopped_publication
    backup = tmp_path / "models"
    (case.state / "model-00000001.pt").unlink()
    (case.state / "model-00000002.pt").write_bytes(b"bad")
    with closing(Run(case.catalog, case.state, "cpu")) as run:
        run.save()
    assert (case.state / "generation-00000001.pt").exists()
    copies = preserve_models(case.state, backup)
    assert [r["generation"] for r in copies] == [1, 2, 3]
    assert all(r["score"]["tokens"] for r in copies)
    assert copies == preserve_models(case.state, backup)
    case.state.rename(tmp_path / "hidden")
    verify_preserved(backup, copies)
    file = backup / copies[0]["file"]
    file.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="preserved"):
        verify_preserved(backup, copies)


def test_keep_both_runs_and_report_gap(stopped_publication, tmp_path):
    case = stopped_publication
    backup = tmp_path / "models"
    other = tmp_path / "other"
    with Run(case.catalog, other, "cpu", seed=171):
        pass
    a = preserve_models(case.state, backup)
    b = preserve_models(other, backup)
    assert a[0]["file"] != b[0]["file"]
    assert len(list(backup.glob("*.pt"))) == 3
    (case.state / "generation-00000001.pt").unlink()
    (case.state / "model-00000001.pt").unlink()
    with pytest.raises(ValueError, match="generation 1"):
        preserve_models(case.state, tmp_path / "other-exports")


def test_legacy_model_without_weight_digest_needs_a_verified_bundle(stopped_publication, tmp_path):
    import sqlite3

    state = stopped_publication.state
    with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
        db.execute("UPDATE generations SET summary=json_remove(summary, '$.compact_weights_sha256')")
    # The first compact file still exists. Only G2 has a full checkpoint to authenticate it.
    (state / "generation-00000001.pt").rename(tmp_path / "held.pt")
    gaps = []
    copies = preserve_models(state, tmp_path / "exports", gaps=gaps)
    assert [row["generation"] for row in copies] == [2]
    verify_preserved(tmp_path / "exports", copies)
    gap, = gaps
    assert "model-00000001.pt" in gap and "no published tensor digest" in gap
    assert "generation-00000001.pt" in gap and "No such file" in gap
    assert (state / "model-00000001.pt").is_file()


def test_review_items_and_protect_active_work(tmp_path):
    work = tmp_path / "oeis-004-rehearsal-example"
    work.mkdir()
    original = work / "run.log"
    original.write_bytes(b"x" * 4100)
    paths = [work]
    first, = inventory(paths, [])
    assert first["reclaimable"] > 0 and work.exists()
    original.write_bytes(b"x")
    with pytest.raises(ValueError, match="changed"):
        remove_reviewed(first, [])
    link = tmp_path / "link"
    os.link(original, link)
    assert inventory(paths, [])[0]["reclaimable"] == 0
    link.unlink()
    link.symlink_to(work)
    assert inventory([link], [])[0]["protected"]
    for dependency in (original, work, tmp_path):
        assert inventory(paths, [dependency])[0]["protected"]
    (work / "lineage.sqlite").touch()
    assert inventory(paths, [])[0]["protected"]
    (work / "lineage.sqlite").unlink()
    first, = inventory(paths, [])
    assert remove_reviewed(first, []) >= 0 and not work.exists()
    assert remove_reviewed(first, []) == 0


def test_never_remove_busy_or_unverified_database(stopped_publication, tmp_path):
    case = stopped_publication
    with closing(Run(case.catalog, case.state, "cpu")):
        result, = inventory([case.state], [])
        assert "busy" in result["protected"]
    old = tmp_path / "oeis-004-rehearsal-retired"
    shutil.copytree(case.state, old)
    assert inventory([old], [])[0]["protected"]


def test_cold_evidence_round_trip(stopped_publication, tmp_path):
    from oeis_learn import maintenance
    from oeis_learn.state import replay
    source = stopped_publication.state
    hist = tmp_path / "source.history"
    (hist / "tested.sqlite").write_bytes(b"discardable")
    dest = tmp_path / "cold"
    records = maintenance.pack_evidence({"source": source, "source.history": hist}, dest)
    assert len(records) == 2
    assert "source.history/tested.sqlite" not in records
    source.rename(tmp_path / "away")
    hist.rename(tmp_path / "earlier")
    recovered = tmp_path / "recovered"
    maintenance.restore_evidence(dest, recovered)
    assert (recovered / "source/archive.sqlite").read_bytes() == (tmp_path / "away/archive.sqlite").read_bytes()
    assert replay(stopped_publication.catalog, recovered / "source", "A000001")
    next(dest.glob("*.z")).write_bytes(b"damaged")
    with pytest.raises(ValueError, match="cold"):
        maintenance.restore_evidence(dest, tmp_path / "different")


def test_unrecognized_archive_is_untouched(stopped_publication):
    import sqlite3
    from oeis_learn.state import saved_status

    c = stopped_publication
    with closing(sqlite3.connect(c.state / "archive.sqlite")) as db:
        db.execute("PRAGMA user_version=999")
    (c.state / "writer.lock").unlink()

    def inventory_files():
        return {p.name: p.read_bytes() for p in c.state.iterdir() if p.is_file()}

    before = inventory_files()
    for visit in (lambda: saved_status(c.state), lambda: Run(c.catalog, c.state, "cpu")):
        with pytest.raises(ValueError, match="unsupported archive format 999.*Git revision"):
            visit()
        assert before == inventory_files()


def test_current_public_commands(stopped_publication, capsys):
    import json
    from oeis_learn.cli import main
    c = stopped_publication
    state = ["--state", str(c.state)]
    capsys.readouterr()
    assert main(["status", *state]) == 0
    assert json.loads(capsys.readouterr().out)["save_generation"] == 2
    for kind in ("sequences", "programs"):
        assert main(["list", kind, *state, "--format", "jsonl"]) == 0
        assert "A000001" in capsys.readouterr().out
    status = main(["replay", *state, "--catalog", str(c.catalog), "--entry", "A000001"])
    rows = json.loads(capsys.readouterr().out)
    assert any(row["outcome"] == "pass" for row in rows)
    assert status == int(any(row["outcome"] != "pass" for row in rows))
    for command in ("run", "build-catalog", "export-rewrite-failures", "replay-rewrite-failures"):
        with pytest.raises(SystemExit) as exit_code:
            main([command, "--help"])
        assert exit_code.value.code == 0
