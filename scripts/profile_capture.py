"""Host-only ownership and restart protocol for isolated profile attempts."""
from contextlib import contextmanager, suppress
from functools import cache
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import signal
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("prepare", "restore", "warmup", "measure", "save", "validate", "seal")
TERMINAL = ("completed", "limited", "failed", "interrupted")
LANES = ("fast", "solver", "check")


@cache
def helpers():
    return runpy.run_path(str(ROOT / "assessment/sampler_files.py"))


def write(path, data):
    helpers()["write_json"](path, data)


def digest(value):
    return hashlib.sha256(json.dumps(value, allow_nan=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def manifest(identity):
    return dict(schema=1, id=digest(identity), inputs=identity, created_ns=time.time_ns())


def inventory(directory):
    records = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Redirected attempt artifact")
        if path.is_file() and path != directory / "receipt.json":
            records[path.relative_to(directory).as_posix()] = dict(
                size=path.stat().st_size, sha256=helpers()["file_digest"](path))
    return records


class Attempt:
    def __init__(self, root, kind, key):
        self.base = root / "attempts" / kind
        self.base.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.number = 1 + max((int(p.name) for p in self.base.iterdir() if p.name.isdecimal()), default=0)
        self.path = self.base / f"{self.number:04}"
        self.path.mkdir(mode=0o700)
        self.record = dict(kind=kind, key=key, number=self.number, owner=os.getpid(),
                           start_ns=time.monotonic_ns(), stages={})
        self.stage("prepare")

    def stage(self, name):
        stages = self.record["stages"]
        if stages and STAGES.index(name) <= STAGES.index(next(reversed(stages))):
            raise ValueError("Attempt stage did not advance")
        stages[name] = time.monotonic_ns()
        write(self.path / "started.json", self.record)

    def finish(self, status, result, reason=None):
        if status not in TERMINAL or (status == "completed" and not result):
            raise ValueError("Invalid pass outcome")
        if status == "limited" and not (reason or result.get("limitations")):
            raise ValueError("Missing coverage reason")
        reusable = status in ("completed", "limited")
        if reusable:
            self.stage("seal")
        receipt = dict(self.record, status=status, reason=reason, end_ns=time.monotonic_ns(),
                       result=result, artifacts=inventory(self.path) if reusable else {})
        write(self.path / "receipt.json", receipt)
        write(self.base / "selected.json", dict(number=self.number, sha256=digest(receipt)))
        return receipt


def reusable(root, kind, key):
    base = root / "attempts" / kind
    try:
        selected = json.loads((base / "selected.json").read_text())
        path = base / f"{int(selected['number']):04}"
        receipt = json.loads((path / "receipt.json").read_text())
        if (receipt["status"] in ("completed", "limited") and receipt["key"] == key
                and receipt["kind"] == kind and selected["sha256"] == digest(receipt)
                and receipt["artifacts"] == inventory(path)):
            return receipt
    except (OSError, TypeError, KeyError, ValueError):
        pass
    return None
