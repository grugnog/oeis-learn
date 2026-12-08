"""Exercise one optimizer step and restore it on HIP outside the trial states."""

import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from oeis_learn.run import Run


def exercise(output):
    root = Path(tempfile.mkdtemp(prefix="hip-fixture-", dir=output))
    catalog = root / "catalog"
    catalog.mkdir()
    (catalog / "snapshot.json").write_text(json.dumps({"commit": "hip-qualification-fixture"}))
    pairs = [(str(i), str(i)) for i in range(24)]
    raw = "".join(f"{i} {value}\n" for i, value in pairs).encode()
    oid = hashlib.sha256(raw).hexdigest()
    (catalog / "bfile").write_bytes(raw)
    entry = "A000001"
    with sqlite3.connect(catalog / "inventory.sqlite") as db:
        db.executescript("""
            CREATE TABLE entries(aid TEXT PRIMARY KEY, entry_oid, metadata, main_terms, error);
            CREATE TABLE processed(aid TEXT PRIMARY KEY, signature, result);
        """)
        db.execute("INSERT INTO entries VALUES (?, 'fixture', '{\"offset\":0}', '[]', NULL)", (entry,))
        record = dict(
            aid=entry,
            status="PROCESSED",
            raw_path="bfile",
            available_terms=len(pairs),
            bfile={"storage": "git", "oid": oid},
            reasons=["table"],
            projections={"terms": {"sha256": "sha256:" + oid}},
            indices=[i for i, _ in pairs],
            values=[v for _, v in pairs],
        )
        db.execute("INSERT INTO processed VALUES (?, '', ?)", (entry, json.dumps(record)))
    state = root / "state"
    with Run(catalog, state, "hip", solver_workers=1, check_workers=1) as run:
        (prompt,) = run.page()
        run.submit(prompt, "(program (return $index))")
        run.drain()
        assert run.writer.version > 0 and run.archive.entry_ids == [entry]
        version = run.writer.version
    reopened = Run(catalog, state, "hip", solver_workers=1, check_workers=1)
    try:
        assert reopened.writer.version == version and reopened.archive.entry_ids == [entry]
    finally:
        reopened.close()
    return dict(optimizer_steps=version, restored=True, fixture=root.name)


if __name__ == "__main__":
    print(json.dumps(exercise(Path(sys.argv[1]))))
