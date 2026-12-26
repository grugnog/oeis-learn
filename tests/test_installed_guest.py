"""Standalone check against the distribution that owns the imported native binary."""

import json
from importlib.metadata import distribution
from pathlib import Path

from oeis_learn import _native


def test_installed_guest():
    binary = Path(_native.__file__).resolve()
    dist = distribution("oeis-learn")
    if __name__ == "__main__":
        assert dist.metadata["License-Expression"] == "GPL-3.0-or-later"
        assert "LICENSE" in dist.metadata.get_all("License-File", [])
        license_text = dist.read_text("licenses/LICENSE")
        assert license_text and "GNU GENERAL PUBLIC LICENSE" in license_text
        assert binary in {Path(dist.locate_file(f)).resolve() for f in dist.files}
        assert all(not ({"tests", "fixtures", "specs"} & set(f.parts)) for f in dist.files)
        import sys

        assert binary.is_relative_to(Path(sys.prefix).resolve())
        for name in ("Scheduler", "ParentPool", "CatalogIndex", "current_band"):
            assert hasattr(_native, name), f"missing runtime component {name}"
        notices = ("THIRD_PARTY_NOTICES.md", "licenses/Binaryen-Apache-2.0.txt",
                   "licenses/egg-MIT.txt", "licenses/wasm-opt-rs-Apache-2.0.txt",
                   "licenses/wasm-opt-rs-MIT.txt")
        for notice in notices:
            item, = [f for f in dist.files if str(f).endswith(".dist-info/licenses/" + notice)]
            assert Path(dist.locate_file(item)).read_bytes()
    assert _native.guest_bytes()[:4] == b"\x00asm"
    result = json.loads(
        _native.execute("(program (return (add $index (int 1))))", [str(2**100)])
    )
    assert result == [
        {"index": str(2**100), "outcome": "value", "value": str(2**100 + 1)}
    ]


def installed_start_and_resume():
    import hashlib
    import os
    import sqlite3
    import tempfile
    from unittest.mock import patch

    from oeis_learn.run import Run, provenance
    from oeis_learn.cli import main
    from oeis_learn.state import saved_status

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "snapshot.json").write_text('{"commit":"wheel-test"}')
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.executescript("""
                CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
                CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
            """)
            terms = [str(i) for i in range(32)]
            raw = "".join(f"{i} {i}\n" for i in terms).encode()
            oid = hashlib.sha256(raw).hexdigest()
            path = root / "git-bfiles" / oid
            path.parent.mkdir()
            path.write_bytes(raw)
            entry = "A000001"
            result = dict(aid=entry, status="PROCESSED", indices=terms, values=terms, available_terms=len(terms),
                          projections={"terms": {"sha256": "sha256:" + oid}}, reasons=["table"],
                          bfile={"storage": "git", "oid": oid}, raw_path=str(path.relative_to(root)))
            db.execute("INSERT INTO entries VALUES (?,?,?,?,NULL)", (entry, "blob", '{"offset":0}', "[]"))
            db.execute("INSERT INTO processed VALUES (?,?)", (entry, json.dumps(result)))
        with patch.dict(os.environ):
            os.environ.pop("OEIS_CODE_REVISION", None)
            os.environ.pop("OEIS_IMAGE_DIGEST", None)
            baked = _native.build_revision()
            if expected := os.environ.get("OEIS_EXPECT_REVISION"):
                assert baked == expected, (baked, expected)
            with Run(root, root / "state", "cpu") as run:
                assert provenance()["code_revision"] == baked
                run.submit(run.catalog_pages(1)[0][0], "(program (return (add $index (int 0))))")
                while not run.drain_step():
                    pass
                run.train_pending()
                run.report()
            state = ["--state", str(root / "state")]
            assert saved_status(root / "state")["solved_short"] == 1
            assert main(["list", "programs", *state, "--format", "jsonl"]) == 0
            assert main(["replay", *state, "--catalog", str(root), "--entry", entry]) == 0
            assert main(["score-model", *state, "--generation", "1"]) == 0
            os.environ.update(OEIS_CODE_REVISION="deploy-revision", OEIS_IMAGE_DIGEST="sha256:" + "1"*64)
            with Run(root, root / "state", "cpu") as run:
                assert run.metadata[-1] == provenance()
            os.environ.pop("OEIS_CODE_REVISION")
            os.environ.pop("OEIS_IMAGE_DIGEST")
            with patch.object(_native, "build_revision", return_value=None):
                with Run(root, root / "state", "cpu") as run:
                    assert provenance() == dict(code_revision=None, image_digest=None)
                    assert run.metadata[-1]["code_revision"] == "deploy-revision"


if __name__ == "__main__":
    test_installed_guest()
    installed_start_and_resume()
