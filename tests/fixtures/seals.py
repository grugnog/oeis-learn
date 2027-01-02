"""Independent byte encoders for current publications."""

from hashlib import sha256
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
