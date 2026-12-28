"""Admission, interruption, order and proof boundaries for the workstation screen."""
import json
import zipfile

import pytest

from scripts import storage_checkers as study


def test_positions_are_paired_and_exclude_startup_and_flush():
    assert study.ORDER == (1, 2, 4, 8, 8, 4, 2, 1)
    commits = [dict(events=n, seconds=t) for n, t in [(10, 11), (10, 1), (10, 1), (4, 4)]]
    assert study.rates(commits) == dict(interior=10, early=10, late=10, events=20)
    assert study.rates(commits[:2])["interior"] is None
    with pytest.raises(ValueError):
        study.rates([dict(events=0, seconds=1)])
    arms = [dict(workers=n, work="a", rates=dict(interior=100*n), preview_s=5/n) for n in study.ORDER]
    assert study.compare(arms)["fastest_interior"] == 8
    arms[-1]["work"] = "wrong"
    with pytest.raises(ValueError, match="unmatched"):
        study.compare(arms)


def test_checkers_resume_is_bound_to_cut_and_workspace(tmp_path):
    path = tmp_path/"review.zip"
    pins = dict(build="a", source="b")
    result = study.start(tmp_path, pins, False)
    result["arms"] = [{"workers": 1}]
    study.save(tmp_path, result)
    assert study.start(tmp_path, pins, True) == result
    with pytest.raises(ValueError, match="changed"):
        study.start(tmp_path, dict(pins, build="different"), True)
    with zipfile.ZipFile(path) as z:
        assert json.loads(z.read("checks.json"))["status"] == "running"
    path.write_bytes(b"unrelated")
    with pytest.raises(ValueError, match="review"):
        study.save(tmp_path, result)
    assert path.read_bytes() == b"unrelated"


@pytest.mark.parametrize("workers", [1, 2])
def test_actual_checker_preview(stopped_publication, tmp_path, workers):
    pytest.importorskip("pyarrow")
    old = stopped_publication
    count = 5
    control = study.pilot.streamed_control(old.state.parent, count)
    row = study.preview(old.state.parent, count, workers, control)
    assert row["workers"] == workers and row["work"] == study.fingerprint(control)
    assert sum(c["events"] for c in row["commits"]) == count
    assert row["preview_s"] > 0
    assert not (old.state.parent/"new").exists()
