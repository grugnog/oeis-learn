"""Read-only migration sizing and live free-space checks, outside approval identity."""

from collections import Counter, defaultdict
from contextlib import ExitStack, closing
import math
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time

MIB = 1 << 20
CHUNK = 4 * MIB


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


class Guard:
    """Capture free space once. Later checks cannot ratchet the reserve down."""

    def __init__(self, paths, *, outstanding=CHUNK, reserve=0):
        if reserve < 0:
            raise ValueError("negative space reserve")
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


def guard_for(root, catalog, destination, stage, reserve=0):
    temp = Path(tempfile.gettempdir())
    sort = Path(os.environ.get("SQLITE_TMPDIR") or os.environ.get("TMPDIR") or temp)
    return Guard(dict(source=root, catalog=catalog, work=destination.parent,
                      stage=stage.parent if stage else destination.parent,
                      preview=stage.parent if stage else temp, temp=sort), reserve=reserve)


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
    for row in (source.bundle.get("loop_pool") or {}).get("records", ()):
        if row[-1] or row[-2] is not None:
            result["drain_loop_probes"] += 1
    return dict(result)


def image_size(db):
    return db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]


def _sample(source, width=32, *, scratch_dir=None):
    """Measure lengths through normalized references. Never materialize a large blob."""
    db = source.db
    rows, strata, layouts, entries = [], Counter(), set(), Counter()
    total = 0
    if source.publisher:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, body in (("historical_audits", "data"), ("recipient_verdicts", "result")):
            if table not in tables:
                continue
            total += db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for key in window_ids(db, table, width):
                entry, size = db.execute(f"SELECT entry,length(CAST({body} AS BLOB)) FROM {table} WHERE rowid=?",
                                         (key,)).fetchone()
                rows.append(size)
                entries[entry] += 1
                strata[table] += 1
    else:
        total, = db.execute("SELECT count(*) FROM clean_events").fetchone()
        keys = window_ids(db, "clean_events", width)
        for key in keys:
            row = db.execute("""SELECT e.generation,e.entry,e.representative,length(CAST(e.extra AS BLOB)),
                    r.stop_reason,p.structure,p.wasm,p.assignment,p.literals,p.target,r.prompt,r.verdict
                    FROM clean_events e LEFT JOIN clean_results r ON e.result=r.id
                    LEFT JOIN clean_programs p ON p.id=r.program WHERE e.rowid=?""", (key,)).fetchone()
            gen, entry, representative, extra, reason, *refs = row
            sizes = dict(db.execute("SELECT id,length(CAST(value AS BLOB)) FROM clean_objects "
                                    "WHERE id IN (?,?,?,?,?,?,?)", refs))
            if not set(refs).issubset(sizes):
                raise ValueError("missing object in capacity sample")
            size = extra + sum(sizes[r] for r in refs)
            rows.append(size)
            layouts.add((refs[1], refs[-1]))
            entries[entry] += 1
            strata[f"{gen}/{reason}/{representative}/{size.bit_length()}"] += 1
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
    return dict(events=total, sampled=len(rows), distinct_layouts=len(layouts), strata=dict(strata),
                largest=max(rows, default=0), mean=math.ceil(sum(rows)/max(1, len(rows))),
                max_entry_fanout=max(entries.values(), default=0), dry_payload_bytes=payload, dry_sidecar_bytes=journal,
                dry_page_bytes=data-empty, dry_index_bytes=index, source_image_bytes=image_size(db),
                windows=["early", "middle", "late"], unseen=max(0, total-len(rows)))


def _phases(image, assets, learner, prompts, staged, *, journal=0):
    """Additional bytes relative to OLD. A rename never needs a second copy."""
    stage = image + learner + prompts if staged else 0
    installed = 2*image + learner + prompts + assets
    steps = {
        "rebuild": dict(preview=image+prompts+journal, temp=image),
        "index": dict(preview=image+prompts+journal, temp=2*image),
        "seal": dict(stage=stage),
        "backup": dict(stage=stage, work=2*image+learner+prompts+journal),
        "rollback_copy": dict(stage=stage, work=installed),
        "restore": dict(stage=stage, work=installed+image, temp=image),
        "next_save": dict(stage=stage, work=installed+image+learner+journal),
    }
    if not staged:
        steps["apply_rebuild"] = dict(work=image+prompts+journal, temp=2*image)
    return steps


def _status(values):
    return next((s for s in ("insufficient", "unknown") if s in values), "fit")


def assess(source, catalog, guard, *, staged, hours=24):
    """Return planning scenarios, never a migration receipt or an approval."""
    from . import _native, matching

    start = time.monotonic()
    matching._inputs(catalog)
    revision = _native.CatalogReader(str(catalog)).revision
    assets = {name: (source.root / name).stat().st_size for name in source.assets}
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
    sample = _sample(source, scratch_dir=scratch_dir)
    count = sample["events"]
    if sample["unseen"] and sample["largest"] > 2*sample["mean"]:
        sample = _sample(source, 128, scratch_dir=scratch_dir)
    overhead = math.ceil((sample["dry_index_bytes"] +
                          max(0, sample["dry_page_bytes"]-sample["dry_payload_bytes"])) /
                         max(sample["sampled"], 1))
    # V1 stores JSON audit data and separate verdict, proof and ownership
    # records. These sensitivity multipliers are not proof of a size bound.
    central = 2*MIB + count * (2*sample["mean"] + overhead + 4096)
    upper = 8*MIB + count * (6*sample["largest"] + overhead + 16384)
    learner = max((n for k, n in assets.items() if k.endswith(".pt") and not k.startswith("model-")),
                  default=0)
    if source.publisher:
        learner = assets.get("recovery/" + source.receipt["checkpoint_digest"], learner)
        central = max(central, sample["source_image_bytes"])
        upper = max(upper, 4*sample["source_image_bytes"])
    inventory = (catalog / "inventory.sqlite").stat().st_size
    # Only count unavoidable rollback assets in the lower bound. No
    # speculative compression, deletion, sparse or hard-link savings.
    cases = dict(lower=_phases(0, rollback, 0, 0, staged),
                 central=_phases(central, rollback, learner, inventory, staged, journal=central),
                 upper=_phases(upper, rollback, 2*learner+MIB, 4*inventory+MIB, staged, journal=2*upper))
    phases = {name: coexist(guard.devices, values) for name, values in cases.items()}
    volumes = {}
    reasons = []
    if scratch_dir is None:
        reasons.append("need private scratch space for WAL measurement")
    if sample["unseen"]:
        reasons.append("unsampled rows and layout fan-out require a bounded dry run on a representative copy")
    if source.publisher:
        reasons.append("current lineage expansion needs an activation dry run")
    if revision != source.receipt["catalog_revision"]:
        reasons.append("changed catalog needs a measured projection and re-attestation sample")
    if not sample["sampled"]:
        reasons.append("empty sample has no measured publication payload")
    if sample["largest"] > 65536:
        reasons.append("dry payload cap reached, measure the largest layouts separately")
    for device, volume in guard.volumes.items():
        by_phase = {name: group.get(device, {}) for name, group in phases.items()}
        free = min(volume["initial_free"], available(guard.paths[device])) - volume["reserve"]
        peaks = {name: max((n for phase, n in row.items() if phase != "next_save"), default=0)
                 for name, row in by_phase.items()}
        saves = {name: row.get("next_save", 0) for name, row in by_phase.items()}
        # A read-only source on a separate full volume needs no new allocation.
        can_write = bool(peaks["upper"] or saves["upper"])
        volumes[device] = dict(**volume, phases=by_phase, conversion_bytes=peaks, next_save_bytes=saves,
                               margin_bytes=free-peaks["upper"], next_save_margin_bytes=free-saves["upper"],
                               conversion=verdict(peaks["lower"], None if reasons else peaks["upper"], free) if can_write else "fit",
                               next_save=verdict(saves["lower"], None if reasons else saves["upper"], free) if saves["upper"] else "fit")
    limiting = guard.devices["work"]
    training = horizon(volumes[limiting]["initial_free"]-volumes[limiting]["reserve"],
                       volumes[limiting]["next_save_bytes"]["lower"], None, hours=hours)
    training.update(reason="need comparable post-install allocation, rotation and burst measurements",
                    limiting_scenario_device=limiting)
    blocked = blockers(source)
    return dict(operation="activate" if source.publisher else "migrate", build=_native.build_revision(),
                source=source.receipt, target_revision=revision, layout="migration/v1",
                counts={key: source.summary.get(key) for key in ("model_version", "verified_structures",
                        "sequences_solved", "elapsed_seconds", "discovery_events")},
                blockers=blocked, deferred=["prompt compatibility", "repair availability", "verified install"],
                advice="drain outstanding work or cancel review requests and save again" if blocked else None,
                sample=sample, seconds=time.monotonic()-start, rollback_bytes=rollback,
                assets=assets, image_bytes=dict(central=central, upper=upper),
                volumes=volumes, uncertainty=reasons, training=training,
                basis="sampled planning scenarios, including low sharing, journal, index and restore scratch",
                **{name: _status([v[name] for v in volumes.values()]) for name in ("conversion", "next_save")})
