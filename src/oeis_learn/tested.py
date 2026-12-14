"""Completed frozen tests indexed by fingerprint and verified against their full identity."""

import fcntl
import hashlib
import json
import sqlite3
from collections import Counter, OrderedDict
from pathlib import Path


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


class TestedStore:
    def __init__(self, path, *, entries=256, budget=8 << 20, fingerprint=None, seed=None):
        # SQLite can return BUSY immediately when two first-openers both try to
        # switch the journal mode. Only initialization takes this separate lock.
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(f"{path}.init.lock", "a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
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
        self.seed = None
        if seed and Path(seed).is_file():
            self.seed = sqlite3.connect(Path(seed).resolve().as_uri() + "?mode=ro", uri=True)
        self.entries, self.budget = entries, budget
        self.hot = OrderedDict()
        self.size = 0
        self.stats = Counter()
        self.version = self._version()

    def remember(self, key, data):
        size = len(key) + len(data)
        if size > self.budget or not self.entries or key in self.hot:
            return
        while self.hot and (len(self.hot) >= self.entries or self.size + size > self.budget):
            old, value = self.hot.popitem(last=False)
            self.size -= len(old) + len(value)
        self.hot[key] = data
        self.size += size

    def _version(self):
        return tuple(db.execute("PRAGMA data_version").fetchone()[0]
                     for db in (self.db, self.seed) if db is not None)

    def _forget(self, key):
        old = self.hot.pop(key, None)
        if old is not None:
            self.size -= len(key) + len(old)

    def get(self, stage, identity):
        key = encode(["tested/v2", stage, identity])
        if key in self.hot:
            current = self._version()
            if current == self.version:
                self.stats[stage + ".hot_hits"] += 1
                return json.loads(self.hot[key])
            self.hot.clear()
            self.size = 0
            self.version = current
        fp = self.fingerprint(key)
        found = None
        for db in (self.db, self.seed):
            if db is None:
                continue
            for exact, packed in db.execute("SELECT identity,value FROM completed WHERE fingerprint=?", (fp,)):
                self.stats[stage + ".rows_examined"] += 1
                if exact != key:
                    continue
                if (not isinstance(packed, bytes) or len(packed) <= 32
                        or packed[:32] != hashlib.sha256(key + packed[32:]).digest()
                        or (found is not None and packed[32:] != found)):
                    self._quarantine(stage, key, fp)
                    return None
                found = packed[32:]
        if found is not None:
            self.stats[stage + ".durable_hits"] += 1
            self.remember(key, found)
            return json.loads(found)
        self.stats[stage + ".misses"] += 1
        return None

    def _quarantine(self, stage, key, fp):
        self._forget(key)
        self.stats[stage + ".conflicts"] += 1
        # Empty marker also masks a stale seed until this stage runs again.
        self.db.execute("INSERT OR REPLACE INTO completed VALUES(?,?,?)", (fp, key, b""))

    def put(self, stage, identity, value):
        key, data = encode(["tested/v2", stage, identity]), encode(value)
        if len(key) + len(data) + 32 > self.budget:
            return json.loads(data)
        fp = self.fingerprint(key)
        packed = hashlib.sha256(key + data).digest() + data
        cursor = self.db.execute("""INSERT INTO completed VALUES(?,?,?)
            ON CONFLICT(fingerprint,identity) DO UPDATE SET value=excluded.value
            WHERE length(completed.value)=0""", (fp, key, packed))
        if not cursor.rowcount:
            prior = self.db.execute(
                "SELECT value FROM completed WHERE fingerprint=? AND identity=?", (fp, key)
            ).fetchone()
            if prior != (packed,):
                self._quarantine(stage, key, fp)
                return json.loads(data)
        self.remember(key, data)
        return json.loads(data)

    def close(self):
        if self.seed is not None:
            self.seed.close()
        self.db.close()
