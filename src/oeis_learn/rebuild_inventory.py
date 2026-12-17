"""Summarize a rebuild while keeping archive-sized indexes on disk."""

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar


active_monitor = ContextVar("rebuild_space_monitor", default=None)

from . import qualification
from .tested import encode


INLINE_INPUT_LIMIT = 1024
INPUT_STORAGE = "rebuild_inputs/v2"
WATCHED_ENTRIES = ("A055642", "A004925")


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def inventory(db, receipt, *, details=False, watched_entries=WATCHED_ENTRIES, progress=None,
              details_file=None):
    total, = db.execute("SELECT count(*) FROM inputs").fetchone()
    if details and (details_file or total > INLINE_INPUT_LIMIT):
        # The journal may live in a short-lived TemporaryDirectory. Keep the result
        # outside it, and expose a requested path only after a complete write.
        dest = Path(details_file).absolute() if details_file else None
        with tempfile.NamedTemporaryFile(dir=dest.parent if dest else None,
                prefix="oeis-inputs-", suffix=".jsonl", delete=False) as out:
            path = Path(out.name)
            checksum = hashlib.sha256()
            def emit(row):
                line = encode(row) + b"\n"
                out.write(line)
                checksum.update(line)
            try:
                result = summarize(db, receipt, total, details, watched_entries, progress, emit)
                out.flush()
                os.fsync(out.fileno())
                if dest:
                    os.link(path, dest)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        if dest:
            path.unlink()
        result["details"] = dict(path=str(dest or path), count=total, sha256=checksum.hexdigest())
        return result
    return summarize(db, receipt, total, details, watched_entries, progress, None)


def summarize(db, receipt, total, details, watched_entries, progress, emit):
    # Detailed report-only callers explicitly request the individual records.
    # Small destinations retain the original inline CLI/API response as well.
    rows = [] if not emit and (details or total <= INLINE_INPUT_LIMIT) else None
    journal_digest = hashlib.sha256()
    counts, bands, stops = Counter(), Counter(), Counter()
    coverage = Counter()
    db.execute("CREATE TEMP TABLE comparisons(key TEXT PRIMARY KEY) WITHOUT ROWID")
    representatives = 0
    by_entry = {}
    db.execute("CREATE TEMP TABLE templates(entry,structure,PRIMARY KEY(entry,structure)) WITHOUT ROWID")
    db.execute("CREATE TEMP TABLE packages(entry,rule,digest,PRIMARY KEY(entry,rule,digest)) WITHOUT ROWID")
    try:
        for identity, aid, generation, decision, data, link in db.execute("SELECT * FROM inputs ORDER BY id"):
            journal_digest.update(encode([identity, decision, link, data]))
            record = json.loads(data)
            if decision not in {"representative", "alias", "partial", "original_fallback", "unresolved"}:
                raise ValueError(f"nonfinal rebuild disposition for {identity}")
            if decision != "unresolved" and "evidence" in record:
                eligible = record["evidence"]["qualification"].get("eligible")
                if eligible is not None and (bool(link) != eligible or
                        (decision == "alias" and link == identity) or
                        (decision == "representative" and link != identity)):
                    raise ValueError(f"incomplete rebuild grouping for {identity}")
                if link and link != identity and not db.execute(
                        """SELECT 1 FROM inputs WHERE id=? AND representative=id AND entry=?
                        AND json_extract(data,'$.evidence.structure')=?""",
                        (link, aid, record["evidence"]["structure"])).fetchone():
                    raise ValueError(f"invalid rebuild winner for {identity}")
            counts[decision] += 1
            entry = None
            if aid in watched_entries:
                if aid not in by_entry:
                    by_entry[aid] = dict(original_rows=0, eligible_representatives=0,
                                         dispositions=Counter(), bands=Counter(), stop_reasons=Counter())
                entry = by_entry[aid]
                entry["original_rows"] += 1
                entry["dispositions"][decision] += 1
            d = record.get("evidence")
            if d is not None:
                q = d["qualification"]
                rewrite = d["rewrite"]
                mode = rewrite.get("coverage", {}).get("mode")
                if mode:
                    coverage[mode] += 1
                if "comparison" in rewrite:
                    key = digest([aid, record["rule"], *(rewrite.get(k) for k in
                                  ("version", "policy", "rules", "original", "proposed", "inputs"))])
                    db.execute("INSERT OR IGNORE INTO comparisons VALUES(?)", (key,))
                db.execute("INSERT OR IGNORE INTO templates VALUES(?,?)", (aid, d["structure"]))
                db.execute("INSERT OR IGNORE INTO packages VALUES(?,?,?)", (aid, record["rule"], digest(d["executable"])))
                band = q["band"] or "below-20"
                bands[band] += 1
                stops[q["stop_reason"]] += 1
                representatives += identity == link
                if entry is not None:
                    entry["bands"][band] += 1
                    entry["stop_reasons"][q["stop_reason"]] += 1
                    entry["eligible_representatives"] += identity == link
            if rows is None and not emit:
                continue
            row = dict(input=identity, entry=aid, generation=generation, disposition=decision, representative=link)
            if details and "incoming_audit" in record:
                row["incoming_audit"] = record["incoming_audit"]
            if d is None:
                row["detail"] = record["detail"]
            else:
                row.update(rewrite=d["rewrite"]["disposition"], stop_reason=q["stop_reason"], matched=q["matched"])
                if decision == "unresolved":
                    row["detail"] = q.get("detail") or q["stop_reason"]
                if details:
                    row.update(rewrite_evidence=d["rewrite"], archived_rule=record["rule"])
                    if "recorded" in record:
                        row.update({k: record[k] for k in ("recorded", "audit_id", "audit_context")})
            if decision == "unresolved":
                row.update(failure(record))
            if emit:
                emit(row)
            else:
                rows.append(row)
        for aid, entry in by_entry.items():
            for field in ("dispositions", "bands", "stop_reasons"):
                entry[field] = dict(entry[field])
            entry["canonical_templates"], = db.execute("SELECT count(*) FROM templates WHERE entry=?", (aid,)).fetchone()
            entry["distinct_fitted_programs"], = db.execute("SELECT count(*) FROM packages WHERE entry=?", (aid,)).fetchone()
        templates, = db.execute("SELECT count(*) FROM templates").fetchone()
        packages, = db.execute("SELECT count(*) FROM packages").fetchone()
        comparisons, = db.execute("SELECT count(*) FROM comparisons").fetchone()
    finally:
        db.execute("DROP TABLE comparisons")
        db.execute("DROP TABLE templates")
        db.execute("DROP TABLE packages")
    for retry in db.execute("SELECT id,data FROM retries ORDER BY id,rowid"):
        journal_digest.update(encode(retry))
    retries, = db.execute("SELECT count(*) FROM comparison_retries").fetchone()
    solved, = db.execute("SELECT count(DISTINCT entry) FROM inputs WHERE id=representative").fetchone()
    if progress:
        progress.fields["comparison_modes"] = dict(coverage)
    report = dict(sequences_solved=solved, donors=solved, unique_comparisons=comparisons,
                  unresolved=counts["unresolved"], journal_digest=journal_digest.hexdigest(),
                  comparison_retries=retries, receipt=receipt,
                  original_rows=total, canonical_templates=templates, distinct_fitted_programs=packages,
                  eligible_representatives=representatives, dispositions=dict(counts), bands=dict(bands),
                  stop_reasons=dict(stops), by_entry=by_entry)
    if rows is not None:
        report["inputs"] = rows
    if not details:
        report["input_storage"] = INPUT_STORAGE
    return report


def publish_inputs(db, journal, generation, record_audit):
    db.execute("CREATE INDEX IF NOT EXISTS rebuild_by_entry ON rebuild_inputs(generation,entry,id)")
    journal.execute("""CREATE INDEX IF NOT EXISTS inputs_publication_order
                       ON inputs(entry,(id=representative) DESC,id)""")
    journal.commit()
    for identity, aid, source_generation, decision, data, link in journal.execute("""SELECT * FROM inputs
             ORDER BY entry,(id=representative) DESC,id"""):
        record = json.loads(data)
        record["source_generation"] = source_generation
        history = [json.loads(r[0]) for r in journal.execute(
            "SELECT data FROM retries WHERE id=? ORDER BY rowid", (identity,))]
        if history:
            record["prior_attempts"] = history
        if "evidence" in record:
            field, key = record_audit(record["rule"], record["evidence"], identity == link)
            record[field] = key
        db.execute("INSERT OR REPLACE INTO rebuild_inputs VALUES(?,?,?,?,?,?)",
                   (generation, identity, aid, decision, link, qualification.encode(record)))


def publish_receipt(db, generation, receipt, report):
    summary = {k: v for k, v in report.items() if k != "inputs"}
    db.execute("INSERT OR REPLACE INTO rebuild_receipts VALUES(?,?,?)",
               (generation, qualification.encode(receipt), qualification.encode(summary)))


def conversion_chain(publication, previous):
    """Follow immutable publication identities even across renamed mounts."""
    seen, path = set(), []
    while publication:
        identity = tuple(publication[k] for k in ("run_id", "generation", "checkpoint_digest"))
        if identity in seen:
            raise ValueError("cycle in conversion history")
        path.append(publication)
        seen.add(identity)
        publication = previous(publication)
    yield from reversed(path)


def resolve_history(rewrite, roots, *, readers=None):
    """Resolve only the referenced origin. Never match a later visit by entry."""
    import sqlite3
    from . import compact

    seen = set()
    while rewrite and "history_ref" in rewrite:
        key = rewrite["history_ref"]
        if key in seen:
            raise ValueError(f"cycle in rewrite history {key}")
        seen.add(key)
        problems = []
        for root in dict.fromkeys(roots):
            try:
                record = compact.expand(rewrite, [root], timeout=0.25, readers=readers)
                if any(k in rewrite and rewrite[k] != record.get(k) for k in ("version", "disposition")):
                    raise ValueError("inconsistent comparison metadata")
            except compact.HistoryUnavailable:
                continue
            except sqlite3.OperationalError as exc:
                cause = "busy" if getattr(exc, "sqlite_errorcode", None) in (
                    sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) else "unreadable"
                problems.append(f"{cause} {root}: {exc}")
            except (ValueError, sqlite3.DatabaseError, TypeError, KeyError) as exc:
                problems.append(f"corrupt {root}: {exc}")
            else:
                rewrite = record
                break
        else:
            raise ValueError(f"rewrite history {key}: " + (" / ".join(problems) or "missing key"))
    return rewrite


def preflight(planned):
    """Charge simultaneously live files to the underlying devices, including shared roots."""
    needed = Counter()
    locations = {}
    for component, (path, estimate) in planned.items():
        location = Path(path)
        while not location.exists():
            location = location.parent
        device = str(location.stat().st_dev)
        needed[device] += estimate
        locations[component] = (location, device)
    for component, (location, device) in locations.items():
        if shutil.disk_usage(location).free < needed[device]:
            raise OSError(f"insufficient {component} space at {location}, need {needed[device]} bytes on volume {device}")
    return dict(needed)


def sqlite_temp():
    # Unix SQLite VFS preference order. Runtime fd sampling uses the actual
    # device even for a build with a different private temporary directory.
    for name in (os.getenv("SQLITE_TMPDIR"), os.getenv("TMPDIR"), "/var/tmp", "/usr/tmp", "/tmp", "."):
        if name and Path(name).is_dir() and os.access(name, os.W_OK | os.X_OK):
            return Path(name)
    raise OSError("no writable SQLite temporary directory")


def allocated(roots):
    """Allocated blocks by device, counting shared inodes once, including WAL."""
    from pathlib import Path
    sizes = Counter()
    seen = set()
    for root in roots:
        if root is None:
            continue
        root = Path(root)
        for path in (root.rglob("*") if root.is_dir() else [root]):
            try:
                stat = path.lstat()
            except FileNotFoundError:
                continue
            key = stat.st_dev, stat.st_ino
            if key not in seen:
                sizes[str(stat.st_dev)] += stat.st_blocks * 512
                seen.add(key)
    # SQLite unlinks its temporary sort files on Linux while they are open.
    descriptors = Path("/proc/self/fd")
    if descriptors.is_dir():
        for fd in descriptors.iterdir():
            try:
                name = fd.readlink().name
                if not (name.startswith(("etilqs_", "oeis-checkpoint-"))
                        or name.endswith(" (deleted)") and name.startswith(("#", "tmp"))):
                    continue
                stat = fd.stat()
            except OSError:
                continue
            key = stat.st_dev, stat.st_ino
            if key not in seen:
                sizes[str(stat.st_dev)] += stat.st_blocks * 512
                seen.add(key)
    return sizes


class Progress:
    """Measure private rebuild files without walking the live archive."""
    def __init__(self, emit=None, *, max_bytes=None):
        import time
        self.clock = time.monotonic
        self.start = self.since = self.clock()
        self.stage = "preflight"
        self.roots = ()
        self.times = Counter()
        self.worker_times = Counter()
        self.cache = Counter()
        self.peak = Counter()
        self.fields = {}
        self.emit = emit
        self.max_bytes = max_bytes
        self.periodic = Counter()

    def sample(self):
        self.peak |= allocated(self.roots)
        self.peak |= self.periodic.copy()

    def check(self):
        self.sample()
        if self.max_bytes is not None and sum(self.peak.values()) > self.max_bytes:
            raise ValueError("rebuild peak space budget exceeded")

    @contextmanager
    def watch(self, db=None):
        """Observe SQLite sorts before the statement releases its temporary fds."""
        token = active_monitor.set(self)
        def during_sql():
            if allocated(()):
                self.sample()
            return 0
        from threading import Event, Thread
        stop = Event()
        periodic = self.periodic
        def observe():
            while not stop.wait(.2):
                for device, size in allocated(self.roots).items():
                    periodic[device] = max(periodic[device], size)
        thread = Thread(target=observe, daemon=True)
        if db is not None:
            db.set_progress_handler(during_sql, 8192)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
            self.peak |= periodic
            if db is not None:
                db.set_progress_handler(None, 0)
            active_monitor.reset(token)

    def __call__(self, stage, **fields):
        now = self.clock()
        self.times[self.stage] += now - self.since
        self.since = now
        self.stage = stage
        self.check()
        self.fields.update(fields)
        if self.emit:
            self.emit(dict(stage=stage, **self.summary()))

    def summary(self):
        elapsed = self.clock() - self.start
        remaining = max(0, self.fields.get("total", 0) - self.fields.get("processed", 0))
        remaining += self.fields.get("repairs", 0)
        count = self.fields.get("evaluated", 0)
        rate = count / max(1e-6, self.times["evaluating"])
        return dict(self.fields, elapsed_seconds=elapsed, stage_seconds=dict(self.times),
                    evaluator_seconds=dict(self.worker_times), cache=dict(self.cache),
                    remaining=remaining, originals_per_second=rate,
                    remaining_seconds=remaining / rate if rate else (None if remaining else 0),
                    peak_extra_bytes=dict(self.peak))


def failure(record):
    verdict = record.get("evidence", {}).get("qualification", {})
    cause = verdict.get("stop_reason") or "original_unavailable"
    return dict(cause=cause, detail=record.get("detail") or verdict.get("detail") or cause,
                history_ref=record.get("history_ref"), retry_required=True)


def selection_report(journal, directory, report):
    """Keep large affected lists outside the checkpoint and CLI response."""
    stream = hashlib.sha256()
    path = directory / "selections.jsonl"
    pending = path.with_suffix(".pending")
    with pending.open("wb") as out:
        for record in journal.execute("""SELECT id,entry,decision,representative,
                CASE WHEN decision='unresolved' THEN data END,
                EXISTS(SELECT 1 FROM comparison_retries WHERE id=inputs.id) FROM inputs ORDER BY id"""):
            identity, entry, decision, winner, raw, pending_retry = record
            row = dict(input=identity, entry=entry, disposition=decision, winner=winner, pending=pending_retry)
            if raw:
                row.update(failure(json.loads(raw)))
            line = encode(row) + b"\n"
            stream.update(line)
            out.write(line)
    pending.replace(path)
    return dict(path=str(path), count=report["original_rows"], sha256=stream.hexdigest())


def maintenance_inputs(archive, batch, *, start=0, history=None):
    """Stream the actual fitted winners in their verified training order.

    discovery_members identifies the first admission. A later binding can win
    without changing that row. Resolve the winning audit directly in bounded SQL
    batches and verify its canonical bytes, rank and training slot.
    """
    from itertools import batched, islice
    from .state import ArchivedEvidence
    from . import _native

    current = archive.representatives
    total = archive.verified_structures
    if not archive.compact or len(current) != total or not 0 <= start <= total:
        raise ValueError("invalid maintenance membership or cursor")
    assets = ArchivedEvidence(archive.db, None)
    guest = bytes(_native.guest_bytes())
    check = qualification.index_validator()
    for chunk in batched(islice(current.items(), start, None), batch):
        keys = [rank[-1] for _, rank in chunk]
        found = archive.db.execute("SELECT * FROM qualification_audits WHERE id IN (" +
                                   ",".join("?" for _ in keys) + ")", keys)
        rows = {r[0]: qualification.AuditRow(*r) for r in found}
        jobs = []
        for (entry, structure), rank in chunk:
            audit = rows.pop(rank[-1], None)
            if audit is None or (audit.entry, audit.structure) != (entry, structure) or audit.generation > archive.generation:
                raise ValueError(f"missing or stale winning audit for {entry}")
            data = qualification.read_record(audit, archive.revision, index_check=check)
            if history and data.get("rewrite"):
                directories, readers = history
                resolve_history(data["rewrite"], directories, readers=readers)
            prompt, target, held = archive.examples[entry][structure]
            q = data["qualification"]
            if (qualification.preference(data, audit.id) != tuple(rank) or not qualification.active_eligible(q)
                    or tuple(map(tuple, data["prompt"])) != prompt or tuple(data["target"]) != target
                    or q["held_out"] != held or assets.assets(audit.rule)[1] != guest):
                raise ValueError(f"winning audit does not match training input {audit.id}")
            start += 1
            jobs.append(dict(ordinal=start, audit=audit.id, generation=audit.generation,
                             entry=entry, structure=structure, assignment=data["assignment"],
                             origin=data.get("origin"), prompt=data["prompt"], source=q["source_id"],
                             rule=audit.rule, rewrite=data.get("rewrite")))
        yield jobs
