"""The optional upload is a narrow projection of two verified sources."""

import json
from runpy import run_path
from zipfile import ZipFile

import pytest

from assessment.solver.cases import _case
from scripts import profile_capture

export = run_path("scripts/export-007-solver.py")
SQUARE = "(program (return (mul (param.get p0) (param.get p0))))"


def test_minimal_export_and_distinct_extension(tmp_path):
    terms = [["-1", "4"], ["1", "4"]]
    prompt = dict(entry="A000123", revision="test", terms=terms)
    x = dict(**_case("archive", 1, "A000123", "test", SQUARE, terms, [0, 1]), known=True)
    y = dict(x, id="b" * 64)
    request = dict(
        **prompt,
        structure=SQUARE,
        subset=[1],
        skipped=False,
        assignment=["secret"],
        id=0,
        parent=None,
        attempts={"solver": 1},
        outcomes={"solver": "fitted"},
        hidden="secret",
    )
    data = dict(
        revision="test",
        opening="sealed",
        fitting=dict(requests=[request, request], assignment_ids=[0]),
    )
    path = tmp_path / "out.zip"
    export["pack"](path, data, [x], [x, y])
    with ZipFile(path) as z:
        raw = z.read("visible.json")
    assert b"secret" not in raw and b"A000123" not in raw and b"assignment" not in raw
    payload = json.loads(raw)
    assert [len(payload[k]) for k in ("archive", "extra", "requests")] == [1, 1, 2]
    assert payload["requests"][0]["subset"] == [1]
    assert payload["requests"][0]["id"] != payload["requests"][1]["id"]
    assert payload["requests"][0]["assigned"] is True


def test_export_verifies_selected_capture_and_opening(tmp_path):
    base = tmp_path / "attempts/capture"
    path = base / "0002"
    (path / "result").mkdir(parents=True)
    cases = path / "result/cases.json"
    cases.write_text(json.dumps(dict(opening="abc", revision="xyz")))
    meta = profile_capture.inventory(path)
    receipt = dict(
        kind="capture",
        status="completed",
        number=2,
        artifacts=meta,
        result=dict(signature=meta["result/cases.json"]["sha256"]),
    )
    (path / "receipt.json").write_text(json.dumps(receipt))
    (base / "selected.json").write_text(
        json.dumps(dict(number=2, sha256=profile_capture.digest(receipt)))
    )
    load = export["load_capture"]
    assert load(tmp_path, "abc", "xyz")["revision"] == "xyz"
    with pytest.raises(ValueError, match="publication"):
        load(tmp_path, "wrong", "xyz")
    cases.write_bytes(cases.read_bytes() + b" ")
    with pytest.raises(ValueError, match="capture"):
        load(tmp_path, "abc", "xyz")
