"""Short, opt-in diagnostics shared by the owner and solver relays."""

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from threading import RLock
from uuid import uuid4

from z3 import get_full_version

from . import _native

ASSESSMENT_SECONDS = 30
ASSESSMENT_BYTES = 16 * 1024 * 1024
STATUS_BYTES = 8192


def encoded(record):
    return (json.dumps(record, separators=(",", ":")) + "\n").encode()


def atomic_write(path, data, deadline_ns=None, stopped=None):
    temporary = path.with_suffix(path.suffix + ".pending")
    try:
        def cutoff():
            if deadline_ns is not None and time.monotonic_ns() >= deadline_ns:
                return "time_limit"
            if stopped is not None and stopped.exists():
                return "capture_closed"

        if cause := cutoff():
            return cause
        with temporary.open("xb") as stream:
            stream.write(data)
        if cause := cutoff():
            return cause
        temporary.replace(path)
        return "complete"
    except OSError:
        return "io_error"
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def build_identity():
    with Path(_native.__file__).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(native_revision=_native.build_revision(), native_sha256=digest, z3_version=get_full_version())


class Capture:
    def __init__(self, path, run_id, source_revision, *, seconds=ASSESSMENT_SECONDS, limit=ASSESSMENT_BYTES):
        self.path = Path(path).resolve()
        self.path.mkdir()
        self.labels = dict(run_id=run_id, capture_id=uuid4().hex)
        self.build = dict(build_identity(), source_revision=source_revision)
        self.started_ns = time.monotonic_ns()
        self.deadline_ns = self.started_ns + int(seconds * 1e9)
        self.limit = limit
        self.used = 0
        self.lock = RLock()
        self.reason = None
        self.cases = {}

    def active(self):
        with self.lock:
            if self.reason is None and time.monotonic_ns() >= self.deadline_ns:
                self.close("time_limit")
            return self.reason is None

    def reserve(self, size):
        # A reservation covers both staging and committed bytes. An atomic
        # rename does not create a second copy, and failed writes can cost space.
        if not self.active():
            return self.reason
        if self.used + size > self.limit - STATUS_BYTES:
            self.close("byte_limit")
            return "byte_limit"
        self.used += size
        return None

    def close(self, reason="search_stopped"):
        with self.lock:
            if self.reason is not None:
                return
            self.reason = reason
            status = dict(self.labels, started_ns=self.started_ns, deadline_ns=self.deadline_ns,
                          reason=reason, bytes_reserved=self.used, cases=self.cases)
            data = encoded(status)
            if len(data) > STATUS_BYTES or atomic_write(self.path / "status.json", data) != "complete":
                print(f"assessment status unavailable at {self.path} ({reason})", file=sys.stderr, flush=True)

    def stream(self, name, record):
        with self.lock:
            data = encoded(dict(self.labels, **record))
            if self.reserve(len(data)):
                return False
            try:
                with (self.path / name).open("ab") as stream:
                    before = stream.tell()
                    committed = False
                    try:
                        stream.write(data)
                        stream.flush()
                        committed = time.monotonic_ns() < self.deadline_ns
                        if committed:
                            return True
                    finally:
                        if not committed:
                            stream.truncate(before)
            except OSError:
                self.close("io_error")
                return False
            self.close("time_limit")
            return False

    def enroll(self, job, attempt, fit_seconds):
        with self.lock:
            if len(self.cases) >= 4 or not self.active():
                return None
            try:
                prompt = job["prompt"]
                pairs = [prompt["terms"][i] for i in job["subset"]]
                entry, revision, structure = prompt["entry"], prompt["revision"], job["structure"]
            except (KeyError, IndexError, TypeError):
                return None  # The ordinary fit path still handles malformed input.
            subset_digest = hashlib.sha256(encoded(pairs)).hexdigest()
            case = f"{job['cursor']}-{subset_digest[:12]}-{len(self.cases) + 1}"
            path = self.path / "cases" / case
            request = dict(self.labels, case_id=case, attempt=attempt, entry=entry,
                           catalog_revision=revision, build=self.build, structure=structure,
                           visible_pairs=pairs, subset=job["subset"], subset_digest=subset_digest,
                           fit_seconds=fit_seconds, stage="scheduled",
                           fit_settings=dict(rlimit=_native.solver_work_limit(), solver=True))
            data = encoded(request)
            if self.reserve(len(data)):
                return None
            try:
                path.mkdir(parents=True)
                outcome = atomic_write(path / "request.json", data, self.deadline_ns)
            except OSError:
                outcome = "io_error"
            if outcome != "complete":
                self.close(outcome)
                return None
            self.cases[case] = dict(stage="scheduled", query="unobserved")
            return str(path)

    def query_budget(self, case, size):
        with self.lock:
            if self.used + size > self.limit - STATUS_BYTES:
                self.observe(case, query="byte_limit")
            cause = self.reserve(size)
            if not cause:
                self.cases[case]["query"] = "writing"
            return self.deadline_ns, cause

    def observe(self, case, **record):
        with self.lock:
            if self.reason is None:
                self.cases[case].update(record)

    def finish_case(self, case, stage, cause):
        with self.lock:
            record = self.cases[case]
            if record["query"] in ("unobserved", "writing"):
                query = "pre_query" if stage == "pre_query" and cause not in (
                    "worker_failure", "solver_wall_timeout") else "unobserved"
                self.observe(case, query=query)
            self.observe(case, stage=stage, cause=cause)
