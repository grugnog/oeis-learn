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


@pytest.mark.parametrize("current", [False, True], ids=["baseline-12", "current"])
@pytest.mark.parametrize("entry,prefix", [
    ("A000004", "9788c18c"), ("A000004", "fb860159"),
    ("A321421", "5d0ba101"), ("A028310", "9e7d5025"), ("A040002", "86ec3d31"),
])
def test_authenticated_selection(catalog, controls, entry, prefix, current):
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
    if entry == "A000004" and not current:
        compared = json.loads(_native.compare_frozen(left, right, guest, inputs["indices"]))
        assert compared["disposition"] == "rejected"
        assert compared["first_difference"] == record["comparison"]["first_difference"]
    rules = None if current else _native.DEFAULT_REWRITE_RULES
    result = review(reader, prompt, **original, guest=guest, rules=rules)
    assert result["executable"]["rules"] == original["executable"]["rules"]
    if current:
        # The extra rules can remove a dead loop entirely. Check the actual
        # selected package and its evidence over every authenticated position.
        normalized = json.loads(_native.normalize(original["structure"], _native.REWRITE_RULES, original["assignment"]))
        assert (result["structure"], result["assignment"]) == (normalized["structure"], normalized["assignment"])
        assert json.loads(rewrite_study.package(result)) == result["executable"]
    elif entry == "A000004":
        assert all(result[k] == original[k] for k in ("structure", "assignment", "executable"))
    else:
        assert result["executable"] == proposal["executable"]
    if current or entry != "A000004":
        compared = result["rewrite"]["comparison"]
        assert compared["disposition"] == ("agreement" if entry == "A000004" else "improvement")
        assert compared["executed"] == len(inputs["indices"]) and compared["first_difference"] is None
        assert compared["numeric"] + compared["improvements"] == compared["executed"]
        assert len(compared["recoveries"]) == record["comparison"]["improvements"]
        assert all(r["value"] == str(value(int(r["index"]))) for r in compared["recoveries"])
    q = result["qualification"]
    assert q["eligible"] and q["matched"] == min(count, 10001)
    assert q["checked_indices"] == inputs["indices"] and q["executed"] == q["matched"]
    assert q["stop_reason"] == audit["qualification"]["stop_reason"]
    assert q["source_id"] == audit["qualification"]["source_id"]


def test_remounted_g3_pair_over_exact_indices(controls, tmp_path):
    import hashlib
    from contextlib import closing
    from oeis_learn import compact
    from oeis_learn.rebuild_inventory import resolve_history

    _, records, audits, guest = controls
    key = "d4854db31ce8677f902ffb7c07b1a3050bf754553ba5728ef2787dfa6c95b833"
    assert (audits[key]["entry"], audits[key]["generation"]) == ("A000982", 3)
    early, late, mounted = [tmp_path / name for name in ("early", "late", "mounted")]
    with closing(compact.Lineage(early)) as history:
        ref = history.store(records[key])
        history.flush()
    assert ref["history_ref"] == key
    early.rename(mounted)
    with closing(compact.Lineage(late)) as history:
        history.store(dict(records[key], version="later"))
        history.flush()
    record = resolve_history(ref, [late, mounted])
    indices = [str(n) for n in range(3001)]
    ordered = json.dumps(["ordered-inputs/v1", "unknown", 3001, indices], separators=(",", ":"))
    assert hashlib.sha256(ordered.encode()).hexdigest() == record["inputs"]["identity"]
    result = json.loads(_native.compare_frozen(rewrite_study.package(record["original"]),
                        rewrite_study.package(record["proposed"]), guest, indices))
    assert result["disposition"] == "agreement" and result["numeric"] == 3001
