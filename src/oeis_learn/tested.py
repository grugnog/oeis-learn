"""Completed frozen tests indexed by fingerprint and verified against their full identity."""

import fcntl
import hashlib
import json
import sqlite3
import os
from time import monotonic_ns, thread_time_ns
from collections import Counter, OrderedDict
from pathlib import Path


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


class TestedStore:
    """Durable verdicts with a bounded worker-local cache."""

    def __init__(self, path, *, entries=256, budget=8 << 20, fingerprint=None, durable_bytes=256 << 20):
        if durable_bytes < 1:
            raise ValueError("expected positive cache budget")
        self.durable_bytes = durable_bytes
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
                # Charge exact logical bytes, including writes by other workers.
                # Free pages remain reusable. No read-side touches on the hot path.
                self.db.execute("CREATE TABLE IF NOT EXISTS cache_size(bytes INTEGER)")
                if not self.db.execute("SELECT 1 FROM cache_size").fetchone():
                    self.db.execute("""INSERT INTO cache_size SELECT coalesce(sum(length(identity)+
                        length(fingerprint)+length(value)),0) FROM completed""")
                for event, delta in (("INSERT", "length(new.identity)+length(new.fingerprint)+length(new.value)"),
                                     ("DELETE", "-length(old.identity)-length(old.fingerprint)-length(old.value)"),
                                     ("UPDATE", "length(new.value)-length(old.value)")):
                    self.db.execute(f"""CREATE TRIGGER IF NOT EXISTS size_{event} AFTER {event} ON completed
                                    BEGIN UPDATE cache_size SET bytes=bytes+{delta}; END""")
                self._evict()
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
            cpu_elapsed = thread_time_ns() - cpu
            # Waiting includes storage and descheduling as well as SQLite locks.
            if key in ("read_ns", "write_ns"):
                self.observed[key.removesuffix("_ns") + "_offcpu_ns"] += max(0, wall - cpu_elapsed)
            self.observed[prefix + "_cpu_ns"] += cpu_elapsed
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
        key = encode(["tested/v2", stage, identity])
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
        key, data = encode(["tested/v2", stage, identity]), encode(value)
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

    def _evict(self):
        while self.db.execute("SELECT bytes FROM cache_size").fetchone()[0] > self.durable_bytes:
            # Keys are distributed by fingerprint. Evict a small page, keeping
            # memory and transaction size independent of the warm population.
            removed = self.db.execute("""DELETE FROM completed WHERE (fingerprint,identity) IN
                    (SELECT fingerprint,identity FROM completed ORDER BY fingerprint,identity LIMIT 64)""").rowcount
            if not removed:
                break
            if self.observed is not None:
                self.observed["durable_evictions"] += removed

    def put(self, stage, identity, value):
        key, data = encode(["tested/v2", stage, identity]), encode(value)
        if len(key) + len(data) + 32 > min(self.budget, self.durable_bytes):
            return json.loads(data)
        fp = self.fingerprint(key)
        packed = hashlib.sha256(key + data).digest() + data
        start = self._start()
        # SQLite evaluates RETURNING before the AFTER trigger. Include this
        # row in the pressure check without a second statement on every write.
        # An empty-row repair can overestimate by its key. Eviction rechecks.
        cursor = self.db.execute("""INSERT INTO completed VALUES(?,?,?)
            ON CONFLICT(fingerprint,identity) DO UPDATE SET value=excluded.value
            WHERE length(completed.value)=0
            RETURNING (SELECT bytes FROM cache_size)""", (fp, key, packed))
        previous = cursor.fetchone()
        if previous and previous[0] + len(fp) + len(key) + len(packed) > self.durable_bytes:
            self._evict()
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


class RecipientResults:
    """Resolve verifier results per current recipient, never by an origin's hit."""

    def __init__(self, store, reader, revision, recipients, *, split, rules, policy, binding,
                 validate, lookup=True, committed=None):
        from . import _native

        self.store = store
        self.reader = reader
        self.revision = revision
        self.reused = {}
        self._pending = {}
        self._stamps = {}
        self.changed = {}
        self.validate = validate
        context = [bytes(binding).hex(), revision, split, list(rules), policy, _native.ORIGINAL_POLICY]
        for entry in sorted(set(recipients)):
            source = reader.reuse_identity(entry, revision)
            key = [context, entry, source]
            self._stamps[entry] = source
            if lookup and source and committed and entry in committed:
                stamp, saved = committed[entry]
                if stamp == source:
                    if self.authenticate(entry, saved):
                        self.reused[entry] = saved
                    continue
            cached = store.get("recipient", key) if source and lookup else None
            if cached is not None:
                try:
                    if not self._settled(cached):
                        raise ValueError("incomplete recipient")
                    if not self.authenticate(entry, cached):
                        continue
                except (ValueError, KeyError, TypeError, OverflowError, IndexError):
                    store.reject("recipient", key, cached)
                else:
                    self.reused[entry] = cached
                    continue
            self._pending[entry] = key

    @property
    def missing(self):
        return list(self._pending)

    @staticmethod
    def _settled(v):
        from .learning import evidence_weight

        try:
            k, h, reason = v["matched"], v["held_out"], v["stop_reason"]
            if (v["first_unresolved"] is not None or not v["source_id"]
                    or any(sample["error"] == "worker_failure" for sample in v.get("sparse", ()))
                    or type(k) is not int or type(h) is not int or not 0 <= h <= k):
                return False
            failure = v["first_failure"]
            eligible = k >= 20 and h > 0 and reason == "source_end"
            if (v["eligible"] is not eligible or v["source_end"] is not (reason == "source_end")
                    or v["weight"] != (evidence_weight(h) if eligible else 0)):
                return False
            if reason in ("source_end", "source_limited"):
                return not failure and v["executed"] == k
            return (reason in ("mismatch", "invalid_operation")
                    and failure["ordinal"] == k and v["executed"] == k + 1)
        except (KeyError, TypeError, OverflowError):
            return False

    def current(self, entry):
        stamp = self.reader.reuse_identity(entry, self.revision)
        if stamp != self._stamps[entry] or not stamp:
            self.changed[entry] = "source_conflict" if stamp else "source_unavailable"
            return False
        return True

    def authenticate(self, entry, check):
        if not self.current(entry):
            return False
        try:
            self.validate(entry, check)
        except (ValueError, OSError):
            # A pinned digest mismatch on an unchanged input remains an error.
            if self.current(entry):
                raise
            return False
        return True

    def record(self, results):
        if not results.keys() <= self._pending.keys():
            raise ValueError("verdict outside pending recipients")
        settled = [entry for entry, result in results.items()
                   if self._stamps[entry] and self._settled(result)]
        settled = [e for e in settled if self.authenticate(e, results[e])]
        if not settled:
            return
        try:
            with self.store.db:
                self.store.db.execute("BEGIN IMMEDIATE")
                for entry in settled:
                    if self.current(entry):
                        self.store.put("recipient", self._pending[entry], results[entry])
        except BaseException:
            # A rolled-back batch cannot leave provisional hits in memory.
            for entry in results:
                self.store._forget(encode(["tested/v2", "recipient", self._pending[entry]]))
            raise
        for entry in settled:
            del self._pending[entry]
