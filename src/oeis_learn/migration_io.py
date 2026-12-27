"""Durable installation, bounded audit writes and diagnostics for stopped imports."""

import fcntl
import json
import os
import resource
import shutil
import sqlite3
import sys
import time
from collections import Counter, deque
from contextlib import contextmanager
from itertools import chain

from .migration_capacity import write_budget
from .tested import encode


@contextmanager
def locked_directory(path, *, shared=False):
    """Keep the parent locked through the last rename and directory fsync."""
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        yield directory
    finally:
        os.close(directory)


def write_marker(path, report):
    with path.open("xb") as out:
        out.write(encode(report))
        out.flush()
        os.fsync(out.fileno())


class Progress:
    """Keep every timing and operator counter outside the approved receipt."""

    def __init__(self, enabled=False, *, interval=30):
        self.enabled = enabled
        self.interval = interval
        self.start = self.last = time.monotonic()
        self.phase = None
        self.samples = deque(maxlen=5)
        self.timings = Counter()
        self.root = None
        self.scratch = None
        self.guard = None
        self.forecast = None
        self.role = "work"
        self.mix = None

    def forecast_fields(self, elapsed):
        if self.forecast is None:
            return {}
        upper = self.forecast["remaining_upper_s"]
        if upper is None:
            return dict(unknown_phases=self.forecast["unknown"])
        return dict(estimate_remaining_s=max(0, upper-elapsed), estimate_overrun_s=max(0, elapsed-upper))

    def check(self, phase, size=4 << 20, *, sort=0):
        if self.guard is not None:
            needs = {self.role: size}
            if sort:
                needs["temp"] = sort
            self.guard.check(phase, needs)

    def image_bytes(self):
        if self.root:
            return sum(p.stat().st_size for p in self.root.glob("current.sqlite*"))
        return 0

    def begin(self, phase, **fields):
        if self.enabled:
            if self.phase:
                self.timings[self.phase] += time.monotonic() - self.since
            self.phase = phase
            self.last = self.since = time.monotonic()
            self.samples.clear()
            self.mix = None
            self.emit(**fields)

    def emit(self, **fields):
        if not self.enabled:
            return
        now = self.last = time.monotonic()
        row = dict(phase=self.phase, elapsed_s=round(now-self.start, 2),
                   phase_s=round(now-self.since, 2), **self.forecast_fields(now-self.start),
                   peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, **fields)
        if self.root and self.root.is_dir():
            row["free_bytes"] = shutil.disk_usage(self.root).free
            row["work_bytes"] = self.image_bytes()
            row["sidecar_bytes"] = sum(p.stat().st_size for p in self.root.glob("current.sqlite-*"))
            if self.scratch and self.scratch.is_dir():
                row["scratch_bytes"] = sum(p.stat().st_size for p in self.scratch.iterdir() if p.is_file())
                row["shard_bytes"] = sum(p.stat().st_size for p in (self.root/"shards").glob("*.parquet"))
            if fields.get("events"):
                total = row["work_bytes"] + row.get("scratch_bytes", 0) + row.get("shard_bytes", 0)
                row["bytes_per_event"] = round(total/fields["events"], 2)
        if self.guard:
            # Re-sample after the previous unit, including completed renames.
            self.guard.observe()
            row["devices"] = self.guard.readings()
            usage = resource.getrusage(resource.RUSAGE_SELF)
            row["cpu_s"] = round(usage.ru_utime + usage.ru_stime, 3)
        if self.timings:
            row["seconds"] = {k: round(v, 3) for k, v in self.timings.items()}
        print(json.dumps(row, sort_keys=True), file=sys.stderr, flush=True)

    def update(self, completed, total, *, final=False, unit="events", **fields):
        if not self.enabled:
            return
        now = time.monotonic()
        if not final and now - self.last < self.interval:
            return
        if completed and "prefix_pairs" in fields:
            mix = (fields["prefix_pairs"] / completed, fields.get("reusable", 0) / completed)
            if self.mix and any(abs(x-y) > .25*max(x,y,1e-6) for x,y in zip(self.mix, mix)):
                self.samples.clear()
            self.mix = mix
        if self.samples and total is not None and total > completed:
            start, previous = self.samples[0]
            rate = (completed - previous) / max(now - start, 1e-9)
            fields[unit + "_per_s"] = round(rate, 2)
            if rate > 0 and len(self.samples) >= 2:
                t, count = self.samples[-1]
                recent = (completed - count) / max(now - t, 1e-9)
                if 0.5 * rate <= recent <= 1.5 * rate:
                    fields["phase_eta_s"] = round((total - completed) / rate)
        self.samples.append((now, completed))
        self.emit(**{unit: completed, "total_" + unit: total}, **fields)


class AuditWriter:
    """Keep audit rowids in source order and links behind their parent rows."""

    def __init__(self, db, *, append, limit=64, budget=4 << 20, progress=None):
        self.progress = progress
        self.db = db
        self.append = append and not db.execute("SELECT 1 FROM recipient_verdicts LIMIT 1").fetchone()
        self.limit = min(limit, db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER) // 10)
        if self.limit < 1:
            raise ValueError("SQLite variable limit too low for an audit")
        self.budget = budget
        self.size = 0
        self.rows = []
        self.links = []

    def publish(self, publisher, prepared, entry, *, proof=None, occurrence=None):
        # A duplicate may need the previous attestation link while resolving
        # conflicting evidence. A withdrawal ends the append-only invariant.
        if self.db.execute("SELECT 1 FROM recipient_verdicts WHERE entry=? AND evaluation=?",
                           (entry, prepared["evaluation"])).fetchone():
            self.flush()
            verdict = publisher._publish(prepared, (), occurrence=occurrence)[entry]
            if self.db.execute("SELECT 1 FROM membership_events WHERE verdict=? AND kind='withdrawal'",
                               (verdict,)).fetchone():
                self.append = False
            return verdict
        if self.append:
            check = prepared["checks"][entry]
            # A new proof of the same authenticated end cannot change the
            # entry's band. Leave the fast path on any exception to that rule.
            prior = self.db.execute("""SELECT json_extract(v.result,'$.matched')
                FROM current_examples c JOIN recipient_verdicts v ON v.id=c.verdict
                WHERE c.entry=? LIMIT 1""", (entry,)).fetchone()
            if not check["eligible"] or not check["source_end"] or prior and prior != (check["matched"],):
                self.append = False
        return publisher._publish(prepared, (), append=self.append, proof=proof, occurrence=occurrence)[entry]

    def add(self, fields, link):
        size = sum(len(v.encode()) if isinstance(v, str) else 8 for v in (*fields, *(link or ())))
        if self.size + size > self.budget:
            self.flush()
        self.rows.append(fields)
        self.size += size
        if link:
            self.links.append(link)
        if len(self.rows) >= self.limit or self.size >= self.budget:
            self.flush()

    def flush(self):
        if self.rows and self.progress:
            self.progress.check("audit_rows", write_budget(self.size, len(self.rows)))
        for table, rows in (("historical_audits", self.rows), ("attested_links", self.links)):
            if rows:
                params = "(" + ",".join("?" * len(rows[0])) + ")"
                values = ",".join([params] * len(rows))
                self.db.execute(f"INSERT INTO {table} VALUES {values}", tuple(chain.from_iterable(rows)))
                rows.clear()
        self.size = 0
