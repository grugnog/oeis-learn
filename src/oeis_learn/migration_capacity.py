"""Read-only migration sizing and live free-space checks, outside approval identity."""

from collections import Counter, defaultdict
from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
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
    if table not in {"historical_audits", "recipient_verdicts"} or width <= 0:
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
        if stage not in ("fast", "solver"):
            result[f"drain_{stage}"] += 1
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


def _sample(source, width=32, *, prior=None):
    """Measure lengths through normalized references. Never materialize a large blob."""
    db = source.db
    rows, strata, entries = [], Counter(), Counter()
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
    live_links = 0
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
    coverage = dict(total_generations=generation, remaining_events=total-len(rows),
                    method="sparse rowid windows", largest_unseen=None, population_bound=None)
    return dict(events=total, coverage=coverage, sampled=len(rows), strata=dict(strata),
                templates=templates, template_bytes=template_bytes,
                live_origin_recipient_links=live_links,
                largest=max(rows, default=0), mean=math.ceil(sum(rows)/max(1, len(rows))),
                max_entry_fanout=max(entries.values(), default=0), source_image_bytes=image_size(db),
                windows=["early", "middle", "late"], unseen=max(0, total-len(rows)))


def _ceil(n, d):
    return (n+d-1)//d


# At 5d47f928 both cuts retained the same results. The second doubled
# event count by adding siblings. See capacity.md for the page inventory.
_SPREAD, _SHARED = 9_061, 5_077


def _compact_pages(events, results, templates, groups, shards):
    """Project the installed tables and secondary indexes separately."""
    def project(roots, spread, siblings):
        delta = siblings - spread
        residual = spread - roots - delta
        return roots + _ceil(delta*events*_SHARED + residual*results*_SPREAD, _SPREAD*_SHARED)

    # Exclude exact keys, group directory, its index and the embedded file
    # inventory from these projections. Each has its own scaling variable.
    tables, indexes = project(58, 2_918, 4_047), project(53, 1_005, 1_433)
    # Retain a root per tree. The larger measured directory has 3,133 groups.
    indexes += max(1, _ceil(11*groups, 3133))
    blocks = 1 + _ceil(75*groups, 3133)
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


def compact_scenario(*, events, templates, rollback, learner, prompts,
                     rows=128, shard_groups=8, block_size=4096, stress=False, group_rows=None):
    """Project one result per event, with no assumed reuse or guaranteed upper bound."""
    width = rows if group_rows is None else group_rows
    if (type(stress) is not bool
            or any(type(n) is not int or n < 0 for n in (events, templates, rollback, learner, prompts))
            or any(type(n) is not int or n < 1 for n in (block_size, width, rows, shard_groups))
            or width > rows):
        raise ValueError("invalid capacity inputs")
    groups = _ceil(events, width)
    shards = _ceil(groups, shard_groups)
    sizes = _compact_pages(events, events, templates, groups, shards)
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
    journal = (2 if stress else 1)*image
    from .checkpoint_pages import archive_bound, ARCHIVE_FILES
    archive = archive_bound(image)
    sizes.update(image=image, segments=segments, learner=learner, marker=marker, manifest=manifest,
                 both_recoveries=both, after_save=stage+saved, journal=journal,
                 retirement_pack_limit=archive, later_packs="additional, per retired generation",
                 membership_scratch=events*256)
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
    return dict(layout="parquet", status="unknown", files=file_counts, events=events,
                results=events, templates=templates,
                rows=rows, shard_groups=shard_groups,
                group_rows=width, groups=groups, last_group_rows=events-(groups-1)*width if groups else 0,
                commits=shards, shards=shards, last_shard_groups=groups-(shards-1)*shard_groups if shards else 0,
                group_occupancy=events/(rows*groups) if groups else None,
                shard_occupancy=groups/(shard_groups*shards) if shards else None,
                block_size=block_size, bytes=sizes, phases=phases)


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


def _compact_cases(sample, guard, rows, shard_groups, rollback, learner, inventory):
    from .evidence_store import LIMIT, SHARD_GROUPS

    rows = 128 if rows is None else rows
    shard_groups = SHARD_GROUPS if shard_groups is None else shard_groups
    count = sample["events"]
    device = guard.devices["work"]
    block = os.statvfs(guard.paths[device]).f_frsize
    cases = {}
    for name, size in (("central", sample["mean"]), ("upper", sample["largest"])):
        # Source length approximates the encoded record passed to _groups.
        # Actual occupancy and oversize failures remain unqualified.
        width = min(rows, max(1, LIMIT//max(1, size)))
        stress = name == "upper"
        cases[name] = compact_scenario(events=count, templates=sample["templates"],
            rollback=rollback, learner=2*learner+MIB if stress else learner,
            prompts=4*inventory+MIB if stress else inventory, rows=rows, shard_groups=shard_groups,
            block_size=block, group_rows=width, stress=stress)
    return dict(scenarios=cases, requested_storage=dict(layout="parquet", rows=rows,
                shard_groups=shard_groups, bytes_per_group=LIMIT))


def assess(source, catalog, guard, *, hours=24, rows=None, shard_groups=None):
    """Return planning scenarios, never a migration receipt or an approval."""
    from . import _native, evidence, matching
    from .tested import encode

    start = time.monotonic()
    matching._inputs(catalog)
    revision = _native.CatalogReader(str(catalog)).revision
    assets, pins = _pinned_assets(source)
    rollback = sum(assets.values())
    sample = _sample(source)
    if sample["unseen"] and sample["largest"] > 2*sample["mean"]:
        sample = _sample(source, 128, prior=sample)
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
    # Only the mandatory rollback copy supplies a lower bound. Project
    # its coexistence with the sealed stage separately in each scenario.
    lower = {"rollback_copy": {"work": rollback}, "next_save": {"work": rollback},
             "rotation": {"work": rollback}, "maintenance": {"work": rollback}}
    cases = dict(lower=lower)
    details = _compact_cases(sample, guard, rows, shard_groups, rollback, learner, inventory)
    stress = details["scenarios"]["upper"]["bytes"]
    image = stress["image"]
    guard.protect(work=max(image, stress["learner"], stress["manifest"]),
                  preview=max(image, stress["learner"], inventory),
                  temp=max(image, inventory), python_temp=max(image, learner))
    margins = {device: min(v["initial_free"], available(guard.paths[device])) - v["reserve"]
               for device, v in guard.volumes.items()}
    cases.update({k: v["phases"] for k, v in details["scenarios"].items()})
    images = {k: v["bytes"]["image"] for k, v in details["scenarios"].items()}
    basis = ("observed SQLite pages and Parquet shards, one result per occurrence, "
             "sampled lengths for group occupancy and inventory as prompt proxy")
    reasons = ["encoded group occupancy and page density may differ",
               "pending work, learner, prompts, journal, restore scratch and save growth lack bounds",
               "current lineage expansion needs an activation dry run"]
    volumes = {}
    phases = {name: coexist(guard.devices, values) for name, values in cases.items()}
    if sample["unseen"]:
        reasons.append("unsampled rows and layout fan-out require a bounded dry run on a representative copy")
    if revision != source.receipt["catalog_revision"]:
        reasons.append("changed catalog needs a measured projection and re-attestation sample")
    if not sample["sampled"]:
        reasons.append("empty sample has no measured publication payload")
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
        volumes[device] = dict(**volume, phases=by_phase,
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
    return dict(operation="activate", build=_native.build_revision(),
                source=source.receipt, target_revision=revision, layout="parquet",
                policy=evidence.ORIGINAL_POLICY,
                counts={key: source.summary.get(key) for key in ("model_version", "verified_structures",
                        "sequences_solved", "elapsed_seconds", "discovery_events")},
                blockers=blocked, mandatory=dict(mandatory),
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
