"""Durable installation, bounded audit writes and diagnostics for stopped imports."""

import fcntl
import hashlib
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


def forecast_pins(estimate):
    """Match the protected save and installation policy without pinning mutable free space."""
    source = estimate["source"]
    return dict(run=source["run_id"], generation=source["generation"],
                source=hashlib.sha256(encode(source)).hexdigest(), build=estimate["build"],
                policy=estimate["policy"], catalog=estimate["target_revision"], layout=estimate["layout"],
                storage=estimate.get("requested_storage"), reporting=estimate["sample"].get("reporting"),
                events=estimate["sample"]["events"], inputs=estimate.get("authenticated_inputs"),
                devices={k: sorted(v["roles"]) for k, v in estimate["volumes"].items()})


class Progress:
    """Keep every timing and operator counter outside the approved receipt."""

    def __init__(self, enabled=False, *, interval=30):
        self.enabled = enabled
        self.interval = interval
        self.start = self.last = time.monotonic()
        self.phase = None
        self.samples = deque(maxlen=5)
        self.timings = Counter()
        self.nested = Counter()
        self.root = None
        self.scratch = None
        self.scratch_shards = self.shard_bytes = 0
        self.committed = 0
        self.committed_templates = 0
        self.charged = set()
        self.guard = None
        self.forecast = None
        self.expected_prefix = None
        self.role = "work"
        self.credit = 0
        self.refresh = 0.
        self.mix = None

    def load_forecast(self, estimate, resume):
        """Optional operator observations never grant space credit or alter a receipt."""
        path = os.environ.get("OEIS_MIGRATION_FORECAST")
        if not self.enabled or not path:
            return
        self.expected_prefix = None
        try:
            with open(path, "rb") as stream:
                report = json.load(stream)
            digest = report.pop("digest")
            plan = report["migration"]
            if (report["format"] != "migration-forecast/v1" or report["pins"] != forecast_pins(estimate)
                    or hashlib.sha256(encode(report)).hexdigest() != digest or plan["resumed"] is not resume):
                raise ValueError("unmatched migration forecast")
            for field in ("machine_seconds", "excluded_operator_wait", "remaining_upper_s"):
                value = plan[field]
                if field == "remaining_upper_s" and value is None and plan["unknown"]:
                    continue
                if type(value) not in (int, float) or not 0 <= value < float("inf"):
                    raise ValueError("invalid migration clocks")
            # Retain the smaller free sample and the larger reserve when the
            # stopped estimate and this attempt start with different budgets.
            for device, sample in estimate["volumes"].items():
                basis = plan["basis"][device]
                free = min(sample["free"], basis["free"])
                reserve = max(sample["reserve"], basis["reserve"])
                if reserve > basis["reserve"] or free < basis["free"]:
                    report["training"] = dict(status="unknown", reason="less space after reserve")
                    report["review"] = True
                for stage in ("conversion", "next_save"):
                    if basis[stage] is not None:
                        margin = free - reserve - basis[stage]
                        check = plan["devices"][device][stage]
                        check["remaining"] = margin
                        if margin < 0:
                            check["status"] = plan[stage] = "insufficient"
                            report["review"] = True
            self.forecast = dict(plan, training=report["training"], review=report["review"])
            self.expected_prefix = plan["completed"] if resume else None
        except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
            self.forecast = dict(remaining_upper_s=None, review=True, unknown=["missing or unmatched forecast"])

    def forecast_fields(self, elapsed):
        if self.forecast is None:
            return {}
        plan = self.forecast
        upper = plan["remaining_upper_s"]
        spent = plan.get("machine_seconds", 0)
        result = dict(operator_review=plan.get("review", True) or spent+elapsed >= 48*3600)
        if "machine_seconds" in plan:
            result.update(prior_machine_s=spent, machine_s=spent+elapsed,
                          excluded_operator_wait_s=plan["excluded_operator_wait"])
        if self.phase == "capacity":
            result["measured_forecast"] = plan
        if self.expected_prefix is not None:
            return dict(result, unknown_phases=["awaiting authenticated prefix"])
        if upper is None:
            return dict(result, unknown_phases=plan["unknown"])
        return dict(result, estimate_remaining_s=max(0, upper-elapsed), estimate_overrun_s=max(0, elapsed-upper))

    def _invalidate_forecast(self, reason):
        if self.forecast is not None:
            self.forecast.update(remaining_upper_s=None, review=True, unknown=[reason])

    def check(self, phase, size=4 << 20, *, sort=0, indivisible=None):
        if self.guard is not None:
            self.credit = 0
            # A copy with SQLite journal space is one image plus working
            # room. Do not treat the simultaneous copies as a single write.
            if indivisible is None and phase in ("final_copy", "finalize_evidence", "restore_copy"):
                indivisible = (size+1)//2
            single = size if indivisible is None else indivisible
            if sort:
                self.guard.protect(temp=sort if indivisible is None else min(sort, single))
            self.guard.protect(**{self.role: single})
            needs = {self.role: size}
            if sort:
                needs["temp"] = sort
            self.guard.check(phase, needs)

    def debit(self, phase, size):
        """Share one checked allocation across small records, refreshing at least every second."""
        if self.guard is None:
            return
        cost = 4*(4*size + 16384)
        now = time.monotonic()
        if self.credit < cost or now >= self.refresh or phase not in self.charged:
            self.charged.add(phase)
            budget = max(cost, write_budget(size))
            self.check(phase, budget)
            self.credit, self.refresh = budget, now+1
        self.credit -= cost

    def image_bytes(self):
        if self.root:
            return sum(p.stat().st_size for p in self.root.glob("current.sqlite*"))
        return 0

    def begin(self, phase, **fields):
        self.credit = 0
        if self.expected_prefix is not None and phase == "preparing_evidence":
            if self.expected_prefix != fields.get("last_committed_ordinal"):
                self._invalidate_forecast("changed restart prefix")
            self.expected_prefix = None
        if self.enabled:
            if self.phase:
                self.timings[self.phase] += time.monotonic() - self.since
            self.phase = phase
            self.last = self.since = time.monotonic()
            self.samples.clear()
            self.mix = None
            if phase == "preparing_evidence" and fields.get("last_committed_ordinal"):
                self._check_mix(fields["last_committed_ordinal"], fields)
            self.emit(**fields)

    def emit(self, **fields):
        if not self.enabled:
            return
        self.committed = fields.get("last_committed_ordinal", self.committed)
        now = self.last = time.monotonic()
        row = dict(phase=self.phase, elapsed_s=round(now-self.start, 2),
                   phase_s=round(now-self.since, 2), **self.forecast_fields(now-self.start),
                   peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, **fields)
        if self.root and self.root.is_dir():
            row["free_bytes"] = shutil.disk_usage(self.root).free
            row["work_bytes"] = self.image_bytes()
            row["sidecar_bytes"] = sum(p.stat().st_size for p in self.root.glob("current.sqlite-*"))
            if self.scratch and self.scratch.is_dir():
                files = (self.scratch/name for name in ("work.sqlite", "work.sqlite-journal",
                                                         "work.sqlite-wal", "work.sqlite-shm", "owner", "ready"))
                row["scratch_bytes"] = self.scratch_shards + sum(p.stat().st_size for p in files if p.is_file())
                row["shard_bytes"] = self.shard_bytes
            if fields.get("events"):
                total = row["work_bytes"] + row.get("scratch_bytes", 0) + row.get("shard_bytes", 0)
                row["bytes_per_event"] = round(total/fields["events"], 2)
        if self.guard:
            # Re-sample after the previous unit, including completed renames.
            self.guard.observe()
            row["devices"] = self.guard.readings()
            usage = resource.getrusage(resource.RUSAGE_SELF)
            row["cpu_s"] = round(usage.ru_utime + usage.ru_stime, 3)
        if self.nested:
            row["nested_seconds"] = {k: round(v, 3) for k, v in self.nested.items()}
        if self.timings:
            row["seconds"] = {k: round(v, 3) for k, v in self.timings.items()}
        print(json.dumps(row, sort_keys=True), file=sys.stderr, flush=True)

    def _check_mix(self, completed, fields):
        if completed and "prefix_pairs" in fields:
            mix = (fields["prefix_pairs"] / completed, fields.get("reusable", 0) / completed)
            if self.mix and any(abs(x-y) > .25*max(x,y,1e-6) for x,y in zip(self.mix, mix)):
                self.samples.clear()
                self._invalidate_forecast("changed publication mix")
            self.mix = mix

    def update(self, completed, total, *, final=False, unit="events", **fields):
        self.committed = fields.get("last_committed_ordinal", self.committed)
        self.committed_templates = fields.get("last_committed_templates", self.committed_templates)
        if not self.enabled:
            return
        self._check_mix(completed, fields)
        now = time.monotonic()
        if not final and now - self.last < self.interval:
            return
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
