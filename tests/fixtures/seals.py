"""Independent byte encoders for current publications and stopped format-6 inputs."""

from hashlib import sha256
from itertools import batched
import json
from struct import pack


def _row(values):
    encoded = bytearray(pack("<Q", len(values)))
    for item in values:
        if item is None:
            encoded += b"n"
        elif isinstance(item, int):
            encoded += b"i" + pack("<q", item)
        elif isinstance(item, float):
            encoded += b"f" + pack("<d", item)
        else:
            text = isinstance(item, str)
            payload = item.encode() if text else item
            encoded += (b"s" if text else b"b") + pack("<Q", len(payload)) + payload
    return encoded


def current_roots(db):
    """Sort small fixture rows by their leading logical keys, independently of SQLite's plan."""
    tables = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    evidence = ["fitted_evaluations", "fitted_proposals", "recipient_sources", "recipient_verdicts",
                "verdict_conflicts", "membership_events"]
    evidence.extend(t for t in ("extension_observations", "verdict_supplements") if t in tables)
    roots = dict(generation=db.execute("SELECT generation FROM discovery_epoch").fetchone()[0])
    for domain, sources in (
            ("evidence", evidence), ("membership", ["current_support", "current_examples"]),
            ("learning", ["learning_state", "learning_use"])):
        root = sha256(f"current-{domain}/v1\0".encode())
        for table in ("discovery_epoch", *sources):
            rows = sorted(db.execute(f"SELECT * FROM {table}"))
            root.update(sha256(b"".join(map(_row, rows))).digest())
        roots[domain] = root.hexdigest()
    return roots


def format6_rows(db):
    """Reconstruct the original ordered-training/v1 JSON, including its exact field order."""
    tables = ("guests", "rules", "clean_objects", "clean_programs", "clean_results", "clean_events",
              "discovery_members", "solution_tags", "evidence_seals", "qualification_manifests")
    result = {}
    for table in sorted(tables):
        prefix = sha256(table.encode()).digest()
        through, tail = -(1 << 63), b""
        for batch in batched(db.execute(f"SELECT rowid,* FROM {table} ORDER BY rowid"), 16_384):
            data = b"".join(map(_row, batch))
            if len(batch) == 16_384:
                prefix, through = sha256(prefix + data).digest(), batch[-1][0]
            else:
                tail = data
        result[table] = dict(through=through, prefix=list(prefix), digest=list(sha256(prefix + tail).digest()))
    return json.dumps(result, separators=(",", ":"))
