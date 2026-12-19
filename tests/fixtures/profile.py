"""Deterministic profiler inputs. All times use nanoseconds unless otherwise stated."""
from hashlib import sha256


def inventory(*roots):
    return {p: sha256(p.read_bytes()).hexdigest() for root in roots for p in root.rglob("*") if p.is_file()}


class Clock:
    now = 0

    def advance(self, seconds):
        self.now += round(seconds * 1e9)
        return self.now


def sample(t, pid=42, birth=1):
    return dict(monotonic_ns=t, stage="measure", metrics={"cores": 2, "gpu_busy_percent": 45},
                processes={str(pid): dict(start=birth, role="solver", cpu_s=t/2e9)}, threads={})


def events():
    return [dict(kind="kernel", name="gemm", start=0, end=40_000_000),
            dict(kind="copy", name="HostToDevice", start=30_000_000, end=60_000_000, size=512)]


def replies():
    return [("fast", 1, "success"), ("solver", 2, "timeout"), ("solver", 2, "success"),
            ("check", 3, "skipped"), ("check", 1, "success")]
