"""Completed frozen tests indexed by fingerprint and verified against their full identity."""

import fcntl
import hashlib
import json
import sqlite3
from collections import Counter, OrderedDict
from pathlib import Path


# Keep the old writer's database and any immutable history seals untouched.
LIVE_CACHE = "tested-v2.sqlite"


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
                self.db.execute("""CREATE TABLE IF NOT EXISTS masked_seed(
                    identity BLOB PRIMARY KEY) WITHOUT ROWID""")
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
            if db is self.seed and self.db.execute(
                    "SELECT 1 FROM masked_seed WHERE identity=?", (key,)).fetchone():
                continue
            for exact, packed in db.execute("SELECT identity,value FROM completed WHERE fingerprint=?", (fp,)):
                self.stats[stage + ".rows_examined"] += 1
                if exact != key:
                    continue
                if (not isinstance(packed, bytes) or len(packed) <= 32
                        or packed[:32] != hashlib.sha256(key + packed[32:]).digest()
                        or (found is not None and packed[32:] != found)):
                    self._quarantine(stage, key, fp, seed=db is self.seed)
                    return None
                found = packed[32:]
        if found is not None:
            self.stats[stage + ".durable_hits"] += 1
            self.remember(key, found)
            return json.loads(found)
        self.stats[stage + ".misses"] += 1
        return None

    def reject(self, stage, identity, value):
        """Discard only the observed invalid payload, even if a peer repaired it."""
        key, data = encode(["tested/v2", stage, identity]), encode(value)
        self._forget(key)
        packed = hashlib.sha256(key + data).digest() + data
        fp = self.fingerprint(key)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("DELETE FROM completed WHERE fingerprint=? AND identity=? AND value=?",
                            (fp, key, packed))
            if self.seed and self.seed.execute(
                    "SELECT 1 FROM completed WHERE fingerprint=? AND identity=? AND value=?",
                    (fp, key, packed)).fetchone():
                self.db.execute("INSERT OR IGNORE INTO masked_seed VALUES(?)", (key,))
        self.stats[stage + ".invalid"] += 1

    def _quarantine(self, stage, key, fp, *, seed=False):
        self._forget(key)
        self.stats[stage + ".conflicts"] += 1
        # Serialize competing repairs. Only the first observer of a bad seed
        # may invalidate the writable value. Never mask by fingerprint alone.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if seed and not self.db.execute("INSERT OR IGNORE INTO masked_seed VALUES(?)", (key,)).rowcount:
                return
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


def layout_checksum(fp, key, value):
    """Scan identity for offline layout comparisons. V1 had no value checksum."""
    if not value:
        raise ValueError("cache has quarantined entries")
    if key.startswith(b'["tested/v1",'):
        if fp != hashlib.blake2b(key, digest_size=16).digest():
            raise ValueError("legacy cache fingerprint mismatch")
        # Compare opaque bytes across copies. TestedStore never consumes v1.
        return hashlib.sha256(key + value).digest()
    if value[:32] != hashlib.sha256(key + value[32:]).digest():
        raise ValueError("cache checksum mismatch")
    return value[:32]


def trial_layout(source, path, mode, *, limit, sample=lambda: None):
    """Offline comparison only. Never migrate a live or sealed cache in place."""
    import time
    import zlib
    from contextlib import closing

    if mode not in ("original", "compact", "compressed", "evicted") or limit < 0:
        raise ValueError("invalid cache trial")
    path.touch(exist_ok=False)
    start = time.monotonic()
    compressed = mode == "compressed"
    with closing(sqlite3.connect(path)) as db, db:
        columns = "fingerprint BLOB NOT NULL, identity BLOB NOT NULL, value BLOB NOT NULL"
        if mode == "compact":
            db.execute(f"CREATE TABLE completed({columns})")
            db.execute("CREATE INDEX lookup ON completed(fingerprint)")
        else:
            db.execute(f"CREATE TABLE completed({columns}, PRIMARY KEY(fingerprint,identity)) WITHOUT ROWID")
        count = 0
        for fp, key, value in source.execute("SELECT * FROM completed ORDER BY fingerprint,identity"):
            layout_checksum(fp, key, value)
            if mode != "evicted" or count < limit:
                db.execute("INSERT INTO completed VALUES(?,?,?)", (fp, key, zlib.compress(value) if compressed else value))
            count += 1
            if count % 256 == 0:
                sample()
        db.commit()
        sample()
    migrated = time.monotonic()
    with closing(sqlite3.connect(path)) as db:
        retained, = db.execute("SELECT count(*) FROM completed").fetchone()
        opened = time.monotonic()
        misses = 0
        for fp, key, value in source.execute("SELECT * FROM completed"):
            row = db.execute("SELECT value FROM completed WHERE fingerprint=? AND identity=?", (fp, key)).fetchone()
            if row is None:
                misses += 1
            elif (zlib.decompress(row[0]) if compressed else row[0]) != value:
                raise ValueError("cache migration changed an exact result")
        if count - misses != retained or retained != (min(limit, count) if mode == "evicted" else count):
            raise ValueError("incomplete cache migration")
    return dict(layout=mode, retained=retained, checked=count, misses=misses,
                migration_s=migrated-start, reopen_s=opened-migrated, verification_s=time.monotonic()-opened)
