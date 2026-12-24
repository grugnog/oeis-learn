import hashlib
import json
import random
import sqlite3
import zipfile
from contextlib import closing

import pytest

from sources import REVISION, write


def test_collect_full_sources_and_report_omissions(tmp_path):
    root = tmp_path / "catalog"
    root.mkdir()
    (root / "snapshot.json").write_text(json.dumps({"commit": REVISION}))
    content = random.Random(3).randbytes(29 * 1024**2)
    digest = hashlib.sha256(content).hexdigest()
    (root / "raw").write_bytes(content)
    records = {"A000001": dict(raw_path="raw", bfile=dict(oid=digest)), "A000002": {},
               "A000003": dict(raw_path="raw", bfile=dict(oid="0" * 64)),
               "A000004": dict(raw_path="../outside", bfile=dict(oid=digest))}
    with closing(sqlite3.connect(root / "inventory.sqlite")) as db, db:
        db.execute("CREATE TABLE processed(aid TEXT PRIMARY KEY, result TEXT)")
        db.executemany("INSERT INTO processed VALUES (?,?)", [(e, json.dumps(v)) for e, v in records.items()])
    out = tmp_path / "out"
    write(root, out, list(records))
    parts = sorted(out.glob("*.zip"))
    assert len(parts) == 2
    recovered = bytearray()
    for path in parts:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name == "sources.json":
                    assert json.loads(z.read(name))["entries"] == dict(
                        A000001=digest, A000002="main only", A000003="digest conflict", A000004="missing")
                else:
                    assert name.startswith("A000001/")
                    recovered.extend(z.read(name))
    assert recovered == content
    with pytest.raises(FileExistsError):
        write(root, out, list(records))
    from verification import originals
    assert list(originals(parts, records)) == [("A000001", content)]
    with pytest.raises(ValueError, match="digest"):
        list(originals(parts[:1], records))
    with pytest.raises(ValueError, match="membership"):
        list(originals(parts, []))
