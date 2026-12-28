"""Private, bounded checker study evidence. No preview or installation authority."""

import json
import math
import os
import re
import zipfile
import zlib

from oeis_learn.tested import encode
from scripts import migrate_storage as operator
from scripts.profile_storage import fingerprint
from scripts.profile_workload import is_digest

LIMIT = 8 << 20


def census(preflight):
    capacity = preflight["capacity"]
    return fingerprint([preflight["source_digest"], preflight["publication"], capacity["loop_probes"],
                        capacity["mandatory"], capacity["queue_validation"], capacity["blockers"], "simulation only"])


def binding(report):
    return fingerprint([report[k] for k in ("pins", "census", "sample_root", "sample", "sample_seal")])


def _allowance(report):
    volumes = report.get("allowance")
    if not isinstance(volumes, dict) or not volumes or not report.get("space_phase"):
        raise ValueError("missing checker allowance")
    for key, volume in volumes.items():
        free, floor = volume["free_bytes"], volume["reserve_bytes"]
        low = volume["minimum_free_bytes"]
        delta = volume["peak_device_delta_bytes"]
        if (not key.isdecimal() or any(type(n) is not int or n < 0 for n in (free, floor, low, delta))
                or low > free or free-floor != volume["margin_bytes"]
                or floor < max(report["pins"]["reserve"], (low+delta+9)//10)):
            raise ValueError("invalid checker volume")


def _positive(value):
    return type(value) in (int, float) and 0 < value < math.inf


def _validate(report):
    if (report["version"] != 2 or type(report["sequence"]) is not int or report["sequence"] < 1
            or report["simulation_only"] is not True or not isinstance(report["pins"], dict)
            or report["status"] not in ("running", "incomplete", "complete")
            or not isinstance(report["phase"], str) or not report["phase"]
            or not isinstance(report["failures"], list) or len(report["failures"]) > 8
            or not isinstance(report["holds"], list) or not report["holds"]
            or not isinstance(report["arms"], list)):
        raise ValueError("invalid checker review")
    if "allowance" in report or "preflight" in report:
        _allowance(report)
    if "preflight" in report:
        probes = report["preflight"]["capacity"]["loop_probes"]
        if (report["census"] != census(report["preflight"])
                or probes is not None and (probes["retired"] is not False or probes["would_retire"] is not True)):
            raise ValueError("changed checker census or simulated retirement")
    if "sample" not in report:
        if (report["arms"] or report["status"] == "complete" or
                {"control", "sample_root", "sample_seal", "binding", "recovery", "sqlite", "parquet"} & report.keys()):
            raise ValueError("missing checker sample")
        return
    sample = report["sample"]
    if (not re.fullmatch(r"cut-[a-z0-9_]{8}", report["sample_root"])
            or type(sample["events"]) is not int or not 0 < sample["events"] <= 2*report["pins"]["size"]
            or sample["requested"] != report["pins"]["size"] or sample["rehearsal"] is not True
            or sample["publication"] != report["preflight"]["publication"]
            or sample["head"] != report["preflight"]["generation"] or sample["held_out"] is not False
            or len(sample["rowid_thirds"]) != 3 or sum(sample["rowid_thirds"]) != sample["events"]
            or not all(map(is_digest, (sample["sampled_rows"], sample["publication"], report["sample_seal"])))
            or report["binding"] != binding(report)):
        raise ValueError("changed sample binding")
    order = report["pins"]["order"]
    if len(report["arms"]) > len(order):
        raise ValueError("unexpected checker positions")
    if "control" in report:
        control = report["control"]
        if (control["historical"]["events"] != sample["events"] or not _positive(report["control_s"])
                or not all(is_digest(control[k]) for k in ("ordered", "ranked")) or not control["expected"]):
            raise ValueError("changed checker control")
    for i, arm in enumerate(report["arms"]):
        if (arm["workers"] != order[i] or arm["work"] != fingerprint(report["control"])
                or sum(c["events"] for c in arm["commits"]) != sample["events"]
                or not all(type(c["events"]) is int and c["events"] > 0 and _positive(c["seconds"])
                           for c in arm["commits"]) or not _positive(arm["preview_s"])
                or arm["rates"]["interior"] is not None and not _positive(arm["rates"]["interior"])):
            raise ValueError("unmatched checker position")
    for layout in ("sqlite", "parquet"):
        if layout in report and (len(report["arms"]) != len(order)
                                 or report[layout]["work"]["ordered"] != report["control"]["ordered"]):
            raise ValueError("unmatched installed sample")
    if report.get("recovery", {}).get("completed"):
        recovery = report["recovery"]
        if (recovery["copies"] != [2, 1] or recovery["rollback"] is not True
                or recovery["pressure"] != "stopped safely" or recovery["committed"]+recovery["resumed"] != sample["events"]
                or report["sqlite"]["work"] != report["parquet"]["work"]):
            raise ValueError("incomplete recovery proof")
    elif report["status"] == "complete":
        raise ValueError("missing recovery proof")


def previous(root):
    path = root/"review.zip"
    if not os.path.lexists(path):
        return None, None
    st = path.lstat()
    if path.is_symlink() or not path.is_file() or st.st_nlink != 1 or st.st_size > LIMIT:
        raise ValueError("indirect or excessive review, preserve it and use a fresh workspace")
    try:
        with zipfile.ZipFile(path) as archive:
            item, = archive.infolist()
            if (item.filename != "checks.json" or item.file_size > LIMIT or item.compress_size > LIMIT
                    or item.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)):
                raise ValueError("unexpected review contents")
            raw = archive.read(item)
            if len(raw) > LIMIT or archive.comment != operator._owner(root, {"checks.json": raw}):
                raise ValueError("unbound review")
            report = json.loads(raw)
            if raw != encode(report):
                raise ValueError("noncanonical checker review")
            _validate(report)
            return (st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns), report
    except (zipfile.BadZipFile, ValueError, TypeError, KeyError, AttributeError, RuntimeError,
            EOFError, zlib.error, OverflowError) as e:
        raise ValueError("invalid checker review, preserve it and use a fresh workspace") from e


def fresh(root):
    """Allow only an empty workspace or launcher residue from before the guest wrote its first record."""
    for path in root.iterdir():
        if not path.is_symlink():
            if path.name == "tmp" and path.is_dir() and not any(path.iterdir()):
                continue
            if path.is_file() and path.stat().st_nlink == 1:
                if (path.name == "checkers.lock" and path.stat().st_size == 0
                        or re.fullmatch(r"checkers\.[a-zA-Z0-9]{8}\.log", path.name)):
                    continue
        raise ValueError("missing review with private remnants, preserve them and use a fresh workspace")


def save(root, report):
    stamp, old = previous(root)
    if ((old and old["pins"] != report["pins"]) or report["sequence"] != (old["sequence"] if old else 0)):
        raise ValueError("missing or changed checker review")
    if not old:
        fresh(root)
    next_record = dict(report, sequence=report["sequence"]+1)
    _validate(next_record)
    if old and "allowance" in old:
        previous_volumes, current = old["allowance"], report.get("allowance", {})
        if (set(previous_volumes) != set(current) or any(current[k]["reserve_bytes"] < v["reserve_bytes"]
                                                          for k, v in previous_volumes.items())):
            raise ValueError("missing or reduced checker reserve")
    raw = encode(next_record)
    # Leave room for zip headers and incompressible deflate overhead.
    if len(raw) > LIMIT - 16384:
        raise ValueError("excessive checker review")
    path = operator._write_review(root, {"checks.json": raw}, previous=stamp)
    if path != root/"review.zip":
        raise ValueError("concurrent change to checker review")
    report["sequence"] = next_record["sequence"]
