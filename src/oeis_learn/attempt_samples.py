"""Best-effort examples owned by the single state writer, outside recovery."""

from collections import Counter
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import stat
import time

from . import _native
from .attribution import FAILURE_REASONS, failure_category

BUDGET = 1 << 20
_FILE = re.compile(r"examples-v1-(0|[1-9][0-9]*)-([1-9][0-9]*)\.jsonl")
_FIELDS = {"captured", "expires", "solver", "reason", "entry", "terms", "structure"}
_DIGITS = re.compile(r"-?[0-9]+")
_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK
_ERRORS = (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError)


def _visible(row):
    terms = row["terms"]
    if (not re.fullmatch(r"A[0-9]{6}", row["entry"]) or not isinstance(terms, list)
            or not 0 < len(terms) <= 20 or any(
                not isinstance(pair, (tuple, list)) or len(pair) != 2 or any(
                    type(n) not in (str, int) or not _DIGITS.fullmatch(str(n)) for n in pair)
                for pair in terms)):
        return False
    # A structure must be a program. Reject exception text and injected
    # objects even if the caller placed them under an allowlisted field.
    _native.tokens(row["structure"])
    return True


def _encode(proposal, category, now, hours):
    # No worker exception, solver transcript, origin tags, hidden output or
    # arbitrary prompt fields. These are visible inputs, never replay proofs.
    prompt = proposal["prompt"]
    row = dict(captured=now, expires=now+hours*3600, solver=category[0], reason=category[1],
               entry=prompt["entry"], terms=prompt["terms"], structure=proposal["structure"])
    if not _visible(row):
        raise ValueError("invalid example fields")
    return json.dumps(row, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _owned(fd):
    s = os.fstat(fd)
    if s.st_uid != os.geteuid() or s.st_mode & 0o077 or (
            not stat.S_ISDIR(s.st_mode) and (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1)):
        raise ValueError("unowned diagnostic path")
    return s.st_size


class Examples:
    """At most one opportunity per solver and reason each minute.

    The byte limit is shared across restarts and all configured lifetimes.
    A torn file costs its bucket, never a retry or a checkpoint.
    """

    def __init__(self, state, hours=24, *, clock=None):
        if type(hours) is not int or hours < 0:
            raise ValueError("expected nonnegative example hours")
        self.directory = Path(state)/"attempt-samples"
        self.hours, self.clock = hours, time.time if clock is None else clock
        self.counts = Counter()
        self.last = self.hour = self.minute = -1
        self.used = self.file_size = 0
        self.selected = set()
        self.deferred = False
        self.sweep()

    @contextmanager
    def _open(self, create=False):
        if create:
            self.directory.mkdir(mode=0o700, exist_ok=True)
        folder = os.open(self.directory, os.O_DIRECTORY | _FLAGS)
        try:
            _owned(folder)
            yield folder
        finally:
            os.close(folder)

    def _time(self):
        now = self.clock()
        if not math.isfinite(now) or now < 0 or now < self.last:
            raise ValueError("uncertain clock")
        self.last = now
        return int(now)

    def _scan(self, *, discard):
        now = self._time()
        current = now//3600
        result, remove = [], []
        used = file_size = 0
        try:
            with self._open() as folder:
                for name in os.listdir(folder):
                    match = _FILE.fullmatch(name)
                    if not match:
                        continue
                    bucket, hours = map(int, match.groups())
                    with os.fdopen(os.open(name, os.O_RDONLY | _FLAGS, dir_fd=folder), "rb") as stream:
                        size = _owned(stream.fileno())
                        if not 0 < size <= BUDGET:
                            raise ValueError("damaged example bucket")
                        if bucket == current:
                            used += size
                            if hours == self.hours:
                                file_size = size
                        active = False
                        for line in stream:
                            row = json.loads(line)
                            if (not isinstance(row, dict) or set(row) != _FIELDS or not line.endswith(b"\n")
                                    or type(row.get("captured")) is not int
                                    or type(row.get("expires")) is not int or row["captured"]//3600 != bucket
                                    or row["expires"] != row["captured"] + hours * 3600
                                    or row["solver"] not in ("fast", "solver", "other")
                                    or row["reason"] not in FAILURE_REASONS | {"unknown"}):
                                raise ValueError("damaged example")
                            self.last = max(self.last, row["captured"])
                            if row["captured"] > now:
                                raise ValueError("uncertain clock")
                            if row["expires"] > now:
                                active = True
                                if not discard and _visible(row):
                                    result.append(row)
                        if not active:
                            remove.append(name)
                # Check every capture time before removing any complete bucket.
                if discard:
                    for name in remove:
                        os.unlink(name, dir_fd=folder)
                        self.counts["expired_buckets"] += 1
        except FileNotFoundError:
            if self.directory.is_symlink() or self.directory.exists():
                raise
        self.hour, self.used, self.file_size, self.deferred = current, used, file_size, False
        return result

    def sweep(self):
        try:
            self._scan(discard=True)
        except _ERRORS:
            self.deferred = True

    def rows(self):
        try:
            return self._scan(discard=False)
        except _ERRORS:
            self.deferred = True
            return []

    def observe(self, failed):
        self.counts["eligible"] += len(failed)
        if not self.hours or not failed:
            return
        try:
            now = self._time()
            if now//3600 != self.hour:
                self.sweep()
            if self.deferred or self.used >= BUDGET:
                return
            if self.minute != now//60:
                self.minute = now//60
                self.selected.clear()
            for proposal in failed:
                category = failure_category(proposal)
                if category in self.selected:
                    continue
                self.selected.add(category)
                if (len(proposal["structure"]) > BUDGET
                        or sum(len(n) for pair in proposal["prompt"]["terms"]
                               for n in pair if isinstance(n, str)) > BUDGET):
                    self.counts["oversize"] += 1
                    continue
                try:
                    raw = _encode(proposal, category, now, self.hours)
                except _ERRORS:
                    self.counts["invalid"] += 1
                    continue
                if len(raw) > BUDGET:
                    self.counts["oversize"] += 1
                    continue
                if len(raw) + self.used > BUDGET:
                    continue
                name = f"examples-v1-{self.hour}-{self.hours}.jsonl"
                with self._open(create=True) as folder:
                    fd = os.open(name, _FLAGS | os.O_CREAT | os.O_APPEND | os.O_WRONLY,
                                 0o600, dir_fd=folder)
                    try:
                        if _owned(fd) != self.file_size:
                            raise ValueError("changed diagnostic bucket")
                        written = os.write(fd, raw)
                        self.counts["bytes"] += written
                        if written != len(raw):
                            raise ValueError("changed or incomplete diagnostic bucket")
                    finally:
                        os.close(fd)
                self.used += len(raw)
                self.file_size += len(raw)
                self.counts["captured"] += 1
        except _ERRORS:
            self.deferred = True

    def report(self):
        try:
            if self._time()//3600 != self.hour:
                self.sweep()
        except _ERRORS:
            self.deferred = True
        c = self.counts
        return dict(hours=self.hours, budget_per_hour=BUDGET, eligible=c["eligible"], captured=c["captured"],
                    expired_buckets=c["expired_buckets"], invalid=c["invalid"],
                    omitted=c["eligible"]-c["captured"], oversize=c["oversize"],
                    bytes=c["bytes"], deferred_cleanup=self.deferred)
