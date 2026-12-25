"""Pinned signed catalogs, including one-pass generators of long b-files."""

import hashlib
import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing, nullcontext
from dataclasses import dataclass


@dataclass(frozen=True)
class CatalogEntry:
    """Override one row of a fixture. A supplied projection gets its own receipt."""

    pairs: Iterable[tuple[int, int]]
    offset: int | None = None
    source: str | None = None
    projection: Iterable[tuple[int, int]] | None = None
    corrupt_projection: bool = False


def projection_digest(pairs):
    data = "".join(f"{i} {v}\n" for i, v in pairs).encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _write_entry(root, aid, entry, source, trailing_newlines):
    if source not in {"bfile", "missing", "main"}:
        raise ValueError(f"unknown fixture source: {source}")
    draft = root / ".bfile"
    offset, count = entry.offset, 0
    projected, main = [], []
    digest = hashlib.sha256()
    with draft.open("wb") if source == "bfile" else nullcontext() as stream:
        for count, (index, value) in enumerate(entry.pairs, 1):
            if offset is None:
                offset = index
            if offset <= index < offset + 120:
                projected.append((index, value))
            if source == "main":
                main.append(str(value))
            else:
                line = f"{index} {value}\n".encode("ascii")
                digest.update(line)
                if stream is not None:
                    stream.write(line)
        tail = b"\n" * trailing_newlines
        digest.update(tail)
        if stream is not None:
            stream.write(tail)

    oid = digest.hexdigest()
    raw_path = f"git-bfiles/{oid}"
    if source == "bfile":
        (root / "git-bfiles").mkdir(exist_ok=True)
        draft.replace(root / raw_path)
    elif entry.source == "missing":
        # A sibling with identical bytes must not repair this missing row.
        raw_path = f"missing/{aid}/{oid}"
    if entry.projection is not None:
        projected = list(entry.projection)
    receipt = "sha256:" + "0" * 64 if entry.corrupt_projection else projection_digest(projected)
    has_bfile = source != "main"
    result = dict(
        aid=aid,
        status="PROCESSED",
        indices=[str(i) for i, _ in projected],
        values=[str(v) for _, v in projected],
        available_terms=count,
        projections={"terms": {"sha256": receipt}},
        bfile={"storage": "git", "oid": oid} if has_bfile else None,
        reasons=["table"] if has_bfile else ["no_bfile_main_terms_only"],
        raw_path=raw_path if has_bfile else None,
    )
    return offset if offset is not None else 0, main, result


def fixture_catalog(tmp_path):
    def build(rows, name="catalog", revision="pinned-fixture", *, source="bfile", trailing_newlines=0):
        if source not in {"bfile", "missing", "main"}:
            raise ValueError(f"unknown fixture source: {source}")
        root = tmp_path / name
        root.mkdir()
        (root / "snapshot.json").write_text(json.dumps({"commit": revision}))
        with closing(sqlite3.connect(root / "inventory.sqlite")) as db, db:
            db.executescript(
                "CREATE TABLE entries(aid TEXT PRIMARY KEY, entry_oid, metadata, main_terms, error); CREATE TABLE processed(aid TEXT PRIMARY KEY, signature, result);"
            )
            for aid, pairs in rows.items():
                entry = pairs if isinstance(pairs, CatalogEntry) else CatalogEntry(pairs)
                offset, main, result = _write_entry(
                    root, aid, entry, source if entry.source is None else entry.source, trailing_newlines,
                )
                db.execute(
                    "INSERT INTO entries VALUES (?,?,?,?,NULL)",
                    (
                        aid,
                        "blob",
                        json.dumps({"offset": offset}),
                        json.dumps(main),
                    ),
                )
                db.execute(
                    "INSERT INTO processed VALUES (?,?,?)",
                    (aid, "", json.dumps(result)),
                )
        return root

    return build
