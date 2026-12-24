"""Small signed catalog for local validation and test fixtures."""

import hashlib
import json
import sqlite3


def projection_digest(pairs):
    data = "".join(f"{i} {v}\n" for i, v in pairs).encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def fixture_catalog(tmp_path):
    def build(rows, name="catalog", revision="pinned-fixture", *, source="bfile", trailing_newlines=0):
        if source not in {"bfile", "missing", "main"}:
            raise ValueError(f"unknown fixture source: {source}")
        root = tmp_path / name
        root.mkdir()
        (root / "snapshot.json").write_text(json.dumps({"commit": revision}))
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.executescript(
                "CREATE TABLE entries(aid TEXT PRIMARY KEY, entry_oid, metadata, main_terms, error); CREATE TABLE processed(aid TEXT PRIMARY KEY, signature, result);"
            )
            for aid, pairs in rows.items():
                offset = pairs[0][0] if pairs else 0
                projection = [(i, v) for i, v in pairs if i < offset + 120]
                original = (
                    "".join(f"{i} {v}\n" for i, v in pairs).encode("ascii") + b"\n" * trailing_newlines
                )
                oid = hashlib.sha256(original).hexdigest()
                raw_path = f"git-bfiles/{oid}"
                if source == "bfile":
                    (root / "git-bfiles").mkdir(exist_ok=True)
                    (root / raw_path).write_bytes(original)
                has_bfile = source != "main"
                result = dict(
                    aid=aid,
                    status="PROCESSED",
                    indices=[str(i) for i, _ in projection],
                    values=[str(v) for _, v in projection],
                    available_terms=len(pairs),
                    projections={"terms": {"sha256": projection_digest(projection)}},
                    bfile={"storage": "git", "oid": oid} if has_bfile else None,
                    reasons=["table"] if has_bfile else ["no_bfile_main_terms_only"],
                    raw_path=raw_path if has_bfile else None,
                )
                db.execute(
                    "INSERT INTO entries VALUES (?,?,?,?,NULL)",
                    (
                        aid,
                        "blob",
                        json.dumps({"offset": offset}),
                        "[]" if has_bfile else json.dumps([str(v) for _, v in pairs]),
                    ),
                )
                db.execute(
                    "INSERT INTO processed VALUES (?,?,?)",
                    (aid, "", json.dumps(result)),
                )
        return root

    return build
