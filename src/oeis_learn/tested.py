"""Completed frozen tests indexed by fingerprint and verified against their full identity."""

import fcntl
import hashlib
import json
import sqlite3
import os
from time import monotonic_ns, thread_time_ns
from collections import Counter, OrderedDict
from pathlib import Path


LIVE_CACHE = "tested-v2.sqlite"


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


class _Prepared:
    __slots__ = "stage", "data"

    def __init__(self, stage, identity):
        self.stage = stage
        self.data = encode(["tested/v2", stage, identity])


class TestedStore:
    prepare = _Prepared

    @staticmethod
    def _key(stage, identity):
        if isinstance(identity, _Prepared):
            if identity.stage != stage:
                raise ValueError("different evidence namespace")
            return identity.data
        return encode(["tested/v2", stage, identity])

    def __init__(self, path, *, entries=256, budget=8 << 20, fingerprint=None):
        # SQLite can return BUSY immediately when two first-openers both try to
        # switch the journal mode. Only initialization takes this separate lock.
        self.observed = Counter() if os.environ.get("OEIS_PHASE_TIMING") in ("1", "summary") else None
        self.details = (self.observed is not None and os.environ.get("OEIS_PHASE_TIMING") == "1"
                        and os.environ.get("OEIS_HANDOFF_METRICS") == "1")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(f"{path}.init.lock", "a+b") as lock:
            start = self._start()
            fcntl.flock(lock, fcntl.LOCK_EX)
            self._elapsed("init_lock_ns", start)
            self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
            try:
                if self.db.execute("PRAGMA journal_mode").fetchone() != ("wal",):
                    self.db.execute("PRAGMA journal_mode=WAL")
                self.db.execute("""CREATE TABLE IF NOT EXISTS completed(
                    fingerprint BLOB NOT NULL, identity BLOB NOT NULL, value BLOB NOT NULL,
                    PRIMARY KEY(fingerprint,identity)) WITHOUT ROWID""")
            except BaseException:
                self.db.close()
                raise
        self.fingerprint = fingerprint or (lambda key: hashlib.blake2b(key, digest_size=16).digest())
        self.entries, self.budget = entries, budget
        self.hot = OrderedDict()
        self.size = 0
        self.stats = Counter()
        self.version = self._version()

    def _start(self):
        if self.observed is not None:
            return (monotonic_ns(), thread_time_ns()) if self.details else monotonic_ns()

    def _elapsed(self, key, start, stage=None, size=None):
        if start is None:
            return
        if self.details:
            start, cpu = start
        wall = monotonic_ns() - start
        self.observed[key] += wall
        if self.details and stage:
            prefix = stage + "." + key.removesuffix("_ns")
            self.observed[prefix + "_cpu_ns"] += thread_time_ns() - cpu
            self.observed[prefix + "_wall_ns"] += wall
            self.observed[prefix + "_calls"] += 1
            if size is not None:
                self.observed[prefix + "_bytes"] += size

    def remember(self, key, data):
        size = len(key) + len(data)
        if size > self.budget or not self.entries or key in self.hot:
            return
        while self.hot and (len(self.hot) >= self.entries or self.size + size > self.budget):
            if self.observed is not None:
                self.observed["evictions"] += 1
            old, value = self.hot.popitem(last=False)
            self.size -= len(old) + len(value)
        self.hot[key] = data
        self.size += size

    def _version(self):
        return self.db.execute("PRAGMA data_version").fetchone()[0]

    def _forget(self, key):
        old = self.hot.pop(key, None)
        if old is not None:
            self.size -= len(key) + len(old)

    def get(self, stage, identity):
        key = self._key(stage, identity)
        if key in self.hot:
            if self.details:
                started = self._start()
            current = self._version()
            if self.details:
                self._elapsed("version_ns", started, stage)
            if current == self.version:
                self.stats[stage + ".hot_hits"] += 1
                return json.loads(self.hot[key])
            if self.observed is not None:
                self.observed["invalidations"] += len(self.hot)
            self.hot.clear()
            self.size = 0
            self.version = current
        fp = self.fingerprint(key)
        start = self._start()
        row = self.db.execute(
            "SELECT value FROM completed WHERE fingerprint=? AND identity=?", (fp, key)
        ).fetchone()
        self._elapsed("read_ns", start, stage, len(row[0]) if self.details and row and isinstance(row[0], bytes) else 0)
        if row is not None:
            self.stats[stage + ".rows_examined"] += 1
            packed, = row
            start = self._start()
            invalid = (not isinstance(packed, bytes) or len(packed) <= 32
                    or packed[:32] != hashlib.sha256(key + packed[32:]).digest())
            self._elapsed("validation_ns", start, stage)
            if invalid:
                self._quarantine(stage, key, fp, packed)
                return None
            self.stats[stage + ".durable_hits"] += 1
            self.remember(key, packed[32:])
            return json.loads(packed[32:])
        self.stats[stage + ".misses"] += 1
        return None

    def reject(self, stage, identity, value):
        """Discard only the observed invalid payload, even if a peer repaired it."""
        key, data = self._key(stage, identity), encode(value)
        self._forget(key)
        packed = hashlib.sha256(key + data).digest() + data
        fp = self.fingerprint(key)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("DELETE FROM completed WHERE fingerprint=? AND identity=? AND value=?",
                            (fp, key, packed))
        self.stats[stage + ".invalid"] += 1

    def _quarantine(self, stage, key, fp, observed):
        self._forget(key)
        self.stats[stage + ".conflicts"] += 1
        # A competing worker may already have repaired the observed row.
        self.db.execute("DELETE FROM completed WHERE fingerprint=? AND identity=? AND value=?",
                        (fp, key, observed))

    def put(self, stage, identity, value):
        key, data = self._key(stage, identity), encode(value)
        if len(key) + len(data) + 32 > self.budget:
            return json.loads(data)
        fp = self.fingerprint(key)
        packed = hashlib.sha256(key + data).digest() + data
        start = self._start()
        cursor = self.db.execute("""INSERT INTO completed VALUES(?,?,?)
            ON CONFLICT(fingerprint,identity) DO UPDATE SET value=excluded.value
            WHERE length(completed.value)=0""", (fp, key, packed))
        self._elapsed("write_ns", start, stage, len(packed) if self.details and cursor.rowcount else 0)
        if not cursor.rowcount:
            prior = self.db.execute(
                "SELECT value FROM completed WHERE fingerprint=? AND identity=?", (fp, key)
            ).fetchone()
            if prior is None:
                return json.loads(data)
            if prior != (packed,):
                self._quarantine(stage, key, fp, prior[0])
                return json.loads(data)
        self.remember(key, data)
        return json.loads(data)

    def close(self):
        self.db.close()
