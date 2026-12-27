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


def test_stopped_sample_keeps_pinned_recovery_blobs_after_source_disconnect(catalog, tmp_path):
    from contextlib import closing
    from fixtures.format6_cut import _catalog
    from fixtures.storage_oracle import inventory
    from oeis_learn import archive_reader, matching

    original = catalog({})
    donor_row(original, "A059095", "1")
    donor_row(original, "A000002", "0,1", meta={"offset": 0}, terms="1,2,3,"+str(2**180),
              reason="non-integer or oversized main-entry term")
    expected = matching.project_catalog(original, tmp_path/"control")
    assert expected["coverage"]["available"] == 2
    donor_row(original, "A000003", "1")
    sample = tmp_path/"sample"
    with closing(archive_reader.immutable_image(original/"inventory.sqlite")) as db:
        objects = dict(db.execute("SELECT aid, entry_oid FROM entries"))
        # A loose-object copy cannot work on a packed catalog.
        git = ["git", "--git-dir", original/"oeisdata.git"]
        for aid, oid in objects.items():
            subprocess.run([*git, "update-ref", "refs/tags/"+aid, oid], check=True)
        subprocess.run([*git, "repack", "-adq"], check=True)
        before = inventory(original)
        _, count = _catalog(original, db, sample, {"A059095", "A000002"})
        assert count == 2 and before == inventory(original)
    original.rename(tmp_path/"offline")
    actual = matching.project_catalog(sample, tmp_path/"projection")
    assert actual["visible"] == expected["visible"] and actual["coverage"] == expected["coverage"]
    assert subprocess.run(["git", "--git-dir", sample/"oeisdata.git", "cat-file", "-e",
                           objects["A000003"]]).returncode != 0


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
    from fixtures.admission import indexed

    root = catalog({"A000001": [(0, 4), (1, 5), (2, 6), (3, 7)]})
    donor_row(root, "A059095", "1,x")
    before, _ = indexed(root, tmp_path / "before")
    donor_row(root, "A059095", "1")
    after, _ = indexed(root, tmp_path / "after")
    assert before.prompt("A059095") is None
    assert after.prompt("A059095") == [("1", "1"), ("2", "1")]
    assert after.prompt("A000001") == before.prompt("A000001") == [("0", "4"), ("1", "5")]


def test_warm_original_requires_git_blob(catalog, tmp_path):
    from fixtures.admission import indexed, fitted, proposal

    root = catalog({})
    entry = "A000002"
    values = [1] * 39 + [-1]
    donor_row(root, entry, "0", terms="1,1,1,1", bfile="".join(
        f"{i} {value}\n" for i, value in enumerate(values)).encode())
    reader = _native.CatalogReader(str(root))
    index, snapshot = indexed(root, tmp_path / "visible")
    group = fitted(index, snapshot, proposal(structure="(program (return (int 1)))", entry=entry))
    assert group.advance(20)["complete"]

    def check():
        cursor = group.work.check(str(root), reader.revision, [entry])
        return json.loads(cursor.advance(40))["checks"][entry]

    key = reader.reuse_identity(entry, reader.revision)
    assert key and key == _native.CatalogReader(str(root)).reuse_identity(entry, reader.revision)
    stamps = {entry: key, "invalid": key, "missing": None}
    assert reader.stale_entries(stamps) == {"invalid", "missing"}
    bfile = root / entry
    raw = bfile.read_bytes()
    bfile.write_bytes(raw + b"# changed")
    assert reader.stale_entries(stamps) == set(stamps)
    assert reader.reuse_identity(entry, reader.revision) is None
    bfile.write_bytes(raw)
    assert check()["stop_reason"] == "mismatch"
    git = root / "oeisdata.git"
    git.rename(root / "offline")
    try:
        assert reader.reuse_identity(entry, reader.revision) is None
        assert check()["stop_reason"] == "source_unavailable"
    finally:
        (root / "offline").rename(git)
    assert check()["stop_reason"] == "mismatch"


@pytest.mark.parametrize("wide", [False, True])
def test_recovered_originals_reuse_both_passes_and_mismatches(catalog, tmp_path, wide):
    from contextlib import closing
    from fixtures.admission import indexed, fitted, proposal
    from oeis_learn.qualification import OriginalVerifier
    from oeis_learn.tested import TestedStore

    root = catalog({})
    entry = "A000001"
    value = str(2**180) if wide else "3"
    source = "(program (return (param.get p0)))"
    for n, expected in enumerate((value, "5")):
        raw = "".join(f"{i} {value if i < 23 else expected}\n" for i in range(24)).encode()
        donor_row(root, entry, "0,1" if wide else "0", bfile=raw, terms=",".join([value] * 4),
                  meta={"offset": 0}, reason="non-integer or oversized main-entry term" if wide else "malformed explicit offset")
        index, snapshot = indexed(root, tmp_path / f"projection-{n}")
        for attempt in range(2):
            with closing(TestedStore(tmp_path / "tested.sqlite", entries=0)) as cache:
                group = fitted(index, snapshot, proposal(1 + attempt, source, [value]))
                assert group.advance(20)["survivors"] == [entry]
                reply = OriginalVerifier(root, snapshot, cache).start(group).advance(24)
                assert reply["checks"][entry]["stop_reason"] == ("source_end" if n == 0 else "mismatch")
                assert reply["reused"] == ([entry] if attempt else [])


def test_profile_catalog(catalog, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    r = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(10)]})))
    assert r.prompt("A000001") == r.prompt("A000001")
    data = json.loads(r.profile_stats())
    assert data["source_reads"] == data["prompt_hits"] == 1
    assert data["source_ns"] > 0
