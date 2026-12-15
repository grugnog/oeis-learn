"""Standalone check against the distribution that owns the imported native binary."""

import json
from importlib.metadata import distribution
from pathlib import Path

from oeis_learn import _native


def test_installed_guest():
    binary = Path(_native.__file__).resolve()
    dist = distribution("oeis-learn")
    if __name__ == "__main__":
        assert binary in {Path(dist.locate_file(f)).resolve() for f in dist.files}
        import sys

        assert binary.is_relative_to(Path(sys.prefix).resolve())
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
    import os
    import sqlite3
    import tempfile
    from unittest.mock import patch

    from oeis_learn.run import Run, provenance

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "snapshot.json").write_text('{"commit":"wheel-test"}')
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.executescript("""
                CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
                CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
            """)
        with patch.dict(os.environ):
            os.environ.pop("OEIS_CODE_REVISION", None)
            os.environ.pop("OEIS_IMAGE_DIGEST", None)
            baked = _native.build_revision()
            if expected := os.environ.get("OEIS_EXPECT_REVISION"):
                assert baked == expected, (baked, expected)
            with Run(root, root / "state", "cpu") as run:
                assert provenance()["code_revision"] == baked
            os.environ.update(OEIS_CODE_REVISION="deploy-revision", OEIS_IMAGE_DIGEST="sha256:" + "1"*64)
            with Run(root, root / "state", "cpu") as run:
                assert run.metadata[-1] == provenance()
            os.environ.pop("OEIS_CODE_REVISION")
            os.environ.pop("OEIS_IMAGE_DIGEST")
            with patch.object(_native, "build_revision", return_value=None):
                with Run(root, root / "state", "cpu") as run:
                    assert provenance() == dict(code_revision=None, image_digest=None)
                    assert run.metadata[-1]["code_revision"] == "deploy-revision"


def installed_clean_state():
    import sqlite3
    import subprocess
    import sys
    import tempfile

    from oeis_learn.run import Run

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        catalog = root / "catalog"
        catalog.mkdir()
        (catalog / "snapshot.json").write_text('{"commit":"clean-wheel-test"}')
        with sqlite3.connect(catalog / "inventory.sqlite") as db:
            db.executescript("""
                CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
                CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
            """)
        with Run(catalog,root/"source","cpu",seed=7,forensic=True):
            pass
        command = [str(Path(sys.executable).with_name("oeis-learn")), "clean-state",
                   "--catalog",str(catalog), "--state",str(root/"source"),
                   "--destination",str(root/"clean"), "--history",str(root/"history")]
        done = json.loads(subprocess.check_output(command))
        assert done["pin"]["learner"] == "continue"
        print("Installed clean-state receipt", json.dumps({k:done[k] for k in
              ("invocation_seconds","recovery_seconds","active_bytes","history_bytes","peak_workspace_bytes")}))
        assert json.loads(subprocess.check_output([*command,"--verify-only"])) == done


if __name__ == "__main__":
    test_installed_guest()
    installed_start_and_resume()
    installed_clean_state()
