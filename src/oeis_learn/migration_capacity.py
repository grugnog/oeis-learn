"""Read-only migration sizing and live free-space checks, outside approval identity."""

from collections import Counter, defaultdict
from contextlib import ExitStack, closing
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time

MIB = 1 << 20
CHUNK = 4 * MIB
# Post-install working set only. The staged image transfer uses a DELETE
# journal for the small bootstrap database, then restores the live WAL.
WORKING_SIDECARS = 98_304


def parent(path):
    path = Path(path).resolve()
    while not path.exists():
        path = path.parent
    if not path.is_dir():
        raise ValueError("capacity path is not a directory")
    return path


def available(path):
    return shutil.disk_usage(path).free


def coexist(devices, phases):
    """Add concurrent allocations, never sequential copies or renames."""
    result = defaultdict(Counter)
    for phase, needs in phases.items():
        for role, size in needs.items():
            result[devices[role]][phase] += size
    return {key: dict(value) for key, value in result.items()}


def verdict(lower, upper, remaining):
    if lower > remaining:
        return "insufficient"
    if upper is None or upper > remaining:
        return "unknown"
    return "fit"


def horizon(remaining, rotation, growth_per_hour, *, hours=24, burst=0):
    margin = remaining - rotation - burst
    crossing = None
    if margin < 0:
        status, crossing = "insufficient", 0
    elif (growth_per_hour is None or not math.isfinite(growth_per_hour) or growth_per_hour <= 0
          or hours is None or not math.isfinite(hours) or hours <= 0):
        status = "unknown"
    else:
        crossing = margin / growth_per_hour
        status = "fit" if hours <= crossing else "insufficient"
    return dict(status=status, crossing_hours=crossing, hours=hours,
                growth_per_hour=growth_per_hour, rotation=rotation, burst=burst)


# Required machine work from opening the stopped source to the first usable save.
IMPORT_PHASES = ("authentication", "catalog", "publication", "templates", "indexes",
                 "reconciliation", "sealing", "installation", "cold_restore")


def direct_forecast(phases, *, spent=0, resumed=False, excluded_operator_wait=0):
    """Observed ranges are planning information only. Include every residual phase."""
    def valid(value):
        return type(value) in (int, float) and 0 <= value < math.inf

    def bounds(values):
        if not values or not all(valid(v) and v > 0 for v in values):
            raise ValueError("missing observations")
        return min(values), max(values)

    def remaining(row):
        if row.get("complete") is True:
            return (0, 0)
        if "seconds" in row:
            return bounds(row["seconds"])
        units = row["total"] - row["completed"]
        if not valid(row["total"]) or not valid(row["completed"]) or units < 0:
            raise ValueError("invalid remaining work")
        slow, fast = bounds(row["early"])
        late_slow, late_fast = bounds(row["late"])
        return units / max(fast, late_fast), units / min(slow, late_slow)

    missing = []
    estimates = {}
    if not valid(spent) or not valid(excluded_operator_wait) or type(resumed) is not bool:
        raise ValueError("invalid import clocks")
    for phase in sorted(set(IMPORT_PHASES) | phases.keys()):
        try:
            lo, hi = remaining(phases[phase])
            if not valid(lo) or not valid(hi):
                raise ValueError("unbounded duration")
            estimates[phase] = (lo, hi)
        except (TypeError, ValueError, KeyError, OverflowError, AttributeError):
            missing.append(phase)
    lower, upper = (sum(v[i] for v in estimates.values()) for i in range(2))
    if not missing and not valid(spent+upper):
        missing.append("total")
    return dict(lower_hours=None if missing else (spent+lower)/3600,
                upper_hours=None if missing else (spent+upper)/3600,
                remaining_upper_s=None if missing else upper, remaining_ranges_s=estimates,
                unknown=missing, machine_seconds=spent, excluded_operator_wait=excluded_operator_wait,
                resumed=resumed, review=bool(missing) or spent+upper >= 48*3600)


class Guard:
    """Capture free space once. Later checks cannot ratchet the reserve down."""

    def __init__(self, paths, *, outstanding=CHUNK, reserve=0):
        if reserve < 0:
            raise ValueError("negative space reserve")
        self._persist = None
        self.paths, self.devices, self.volumes = {}, {}, {}
        for role, path in paths.items():
            path = parent(path)
            device = str(path.stat().st_dev)
            self.devices[role] = device
            self.paths[device] = path
            if device not in self.volumes:
                free = available(path)
                self.volumes[device] = dict(initial_free=free, minimum_free=free, free=free,
                                            reserve=max((free + 9)//10, 2*outstanding, reserve), roles=[])
            self.volumes[device]["roles"].append(role)

    def retain(self, floors):
        """A volume can be shared by multiple roles. Reserve its maximum once."""
        if (not isinstance(floors, dict) or set(floors) != set(self.volumes)
                or any(type(n) is not int or n < 0 for n in floors.values())):
            raise ValueError("changed reserve devices or invalid preflight reserve")
        for device, size in floors.items():
            v = self.volumes[device]
            v["reserve"] = max(v["reserve"], size)

    def bind(self, path, identity, *, required=False):
        """Persist the highest observed floors independently of scientific results."""
        from .tested import encode
        from .state import fsync_directory
        import fcntl

        def observe_floor():
            with ExitStack() as stack:
                previous = None
                if os.path.lexists(path):
                    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
                        raise ValueError("indirect migration reserve")
                    # The parent can already be locked for publication.
                    # Serialize concurrent raises on the observed record.
                    opened = stack.enter_context(os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb"))
                    fcntl.flock(opened, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if not os.path.samestat(path.lstat(), os.fstat(opened.fileno())):
                        raise ValueError("replaced migration reserve")
                    raw = opened.read()
                    record = json.loads(raw)
                    if (not isinstance(record, dict) or record.get("owner") != identity
                            or record.get("digest") != hashlib.sha256(encode([identity, record.get("floors")])).hexdigest()):
                        raise ValueError("stale migration reserve record")
                    previous = record["floors"]
                    self.retain(previous)
                elif required or self._persist is not None:
                    raise ValueError("missing migration reserve record")
                values = {key: row["reserve"] for key, row in self.volumes.items()}
                if previous == values:
                    return
                record = dict(owner=identity, floors=values,
                              digest=hashlib.sha256(encode([identity, values])).hexdigest())
                with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                    temp = Path(folder)/"reserve"
                    with temp.open("xb") as f:
                        f.write(encode(record))
                        f.flush()
                        os.fsync(f.fileno())
                    if previous is None:
                        os.link(temp, path)
                    else:
                        os.replace(temp, path)
                fsync_directory(path.parent)
        observe_floor()
        self._persist = observe_floor

    def protect(self, **writes):
        """Raise the floor for an indivisible image, spool, pack or sort run."""
        changed = False
        for role, size in writes.items():
            volume = self.volumes[self.devices[role]]
            volume["outstanding"] = max(volume.get("outstanding", 0), size)
            if volume["reserve"] < 2*size:
                volume["reserve"] = 2*size
                changed = True
        if changed and self._persist:
            self._persist()

    def check(self, phase, needs):
        by_device = coexist(self.devices, {phase: needs})
        for device, amounts in by_device.items():
            size = amounts[phase]
            volume = self.volumes[device]
            free = available(self.paths[device])
            volume.update(free=free, minimum_free=min(volume["minimum_free"], free))
            reserve = volume["reserve"]
            if free - reserve < size:
                raise ValueError(f"insufficient space on device {device} during {phase}, "
                                 f"need {size} additional bytes plus {reserve} reserve, "
                                 f"{free} free. Free space or choose another volume and retry.")

    def observe(self):
        for device, path in self.paths.items():
            volume = self.volumes[device]
            free = available(path)
            volume.update(free=free, minimum_free=min(volume["minimum_free"], free))

    def readings(self):
        return {device: dict(free_bytes=v["free"], reserve_bytes=v["reserve"],
                             margin_bytes=v["free"]-v["reserve"], minimum_free_bytes=v["minimum_free"],
                             peak_device_delta_bytes=v["initial_free"]-v["minimum_free"])
                for device, v in self.volumes.items()}


def scratch_paths(*pinned):
    temp = Path(tempfile.gettempdir()).resolve()
    sort = Path(os.environ.get("SQLITE_TMPDIR") or os.environ.get("TMPDIR") or temp).resolve()
    for path in (sort, temp):
        if not path.is_dir() or not os.access(path, os.W_OK | os.X_OK):
            raise ValueError("unusable migration scratch directory")
        if any(path.is_relative_to(Path(p).resolve()) for p in pinned if p):
            raise ValueError("migration scratch overlaps pinned inputs")
    return temp, sort


def guard_for(root, catalog, destination, stage, reserve=0, previous=None):
    temp, sort = scratch_paths(root, catalog, previous, stage, destination)
    return Guard(dict(source=root, catalog=catalog, work=destination.parent,
                      stage=stage.parent if stage else destination.parent,
                      preview=stage.parent if stage else temp, temp=sort, python_temp=temp), reserve=reserve)


def learner_size(source):
    # The checkpoint is a digest-named file after migration, possibly the
    # independent review replica. Scoring exports are not optimizer bundles.
    return max(((source.root / name).stat().st_size for name, digest in source.assets.items()
                if digest == source.receipt["checkpoint_digest"]), default=0)


def write_budget(payload, rows=1):
    # Allow space for live records, secondary projections and page splits
    # plus a simultaneous WAL copy. Recheck free space before each batch.
    return max(CHUNK, 2 * (4 * payload + 16384 * rows))


def window_ids(db, table, width):
    """Three B-tree seeks. Gaps and a very sparse last window are allowed."""
    if table not in {"clean_events", "historical_audits", "recipient_verdicts"} or width <= 0:
        raise ValueError("invalid sampling request")
    low, = db.execute(f"SELECT min(rowid) FROM {table}").fetchone()
    if low is None:
        return []
    high, = db.execute(f"SELECT max(rowid) FROM {table}").fetchone()
    ids = set()
    for op, value, order in ((">=", low, "ASC"), (">=", (low+high)//2, "ASC"), ("<=", high, "DESC")):
        ids.update(row[0] for row in db.execute(
            f"SELECT rowid FROM {table} WHERE rowid {op} ? ORDER BY rowid {order} LIMIT ?", (value, width)))
    return sorted(ids)


def blockers(source):
    """Only definite activation constraints. Never clear queues in a diagnostic."""
    result = Counter()
    if source.publisher:
        if n := source.receipt.get("outstanding_requests"):
            result["drain_or_cancel_requests"] = n
        tables = {r[0] for r in source.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "review_items" in tables:
            n, = source.db.execute("SELECT count(*) FROM review_items WHERE state IN ('sent','queued')").fetchone()
            if n:
                result["drain_or_cancel_review"] = n
        for table in ("work_items", "visible_delivery", "visible_order"):
            if table in tables:
                n, = source.db.execute(f"SELECT count(*) FROM {table}").fetchone()
                if n:
                    result[f"drain_{table}"] = n
    for stage, job in source.bundle.get("pending_search", {}).get("jobs", ()):
        if job.get("compare_rewrites") or job.get("rewrite_fallback") is not None:
            result["drain_rewrite_comparisons"] += 1
        if stage not in ("fast", "solver", "visible", "admit", "cross_admit"):
            result[f"drain_{stage}"] += 1
    loops = getattr(source, "loop_probes", None)
    if loops is not None:
        pending = loops["waiting"] + loops["dispatched"]
        if pending and not loops["retired"]:
            result["drain_loop_probes"] = pending
    elif source.bundle.get("loop_pool"):
        # Never retire a queue that was not authenticated by the format-6 reader.
        result["drain_loop_probes"] = max(1, len(source.bundle["loop_pool"]["records"]))
    return dict(result)


def image_size(db):
    return db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]


def audit_count(db):
    """Count one row per admission without joining every payload profile."""
    table = "audit_events" if db.execute(
        "SELECT 1 FROM sqlite_schema WHERE name='audit_events' AND type='table'").fetchone() else "historical_audits"
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def live_count(source):
    from . import _native
    from .novelty import template_cut

    cut = source.db, source.receipt["generation"], template_cut(source.db)
    cached = getattr(source, "_live_count", None)
    if cached is None or cached[:3] != cut:
        cached = source._live_count = (*cut, _native.live_occurrences(source.db))
    return cached[3]


def _sample(source, width=32, *, scratch_dir=None, compact=False, prior=None):
    """Measure lengths through normalized references. Never materialize a large blob."""
    db = source.db
    rows, strata, layouts, entries = [], Counter(), set(), Counter()
    total = 0
    generation = source.receipt["generation"]
    from .novelty import template_cut

    census = getattr(source, "template_census", None)
    if prior is not None:
        templates, template_bytes = prior["templates"], prior["template_bytes"]
    elif census and census[0] is db and census[1] == generation and census[2] == template_cut(db):
        templates, template_bytes = census[3]
    elif db.execute("SELECT 1 FROM sqlite_schema WHERE name='template_keys' AND type='table'").fetchone():
        templates, template_bytes = db.execute("""SELECT count(*),coalesce(sum(length(CAST(p.name AS BLOB))
                + CASE WHEN typeof(k.key)='blob' THEN 64 ELSE length(CAST(k.key AS BLOB)) END),0)
                FROM template_keys k JOIN template_periods p ON p.id=k.period
                WHERE k.generation<=?""", (generation,)).fetchone()
    else:
        templates, template_bytes = db.execute("""SELECT count(*),coalesce(sum(
            length(CAST(period AS BLOB)) + length(CAST(digest AS BLOB))),0)
            FROM proposal_templates WHERE generation<=?""", (generation,)).fetchone()
    lineage = origin_bytes = unknown_layouts = missing_history = live_links = 0
    origins, results = Counter(), Counter()
    if source.publisher:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        for table, body in (("historical_audits", "data"), ("recipient_verdicts", "result")):
            if table not in tables:
                continue
            if table == "historical_audits":
                total += (prior["events"] - prior["live_origin_recipient_links"]
                          if prior is not None else audit_count(db))
            else:
                live_links = live_count(source)
                total += live_links
            for key in window_ids(db, table, width):
                if table == "recipient_verdicts" and not db.execute("""SELECT 1 FROM recipient_verdicts v
                       JOIN fitted_proposals p ON p.evaluation=v.evaluation
                       JOIN origin_summary a ON a.proposal=p.id
                       WHERE v.rowid=? AND a.solver!='reattest' LIMIT 1""", (key,)).fetchone():
                    continue
                # A later catalog activation expands the indexed original. Charge
                # the recorded logical length, not the small review projection.
                length = ("logical_bytes" if table == "historical_audits" and "evidence_inventory" in tables
                          else f"length(CAST({body} AS BLOB))")
                relation = db.publication_tables()[2] if table == "recipient_verdicts" else table
                entry, size = db.execute(f"SELECT entry,{length} FROM {relation} WHERE rowid=?", (key,)).fetchone()
                rows.append(size)
                entries[entry] += 1
                strata[table] += 1
    else:
        if prior is None:
            total, = db.execute("SELECT count(*) FROM clean_events WHERE generation<=?", (generation,)).fetchone()
        else:
            total = prior["events"]
        keys = set(window_ids(db, "clean_events", width))
        # Add generation endpoints with two indexed seeks, including sparse
        # tails between the global windows. This is still not a random survey.
        if total > len(keys):
            for n in range(1, generation+1):
                for order in ("ASC", "DESC"):
                    keys.update(r[0] for r in db.execute(f"""SELECT rowid FROM clean_events
                        INDEXED BY clean_event_order WHERE generation=? ORDER BY rowid {order} LIMIT 1""", (n,)))
        keys = sorted(keys)
        for key in keys:
            row = db.execute("""SELECT e.generation,e.entry,e.representative,length(CAST(e.extra AS BLOB)),
                    r.stop_reason,e.result,p.structure,p.wasm,p.assignment,p.literals,p.target,r.prompt,r.verdict
                    FROM clean_events e LEFT JOIN clean_results r ON e.result=r.id
                    LEFT JOIN clean_programs p ON p.id=r.program WHERE e.rowid=?""", (key,)).fetchone()
            gen, entry, representative, extra, reason, result, *refs = row
            if gen > generation:
                continue
            results[result] += 1
            sizes = dict(db.execute("SELECT id,length(CAST(value AS BLOB)) FROM clean_objects "
                                    "WHERE id IN (?,?,?,?,?,?,?)", refs))
            if not set(refs).issubset(sizes):
                raise ValueError("missing object in capacity sample")
            # Keep the position order and signs. A WASM or verdict id
            # changes independently of the layout it refers to.
            positions, = db.execute("""SELECT CASE WHEN length(CAST(value AS BLOB))<=?
                      THEN json_extract(value,'$.checked_indices') END
                      FROM clean_objects WHERE id=?""", (MIB, refs[-1])).fetchone()
            if positions is None:
                unknown_layouts += 1
            else:
                layouts.add(hashlib.sha256(positions.encode()).digest())
            origin, key_ref = db.execute("""SELECT CASE WHEN length(CAST(extra AS BLOB))<=?
                THEN json_extract(extra,'$.origin') END,
                json_extract(extra,'$.rewrite.history_ref') FROM clean_events WHERE rowid=?""", (MIB, key)).fetchone()
            if origin:
                origins[hashlib.sha256(origin.encode()).digest()] += 1
                origin_bytes += len(origin.encode())
            seen = set()
            expanded = 0
            while key_ref:
                if key_ref in seen:
                    raise ValueError("cycle in sampled history")
                seen.add(key_ref)
                history = source.history and source.history.execute("""SELECT length(CAST(data AS BLOB)),
                    json_extract(CAST(data AS TEXT),'$.history_ref') FROM rewrites WHERE id=?""", (key_ref,)).fetchone()
                if not history:
                    missing_history += 1
                    break
                expanded, key_ref = history
            lineage += expanded
            size = extra + expanded + sum(sizes[r] for r in refs)
            rows.append(size)
            entries[entry] += 1
            strata[f"{gen}/{reason}/{representative}/{size.bit_length()}"] += 1
    dry = {} if compact else _dry_audit(rows, scratch_dir)
    coverage = dict(total_generations=generation, remaining_events=total-len(rows),
                    method="sparse rowid windows" if source.publisher else "rowid windows and generation endpoints",
                    generations_seen=None if source.publisher else len({k.split("/")[0] for k in strata}),
                    largest_unseen=None, population_bound=None)
    return dict(events=total, coverage=coverage, sampled=len(rows), distinct_layouts=len(layouts) if not source.publisher else None,
                sampled_results=len(results) if not source.publisher else None,
                max_result_fanout=max(results.values(), default=0),
                unknown_layouts=unknown_layouts, strata=dict(strata), expanded_history_bytes=lineage,
                missing_history=missing_history, templates=templates, template_bytes=template_bytes,
                origin_bytes=origin_bytes, max_origin_fanout=max(origins.values(), default=0),
                live_origin_recipient_links=live_links,
                largest=max(rows, default=0), mean=math.ceil(sum(rows)/max(1, len(rows))),
                max_entry_fanout=max(entries.values(), default=0), source_image_bytes=image_size(db), **dry,
                windows=["early", "middle", "late"], unseen=max(0, total-len(rows)))


def _dry_audit(rows, scratch_dir):
    # Dry page write using actual audit DDL and indexes. Cap each surrogate
    # payload to keep this diagnostic bounded even for adversarial lengths.
    from .migration import create_history, _history_indexes
    with ExitStack() as stack:
        location = ":memory:"
        if scratch_dir is not None:
            location = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=scratch_dir))) / "dry.sqlite"
        scratch = stack.enter_context(closing(sqlite3.connect(location)))
        scratch.execute("PRAGMA max_page_count=8192")
        if scratch_dir is not None:
            scratch.execute("PRAGMA journal_mode=WAL")
            scratch.execute("PRAGMA wal_autocheckpoint=0")
        create_history(scratch, defer=True)
        empty = image_size(scratch)
        payload = 0
        for i, size in enumerate(rows):
            n = min(size, 65536)
            payload += n
            scratch.execute("INSERT INTO historical_audits VALUES(?,1,?,1,'reusable','sample',0,0,zeroblob(?),?)",
                            (f"{i:064x}", f"A{i:06}", n, f"{i:064x}"))
        scratch.commit()
        data = image_size(scratch)
        _history_indexes(scratch)
        scratch.commit()
        index = image_size(scratch)-data
        journal = (sum(p.stat().st_size for p in location.parent.glob("dry.sqlite-*"))
                   if scratch_dir is not None else None)
    return dict(dry_payload_bytes=payload, dry_sidecar_bytes=journal,
                dry_page_bytes=data-empty, dry_index_bytes=index)


def _ceil(n, d):
    return (n+d-1)//d


# At 5d47f928 both cuts retained the same results. The second doubled
# event count by adding siblings. See capacity.md for the page inventory.
_SPREAD, _SHARED = 9_061, 5_077


def _compact_pages(layout, events, results, templates, groups, shards):
    """Project the installed tables and secondary indexes separately."""
    def project(roots, spread, siblings):
        delta = siblings - spread
        residual = spread - roots - delta
        return roots + _ceil(delta*events*_SHARED + residual*results*_SPREAD, _SPREAD*_SHARED)

    # Exclude exact keys, group directory, its index and the embedded file
    # inventory from these projections. Each has its own scaling variable.
    if layout == "sqlite":
        tables, indexes = project(58, 5_826, 11_135), project(53, 1_226, 1_890)
    else:
        tables, indexes = project(58, 2_918, 4_047), project(53, 1_005, 1_433)
    # Retain a root per tree. The 3,133-group control provides the larger
    # directory and inventory. At 142 groups inline payloads cost 662−5 pages.
    indexes += max(1, _ceil(11*groups, 3133))
    blocks = 1 + _ceil(75*groups, 3133)
    if layout == "sqlite":
        blocks += _ceil(657*events, 2*_SPREAD)
    pages = dict(tables=tables, indexes=indexes, group_table=blocks,
                 template_keys=1 + _ceil(238*templates, 21_048), inventory=1 + _ceil(41*shards, 1567))
    return {key: value*4096 for key, value in pages.items()}


def _segments(events, groups, shards, width, shard_groups, block_size):
    """Price the last partial file separately. The temporary file is renamed."""
    if not shards:
        return 0
    # Skeletons with one and two groups in the installed PyArrow schema
    # measured 3,895 and 7,207 bytes. Apportion remaining physical content
    # of the larger sibling cut to rows. No loop over the full archive.
    header, metadata = 583, 3312
    data = 6_926_019 - 71*header - 142*metadata

    def allocated(n, g):
        length = header + g*metadata + _ceil(n*data, 2*_SPREAD)
        return _ceil(length, block_size)*block_size

    full = shards-1
    return (full*allocated(width*shard_groups, shard_groups)
            + allocated(events-full*width*shard_groups, groups-full*shard_groups))


def installation_bytes(*, rollback, working, prompts, other, recovery, stage):
    """One retained source, one live image, one independent recovery and the reviewed stage."""
    installed = rollback + working + prompts + other + recovery
    return dict(rollback=rollback, working=working, prompts=prompts, other=other, recovery=recovery,
                stage=stage, installed=installed, after_install=installed+stage)


def compact_scenario(layout, *, events, results, templates, rollback, learner, prompts,
                     rows=128, shard_groups=2, block_size=4096, low_sharing=False, group_rows=None):
    """Conditional format-6 sizing from counts and file sizes, without opening any files.

    Rows and groups are limits. Pass an occupancy assumption for byte-limited
    groups. A missing result census uses one result per event, never the
    apparent reuse of a small window. Nothing here is an upper bound.
    """
    width = rows if group_rows is None else group_rows
    if (layout not in ("sqlite", "parquet") or type(low_sharing) is not bool
            or any(type(n) is not int or n < 0 for n in (events, templates, rollback, learner, prompts))
            or any(type(n) is not int or n < 1 for n in (block_size, width, rows, shard_groups))
            or width > rows or results is not None and (type(results) is not int
                                                       or not int(bool(events)) <= results <= events)):
        raise ValueError("invalid compact capacity inputs")
    unique = events if low_sharing or results is None else results
    extrapolated = (None if results is None or not events else
                    not _SPREAD*unique <= events*_SHARED <= 2*_SPREAD*unique)
    groups = _ceil(events, width)
    commits = _ceil(groups, shard_groups)
    shards = commits if layout == "parquet" else 0
    sizes = _compact_pages(layout, events, unique, templates, groups, shards)
    image = sum(sizes.values())
    segments = _segments(events, groups, shards, width, shard_groups, block_size)

    # A mutable SQLite image has no private copy of the immutable files.
    # Each checkpoint has both. Count the marker, sidecars, request inbox,
    # execution/cache files and the measured first-save increase separately.
    marker = 8192
    # Both preview.json and migration.json carry each shard twice, in the
    # evidence inventory and in the digest map for the sealed stage.
    manifest = _ceil(218*shards, block_size)*block_size
    working = image + WORKING_SIDECARS
    other = 81_920 + manifest
    recovery = image + segments + learner + marker
    stage = recovery + prompts + manifest
    sizes.update(installation_bytes(rollback=rollback, working=working, prompts=prompts,
                                    other=other, recovery=recovery, stage=stage))
    installed = sizes["installed"]
    both = 2*recovery + 106_496
    saved = installed - recovery + both + 106_496 + 180_224
    journal = (2 if low_sharing else 1)*image
    from .checkpoint_pages import archive_bound, ARCHIVE_FILES
    archive = archive_bound(image)
    sizes.update(image=image, segments=segments, learner=learner, marker=marker, manifest=manifest,
                 both_recoveries=both, after_save=stage+saved, journal=journal,
                 retirement_pack_limit=archive, later_packs="additional, per retired generation",
                 membership_scratch=unique*256)
    # Count the two recovery slots, the reviewed stage and a temporary
    # segment, plus receipts, rank workspace, packs and directory entries.
    file_counts = dict(through_save=3*shards+64, rotation=3*shards+64+ARCHIVE_FILES,
                       per_retired_generation=ARCHIVE_FILES, bounded=False)
    # Retain the resumable image and its shards until sealing the private
    # copy. During backup a private spool holds the reviewed bundle. The
    # installation rename and checkpoint promotion do not duplicate files.
    rotation = saved + image + learner + journal + archive
    phases = dict(
        source_load=dict(python_temp=learner),
        rebuild=dict(preview=image+segments+prompts+journal, temp=image),
        index=dict(preview=3*image+segments+prompts+journal, temp=2*image),
        final_copy=dict(preview=2*(image+segments)+prompts+journal+2*manifest),
        membership=dict(preview=2*(image+segments)+prompts+sizes["membership_scratch"]+journal),
        seal=dict(preview=image+segments+manifest, stage=stage),
        backup=dict(stage=stage, work=working+prompts+other+2*image+2*learner+2*segments+2*manifest+CHUNK,
                    temp=image),
        rollback_copy=dict(stage=stage, work=installed),
        # The independent child can still allocate two work images after
        # the installed tree is durable, plus one sort and one restore spool.
        restore=dict(stage=stage, work=installed+2*image, temp=image, python_temp=image),
        next_save=dict(stage=stage, work=saved+journal),
        rotation=dict(stage=stage, work=rotation),
        maintenance=dict(stage=stage, work=rotation+image+learner, python_temp=image))
    return dict(layout=layout, status="unknown", files=file_counts, events=events, result_rows=results, results=unique,
                templates=templates, low_sharing=low_sharing, reuse_extrapolated=extrapolated,
                rows=rows, shard_groups=shard_groups,
                group_rows=width, groups=groups, last_group_rows=events-(groups-1)*width if groups else 0,
                commits=commits, shards=shards, last_shard_groups=groups-(shards-1)*shard_groups if shards else 0,
                group_occupancy=events/(rows*groups) if groups else None,
                shard_occupancy=groups/(shard_groups*shards) if shards else None,
                block_size=block_size, bytes=sizes, phases=phases)


def _phases(image, assets, learner, prompts, staged, *, journal=0):
    """Additional bytes relative to OLD. A rename never needs a second copy."""
    stage = image + learner + prompts if staged else 0
    installed = 2*image + learner + prompts + assets
    # The very next save creates the fallback pair. Later rotations must
    # retain that pair until the replacement commit is durable. Allow one
    # full range rewrite plus the scoring export before retiring old files.
    rotation = installed + 2*(image + learner) + journal
    # Keep the last resumable image until the independent working copy
    # has become the durable stage. The rename incurs no third image.
    private = image if staged else 0
    steps = {
        "rebuild": dict(preview=private+image+prompts+journal, temp=image),
        "index": dict(preview=private+image+prompts+journal, temp=2*image),
        "seal": dict(preview=private, stage=stage),
        "backup": dict(stage=stage, work=2*image+learner+prompts+journal),
        "rollback_copy": dict(stage=stage, work=installed),
        "restore": dict(stage=stage, work=installed+image, temp=image, python_temp=image),
        "next_save": dict(stage=stage, work=installed+image+learner+journal),
        "rotation": dict(stage=stage, work=rotation),
        "maintenance": dict(stage=stage, work=rotation+image+learner, python_temp=image),
    }
    if not staged:
        steps["apply_rebuild"] = dict(work=image+prompts+journal, temp=2*image)
    return steps


def event_budgets(devices, margins, events, assets, learner, prompts, staged):
    """Invert the upper scenario at every simultaneous peak, by physical device.

    Use a unit image to count concurrent copies, including two journal
    equivalents and sort space. Already allocated OLD is in the free reading.
    """
    fixed = coexist(devices, _phases(0, assets, learner, prompts, staged))
    copies = coexist(devices, _phases(1, 0, 0, 0, staged, journal=2))
    budgets = {}
    for device, phases in copies.items():
        budgets[device] = {}
        for phase, copies_at_peak in phases.items():
            base = fixed[device][phase]
            slack = margins[device] - base
            budgets[device][phase] = dict(fixed_bytes=base, copies=copies_at_peak,
                bytes_per_event=slack // (events * copies_at_peak) if events and copies_at_peak else None)
    return budgets


def _status(values):
    return next((s for s in ("insufficient", "unknown") if s in values), "fit")


def _pinned_assets(source):
    """Existing pins already reduce free space. A rollback copies each name."""
    seen, pins, copies = set(), Counter(), {}
    for name in source.assets:
        info = (source.root/name).stat()
        where = info.st_dev, info.st_ino
        if where not in seen:
            seen.add(where)
            pins[str(info.st_dev)] += info.st_blocks * 512
        copies[name] = info.st_size
    return copies, pins


def _compact_cases(source, sample, guard, layout, rows, shard_groups, rollback, learner, inventory):
    from .evidence_store import LIMIT, SHARD_GROUPS

    rows = 128 if rows is None else rows
    shard_groups = SHARD_GROUPS if shard_groups is None else shard_groups
    count = sample["events"]
    results = sample["sampled_results"]
    if sample["unseen"] and not source.publisher:
        # Use SQLite's simple count on the normalized result tree. Never
        # sort or group the occurrences by result to estimate reuse.
        result_rows, = source.db.execute("SELECT count(*) FROM clean_results").fetchone()
        sample["result_rows"] = result_rows
        results = min(count, result_rows) or None
    device = guard.devices["work"]
    block = os.statvfs(guard.paths[device]).f_frsize
    cases = {}
    for name, size in (("central", sample["mean"]), ("upper", sample["largest"])):
        # Source length approximates the encoded record passed to _groups.
        # Actual occupancy and oversize failures remain unqualified.
        width = min(rows, max(1, LIMIT//max(1, size)))
        stress = name == "upper"
        cases[name] = compact_scenario(layout, events=count, results=results, templates=sample["templates"],
            rollback=rollback, learner=2*learner+MIB if stress else learner,
            prompts=4*inventory+MIB if stress else inventory, rows=rows, shard_groups=shard_groups,
            block_size=block, group_rows=width, low_sharing=stress)
    return dict(scenarios=cases, requested_storage=dict(layout=layout, experimental=True, rows=rows,
                shard_groups=shard_groups, bytes_per_group=LIMIT))


def assess(source, catalog, guard, *, staged, hours=24, layout=None, rows=None, shard_groups=None):
    """Return planning scenarios, never a migration receipt or an approval."""
    from . import _native, evidence, matching
    from .tested import encode

    start = time.monotonic()
    matching._inputs(catalog)
    revision = _native.CatalogReader(str(catalog)).revision
    assets, pins = _pinned_assets(source)
    rollback = sum(assets.values())
    scratch_dir = Path(tempfile.gettempdir()).resolve()
    # Never create scratch files in the catalog or either source. Leave
    # room for the dry database, WAL and SHM even at maximum sample size.
    scratch_free = available(scratch_dir)
    scratch_key = str(scratch_dir.stat().st_dev)
    scratch_reserve = guard.volumes.get(scratch_key, {}).get("reserve", (scratch_free+9)//10)
    if (any(scratch_dir.is_relative_to(path) for path in (source.root, catalog, source.previous_root) if path)
            or scratch_free - scratch_reserve < 96*MIB):
        scratch_dir = None
    sample = _sample(source, scratch_dir=scratch_dir, compact=bool(layout))
    count = sample["events"]
    if sample["unseen"] and sample["largest"] > 2*sample["mean"]:
        sample = _sample(source, 128, scratch_dir=scratch_dir, compact=bool(layout), prior=sample)
    # Exact historical keys survive the transition. The old bundle is
    # already charged, so add the observer only when seeding a new one.
    observer = source.converted or source.bundle["random_proposals"]
    registers = len(observer.get("template_variety", b""))
    receipt = len(encode(source.reporting)) if source.reporting else 0
    sample["reporting"] = dict(method=observer.get("template_method", "exact"),
                               historical_key_bytes=sample["template_bytes"], estimator_bytes=registers,
                               transition_bytes=receipt)
    learner = learner_size(source) + (registers if source.converted else 0) + receipt
    inventory = (catalog / "inventory.sqlite").stat().st_size
    guard.protect(python_temp=learner)
    margins = {device: min(v["initial_free"], available(guard.paths[device])) - v["reserve"]
               for device, v in guard.volumes.items()}
    # Only the mandatory rollback copy supplies a lower bound for the
    # capacity guard. Neither the sample nor a sensitivity case can approve.
    cases = dict(lower=_phases(0, rollback, 0, 0, staged))
    details = {}
    if layout:
        if not staged:
            raise ValueError("compact storage requires a stage")
        details = _compact_cases(source, sample, guard, layout, rows, shard_groups, rollback, learner, inventory)
        stress = details["scenarios"]["upper"]["bytes"]
        image = stress["image"]
        guard.protect(work=max(image, stress["learner"], stress["manifest"]),
                      preview=max(image, stress["learner"], inventory),
                      temp=max(image, inventory), python_temp=max(image, learner))
        margins = {device: min(v["initial_free"], available(guard.paths[device])) - v["reserve"]
                   for device, v in guard.volumes.items()}
        cases.update({k: v["phases"] for k, v in details["scenarios"].items()})
        images = {k: v["bytes"]["image"] for k, v in details["scenarios"].items()}
        budgets = {}  # No single image multiplier for a mix of shards and SQLite.
        basis = "5d47f928 installed pages and shards, source lengths for group occupancy, inventory as prompt proxy"
        reasons = ["result rows may include unreferenced results, encoded group occupancy and page density may differ",
                   "pending work, converted learner, prompts, journal, restore scratch and save growth lack bounds"]
        reuse = details["scenarios"]["central"]["reuse_extrapolated"]
        if reuse is None:
            reasons.append("no measured result mix, assuming one result per occurrence")
        elif reuse:
            reasons.append("events per result outside the 1.78 to 3.57 workstation calibration range")
    else:
        overhead = math.ceil((sample["dry_index_bytes"] +
                              max(0, sample["dry_page_bytes"]-sample["dry_payload_bytes"])) /
                             max(sample["sampled"], 1))
        # V1 stores JSON audit data and separate verdict, proof and ownership
        # records. These sensitivity multipliers are not proof of a size bound.
        templates = sample["template_bytes"] + 32*sample["templates"]
        central = 2*MIB + 2*templates + count * (2*sample["mean"] + overhead + 4096)
        upper = 8*MIB + 4*templates + count * (6*sample["largest"] + overhead + 16384)
        if source.publisher:
            central = max(central, sample["source_image_bytes"])
            upper = max(upper, 4*sample["source_image_bytes"])
        images = dict(central=central, upper=upper)
        cases.update(central=_phases(central, rollback, learner, inventory, staged, journal=central),
                     upper=_phases(upper, rollback, 2*learner+MIB, 4*inventory+MIB, staged, journal=2*upper))
        budgets = event_budgets(guard.devices, margins, count, rollback, 2*learner+MIB, 4*inventory+MIB, staged)
        basis = "sampled planning scenarios, including low sharing, journal, index and restore scratch"
        reasons = ["indexed audit dry writes exclude publication and pending-work expansion"]
    volumes = {}
    phases = {name: coexist(guard.devices, values) for name, values in cases.items()}
    if sample["unknown_layouts"] or sample["missing_history"]:
        reasons.append("incomplete checked positions or rewrite history")
    if not layout and scratch_dir is None:
        reasons.append("need private scratch space for WAL measurement")
    if sample["unseen"]:
        reasons.append("unsampled rows and layout fan-out require a bounded dry run on a representative copy")
    if source.publisher:
        reasons.append("current lineage expansion needs an activation dry run")
    if revision != source.receipt["catalog_revision"]:
        reasons.append("changed catalog needs a measured projection and re-attestation sample")
    if not sample["sampled"]:
        reasons.append("empty sample has no measured publication payload")
    if not layout and sample["largest"] > 65536:
        reasons.append("dry payload cap reached, measure the largest layouts separately")
    for device, volume in guard.volumes.items():
        by_phase = {name: group.get(device, {}) for name, group in phases.items()}
        free = margins[device]
        peaks = {name: max((n for phase, n in row.items()
                            if phase not in ("next_save", "rotation", "maintenance")), default=0)
                 for name, row in by_phase.items()}
        saves = {name: row.get("next_save", 0) for name, row in by_phase.items()}
        through = {k: max(peaks[k], saves[k]) for k in peaks}
        maintenance = {name: max(row.get("rotation", 0), row.get("maintenance", 0))
                       for name, row in by_phase.items()}
        # A read-only source on a separate full volume needs no new allocation.
        can_write = bool(peaks["upper"] or saves["upper"])
        volumes[device] = dict(**volume, phases=by_phase, event_budgets=budgets.get(device, {}),
                               conversion_bytes=peaks, next_save_bytes=saves, through_save_bytes=through,
                               available_after_reserve=free, upper_bound_bytes=None,
                               through_save_margin_bytes={k: free-v for k, v in through.items()},
                               source_pinned_bytes=pins[device], maintenance_bytes=maintenance,
                               maintenance_margin_bytes=free-maintenance["upper"],
                               margin_bytes=free-peaks["upper"], next_save_margin_bytes=free-saves["upper"],
                               conversion=verdict(peaks["lower"], None if reasons else peaks["upper"], free) if can_write else "fit",
                               next_save=verdict(saves["lower"], None if reasons else saves["upper"], free) if saves["upper"] else "fit")
    limits = {scenario: min(volumes, key=lambda d: margins[d] - volumes[d]["maintenance_bytes"][scenario]
                            if volumes[d]["maintenance_bytes"]["upper"] else math.inf)
              for scenario in cases}
    limiting = limits["upper"]
    training = horizon(margins[limits["lower"]], volumes[limits["lower"]]["maintenance_bytes"]["lower"],
                       None, hours=hours)
    training.update(reason="need comparable post-install allocation, rotation and burst measurements",
                    limiting_scenario_device=limiting, limiting_devices=limits)
    blocked = blockers(source)
    jobs = source.bundle.get("pending_search", {})
    mandatory = Counter(stage for stage, _ in jobs.get("jobs", ()))
    mandatory["ready_fits"] = len(jobs.get("ready_fits", ()))
    mandatory["transfers"] = len(jobs.get("transfer_ready", ()))
    mandatory["rewrite_comparisons"] = blocked.get("drain_rewrite_comparisons", 0)
    advice = migration_advice(blocked, reasons)
    return dict(operation="activate" if source.publisher else "migrate", build=_native.build_revision(),
                source=source.receipt, target_revision=revision, layout=layout or "migration/v1",
                policy=evidence.ORIGINAL_POLICY,
                counts={key: source.summary.get(key) for key in ("model_version", "verified_structures",
                        "sequences_solved", "elapsed_seconds", "discovery_events")},
                blockers=blocked, mandatory=dict(mandatory), loop_probes=getattr(source, "loop_probes", None),
                deferred=["prompt compatibility", "repair availability", "verified install"],
                advice=advice,
                sample=sample, seconds=time.monotonic()-start, rollback_bytes=rollback,
                assets=assets, image_bytes=images, **details,
                volumes=volumes, uncertainty=reasons, training=training,
                basis=basis,
                **{name: _status([v[name] for v in volumes.values()]) for name in ("conversion", "next_save")})


def migration_advice(blocked, reasons):
    advice = None
    if blocked:
        advice = ("Resolve mandatory work on the producer, then save and recheck."
                  if set(blocked) != {"drain_loop_probes"} else
                  "A sampler can wait indefinitely. Review the census and explicitly retire eligible loop probes.")
    elif reasons:
        advice = "Capacity is uncertain. Review the stress scenario, device reserves and missing evidence."
    return advice
