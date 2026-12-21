"""The schedule and offline reader depend only on the standard library."""

import stat
from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from ..sampler_files import atomic_output, file_digest
from ..trial_metrics import FRAMES
from ..trial_records import digest
from ..trial_review import (
    EXPANDED,
    HEX,
    MEMBERS,
    PACKED,
    comparable,
    coordination_ns,
    count,
    encode,
    parse,
    require,
    service_bounds,
    valid_draw,
    verify_checks,
)
from ..trial_workstation import ROOT, ROUTES, schedule
from .sql import OPERATIONS

# Frozen against the verified capture, never supplied by the new ZIP.
SCREEN = "2d10149bd2ba4e649511a2348fc6a169d11ddd7a82a134b167f216d34934e6e8"
ATTEMPTS = "d137612a202f59c8c9143b170a4a08972dd7ee81112ca0a7836c776f4d7800ec"
MIXED = dict(fast=1049, solver=495, visible=324, admit=8, cross_admit=60, stateful=0)
DRAWS = [
    1253,
    19,
    1250,
    19,
    1280,
    19,
    1251,
    19,
    1264,
    22,
    1264,
    22,
    1251,
    18,
    1243,
    18,
    1263,
    18,
    1300,
    18,
    1234,
    18,
]
SIGNATURE = {
    "mixed": "9c6f7ee71e39108419c281d018347b15022644300a27b748eab2833c54ef80b2",
    "suffix": "e46c954af72b1b868816f8d126a1f25f653977e3a6c63b457a553e998ed9d99b",
}
CHECKS = {
    "mixed": "bace836ffa097aad165688943904fcc470fa0768959c9e7ded0304a556b99c4a",
    "suffix": "250455753533d85f72116432581cdcd2ef88b205c2a221fe60ee1775b2d15bec",
}
COUNTERS = (
    "assignments",
    "wakeups",
    "empty_reply_queues",
    "reply_messages",
    "results_on_wakeup",
    "blocking_poll_timeout",
)
IO = ("read_bytes", "write_bytes", "cancelled_write_bytes")
HITS = tuple(
    stage + "." + key
    for stage in ("comparison", "extension", "loop_witness", "qualification")
    for key in ("hot_hits", "durable_hits", "misses")
)
CACHE = (
    "init_lock_ns",
    "read_ns",
    "write_ns",
    "validation_ns",
    "version_ns",
    *(s + ".write_bytes" for s in ("comparison", "extension", "loop_witness", "qualification")),
)


def reader():
    files = [ROOT / "scripts/diagnose-007.py", *(ROOT / "assessment/focus").glob("*.py")]
    return digest([schedule("screen")["reader"], {p.name: file_digest(p) for p in files}])


def blocks():
    # Each block is a single restart unit. Only the first one copies the large cache.
    result = {"snapshot": [(load, "rust", "snapshot", True) for load in ("mixed", "sparse")]}
    for i, order in enumerate(("rc", "cr", "rc")):
        managers = ["python" if role == "r" else "rust" for role in order]
        stores = ["memory", "disk"] if i != 1 else ["disk", "memory"]
        # Reopen the two populated Rust databases in fresh pools. Resetting
        # both model and process state keeps reuse confined to the store.
        cold = [(m, "memory") for m in managers]
        cold.insert(0 if i == 1 else 2, ("rust", "disk"))
        result[f"mixed-{i}"] = [
            *(("mixed", m, s, True) for m, s in cold),
            *(("mixed", "rust", "warm-" + s, True) for s in stores),
            *(("mixed", m, "memory", False) for m in managers),
        ]
        for load in ("burst", "sparse") if i == 1 else ("sparse", "burst"):
            result[f"{load}-{i}"] = [
                (load, "rust", "disk" if role == "r" else "memory", True) for role in order
            ]
    return result


def reason(error):
    return {"database is locked": "busy", "database table is locked": "locked"}.get(
        str(error), "other"
    )


def counts(row, keys):
    require(type(row) is dict and set(row) == set(keys) and all(map(count, row.values())))


def sample(values):
    require(type(values) is list and len(values) == 5 and count(values[0]))
    if values[0]:
        return service_bounds(values)
    require(values == [0] * 5 and all(map(count, values)))
    return 0, 0


def validate_cell(row, item, *, plan, identities, routes):
    load, _, _, detail = item
    require(
        type(row) is dict
        and set(row)
        == set(
            "load manager storage detail ns routes work signature failures "
            "replacements checks tokens draws cpu counters frames cache first refill sql hits io device_steps".split()
        )
    )
    require((row["load"], row["manager"], row["storage"]) == item[:3] and row["detail"] is detail)
    require(HEX.fullmatch(row["signature"]) and count(row["ns"]) and row["ns"] > 0)
    mixed = load == "mixed"
    expected = identities["mixed" if mixed else "suffix"]
    if not mixed:
        routes = {s: sum(r[1] == s for r in expected) for s in ROUTES}
    require(count(row["work"]) and row["work"] == sum(routes.values()) and row["work"] > 0)
    require(count(row["replacements"]) and set(row["routes"]) == set(ROUTES))
    for s, values in row["routes"].items():
        sample(values)
        require(values[0] == routes[s] and values[-1] <= row["ns"])
    require(
        type(row["draws"]) is list and len(row["draws"]) == (len(plan["waves"]) if mixed else 0)
    )
    require(all(valid_draw(t, "sparse" if i % 2 else "full") for i, t in enumerate(row["draws"])))
    require(count(row["tokens"]) and row["tokens"] == sum(row["draws"]))
    if mixed:
        coordination_ns({"coordination": row["cpu"]})
    else:
        require(row["cpu"] is None)
    require(
        type(row["device_steps"]) is list
        and len(row["device_steps"]) == (2 * len(row["draws"]) if detail else 0)
    )
    require(sum(w for w, _ in row["device_steps"]) <= row["ns"])
    for wall, gpu in row["device_steps"]:
        require(count(wall) and wall <= row["ns"] and (gpu is None or count(gpu)))
    require(type(row["failures"]) is list and len(row["failures"]) <= row["work"])
    missing = set()
    for key, stage, category in row["failures"]:
        require(count(key) and key not in missing and stage in ROUTES and routes[stage])
        require(category in ("busy", "locked", "other"))
        if stage in ("admit", "cross_admit"):
            require(any(k == key and s == stage for k, s, _ in expected))
        else:
            require(mixed and key < row["work"] and not any(k == key for k, *_ in expected))
        missing.add(key)
    if detail:
        verify_checks(row["checks"], [r for r in expected if r[0] not in missing])
        counts(row["counters"], COUNTERS)
        counts(row["frames"], FRAMES)
        counts(row["cache"], CACHE)
        counts(row["hits"], HITS)
        if row["io"] is not None:
            counts(row["io"], IO)
        for k in ("first", "refill"):
            require(set(row[k]) == set(ROUTES))
            for stage, v in row[k].items():
                sample(v)
                require(v[0] <= routes[stage])
        require(set(row["sql"]) == set(OPERATIONS))
        for op, measured in row["sql"].items():
            require(type(measured) is dict)
            stats = measured.copy()
            if op == "write":
                pre, post = stats.pop("before"), stats.pop("after")
                a, b = sample(pre)
                c, d = sample(post)
                marked, before = stats.pop("marked_ns"), stats.pop("before_ns")
                require(pre[0] == post[0] <= stats["wall"][0])
                require(count(marked) and count(before) and marked <= stats["wall_ns"])
                require(a <= before <= b and c <= marked - before <= d)
            lo, hi = sample(stats["wall"])
            counts(
                {k: v for k, v in stats.items() if k != "wall"},
                ("wall_ns", "cpu_ns", "busy", "locked", "other", "concurrent"),
            )
            require(lo <= stats["wall_ns"] <= hi and stats["concurrent"] <= stats["wall"][0])
            require(stats["concurrent"] <= sum(plan["split"][1:]))
            require(bool(stats["concurrent"]) == bool(stats["wall"][0]))
            require(stats["wall"][0] or not stats["cpu_ns"])
            require(stats["wall"][-1] <= row["ns"])
            require(stats["busy"] + stats["locked"] + stats["other"] <= stats["wall"][0])
    else:
        require(row["checks"] == [] and row["io"] is None and row["hits"] == {})
        require(
            all(row[k] == {} for k in ("frames", "counters", "cache", "sql", "first", "refill"))
        )


def problems(row):
    key = "mixed" if row["load"] == "mixed" else "suffix"
    issues = []
    if row["failures"] or row["replacements"]:
        issues.append("worker")
    if row["signature"] != SIGNATURE[key] or (key == "mixed" and row["draws"] != DRAWS):
        issues.append("work")
    if row["detail"]:
        if key == "mixed" and (
            row["cpu"]["relay_ns"] is None or any(gpu is None for _, gpu in row["device_steps"])
        ):
            issues.append("timing")
        if digest(comparable(row["checks"])) != CHECKS[key]:
            issues.append("admission")
        if any(s["busy"] + s["locked"] + s["other"] for s in row["sql"].values()):
            issues.append("sqlite")
        if (
            not row["frames"]["worker_cpu_ns"]
            or not row["counters"]["assignments"]
            or not row["sql"]["read"]["wall"][0]
            or not sum(row["hits"].values())
        ):
            issues.append("coverage")
    return issues


def validate_block(name, results, identities, *, partial=False):
    expected = blocks()[name]
    require(type(results) is list and len(results) <= len(expected))
    require(partial or len(results) == len(expected))
    plan = schedule("screen")
    for item, result in zip(expected, results):
        validate_cell(result, item, plan=plan, identities=identities, routes=MIXED)


def compare(name, cells):
    """Keep timing-off and observed costs separate. The copied cache stands alone."""
    estimates = []
    observed = {(c["manager"], c["storage"], c["detail"]): c for c in cells}

    def pair(label, left, right):
        if left not in observed or right not in observed:
            return
        ref, trial = observed[left], observed[right]
        flags = [problems(ref), problems(trial)]
        if ref["draws"] != trial["draws"]:
            flags[1].append("draws")
        estimates.append(
            dict(
                name=name,
                comparison=label,
                issues=flags,
                saving=None if any(flags) else 1 - trial["ns"] / ref["ns"],
            )
        )

    if name == "snapshot":
        return [
            dict(name=name, comparison=c["load"], issues=[problems(c)], saving=None) for c in cells
        ]
    if name.startswith("mixed"):
        for detail in (True, False):
            pair(
                "scheduler-detail" if detail else "scheduler-off",
                ("python", "memory", detail),
                ("rust", "memory", detail),
            )
        pair("warm-storage", ("rust", "warm-disk", True), ("rust", "warm-memory", True))
        for kind in ("disk", "memory"):
            pair("reuse-" + kind, ("rust", kind, True), ("rust", "warm-" + kind, True))
    pair("storage", ("rust", "disk", True), ("rust", "memory", True))
    return estimates


def members(key, rows, verified, reason, identities):
    require(type(verified) is bool and HEX.fullmatch(key))
    require(reason in (None, "interrupted", "collection", "drift", "recheck"))
    require(verified == (reason is None))
    require(digest(identities) == ATTEMPTS or (not rows and not verified and identities == {}))
    names = list(blocks())
    require(len(rows) <= len(names) and (not verified or len(rows) == len(names)))
    entries, comparisons, windows = [], [], []
    for name, row in zip(names, rows):
        require(set(row) == {"name", "attempt", "status", "cells"})
        require(row["name"] == name and row["status"] in ("ok", "crash", "interrupted"))
        require(
            count(row["attempt"])
            and 0 < row["attempt"]
            and (row["status"] != "interrupted" or (not verified and row is rows[-1]))
        )
        validate_block(name, row["cells"], identities, partial=row["status"] != "ok")
        entries.append({k: row[k] for k in ("name", "attempt", "status")})
        windows.append(row["cells"])
        for comparison in compare(name, row["cells"]):
            if not verified or row["status"] != "ok":
                comparison["saving"] = None
            comparisons.append(comparison)
    data = {
        "attempts.jsonl": entries,
        "windows.jsonl": windows,
        "checks.jsonl": [identities],
        "comparisons.jsonl": comparisons,
    }
    manifest = dict(
        schema="007-focus-v1",
        reader=reader(),
        key=key,
        screen=SCREEN,
        build=schedule("screen")["builds"]["KB"],
        verified=verified,
        reason=reason,
        adopt=False,
        members={},
    )
    parts = {}
    for member, records in data.items():
        raw = b"".join(encode(record) + b"\n" for record in records)
        parts[member] = raw
        manifest["members"][member] = dict(
            size=len(raw), rows=len(records), sha256=sha256(raw).hexdigest()
        )
    parts["manifest.json"] = encode(manifest)
    return parts, comparisons


def write(root, key, rows, verified, reason, identities=None):
    parts, _ = members(key, rows, verified, reason, identities or {})
    require(sum(map(len, parts.values())) <= EXPANDED)
    with atomic_output(root / "review.zip") as stream:
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
            for name, raw in parts.items():
                z.writestr(name, raw)
        require(stream.tell() <= PACKED)


def observation(name, cell):
    """Report raw costs alongside the paired savings, including adverse cells."""
    fields = (
        "load",
        "manager",
        "storage",
        "detail",
        "ns",
        "tokens",
        "work",
        "replacements",
        "cpu",
        "counters",
        "hits",
        "io",
    )
    record = {k: cell[k] for k in fields}
    record.update(block=name, issues=problems(cell), errors=len(cell["failures"]))
    if cell["detail"]:
        events = cell["device_steps"]
        record.update(
            notified=cell["frames"]["notified"],
            refill=cell["refill"],
            first=cell["first"],
            write=cell["sql"]["write"],
            read=cell["sql"]["read"],
            step_wall_ns=sum(wall for wall, _ in events) if events else None,
            stream_ns=sum(v for _, v in events)
            if events and all(v is not None for _, v in events)
            else None,
        )
    return record


def read(path):
    require(not path.is_symlink() and path.stat().st_size <= PACKED)
    with ZipFile(path) as z:
        require(len(z.infolist()) == len(MEMBERS) and set(z.namelist()) == set(MEMBERS))
        remaining = EXPANDED
        data = {}
        for info in z.infolist():
            require(
                info.file_size <= remaining
                and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
            )
            require(info.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not info.flag_bits & 1)
            with z.open(info) as stream:
                raw = stream.read(remaining + 1)
            require(len(raw) == info.file_size)
            remaining -= len(raw)
            data[info.filename] = raw
    m = parse(data["manifest.json"])
    entries = [parse(line) for line in data["attempts.jsonl"].splitlines()]
    windows = [parse(line) for line in data["windows.jsonl"].splitlines()]
    rows = [dict(entry, cells=w) for entry, w in zip(entries, windows, strict=True)]
    rebuilt, comparisons = members(
        m["key"], rows, m["verified"], m["reason"], parse(data["checks.jsonl"])
    )
    require(data == rebuilt)
    complete = m["verified"] and all(row["status"] == "ok" for row in rows)
    return dict(
        archive=file_digest(path),
        complete=complete,
        adopt=False,
        reason=m["reason"],
        attempts=entries,
        comparisons=comparisons,
        observations=[observation(row["name"], cell) for row in rows for cell in row["cells"]],
        clean=complete and not any(any(pair["issues"]) for pair in comparisons),
    )
