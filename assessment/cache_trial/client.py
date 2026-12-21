"""Shared exact reads and synchronous mutation receipts for private admission trials."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from select import POLLIN, poll
from socket import AF_UNIX, SOCK_STREAM, socket
from threading import Lock
from typing import ClassVar
from weakref import WeakValueDictionary

from oeis_learn import _native
from oeis_learn.tested import CacheMetrics, encode

from .owner import ABSENT, LIMIT, LOAD, PUT, REJECT, RELEASE, REPLY, REQUEST


@dataclass(frozen=True)
class Prepared:
    stage: str
    key: bytes

    @classmethod
    def freeze(cls, stage, identity):
        return cls(stage, encode(["tested/v2", stage, identity]))


class _View:
    # LMDB requires one Environment per process per directory.
    _views: ClassVar = WeakValueDictionary()
    _lock = Lock()

    @classmethod
    def open(cls, config):
        with cls._lock:
            view = cls._views.get(config.directory)
            if view is None:
                view = cls()
                view.reader = _native.CacheReader(config.directory / "hot", config.size)
                cls._views[config.directory] = view
            return view


class Client(CacheMetrics):
    def __init__(self, path, config, *, fingerprint=None):
        super().__init__()
        if Path(path).resolve() != config.path:
            raise ValueError("cache client bound to another database")
        self.fingerprint = fingerprint or (
            lambda key: hashlib.blake2b(key, digest_size=16).digest()
        )
        self.view = _View.open(config) if config.size else None
        self.connection = socket(AF_UNIX, SOCK_STREAM)
        self.connection.settimeout(30)
        self.connection.connect(str(config.directory / "owner.sock"))
        self.reader = self.connection.makefile("rb")
        self.poller = poll()
        self.poller.register(self.connection, POLLIN)
        self.singleflight = config.singleflight
        self.held = False

    def close(self):
        self.held = False
        self.reader.close()
        self.connection.close()
        self.view = None

    def disconnected(self):
        # All requests are synchronous. A readable idle socket means EOF
        # or an out-of-sequence reply. Neither permits another shared hit.
        return bool(self.poller.poll(0))

    def _read(self, n):
        result = self.reader.read(n)
        if len(result) != n:
            raise EOFError("cache writer disconnected")
        return result

    def _call(self, tag, key=b"", data=b""):
        if len(key) + len(data) > LIMIT:
            raise ValueError("oversize private cache request")
        fp = self.fingerprint(key) if key else bytes(16)
        if len(fp) != 16:
            raise ValueError("invalid cache fingerprint")
        try:
            self.connection.sendall(
                REQUEST.pack(tag, fp, len(key), len(data)) + key + data
            )
            conflict, wrote, waited, n = REPLY.unpack(self._read(REPLY.size))
            if n != ABSENT and (tag != LOAD or n > LIMIT):
                raise OSError("invalid cache reply")
            value = None if n == ABSENT else self._read(n)
        except (OSError, EOFError):
            # Never let a late reply settle a subsequent operation.
            self.close()
            raise
        self.held = self.singleflight and tag == LOAD and value is None and waited != 2
        return conflict, wrote, waited, value

    def release(self):
        if self.held:
            self._call(RELEASE)

    @staticmethod
    def _key(stage, identity):
        if isinstance(identity, Prepared):
            if identity.stage != stage:
                raise ValueError("prepared key belongs to a different stage")
            return identity.key
        return Prepared.freeze(stage, identity).key

    def get(self, stage, identity):
        self.release()
        key = self._key(stage, identity)
        if len(key) + 32 > LIMIT:
            self.stats[stage + ".misses"] += 1
            return None
        start = self._start()
        packed = None
        if self.view is not None:
            if self.disconnected():
                raise EOFError("cache writer disconnected")
            packed = self.view.reader.lookup(self.fingerprint(key), key)
        hot = packed is not None
        if not hot:
            conflict, _, waited, packed = self._call(LOAD, key)
            if conflict:
                self.stats[stage + ".conflicts"] += 1
            if waited:
                self.stats[stage + (".waited" if waited == 1 else ".bypassed")] += 1
        self._elapsed("read_ns", start, stage, len(packed) if packed else 0)
        if packed is None:
            self.stats[stage + ".misses"] += 1
            return None
        self.stats[stage + ".rows_examined"] += 1
        start = self._start()
        valid = (
            len(packed) > 32
            and packed[:32] == hashlib.sha256(key + packed[32:]).digest()
        )
        self._elapsed("validation_ns", start, stage)
        if not valid:
            self._call(REJECT, key, packed)
            self.stats[stage + ".conflicts"] += 1
            return None
        self.stats[stage + (".hot_hits" if hot else ".durable_hits")] += 1
        return json.loads(packed[32:])

    def put(self, stage, identity, value):
        key, data = self._key(stage, identity), encode(value)
        if len(key) + len(data) + 32 <= LIMIT:
            packed = hashlib.sha256(key + data).digest() + data
            start = self._start()
            conflict, wrote, _, _ = self._call(PUT, key, packed)
            self._elapsed("write_ns", start, stage, len(packed) if wrote else 0)
            if conflict:
                self.stats[stage + ".conflicts"] += 1
        else:
            self.release()
        return json.loads(data)

    def reject(self, stage, identity, value):
        key, data = self._key(stage, identity), encode(value)
        self._call(REJECT, key, hashlib.sha256(key + data).digest() + data)
        self.stats[stage + ".invalid"] += 1
