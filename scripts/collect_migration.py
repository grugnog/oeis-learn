"""Collect a private format-6 review ZIP from a stopped migration workspace."""

import argparse
from collections import Counter
from contextlib import closing, contextmanager
import fcntl
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import zipfile


FORMAT = "migration-review/v1"
MIB = 1 << 20
REVIEW_LIMIT = 8*MIB
MARKER_LIMIT = 64*MIB  # Two entries per shard. About 6 MiB at 29,269 shards.


class ReviewError(ValueError):
    """A path-free diagnostic safe to display on the terminal."""


def require(condition, message):
    if not condition:
        raise ReviewError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def checksum(value):
    require(re.fullmatch("[0-9a-f]{64}", value), "invalid identity digest")
    return value


def canonical(raw):
    result = json.loads(raw)
    require(isinstance(result, dict) and encode(result) == raw, "invalid or noncanonical record")
    return result


def number(n):
    require(type(n) is int and 0 <= n < 2**64, "invalid count or byte size")
    return n


def counts(row, keys):
    return {k: number(row[k]) for k in keys.split()}


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_blocks, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def opened(path, limit=None):
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "indirect or nonregular file")
    require(limit is None or before.st_size <= limit, "oversized migration record")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        require(stamp(os.fstat(stream.fileno())) == stamp(before), "replaced file")
        yield stream
        require(stamp(path.lstat()) == stamp(os.fstat(stream.fileno())) == stamp(before), "changed file")


def read(path, limit=REVIEW_LIMIT):
    with opened(path, limit) as stream:
        raw = stream.read(limit+1)
    require(len(raw) <= limit, "record grew while reading")
    return raw


def load_pins(work):
    """Check the host path and identity used by the pinned operator."""
    pins = canonical(read(work/"preflight-pins.json"))
    seal = pins.pop("seal", None)
    require(seal == digest(pins), "changed preflight pins")
    pins["seal"] = seal
    request, info = pins["request"], work.lstat()
    source, catalog, path = map(Path, request["paths"])
    require(path == work == work.resolve() and stat.S_ISDIR(info.st_mode)
            and info.st_dev == request["device"] and info.st_ino == request["directory"]
            and all(p.is_absolute() and ".." not in p.parts and not p.is_relative_to(work)
                    and not work.is_relative_to(p) for p in (source, catalog)),
            "moved workspace or changed device")
    settings = request["settings"]
    require(settings == dict(layout="parquet", rows=128, shard_groups=8, workers=number(settings["workers"]))
            and settings["workers"] and type(pins["retire_loop_probes"]) is bool
            and number(pins["reserve"]) == pins["reserve_floors"][str(info.st_dev)],
            "unexpected pinned settings or reserve")
    return pins


def validate_marker(raw, pins):
    """Match Rust identity::receipt framing and the original operator's input stamps."""
    require(len(raw) <= MARKER_LIMIT, "oversized preview")
    report = canonical(raw)
    seal = report.pop("digest", None)
    domain, payload = b"migration/staged/v2", encode(report)
    header = (b"oeis-id\x01" + len(domain).to_bytes(8, "big") + domain
              + (1).to_bytes(8, "big") + len(payload).to_bytes(8, "big"))
    h = sha256(header)
    h.update(payload)
    require(h.hexdigest() == seal, "changed preview")
    report["digest"] = seal
    request = pins["request"]
    stage, source, rollback = report["stage"], report["source"], report["rollback"]
    catalog, = stage["catalogs"]
    paths = [rollback["state"], catalog["path"], str(Path(stage["path"]).parent)]
    root = Path(paths[2])
    require(paths in (request["paths"], ["/source", "/catalog", "/out"])
            and stage["path"] == str(root/"stage") and report["destination"] == str(root/"new")
            and stage["format"] == 2 and report["operation"] == "migrate"
            and source["archive_format"] == 6 and rollback["merges_later_learning"] is False,
            "unexpected stage, paths or source format")
    publication = {k: source[k] for k in ("generation", "checkpoint_digest", "catalog_revision", "run_id",
                                          "model_version", "source_revision")}
    probes = report["pending"]["loop_probes"]
    require(digest(publication) == pins["publication"]
            and (probes is None or probes["retired"] is pins["retire_loop_probes"])
            and digest([source, rollback["assets"], stage["catalogs"], probes,
                        pins["retire_loop_probes"], request]) == pins["inputs"],
            "changed source, catalog, choices or publication")
    storage = report["storage"]
    build = request["build"]["build"]
    engine = sha256()
    for name, checksum in sorted(build["modules"].items()):
        if "/" not in name:
            engine.update(encode([name, checksum]))
    engine.update(build["native"].encode())
    require(storage["modules"] == engine.hexdigest() and storage["build"] == build["revision"]
            and storage["pyarrow"] == request["build"]["pyarrow"]
            and all(storage[k] == request["settings"][k] for k in ("layout", "rows", "shard_groups"))
            and storage["engine"] == "ordered-publication/v7"
            and storage["evidence_format"] == storage["inventory"]["domain"] == "ordered-evidence/v6"
            and storage["inventory"]["layout"] == "parquet"
            and report["target"]["guest"] == build["guest"]
            and source["catalog_revision"] == rollback["catalog_revision"] == report["target"]["revision"]
            and source["source_revision"] == rollback["revision"]
            and report["target"]["snapshot_file"] == catalog["files"]["snapshot.json"]
            and source["checkpoint_digest"] == rollback["assets"][f'generation-{source["generation"]:08d}.pt'],
            "incompatible stage build or policy")
    return report


def load_floors(work, pins, marker):
    record = canonical(read(work/".stage.reserve.json"))
    stage = marker["stage"]
    owner = digest([marker["rollback"]["state"], stage["path"], marker["destination"],
                    stage["catalogs"][0]["path"]])
    floors = record["floors"]
    require(owner == record["owner"] and record["digest"] == digest([owner, floors])
            and floors.keys() == pins["reserve_floors"].keys()
            and all(number(v) >= number(pins["reserve_floors"][d]) for d, v in floors.items()),
            "changed stage reserve or devices")
    return floors


def load_review(work, pins):
    with zipfile.ZipFile(io.BytesIO(read(work/"review.zip"))) as z:
        names = z.namelist()
        require(len(names) == len(set(names)) and "preflight.json" in names
                and set(names) <= {"preflight.json", "status.json", "failures.json"}
                and all(i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for i in z.infolist())
                and sum(i.file_size for i in z.infolist()) <= REVIEW_LIMIT, "unexpected review ZIP")
        contents = {key: z.read(key) for key in names}
        info = work.stat()
        entries = sorted((key, sha256(value).hexdigest()) for key, value in contents.items())
        require(z.comment == digest([info.st_dev, info.st_ino, entries]).encode(), "changed review ZIP")
    pre = canonical(contents["preflight.json"])
    cap = pre["capacity"]
    base = cap["scenarios"]["central"]
    inputs = counts(cap["source_bytes"], "archive lineage checkpoint model prior_scoring")
    population = dict(events=base["events"], results=cap["sample"].get("result_rows", base["result_rows"]),
                      templates=base["templates"], rollback=cap["rollback_bytes"]-inputs["prior_scoring"],
                      learner=inputs["checkpoint"], prompts=base["bytes"]["prompts"])
    require(pre["operation"] == "preflight" and pre["publication"] == pins["publication"]
            and pre["rehearsal"] == digest(dict(publication=pins["publication"], population=population))
            and pre["settings"] == pins["request"]["settings"]
            and pre["build"] == pins["request"]["build"]["build"]["revision"]
            and pre["refusals"] == [] and cap["blockers"] == {}
            and sum(inputs.values()) == cap["rollback_bytes"]
            and cap["sample"]["events"] == base["events"] and cap["sample"]["templates"] == base["templates"]
            and {d: v["reserve"] for d, v in cap["volumes"].items()} == pins["reserve_floors"],
            "preflight differs from pinned choices or census")
    failure = None
    if "status.json" in contents:
        last = canonical(contents["status.json"])
        failure = counts(last, "exit last_committed_ordinal last_committed_templates")
        failure["phase"] = last.get("phase") if last.get("phase") in PHASES else None
        failure["cut_requires_recovery"] = last.get("cut_requires_recovery") is True
    return pre, failure


def footprint(root, raw, marker, block):
    """One sequential hash pass over the sealed inventory. Never open SQLite or unpickle."""
    stage = marker["stage"]
    inventory = marker["storage"]["inventory"]
    shards = inventory["files"]
    components = {"work.sqlite": "image", "bundle.pt": "learner", "summary.json": "summary",
                  "membership-changes.jsonl.gz": "membership_export", "preview.json": "manifest"}
    directories = {"prompts": "prompts"}
    if shards:
        directories["shards"] = "segments"
    require({p.name for p in root.iterdir()} == components.keys() | directories.keys(),
            "unexpected sealed stage entries")
    for name, category in directories.items():
        parent = root/name
        require(stat.S_ISDIR(parent.lstat().st_mode), "indirect stage directory")
        for path in parent.iterdir():
            components[str(path.relative_to(root))] = category
            require(len(components) <= len(stage["files"])+1, "unexpected stage file")
    require(components.keys() == stage["files"].keys() | {"preview.json"}
            and sum(k == "segments" for k in components.values()) == len(shards) == inventory["shards"],
            "incomplete stage inventory")
    logical, allocated, copies = Counter(), Counter(), Counter()
    device = root.stat().st_dev
    before = {}
    checked, last = 0, time.monotonic()
    total = number(stage["bytes"]) + len(raw)
    for name, category in components.items():
        path = root/name
        info = path.lstat()
        before[path] = stamp(info)
        require(info.st_dev == device, "changed stage device")
        logical[category] += info.st_size
        allocated[category] += info.st_blocks*512
        copies[category] += ((info.st_size+block-1)//block)*block
        with opened(path) as stream:
            h = sha256()
            while chunk := stream.read(MIB):
                h.update(chunk)
                checked += len(chunk)
                if time.monotonic() - last >= 30:
                    print(f"Checking stage | {checked:,}/{total:,} bytes", file=sys.stderr, flush=True)
                    last = time.monotonic()
        expected = stage["files"].get(name) if name != "preview.json" else sha256(raw).hexdigest()
        require(h.hexdigest() == expected, "changed stage contents")
        if category == "segments":
            require(shards[path.name] == [info.st_size, expected], "inconsistent shard inventory")
    for totals in (logical, allocated, copies):
        totals["stage"] = sum(totals.values())
    require(logical["stage"] == stage["bytes"] + len(raw)
            and all(stamp(path.lstat()) == old for path, old in before.items()), "changed stage inventory")
    storage = marker["storage_components"]
    expected = dict(working=logical["image"]+98_304, prompts=logical["prompts"], other=81_920+len(raw),
                    recovery=logical["image"]+logical["segments"]+logical["learner"]+8192,
                    rollback=number(storage["rollback"]))
    expected.update(installed=sum(expected.values()), stage=logical["stage"])
    expected["after_install"] = expected["installed"]+expected["stage"]
    require(storage == expected and marker["storage_estimate_bytes"] == storage["after_install"],
            "stage differs from installation estimate")
    return dict(logical=logical, allocated=allocated, copies=copies, files=len(components),
                shards=len(shards), groups=number(inventory["blocks"]))


def histogram(values, names):
    require(isinstance(values, dict) and values.keys() <= set(names.split()), "unknown counter")
    return {k: number(n) for k, n in values.items()}


def preflight_summary(pre):
    cap = pre["capacity"]
    probes = cap["loop_probes"]
    if probes is not None:
        require(type(probes["retired"]) is bool, "unknown retirement decision")
        probes = dict(counts(probes, "waiting dispatched live consumed"), retired=probes["retired"])
    queue = cap["queue_validation"]
    require(queue["blockers"] == {} and cap["conversion"] in ("fit", "unknown", "insufficient")
            and cap["next_save"] in ("fit", "unknown", "insufficient"), "unexpected preflight decision")
    return dict(seconds=seconds(pre["seconds"]), conversion=cap["conversion"], next_save=cap["next_save"],
                sample=counts(cap["sample"], "events templates sampled sampled_results unknown_layouts missing_history"),
                mandatory=histogram(cap["mandatory"], "fast solver visible admit cross_admit ready_fits "
                                    "transfers rewrite_comparisons"),
                loop_probes=probes, blockers=cap["blockers"],
                queue_validation=counts(queue, "converted prior_ready pending_fits buffered_pages unknown_versions"),
                rollback_bytes=number(cap["rollback_bytes"]),
                files=counts(pre["files"], "shards stage_and_two_recoveries rotation_with_inputs stress_with_inputs"),
                source_bytes=counts(cap["source_bytes"], "archive lineage checkpoint model prior_scoring"),
                scoring_gaps=len(cap["scoring_gaps"]),
                proportional_hours=[seconds(h) for h in pre["duration"]["proportional_hours"]],
                upper_bound_hours=None)


def support_counts(db):
    """Count the verdict rows and the keys used by migration_impact._rows separately."""
    from itertools import groupby
    from operator import itemgetter

    repeated = set()
    verdicts = assignments = 0
    differences = dict(differing_fuel=0, differing_memory=0, differing_policy=0,
                       differing_revision=0, differing_held_out=0)
    start = last = time.monotonic()

    def progress():
        # The sort can run for minutes before SQLite delivers its first row.
        nonlocal last
        now = time.monotonic()
        if now - last >= 30:
            print(f"Checking support | {verdicts:,} verdicts grouped | elapsed {now-start:.0f}s",
                  file=sys.stderr, flush=True)
            last = now
        return 0

    db.set_progress_handler(progress, 250_000)
    rows = db.execute("""SELECT entry,structure,assignment,verdict FROM current_support
                         ORDER BY entry,structure,assignment""")
    for key, group in groupby(rows, itemgetter(0, 1, 2)):
        ids = [r[3] for r in group]
        verdicts += len(ids)
        assignments += 1
        if len(ids) == 1:
            continue
        repeated.add(key)
        # Only look up the execution contracts of the repeated assignments.
        details = [db.execute("""
            SELECT json_extract(e.binding,'$.executable.rules.fuel') AS differing_fuel,
                   json_extract(e.binding,'$.executable.rules.memory_bytes') AS differing_memory,
                   e.policy AS differing_policy, e.revision AS differing_revision,
                   json_extract(v.result,'$.held_out') AS differing_held_out, v.evaluation
            FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation
            WHERE v.id=?""", (identity,)).fetchone() for identity in ids]
        require(all(details) and len({r["evaluation"] for r in details}) == len(ids),
                "repeated support lacks distinct evaluations")
        for name in differences:
            values = {r[name] for r in details}
            require(None not in values, "incomplete evaluation for repeated support")
            differences[name] += len(values) > 1
    return repeated, dict(verdicts=verdicts, distinct_assignments=assignments,
                          repeated_assignments=len(repeated), extra_verdicts=verdicts-assignments,
                          **differences)


def check_support(root, marker, membership):
    """Opt-in only, after the stage inventory and all component hashes match."""
    import gzip
    try:
        import sqlite3
    except ImportError as exc:
        raise ReviewError("--verify-support requires Python with SQLite support") from exc

    print("Checking eligible verdicts and distinct assignments on the sealed image", file=sys.stderr, flush=True)
    image = root/"work.sqlite"
    try:
        with opened(image), closing(sqlite3.connect(image.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            repeated, result = support_counts(db)
    except sqlite3.Error as exc:
        code = getattr(exc, "sqlite_errorname", "SQLite error")
        raise ReviewError(f"cannot recount sealed support ({code}, SQLite {sqlite3.sqlite_version})") from exc

    support = membership["support"]
    require(result["verdicts"] == marker["current"]["bindings"]
            and result["distinct_assignments"] == support.get("retained", 0)+support.get("newly_eligible", 0),
            "sealed support counts differ from the current verdicts or distinct assignments")
    # Compare the sealed change export locally. Only aggregate counts leave the host.
    overlap = 0
    if repeated:
        h = sha256()
        new = 0
        with opened(root/"membership-changes.jsonl.gz") as stream, gzip.GzipFile(fileobj=stream) as changes:
            for raw in changes:
                h.update(raw)
                change = json.loads(raw)
                if change["kind"] == "supplier" and change["status"] == "newly_eligible":
                    new += 1
                    key = change["entry"], change["structure"], encode(change["assignment"]).decode()
                    overlap += key in repeated
        require(h.hexdigest() == marker["impact"]["sha256"]
                and new == membership["supplier"].get("newly_eligible", 0),
                "supplier changes differ from impact")
    return dict(result, new_suppliers_on_repeats=overlap)


def check_membership(membership, ordered):
    support, credit = membership["support"], membership["credit"]
    require(support.keys() <= {"retained", "withheld", "newly_eligible"}
            and credit.keys() <= {"retained", "withheld", "newly_eligible", "changed"},
            "unexpected support or credit status")
    require(credit.get("retained", 0)+credit.get("changed", 0) == support.get("retained", 0)
            and all(credit.get(k, 0) == support.get(k, 0) for k in ("newly_eligible", "withheld")),
            "inconsistent credit and support counts")

    training = membership["training"]
    names = {"retained", "withheld", "newly_eligible"}
    require(training.keys() <= names and membership["donor"].keys() <= names,
            "unexpected membership status")
    winner = membership["winner"]
    available = "unavailable" not in winner
    require(ordered is None or ordered == available, "winner availability differs from source")
    def totals(row):
        return tuple(row.get("retained", 0) + row.get(k, 0) for k in ("withheld", "newly_eligible"))
    if available:
        require(winner.keys() <= names and totals(winner) == totals(training)
                and winner.get("retained", 0) <= training.get("retained", 0),
                "winner counts differ from training")
    supplier = membership["supplier"]
    # Unavailable provenance can hide either side of an unchanged slot.
    old, new = (total - known for total, known in zip(totals(training), totals(supplier)))
    unknown = supplier.get("unknown", 0)
    require(supplier.keys() <= names | {"unknown"} and min(old, new) >= 0
            and max(old, new) <= unknown <= old+new
            and old+new-unknown+supplier.get("retained", 0) <= training.get("retained", 0),
            "supplier counts differ from training")


def stage_summary(marker, pre, measured, *, support_root=None):
    cap = pre["capacity"]
    history, expected, impact = marker["historical"], marker["expected"], marker["impact"]
    storage, source = marker["storage"]["inventory"], marker["source"]
    queue, pending, rolled = cap["queue_validation"], marker["pending"], marker["rollback"]
    require(pre["source_digest"] == digest([rolled["assets"], marker["stage"]["catalogs"]])
            and source["generation"] == pre["generation"]
            and marker["storage_components"]["rollback"] == cap["rollback_bytes"]
            and source["model_version"] == expected["model_version"] == cap["counts"]["model_version"]
            and source["compact_weights_sha256"] == expected["compact_weights_sha256"],
            "source or learner differs from preflight")
    classes = histogram(history["classification"], "reusable quarantined pending unavailable limited")
    reasons = histogram(history["reasons"], "verified_end legacy_cap missing_history revoked_proof extension "
                        "changed_source changed_split changed_guest changed_execution missing_selection "
                        "unfinished_check incompatible_history source_unavailable prompt_unavailable main_only "
                        "changed_pairs below_minimum incomplete_coverage")
    require(history["events"] == cap["sample"]["events"] == storage["events"] == expected["audits"]
            == sum(classes.values()) == sum(reasons.values())
            and classes == storage["classification"] == impact["decisions"] and reasons == impact["reasons"]
            and history["entries"] == cap["counts"]["sequences_solved"]
            and history["programs"] == cap["counts"]["verified_structures"]
            and marker["current"] == expected["current"], "unreconciled historical or current counts")
    require(pending["jobs"] == expected["jobs"] == queue["pending_fits"]
            and pending["legacy_version_unknown"] == queue["unknown_versions"]
            and pending["converted"] == queue["converted"] and pending["blockers"] == {}
            and pending["ready_fits"] == expected["ready_fits"] == queue["prior_ready"]+queue["converted"]
            and pending["loop_probes"] == cap["loop_probes"]
            and pending["transfers"] == cap["mandatory"]["transfers"]
            and expected["original_repairs"] == impact["mandatory_repairs"], "unreconciled pending work")
    mandatory = cap["mandatory"]
    require(queue["blockers"] == {} and not cap["blockers"] and not mandatory["rewrite_comparisons"]
            and sum(mandatory.get(k, 0) for k in ("fast", "solver")) == pending["jobs"]
            and sum(mandatory.get(k, 0) for k in ("admit", "cross_admit", "visible")) == pending["converted"]
            and mandatory["ready_fits"] == queue["prior_ready"]
            and queue["unknown_versions"] <= pending["jobs"] + pending["converted"],
            "pending stage counts differ from preflight")
    membership = {}
    for kind in ("training", "donor", "support", "credit", "supplier", "winner"):
        values = impact["membership"][kind]
        if kind == "winner" and "unavailable" in values:
            require(values == {"unavailable": "source has no winner snapshot"}, "ambiguous winner evidence")
            membership[kind] = dict(unavailable=True)
        else:
            membership[kind] = histogram(values, "retained withheld newly_eligible changed unknown")
    for kind, field in (("training", "programs"), ("donor", "entries")):
        row = membership[kind]
        require(row.get("retained", 0)+row.get("newly_eligible", 0) == expected["current"][field],
                f"current {kind} membership differs from impact")
    check_membership(membership, source.get("verified_fields", {}).get("ordered_winners"))
    extra = {}
    if support_root is None:
        row = membership["support"]
        require(row.get("retained", 0)+row.get("newly_eligible", 0) == expected["current"]["bindings"],
                "support assignments differ from verdict count. Recount with --verify-support")
    else:
        extra["support_check"] = check_support(support_root, marker, membership)
    return dict(footprint=measured, **extra,
                historical=dict(counts(history, "events programs entries compatible_prefix_pairs quarantined "
                                       "extensions missing_originals changed_splits"),
                                classification=classes, reasons=reasons, decisions_sha256=checksum(history["digest"])),
                current=counts(expected["current"], "entries programs bindings"),
                membership=membership, membership_sha256=checksum(impact["sha256"]),
                changes=counts(impact, "mandatory_repairs queued_repairs withdrawals optional_reviews_queued "
                               "unavailable_originals"),
                pending=dict(counts(pending, "jobs ready_fits converted transfers legacy_version_unknown "
                                    "discarded_draws dropped_parents dropped_best"),
                             carried_draws=sum(map(number, pending["carried_draws"])),
                             blockers=pending["blockers"], work_items=number(expected["pending"])),
                learner=dict(model_version=number(expected["model_version"]), compact_weights_match=True,
                             continuation_sha256=checksum(expected["continuation"]), roots_sha256=digest(expected["roots"])),
                rollback=dict(assets=len(rolled["assets"]), bytes=number(cap["rollback_bytes"]),
                              merges_later_learning=False, assets_sha256=digest(rolled["assets"])))


def lifecycle(sizes):
    """Rebase migration_capacity.compact_scenario on the sealed files, excluding the stage."""
    image, segments, learner = (sizes[k] for k in ("image", "segments", "learner"))
    manifest, journal = sizes["manifest"], sizes["journal"]
    live = image + 98_304 + sizes["prompts"] + 81_920 + manifest
    recovery = image + segments + learner + 8192
    installed = sizes["rollback"] + live + recovery
    # The second slot has its own shards. A healthy third save can reuse slot one's shards.
    saved = installed + recovery + 2*106_496 + 180_224
    rotation = saved + image + learner + journal + sizes["retirement_pack_limit"]
    return dict(source_load=dict(python_temp=learner),
                backup=dict(work=live + learner + 2*(image + learner + manifest) + segments + 4*MIB, temp=image),
                rollback_copy=dict(work=installed),
                restore=dict(work=installed + 2*image, temp=image, python_temp=image),
                next_save=dict(work=saved + journal),
                rotation=dict(work=rotation),
                maintenance=dict(work=rotation + image + learner, python_temp=image))


def project(phases, roles, free, reserve):
    """Group simultaneous writes on this device and deduct the reserve once."""
    table = {}
    for name, needs in phases.items():
        amount = sum(number(v) for role, v in needs.items() if role in roles)
        margin = None if free is None or not amount else number(free)-number(reserve)-amount
        extra = 0 if not amount else None if margin is None else max(0, -margin)
        table[name] = dict(additional_bytes=amount, margin_bytes=margin, extra_free_needed_bytes=extra)
    peak = max(table, key=lambda k: table[k]["additional_bytes"])
    return dict(phases=table, peak_phase=peak if table[peak]["additional_bytes"] else None,
                extra_free_needed_bytes=table[peak]["extra_free_needed_bytes"])


def forecast(cap, volume, measured):
    """The preflight base was sampled independently of its last free-space reading."""
    available = volume["available_after_reserve"]
    require(type(available) is int and available <= number(volume["initial_free"])-number(volume["reserve"]),
            "inconsistent preflight allowance")
    result = {}
    for name in ("lower", "central", "upper"):
        phases = volume["phases"][name]
        if name != "lower":
            scenario = cap["scenarios"][name]
            expected = {phase: sum(number(n) for k, n in needs.items() if k in volume["roles"])
                        for phase, needs in scenario["phases"].items() if needs.keys() & set(volume["roles"])}
            require(phases == expected and scenario["bytes"]["rollback"] == cap["rollback_bytes"]
                    and scenario["events"] == cap["sample"]["events"], "inconsistent preflight device phases")
        conversion = max((number(n) for k, n in phases.items() if k not in ("next_save", "rotation", "maintenance")),
                         default=0)
        save = phases.get("next_save", 0)
        both = max(save, conversion)
        maintenance = max(phases.get("rotation", 0), phases.get("maintenance", 0))
        require(volume["conversion_bytes"][name] == conversion
                and volume["next_save_bytes"][name] == save and volume["through_save_bytes"][name] == both
                and volume["maintenance_bytes"][name] == maintenance
                and volume["through_save_margin_bytes"][name] == available-both,
                "inconsistent preflight margin")
        if name == "upper":
            require(volume["margin_bytes"] == available-conversion
                    and volume["next_save_margin_bytes"] == available-save
                    and volume["maintenance_margin_bytes"] == available-maintenance,
                    "inconsistent stress margin")
        result[name] = dict(conversion_bytes=conversion, next_save_bytes=save, through_save_margin_bytes=available-both,
                            maintenance_bytes=maintenance, maintenance_margin_bytes=available-maintenance)
        if name != "lower" and "stage" in volume["roles"]:
            components = counts(scenario["bytes"], "stage image segments learner prompts manifest")
            result[name]["components"] = components
            if measured:
                result[name]["allocated_minus_forecast"] = {
                    k: measured["allocated"][k]-n for k, n in components.items()}
    return result


def models(cap, measured):
    """Use rounded private copies and preserve the higher preflight sensitivity case."""
    models = {}
    for name, prior in (("measured", None), ("stress", cap["scenarios"]["upper"]["bytes"])):
        sizes = {key: max(measured["copies"][key], measured["allocated"][key], number(prior[key]) if prior else 0)
                 for key in ("image", "segments", "learner", "prompts", "manifest")}
        sizes["learner"] = max(sizes["learner"], cap["source_bytes"]["checkpoint"])
        image = sizes["image"]
        # checkpoint_pages.archive_bound for the standalone image.
        sizes.update(rollback=cap["rollback_bytes"], journal=(2 if prior else 1)*image,
                     retirement_pack_limit=image+((image+65535)//65536)*1100+512)
        phases = lifecycle(sizes)
        # Additional checks made by the pinned installer before writing or copying.
        inventory = cap["scenarios"]["central"]["bytes"]["prompts"]
        phases["catalog_projection"] = dict(work=4*MIB+4*inventory, temp=inventory)
        phases["restore_stage"] = dict(work=measured["logical"]["stage"]-measured["logical"]["manifest"]
                                      + sizes["rollback"])
        models[name] = dict(sizes=sizes, phases=phases)
    return models


def device_table(work, cap, floors, measured):
    locations = {}
    for path in (work, work/"tmp"):
        if os.path.lexists(path):
            require(stat.S_ISDIR(path.lstat().st_mode), "indirect temporary directory")
            locations[str(path.stat().st_dev)] = path
    cases = models(cap, measured) if measured else None
    devices, owners = {}, {}
    for device, volume in cap["volumes"].items():
        roles = volume["roles"]
        require(re.fullmatch("[0-9]{1,20}", device) and isinstance(roles, list) and roles, "invalid preflight device")
        for role in roles:
            require(role not in owners, "duplicate device role")
            owners[role] = device
        free = inodes = None
        if device in locations:
            try:
                fs = os.statvfs(locations[device])
                free = number(fs.f_bavail*fs.f_frsize)
                inodes = number(fs.f_favail) if fs.f_files else None
            except OSError:
                pass
        reserve = number(floors[device])
        if cases:
            high = cases["stress"]["sizes"]
            writes = {"work": max(high["image"], high["learner"], high["manifest"], 4*MIB),
                      "temp": high["image"], "python_temp": max(high["image"], high["learner"])}
            reserve = max(reserve, 2*max((writes.get(role, 0) for role in roles), default=0),
                          (free+9)//10 if free is not None else 0)
        remaining = {key: project(case["phases"], roles, free, reserve) for key, case in cases.items()} if cases else None
        devices[device] = dict(roles=roles, source_pinned_bytes=number(volume["source_pinned_bytes"]),
                               initial_free_bytes=volume["initial_free"], preflight_reserve_bytes=volume["reserve"],
                               forecast=forecast(cap, volume, measured), free_bytes=free, free_inodes=inodes,
                               persisted_reserve_bytes=floors[device], reserve_bytes=reserve, remaining=remaining)
    require(set(owners) == set("work stage preview temp python_temp source catalog".split())
            and owners["work"] == owners["stage"] == owners["preview"] == str(work.stat().st_dev),
            "inconsistent device map")
    return devices, {key: v["sizes"] for key, v in cases.items()} if cases else None


PHASES = frozenset("""
    validate_source authenticate_archive validate_membership validate_training validate_loop_winners
    validate_references validate_templates pin_catalog capacity preflight_complete catalog_projection
    checking_committed_blocks preparing_evidence verifying_evidence verify_publication
    checking_verified_publication audit_indexes audit_order verify_completed_indexes proposal_templates
    final_copy pending_work reconcile membership_impact verify_continuation seal_stage
""".split())


def seconds(value):
    require(type(value) in (int, float) and 0 <= value < 1e12, "invalid duration")
    return value


def log_summary(path, marker, pre, guarded):
    """Only a matching terminal preparation record can attribute timing to this stage."""
    last = result = None
    peaks = Counter()
    samples = 0
    earliest = {}
    with opened(path) as stream:
        for raw in iter(lambda: stream.readline(REVIEW_LIMIT+1), b""):
            require(len(raw) <= REVIEW_LIMIT, "oversized progress record")
            if not raw.startswith(b"{"):
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                continue  # A killed or interleaved log may have partial lines.
            if row.get("operation") == "prepared":
                require(result is None and row["digest"] == marker["digest"]
                        and row["events"] == marker["historical"]["events"]
                        and row["stage_bytes"] == marker["stage"]["bytes"]
                        and row["blockers"] == marker["pending"]["blockers"], "different stage in preparation log")
                result = row
            if "phase" not in row or "elapsed_s" not in row:
                continue
            require(result is None and seconds(row["elapsed_s"]) >= (last or {}).get("elapsed_s", 0),
                    "mixed preparation attempts")
            if "forecast" in row:
                f = row["forecast"]
                require(f["authenticated_inputs"] == pre["source_digest"] and f["source"] == marker["source"]
                        and f["build"] == pre["build"] and f["sample"]["events"] == pre["capacity"]["sample"]["events"]
                        and (not guarded or f["volumes"] == pre["capacity"]["volumes"]), "different forecast in log")
            for device, reading in row.get("devices", {}).items():
                require(device in pre["capacity"]["volumes"], "unknown progress device")
                free = number(reading["free_bytes"])
                minimum = number(reading["minimum_free_bytes"])
                start = minimum + number(reading["peak_device_delta_bytes"])
                require(minimum <= free and free - number(reading["reserve_bytes"]) == reading["margin_bytes"]
                        and earliest.setdefault(device, start) == start, "inconsistent progress readings")
            for key in ("work_bytes", "scratch_bytes", "shard_bytes", "sidecar_bytes", "peak_rss_kib"):
                if key in row:
                    peaks[key] = max(peaks[key], number(row[key]))
            samples += 1
            last = row
    if result is None or result["inspected"] is True:
        return None
    require(type(result["resumed"]) is bool and result["inspected"] is False, "unknown preparation mode")
    elapsed = seconds(result["seconds"])
    if not last or last["phase"] != "preview_complete":
        return None
    require(last["last_committed_ordinal"] == result["events"]
            and abs(last["elapsed_s"]-elapsed) < 2 and last["devices"].keys() == pre["capacity"]["volumes"].keys(),
            "inconsistent preparation completion")
    readings = {d: counts(v, "free_bytes reserve_bytes minimum_free_bytes peak_device_delta_bytes")
                for d, v in last["devices"].items()}
    return dict(seconds=elapsed, resumed=result["resumed"], includes_preflight=guarded, samples=samples,
                observed_machine_seconds=round(elapsed+(0 if guarded else seconds(pre["seconds"])), 3),
                last_committed_ordinal=number(last["last_committed_ordinal"]), devices=readings, peaks=peaks,
                phase_seconds={k: seconds(v) for k, v in last["seconds"].items() if k in PHASES},
                nested_seconds={k: seconds(v) for k, v in last.get("nested_seconds", {}).items()
                                if k in ("publication", "proof_preparation", "source_checks", "worker_wait")})


def inspect_workspace(work, pins, *, verify_support=False):
    pre, failure = load_review(work, pins)
    missing = ["Installation, cold restore, save growth and the 24-hour training horizon require observations."]
    state = "interrupted" if failure or (work/".stage.preparing").exists() else "preflight"
    identity = dict(generation=number(pre["generation"]), settings=pre["settings"],
                    publication=checksum(pre["publication"]), rehearsal=checksum(pre["rehearsal"]),
                    source_digest=checksum(pre["source_digest"]),
                    build=pre["build"] if re.fullmatch("[0-9a-f]{7,64}", pre["build"]) else None,
                    build_sha256=digest(pins["request"]["build"]), drivers_sha256=digest(pins["request"]["drivers"]))
    floors = pins["reserve_floors"]
    measured = stage = progress = None
    if os.path.lexists(work/"stage"):
        root = work/"stage"
        require(stat.S_ISDIR(root.lstat().st_mode) and root.stat().st_dev == work.stat().st_dev,
                "indirect or moved stage")
        raw = read(root/"preview.json", MARKER_LIMIT)
        marker = validate_marker(raw, pins)
        floors = load_floors(work, pins, marker)
        # Never export the digest used for installation.
        identity["stage_file_sha256"] = sha256(raw).hexdigest()
        identity["producer"] = marker["source"]["source_revision"]
        if not re.fullmatch("[0-9a-f]{7,64}", identity["producer"] or ""):
            identity["producer"] = None
        identity["catalogs_sha256"] = digest(marker["stage"]["catalogs"])
        measured = footprint(root, raw, marker, os.statvfs(root).f_frsize)
        stage = stage_summary(marker, pre, measured, support_root=root if verify_support else None)
        state = "sealed_with_scratch" if (work/".stage.preparing").exists() else "sealed"
        for path in work.iterdir():
            if re.fullmatch(r"(?:prepare(?:-if-ready)?\.[a-zA-Z0-9]{8}\.log|joblog-prepare(?:-if-ready)?)", path.name):
                attempt = log_summary(path, marker, pre, "if-ready" in path.name)
                if attempt is not None:
                    require(progress is None, "ambiguous successful preparations")
                    progress = attempt
        if progress is None:
            missing.append("No complete matching preparation log. Duration and progress are unavailable.")
        elif progress["resumed"] or failure:
            missing.append("Duration covers the successful attempt only. Earlier machine time is unknown.")
    else:
        missing.append("No sealed stage. A failure status is only a hint about interrupted work.")
    if any(os.path.lexists(work/name) for name in ("new", ".new.migrating")):
        state = "destination_present"
        measured = None
        missing.append("Existing destination. Remaining allocations cannot be inferred from the stage.")
    devices, sizes = device_table(work, pre["capacity"], floors, measured)
    for record in devices.values():
        if record["free_bytes"] is None and set(record["roles"]) - {"source", "catalog"}:
            missing.append("Current free space unavailable on a writing device.")
    report = dict(format=FORMAT, review_only=True, state=state, identity=identity,
                  preflight=preflight_summary(pre), stage=stage, progress=progress, failure=failure,
                  devices=devices, projected_sizes=sizes, training="unknown", missing=missing)
    report["binding"] = digest([FORMAT, pins["seal"], report])
    return report


def collect(work, output, *, verify_support=False):
    """Write exactly one fresh private file outside the workspace and both inputs."""
    work, output = Path(work).absolute(), Path(output).absolute()
    require(work == work.resolve(strict=True) and output.parent == output.parent.resolve(strict=True),
            "indirect workspace or output directory")
    with opened(work/"operator.lock") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        pins = load_pins(work)
        require(not any(output.is_relative_to(root) for root in pins["request"]["paths"]),
                "output overlaps protected files")
        require(not os.path.lexists(output), "choose a new output")
        watch = [work, work/"preflight-pins.json", work/"review.zip", work/".stage.reserve.json",
                 work/"stage", work/"stage/preview.json", work/"stage/shards", work/"stage/prompts"]
        if verify_support:
            watch.extend((work/"stage/work.sqlite", work/"stage/membership-changes.jsonl.gz"))
        def stamps():
            return {p: stamp(p.lstat()) for p in watch if os.path.lexists(p)}
        before = stamps()
        try:
            report = inspect_workspace(work, pins, verify_support=verify_support)
            require(not verify_support or report["stage"] is not None, "support verification needs a sealed stage")
        except (KeyError, TypeError, AttributeError, OverflowError) as exc:
            raise ReviewError("missing or malformed migration field") from exc
        require(before == stamps(), "workspace changed during collection")
        raw = encode(report)
        require(len(raw) <= 64 << 10, "oversized review")
        with os.fdopen(os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "wb") as f:
            with zipfile.ZipFile(f, "w", compression=zipfile.ZIP_DEFLATED) as z:
                z.writestr("migration.json", raw)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--verify-support", action="store_true",
                        help="recount verdicts and distinct assignments on the verified read-only stage")
    args = parser.parse_args()
    try:
        report = collect(args.workspace, args.output, verify_support=args.verify_support)
    except BlockingIOError:
        parser.error("operator busy. Wait for it to exit.")
    except ReviewError as error:
        parser.error(str(error))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, EOFError, zipfile.BadZipFile):
        parser.error("collection failed. Check original workspace, receipts, logs, and fresh external output.")
    print("Review only |", report["state"], "| generation", report["identity"]["generation"])
    if report["stage"]:
        print(report["stage"]["historical"]["events"], "historical events")
        if check := report["stage"].get("support_check"):
            print(f"Verified {check['verdicts']:,} verdicts across {check['distinct_assignments']:,} "
                  f"distinct assignments, {check['repeated_assignments']:,} with multiple verdicts")
    for device, record in report["devices"].items():
        if record["remaining"] and "work" in record["roles"]:
            for scenario, result in record["remaining"].items():
                print(f"Device {device} | {scenario} | extra bytes through maintenance "
                      f"{result['extra_free_needed_bytes']} | peak {result['peak_phase']}")
    for reason in report["missing"]:
        print(reason)


if __name__ == "__main__":
    main()
