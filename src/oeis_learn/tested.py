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

    def remember(self, key, data):
        size = len(key) + len(data)
        if size > self.budget or not self.entries or key in self.hot:
            return
        while self.hot and (len(self.hot) >= self.entries or self.size + size > self.budget):
            old, value = self.hot.popitem(last=False)
            self.size -= len(old) + len(value)
        self.hot[key] = data
        self.size += size

    def get(self, stage, identity):
        key = encode(["tested/v1", stage, identity])
        if key in self.hot:
            self.stats[stage + ".hot_hits"] += 1
            return json.loads(self.hot[key])
        for db in (self.db, self.seed):
            if db is None:
                continue
            for exact, data in db.execute("SELECT identity,value FROM completed WHERE fingerprint=?",
                                          (self.fingerprint(key),)):
                self.stats[stage + ".rows_examined"] += 1
                if exact == key:
                    self.stats[stage + ".durable_hits"] += 1
                    self.remember(key, data)
                    return json.loads(data)
        self.stats[stage + ".misses"] += 1
        return None

    def put(self, stage, identity, value):
        key, data = encode(["tested/v1", stage, identity]), encode(value)
        if len(key) + len(data) > self.budget:
            return value
        fp = self.fingerprint(key)
        cursor = self.db.execute("INSERT OR IGNORE INTO completed VALUES(?,?,?)", (fp, key, data))
        if not cursor.rowcount:
            (data,) = self.db.execute(
                "SELECT value FROM completed WHERE fingerprint=? AND identity=?", (fp, key)
            ).fetchone()
        self.remember(key, data)
        return json.loads(data)

    def close(self):
        if self.seed is not None:
            self.seed.close()
        self.db.close()
