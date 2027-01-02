"""Best-effort examples owned by the single state writer, outside recovery."""

from collections import Counter
from contextlib import ExitStack, contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import time
from uuid import uuid4

from . import _native
from .attribution import FAILURE_REASONS, failure_category

BUDGET = 1 << 20
SWEEP_BUCKETS = 8
MAX_NAMES = 4096
_FILE = re.compile(r"examples-v1-(0|[1-9][0-9]*)-([1-9][0-9]*)\.jsonl")
_FIELDS = {"captured", "expires", "solver", "reason", "entry", "terms", "structure"}
_DIGITS = re.compile(r"-?[0-9]+")
_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK
_OWNER = "user.oeis.examples"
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


def _stamp(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_uid, s.st_nlink, s.st_size, s.st_mtime_ns


def _identity(fd):
    info = os.fstat(fd)
    return [info.st_dev, info.st_ino]


def _owner(folder, name, fd):
    return json.dumps(["samples/v1", _identity(folder), name, _identity(fd)]).encode()


def _finish(folder, private, hold, now):
    """Resume only our exact moved inode. Empty owned holds are also retryable."""
    _owned(hold)
    receipt = json.loads(os.getxattr(hold, _OWNER))
    if (not isinstance(receipt, dict) or receipt.get("hold") != _identity(hold)
            or receipt.get("directory") != _identity(folder) or receipt.get("private") != private
            or not _FILE.fullmatch(receipt["name"]) or not 0 <= receipt["expired"] <= now):
        raise ValueError("unrecognized diagnostic expiry")
    removed = False
    with os.scandir(hold) as files:
        if any(item.name != "candidate" for item in files):
            raise ValueError("unrecognized quarantined files")
    try:
        fd = os.open("candidate", os.O_RDONLY | _FLAGS, dir_fd=hold)
    except FileNotFoundError:
        pass  # A previous cleanup unlinked the file or never moved it.
    else:
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(fd)
            if (not 0 < _owned(fd) <= BUDGET or list(_stamp(before)) != receipt["stamp"]
                    or os.getxattr(fd, _OWNER) != _owner(folder, receipt["name"], fd)
                    or hashlib.file_digest(stream, "sha256").hexdigest() != receipt["digest"]):
                raise ValueError("changed quarantined diagnostic bucket")
            after = os.stat("candidate", dir_fd=hold, follow_symlinks=False)
            if _stamp(before) != _stamp(after) or before.st_ctime_ns != after.st_ctime_ns:
                raise ValueError("replaced quarantined diagnostic bucket")
            os.unlink("candidate", dir_fd=hold)
            removed = True
    if not os.path.samestat(os.fstat(hold), os.stat(private, dir_fd=folder, follow_symlinks=False)):
        raise ValueError("changed expiry directory")
    os.rmdir(private, dir_fd=folder)
    return removed


def _expire(folder, name, stream, expected, now):
    """Move the candidate out of its public name before checking and unlinking."""
    current = os.fstat(stream.fileno())
    if (os.getxattr(stream.fileno(), _OWNER) != _owner(folder, name, stream.fileno())
            or _stamp(current) != _stamp(expected) or current.st_ctime_ns != expected.st_ctime_ns
            or not os.path.samestat(current, os.stat(name, dir_fd=folder, follow_symlinks=False))):
        raise ValueError("changed diagnostic bucket")
    private = ".expiry-" + uuid4().hex
    os.mkdir(private, 0o700, dir_fd=folder)
    hold = os.open(private, os.O_DIRECTORY | _FLAGS, dir_fd=folder)
    try:
        _owned(hold)
        stream.seek(0)
        receipt = dict(directory=_identity(folder), hold=_identity(hold), name=name, private=private,
                       expired=now, stamp=_stamp(expected), digest=hashlib.file_digest(stream, "sha256").hexdigest())
        os.setxattr(hold, _OWNER, json.dumps(receipt).encode())
        os.rename(name, "candidate", src_dir_fd=folder, dst_dir_fd=hold)
        moved = os.stat("candidate", dir_fd=hold, follow_symlinks=False)
        if _stamp(moved) != _stamp(expected):
            # Restore without clobbering a new arrival. On conflict both
            # copies remain in place for inspection.
            os.link("candidate", name, src_dir_fd=hold, dst_dir_fd=folder, follow_symlinks=False)
            os.unlink("candidate", dir_fd=hold)
            os.rmdir(private, dir_fd=folder)
            raise ValueError("exchanged diagnostic bucket")
        _finish(folder, private, hold, now)
    finally:
        os.close(hold)


class _UncertainClock(ValueError):
    """A valid bucket demonstrates time moved backwards. Defer every deletion."""


def _read_bucket(stream, info, folder, name, bucket, hours, now):
    """Return a whole, authenticated bucket or none of its rows."""
    fd = stream.fileno()
    if (_owned(fd) != info.st_size or os.getxattr(fd, _OWNER) != _owner(folder, name, fd)
            or not os.path.samestat(info, os.fstat(fd))):
        raise ValueError("unowned diagnostic bucket")
    raw = stream.read(info.st_size)
    if len(raw) != info.st_size:
        raise ValueError("truncated diagnostic bucket")
    rows = []
    for line in raw.splitlines(keepends=True):
        row = json.loads(line)
        if (not isinstance(row, dict) or set(row) != _FIELDS or not line.endswith(b"\n")
                or type(row.get("captured")) is not int or row["captured"]//3600 != bucket
                or type(row.get("expires")) is not int or row["expires"] != row["captured"] + hours * 3600
                or row["solver"] not in ("fast", "solver", "other")
                or row["reason"] not in FAILURE_REASONS | {"unknown"} or not _visible(row)):
            raise ValueError("damaged example")
        if row["captured"] > now:
            raise _UncertainClock(row["captured"])
        if row["expires"] > now:
            rows.append((row, len(line)))
    after = os.stat(name, dir_fd=folder, follow_symlinks=False)
    if _stamp(info) != _stamp(after) or info.st_ctime_ns != after.st_ctime_ns:
        raise ValueError("changed diagnostic bucket")
    return rows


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
        self.deferred = self.backlog = False
        self.deferred_bytes = 0
        self._held = {}
        self.unknown = self.read_truncated = False
        self.identity = None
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
        result, remove, resume = [], [], []
        used = file_size = checked = returned = parsed = backlog_bytes = 0
        selected = set(self.selected) if self.minute == now//60 else set()
        identity = None
        incomplete = False
        if discard:
            # Skip previously rejected candidates until this bounded backlog
            # has drained. A bad file must not spend the whole next sweep.
            previous = self._held if self.backlog and current == self.hour else {}
            self._held = {}
            self.hour = current
            self.backlog = False
            self.deferred_bytes = 0
            self.unknown = False
        else:
            self.read_truncated = False
        try:
            with self._open() as folder, ExitStack() as pending, os.scandir(folder) as files:
                buckets = []
                for index, item in enumerate(files):
                    if index >= MAX_NAMES:
                        raise ValueError("diagnostic directory exceeds scan budget")
                    name = item.name
                    if discard and name in previous and not name.startswith(f"examples-v1-{current}-"):
                        self._held[name] = previous[name]
                        continue
                    if name.startswith(".expiry-"):
                        if discard:
                            if checked < SWEEP_BUCKETS:
                                resume.append(name)
                                checked += 1
                            else:
                                self.backlog = True
                        continue
                    match = _FILE.fullmatch(name)
                    if not match:
                        continue
                    bucket, hours = map(int, match.groups())
                    if bucket > current:
                        raise ValueError("uncertain clock")
                    if discard and bucket < current and bucket + hours > current:
                        continue  # Even the earliest possible capture is still live.
                    if not discard and bucket + hours < current:
                        continue  # Even the latest possible capture has expired.
                    buckets.append((bucket, hours, name))

                # Check this hour first on reads, even after hitting the
                # return cap. No deletion until all clock checks have passed.
                if discard:
                    buckets.sort(key=lambda item: item[0] + item[1])
                else:
                    buckets.sort(reverse=True)
                for bucket, hours, name in buckets:
                    size = 0
                    try:
                        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
                        if not stat.S_ISREG(info.st_mode):
                            raise ValueError("indirect diagnostic bucket")
                        size = info.st_size
                        if not 0 < size <= BUDGET:
                            raise ValueError("damaged example bucket")
                        if bucket == current:
                            used += size
                            if used > BUDGET:
                                raise _UncertainClock(now)  # Cannot check every current timestamp.
                        elif discard:
                            if checked >= SWEEP_BUCKETS:
                                self.backlog = True
                                backlog_bytes += size
                                continue
                            checked += 1
                        elif parsed + size > 2 * BUDGET:
                            self.read_truncated = True
                            continue
                        parsed += size
                        with ExitStack() as opened:
                            stream = opened.enter_context(os.fdopen(
                                os.open(name, os.O_RDONLY | _FLAGS, dir_fd=folder), "rb"))
                            rows = _read_bucket(stream, info, folder, name, bucket, hours, now)
                            if discard and not rows:
                                pending.enter_context(opened.pop_all())
                                remove.append((name, stream, info))
                    except _UncertainClock as error:
                        self.last = error.args[0]
                        raise
                    except _ERRORS:
                        self._held[name] = size
                        if bucket == current:
                            # Neither the minute selection nor remaining byte
                            # budget of an incomplete hour can be reconstructed.
                            incomplete = True
                        continue
                    if bucket == current and hours == self.hours:
                        file_size = size
                        identity = _stamp(info)
                    for row, length in rows:
                        if row["captured"]//60 == now//60:
                            selected.add((row["solver"], row["reason"]))
                        if not discard:
                            if returned + length <= BUDGET:
                                result.append(row)
                                returned += length
                            else:
                                self.read_truncated = True
                for private in resume:
                    amount = 0
                    try:
                        hold = os.open(private, os.O_DIRECTORY | _FLAGS, dir_fd=folder)
                        try:
                            with os.scandir(hold) as items:
                                for i, entry in enumerate(items):
                                    if i >= MAX_NAMES:
                                        raise ValueError("diagnostic quarantine exceeds scan budget")
                                    if entry.is_file(follow_symlinks=False):
                                        amount += entry.stat(follow_symlinks=False).st_size
                            self.counts["expired_buckets"] += int(_finish(folder, private, hold, now))
                        finally:
                            os.close(hold)
                    except _ERRORS:
                        self._held[private] = amount
                for name, stream, stamp in remove:
                    try:
                        _expire(folder, name, stream, stamp, now)
                        self.counts["expired_buckets"] += 1
                    except _ERRORS:
                        self._held[name] = stamp.st_size
                self.unknown = bool(self._held)
                held_bytes = sum(self._held.values())
                self.deferred_bytes = held_bytes + backlog_bytes if discard else max(self.deferred_bytes, held_bytes)
        except FileNotFoundError:
            if self.directory.is_symlink() or self.directory.exists():
                raise
        if discard:
            self.hour, self.used, self.file_size, self.deferred = current, BUDGET if incomplete else used, file_size, False
            self.minute, self.selected, self.identity = now//60, selected, identity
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
        try:
            if self.backlog and not self.deferred:
                self.sweep()
            if not self.hours or not failed:
                return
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
                    create = os.O_CREAT | os.O_EXCL if self.identity is None else 0
                    fd = os.open(name, _FLAGS | create | os.O_APPEND | os.O_WRONLY, 0o600, dir_fd=folder)
                    try:
                        if create:
                            os.setxattr(fd, _OWNER, _owner(folder, name, fd))
                        if (_owned(fd) != self.file_size
                                or os.getxattr(fd, _OWNER) != _owner(folder, name, fd)
                                or self.identity is not None and self.identity != _stamp(os.fstat(fd))):
                            raise ValueError("changed diagnostic bucket")
                        written = os.write(fd, raw)
                        self.counts["bytes"] += written
                        if written != len(raw):
                            raise ValueError("changed or incomplete diagnostic bucket")
                        self.identity = _stamp(os.fstat(fd))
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
                    bytes=c["bytes"], deferred_cleanup=self.deferred or self.backlog or self.unknown,
                    deferred_bytes=self.deferred_bytes, read_truncated=self.read_truncated,
                    cleanup_instruction=("Inspect attempt-samples while stopped. Preserve unknown or exchanged "
                                         "files separately before retrying cleanup."
                                         if self.unknown or self.deferred else None))
