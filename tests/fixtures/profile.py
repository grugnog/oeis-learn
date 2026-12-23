"""Deterministic profiler inputs. All times use nanoseconds unless otherwise stated."""
from hashlib import sha256


def inventory(*roots):
    return {p: sha256(p.read_bytes()).hexdigest() for root in roots for p in root.rglob("*") if p.is_file()}


def events():
    return [dict(kind="kernel", name="gemm", start=0, end=40_000_000),
            dict(kind="copy", name="HostToDevice", start=30_000_000, end=60_000_000, size=512)]


def replies():
    return [("fast", 1, "success"), ("solver", 2, "timeout"), ("solver", 2, "success"),
            ("check", 3, "skipped"), ("check", 1, "success")]
