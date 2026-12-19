import hashlib
import json
import sqlite3
import subprocess

import pytest

from oeis_learn import _native


def donor_row(root, aid, offset, *, bfile=None, keywords="sign", meta=None, terms="1,1,-1,1",
              reason="malformed explicit offset"):
    repo = root / "oeisdata.git"
    if not repo.exists():
        subprocess.run(["git", "init", "--bare", "--quiet", repo], check=True)
    # A059095 at the G95 catalog revision has %O 1 and starts 1,1,-1,1.
    raw = f"%S {aid} {terms}\n%O {aid} {offset}\n%K {aid} {keywords}\n"
    oid = subprocess.check_output(["git", "--git-dir", repo, "hash-object", "-w", "--stdin"],
                                  input=raw, text=True).strip()
    result = dict(aid=aid, entry_oid=oid, status="PROCESSED", reasons=[reason, "incomplete100"],
                  indices=[], values=[], available_terms=0, bfile=None, raw_path=None)
    if bfile:
        (root / aid).write_bytes(bfile)
        result.update(bfile=dict(oid=hashlib.sha256(bfile).hexdigest(), storage="git"),
                      raw_path=aid, available_terms=len(bfile.splitlines()))
    else:
        result["reasons"].append("no_bfile_main_terms_only")
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("INSERT OR REPLACE INTO entries VALUES (?,?,?,?,?)",
                   (aid, oid, json.dumps(meta or {}), "[]", reason))
        db.execute("INSERT OR REPLACE INTO processed VALUES (?,?,?)", (aid, "", json.dumps(result)))


def test_single_offset_restores_pinned_visible_and_reserved_terms(catalog):
    root = catalog({})
    donor_row(root, "A059095", "1")
    donor_row(root, "A000002", "-3", bfile=b"-3 1\n-1 -1\n0 1\n5 8\n")
    reader = _native.CatalogReader(str(root))
    expected = {"A059095": (["1", "2", "3", "4"], ["1", "1"]), "A000002": (["-3", "-1", "0", "5"], ["1", "-1"])}
    for row in json.loads(reader.page("", 10)):
        indices, values = expected[row["entry"]]
        terms = list(map(list, zip(indices[:2], values)))
        assert row["prompt"]["terms"] == terms
        assert json.loads(reader.prompt(row["entry"])) == row["prompt"]
    assert len(json.loads(reader.page("", 10))) == len(expected)


@pytest.mark.parametrize("offset,keywords,meta,bfile,error", [
    ("", "sign", {}, None, "malformed decimal"),
    ("1,x", "sign", {}, None, "malformed explicit offset"),
    ("1,", "sign", {}, None, "malformed explicit offset"),
    ("1,2,3", "sign", {}, None, "malformed explicit offset"),
    ("1", "sign,", {}, None, "malformed keywords"),
    ("1", "sign", {"offset": 2}, None, "catalog offset conflict"),
    ("1", "sign", {}, b"1 7\n2 1\n", "catalog source conflict"),
])
def test_single_offset_preserves_exclusions(catalog, offset, keywords, meta, bfile, error):
    root = catalog({})
    donor_row(root, "A000001", offset, keywords=keywords, meta=meta, bfile=bfile)
    reader = _native.CatalogReader(str(root))
    with pytest.raises(ValueError, match=error):
        reader.prompt("A000001")


def test_single_offset_digest_failure_is_retryable(catalog):
    root = catalog({})
    raw = b"1 1\n2 1\n3 -1\n4 1\n"
    donor_row(root, "A059095", "1", bfile=raw)
    reader = _native.CatalogReader(str(root))
    (root / "A059095").write_bytes(raw + b"# changed\n")
    assert "digest mismatch" in json.loads(reader.page("", 1))[0]["error"]
    (root / "A059095").write_bytes(raw)
    assert json.loads(reader.page("", 1))[0]["prompt"]["terms"] == [["1", "1"], ["2", "1"]]


def test_single_offset_recovers_index_members_without_changing_existing_prompts(catalog, tmp_path):
    root = catalog({"A000001": [(0, 4), (1, 5), (2, 6), (3, 7)]})
    for arm, field in [("A", "1,x"), ("B", "1")]:
        donor_row(root, "A059095", field)
        builder = _native.VisibleIndexBuilder(str(root), str(tmp_path / (arm + ".sqlite")))
        while not builder.step():
            pass
        del builder
    def members(arm):
        with sqlite3.connect(tmp_path / (arm + ".sqlite")) as db:
            return dict(db.execute("SELECT entry,digest FROM members"))
    before, after = members("A"), members("B")
    assert after.keys() - before.keys() == {"A059095"}
    assert after["A000001"] == before["A000001"]


def test_warm_recovered_window_requires_original_git_blob(catalog):
    root = catalog({})
    values = [1, 1, -1, 1] + [1] * 36
    donor_row(root, "A000002", "0", bfile="".join(
        f"{i} {value}\n" for i, value in enumerate(values)).encode())
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000002"))
    exe = _native.frozen_package("(program (return (int 1)))", [])
    def qualify(r):
        return json.loads(r.qualify("A000002", r.revision, exe, _native.guest_bytes(),
                                    prompt=prompt["terms"]))
    key = reader.reuse_identity("A000002", reader.revision)
    assert key and key == _native.CatalogReader(str(root)).reuse_identity("A000002", reader.revision)
    bfile = root / "A000002"
    raw = bfile.read_bytes()
    bfile.write_bytes(raw + b"# changed")
    assert reader.reuse_identity("A000002", reader.revision) is None
    bfile.write_bytes(raw)
    assert qualify(reader)["stop_reason"] == "mismatch"
    git = root / "oeisdata.git"
    git.rename(root / "offline")
    try:
        assert reader.reuse_identity("A000002", reader.revision) is None
        assert qualify(reader)["stop_reason"] == qualify(_native.CatalogReader(str(root)))["stop_reason"] == "source_unavailable"
    finally:
        (root / "offline").rename(git)
    assert qualify(reader)["stop_reason"] == "mismatch"

@pytest.mark.parametrize("wide", [False, True])
def test_recovered_originals_reuse_both_passes_and_mismatches(catalog, tmp_path, wide):
    from contextlib import closing
    from oeis_learn.rewrite import review
    from oeis_learn.tested import TestedStore

    root = catalog({})
    aid = "A000001"
    value = str(2**180) if wide else "3"
    raw = "".join(f"{i} {value}\n" for i in range(24)).encode()
    donor_row(root, aid, "0,1" if wide else "0", bfile=raw, terms=",".join([value] * 4),
              meta={"offset": 0}, reason="non-integer or oversized main-entry term" if wide else "malformed explicit offset")
    source = "(program (return (param.get p0)))"
    for attempt in range(2):
        reader = _native.CatalogReader(str(root))
        prompt = json.loads(reader.prompt(aid))
        with closing(TestedStore(tmp_path / "tested.sqlite")) as cache:
            for binding, stop in (([value], "source_end"), (["5"], "mismatch")):
                exe = json.loads(_native.frozen_package(source, binding))
                result = review(reader, prompt, source, binding, exe, _native.guest_bytes(), cache=cache)
                assert result["qualification"]["stop_reason"] == stop
            if attempt:
                assert cache.stats["qualification.avoided_calls"] == 25
                assert not cache.stats["qualification.misses"]


def test_profile_catalog(catalog, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    r = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(10)]})))
    assert r.prompt("A000001") == r.prompt("A000001")
    data = json.loads(r.profile_stats())
    assert data["source_reads"] == data["prompt_hits"] == 1
    assert data["source_ns"] > 0
