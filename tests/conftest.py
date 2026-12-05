import hashlib
import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")


def legacy_archive(db, version=1):
    db.execute("DROP TABLE solution_tags")
    db.execute("DROP TABLE discovery_members")
    db.execute("ALTER TABLE generations DROP COLUMN membership")
    if version == 1:
        db.execute("DROP TABLE evidence_seals")
    db.execute(f"PRAGMA user_version={version}")


def projection_digest(pairs):
    data = "".join(f"{i} {v}\n" for i, v in pairs).encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


@pytest.fixture
def discovery_yield():
    return json.loads((Path(__file__).parent / "fixtures/discovery-yield.json").read_text())


@pytest.fixture
def catalog(tmp_path):
    def build(rows, name="catalog", revision="pinned-fixture"):
        root = tmp_path / name
        root.mkdir()
        (root / "snapshot.json").write_text(json.dumps({"commit": revision}))
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.executescript(
                "CREATE TABLE entries(aid TEXT PRIMARY KEY, entry_oid, metadata, main_terms, error); CREATE TABLE processed(aid TEXT PRIMARY KEY, signature, result);"
            )
            for aid, pairs in rows.items():
                indices, values = zip(*pairs) if pairs else ((), ())
                result = dict(
                    aid=aid,
                    status="PROCESSED",
                    indices=list(map(str, indices)),
                    values=list(map(str, values)),
                    available_terms=len(pairs),
                    projections={"terms": {"sha256": projection_digest(pairs)}},
                    bfile={"storage": "git"},
                    reasons=["table"],
                    raw_path="uncopied-original",
                )
                db.execute(
                    "INSERT INTO entries VALUES (?,?,?,?,NULL)",
                    (
                        aid,
                        "blob",
                        json.dumps({"offset": indices[0] if indices else 0}),
                        "[]",
                    ),
                )
                db.execute(
                    "INSERT INTO processed VALUES (?,?,?)",
                    (aid, "", json.dumps(result)),
                )
        return root

    return build


def command(*args, ok=True):
    proc = subprocess.run(
        ["oeis-learn", *map(str, args)], text=True, capture_output=True
    )
    if ok:
        assert proc.returncode == 0, proc.stderr
    return proc
