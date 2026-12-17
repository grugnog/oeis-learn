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
