import json
from copy import deepcopy
from zipfile import ZipFile

import pytest

from assessment.trial_review import MEMBERS, parse, read, write_archive
from assessment.trial_workstation import execute, schedule


def test_untrusted_schedule_and_payloads(tmp_path):
    plan = schedule("cpu")

    def arm(a, path):
        return dict(ns=100, work=8, signature="a" * 64, private="/private/catalog")

    rows = execute(tmp_path, plan, "b" * 64, arm)
    path = tmp_path / "review.zip"
    write_archive(tmp_path, plan, rows, True, "b" * 64)
    assert read(path)["complete"]
    with ZipFile(path) as z:
        assert set(z.namelist()) == set(MEMBERS)
        data = {k: z.read(k) for k in z.namelist()}
    assert b"/private" not in b"".join(data.values())
    for name in ("extra", "schedule", "unit", "counts", "hash", "duplicate", "mismatch"):
        parts = deepcopy(data)
        manifest = json.loads(parts["manifest.json"])
        if name == "extra":
            parts["../zip"] = b""
        if name == "schedule":
            del manifest["plan"]["contrasts"]["extra"]
        if name == "unit":
            manifest["plan"]["unit"] = "cycles"
        if name == "counts":
            manifest["members"]["windows.jsonl"]["rows"] += 1
        if name == "hash":
            parts["windows.jsonl"] += b"\n"
        if name == "mismatch":
            manifest["plan"]["gain"] = 0
        parts["manifest.json"] = json.dumps(manifest)
        with ZipFile(path, "w") as z:
            for k, v in parts.items():
                z.writestr(k, v)
            if name == "duplicate":
                with pytest.warns(UserWarning):
                    z.writestr("checks.jsonl", b"")
        with pytest.raises(ValueError):
            read(path)


@pytest.mark.parametrize("data", [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e500}'])
def test_refuse_ambiguous_records(data):
    with pytest.raises(ValueError):
        parse(data)
