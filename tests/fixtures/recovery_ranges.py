"""Small historical format-2 images for reader tests on stopped fixtures."""

from contextlib import closing
import hashlib
import json
import sqlite3
import zlib

from oeis_learn import checkpoint_pages, recovery_inventory, state


def archived_ranges(points, *, first=1):
    """Replace disposable work files with the old two-slot representation."""
    assert points.writer is None or points.closed
    history = points.history()
    keep = {p for _, row in history[:first-1] for p in points.work_paths(row)}
    originals = set()
    converted = []
    for marker, row in history[first-1:]:
        name = points.work_path(row)
        originals.update(points.work_paths(row))
        slot = len(converted) % 2
        directory = points.root / "pages" / f"replica-{slot}"
        directory.mkdir(parents=True, exist_ok=True)
        keys = []
        with checkpoint_pages.readable(name) as image:
            with closing(sqlite3.connect(image.as_uri() + "?immutable=1", uri=True)) as db:
                row["tail"] = {key: db.execute(f"SELECT coalesce(max(rowid),0) FROM {table}").fetchone()[0]
                               for key, table in (("receipts", "proposals_seen"), ("verdicts", "recipient_verdicts"),
                                                  ("comparisons", "comparison_log"), ("rewrites", "rewrite_decisions"))}
                row["tail"]["steps"], = db.execute("SELECT step FROM learning_state").fetchone()
            size = image.stat().st_size
            with image.open("rb") as stream:
                while block := stream.read(65536):
                    keys.append(hashlib.sha256(block).hexdigest())
                    (directory / keys[-1]).write_bytes(zlib.compress(block, 1))
        raw = json.dumps(dict(format=2, slot=slot, keys=keys), separators=(",", ":")).encode()
        (directory / (row["work"] + ".json")).write_bytes(raw)
        row.pop("work_replica", None)
        row["ranges"] = dict(slot=slot, count=len(keys), bytes=size, digest=hashlib.sha256(raw).hexdigest())
        row["verified_metadata"] = state.metadata_seal(row)
        raw = json.dumps(row, sort_keys=True).encode()
        marker.unlink()
        marker.with_name(f'{row["generation"]:016d}-{hashlib.sha256(raw).hexdigest()}.commit').write_bytes(raw)
        converted.append(row)
    for path in originals - keep:
        path.unlink()
    points._records(refresh=True)
    return converted


def verified_history(points, *, deep=False):
    return recovery_inventory.dependencies(points, verify=True, deep=deep)


def checkpoint_study(catalog, tmp_path):
    return catalog({"A000001": [(i, i) for i in range(30)]}), tmp_path / "study"


def before_recipient_turns(db):
    """Recreate earlier schemas without any new service or intake state."""
    for kind in ("trigger", "index", "table"):
        names = [name for name, in db.execute(
            """SELECT name FROM sqlite_schema WHERE type=?
               AND (name GLOB 'service_*' OR name GLOB 'screen_*') ORDER BY name DESC""", (kind,))]
        for name in names:
            db.execute(f'DROP {kind} "{name}"')
