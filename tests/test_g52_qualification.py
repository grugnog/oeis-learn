"""Full, digest-authenticated control windows. Run with the quickstart G52 inputs."""
import json
import os
from pathlib import Path

import pytest

from assessment import rewrite_study, study
from oeis_learn import _native
from oeis_learn.rewrite import review


@pytest.fixture(scope="module")
def controls():
    if not (os.getenv("EVIDENCE") and os.getenv("GUEST")):
        pytest.skip("requires G52 evidence and the historical guest")
    root = Path(os.environ["EVIDENCE"])
    revision = study.inventory(root)["publication"]["catalog_revision"]
    _, records = study.history(root)
    audits = {r["data"]["history_ref"]: r["data"]
              for r in study.records(root / "02-rewrites-001.zip")}
    return revision, records, audits, rewrite_study.guest_bytes(Path(os.environ["GUEST"]))


# Reconstruct the four published b-files locally. The formulas and whitespace
# supply candidate bytes only. Require an exact match to the archived SHA-256.
SOURCES = {
    "A000004": (1001, 9, lambda i: 0),
    "A028310": (10001, 9, lambda i: max(1, i)),
    "A040002": (20001, 4, lambda i: 4 if i else 2),
    "A321421": (1001, 0, lambda i: 10 * (4**i - 1) // 3 + 1),
}


@pytest.mark.parametrize("entry,prefix", [
    ("A000004", "9788c18c"), ("A000004", "fb860159"),
    ("A321421", "5d0ba101"), ("A028310", "9e7d5025"), ("A040002", "86ec3d31"),
])
def test_authenticated_selection(catalog, controls, entry, prefix):
    revision, records, audits, guest = controls
    key, = [k for k in records if k.startswith(prefix)]
    record, audit = records[key], audits[key]
    assert audit["entry"] == entry
    count, newlines, value = SOURCES[entry]
    root = catalog({entry: [(i, value(i)) for i in range(count)]},
                   revision=revision, trailing_newlines=newlines)
    path, = (root / "git-bfiles").iterdir()
    assert "sha256:" + study.digest(path) == audit["qualification"]["source_id"]
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt(entry))
    assert prompt["terms"] == audit["prompt"]
    inputs = json.loads(reader.comparison_inputs(entry, revision))
    assert all(inputs[k] == v for k, v in record["inputs"].items())
    original, proposal = record["original"], record["proposed"]
    left, right = map(rewrite_study.package, (original, proposal))
    # Historical proposal can remain a regression even after the guard prevents it.
    if entry == "A000004":
        compared = json.loads(_native.compare_frozen(left, right, guest, inputs["indices"]))
        assert compared["disposition"] == "rejected"
        assert compared["first_difference"] == record["comparison"]["first_difference"]
    result = review(reader, prompt, **original, guest=guest)
    if entry == "A000004":
        assert result["structure"] == original["structure"]
        assert result["assignment"] == original["assignment"]
    else:
        assert result["executable"] == proposal["executable"]
        compared = result["rewrite"]["comparison"]
        assert compared["disposition"] == "improvement"
        assert len(compared["recoveries"]) == record["comparison"]["improvements"]
        assert all(r["value"] == str(value(int(r["index"]))) for r in compared["recoveries"])
    q = result["qualification"]
    assert q["eligible"] and q["matched"] == min(count, 10001)
    assert q["checked_indices"] == inputs["indices"] and q["executed"] == q["matched"]
    assert q["stop_reason"] == audit["qualification"]["stop_reason"]
    assert q["source_id"] == audit["qualification"]["source_id"]
