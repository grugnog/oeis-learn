"""Compact, allowlisted, versioned profile handoff and offline review (stdlib)."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import zipfile

LIMIT = 30 * 1024**2
EXPANDED = 256 * 1024**2
TABLES = ("windows", "timeline", "diagnostics", "capacity", "opportunities")
MEMBERS = ("manifest.json", "review.md", *(name + ".jsonl" for name in TABLES))
KINDS = ("system", "python", "native", "rocm", "training", "calibration")
STATUSES = ("completed", "limited", "failed", "interrupted")
POOLS = ("fast", "solver", "check")
RATES = {"proposals_per_second": "proposals", "tokens_per_second": "decoded_tokens",
         "steps_per_second": "optimizer_steps"}
REASONS = {"interval only", "CPU samples unavailable", "invalid Python trace", "py-spy unavailable",
           "perf unavailable", "shapes unavailable", "dependency unavailable", "cancelled"}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def numbers(row, names):
    return {key: row[key] for key in names if type(row.get(key)) in (int, float) and math.isfinite(row[key])}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def portable(summary):
    tables = {k: [] for k in TABLES}
    manifest = dict(schema=1, passes={}, device=summary["device"], source_verified=summary["source_verified"],
                    revision=summary["revision"], profile_id=summary.get("profile_id"), clock="monotonic_ns")
    for kind in summary["modes"]:
        entry = summary["passes"][kind]
        data = summary["results"].get(kind, {})
        errors = list(data.get("limitations", []))
        if entry.get("reason"):
            errors.append(entry["reason"])
        refs = [dict(size=r["size"], sha256=r["sha256"]) for r in entry.get("artifacts", {}).values()]
        meta = dict(status=entry["status"], attempt=entry.get("number"), raw=refs,
                    limitations=[s if s in REASONS else "see local log" for s in errors],
                    representative=bool(data.get("representative") and summary["source_verified"]),
                    **numbers(data, ("prepare_s", "first_live_s", "warmup_s", "stop_to_exit_s",
                                     "start_ns", "end_ns", "cpu_capacity")))
        manifest["passes"][kind] = meta
        if "before" in data:
            meta.update(split=data["split"], opening=data["before"]["generation"], closing=data["after"]["generation"])
        if "training" in data:
            w = data["training"]
            row = dict(id=kind, **numbers(w, (*RATES.values(), "active_seconds", "first_ids",
                       "save_stalls", "wait_pct", "worker_failures", "decoder_steps")))
            row["occupancy"] = {pool: numbers(stats, ("assigned", "service"))
                                for pool, stats in w["occupancy"].items() if pool in POOLS}
            tables["windows"].append(row)
    return manifest, tables


def summarize(manifest, tables):
    result = {"passes": manifest["passes"], "windows": {}, "source_verified": manifest["source_verified"]}
    for window in tables["windows"]:
        row = window.copy()
        seconds = row["active_seconds"]
        for rate, name in RATES.items():
            row[rate] = row[name] / seconds if seconds else None
        row["per_active_hour"] = 3600 * row["first_ids"] / seconds if seconds else None
        row["per_million"] = 1e6 * row["first_ids"] / row["proposals"] if row["proposals"] else None
        result["windows"][row["id"]] = row
    return result


def render(summary):
    lines = ["# Discovery profile", "",
             "Review before sharing. Hardware, software, revision, timing and workload fingerprints remain.",
             "Keep raw traces and local logs private.", ""]
    if not summary["source_verified"]:
        lines.append("**Source verification failed. Withhold all performance estimates.**")
    for name, info in summary["passes"].items():
        lines.extend(["", f"## {name} — {info['status']}", "", ", ".join(info["limitations"])])
        if name == "system" and not info["representative"]:
            lines.append("Interval only. Whole-run estimates unavailable.")
        row = summary["windows"].get(name)
        if row and row["active_seconds"]:
            lines += [f"{row['proposals_per_second']:.2f} proposals/s, {row['tokens_per_second']:.1f} tokens/s, "
                      f"{row['steps_per_second']:.3f} steps/s over {row['active_seconds']:.3f} active seconds.",
                      "", "| Pool | Assigned | In service |", "| --- | --- | --- |"]
            for pool, stats in row["occupancy"].items():
                lines.append(f"| {pool} | {stats.get('assigned', 'unknown')} | {stats.get('service', 'unknown')} |")
    return "\n".join(lines) + "\n"


def pack(root, manifest, tables):
    for reduction in range(3):
        manifest["reduction"] = reduction
        report = render(summarize(manifest, tables))
        members = {name+".jsonl": b"".join(map(encode, rows)) for name, rows in tables.items()}
        members["review.md"] = report.encode()
        manifest["members"] = {k: dict(size=len(v), sha256=sha(v)) for k, v in members.items()}
        members["manifest.json"] = encode(manifest)
        with tempfile.NamedTemporaryFile(dir=root) as tmp:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                for name, content in members.items():
                    z.writestr(name, content)
            if tmp.tell() <= LIMIT and sum(map(len, members.values())) <= EXPANDED:
                tmp.flush()
                os.fsync(tmp.fileno())
                (root / "review.md").write_text(report)
                with open(root / "review.zip.pending", "wb") as stream:
                    tmp.seek(0)
                    stream.write(tmp.read())
                os.replace(root / "review.zip.pending", root / "review.zip")
                return
        if reduction == 0:
            tables["timeline"] = coarsen(tables["timeline"])
        elif reduction == 1:
            tables["diagnostics"] = [r for r in tables["diagnostics"] if r.get("kind") != "example"]
    raise ValueError("Mandatory review evidence exceeds archive budget. Raw evidence retained.")


def coarsen(rows):
    reduced = []
    for name in KINDS:
        group = [r for r in rows if r.get("pass") == name and r.get("kind") == "sample"]
        for i in range(0, len(group), 10):
            block = group[i:i+10]
            stats = {}
            for key in set().union(*(r["values"] for r in block)):
                values = [r["values"][key] for r in block if key in r["values"]]
                stats[key] = [min(values), max(values), sum(values)/len(values), len(values)]
            reduced.append(dict(kind="bin", **{"pass": name}, start_ns=block[0]["start_ns"],
                                end_ns=block[-1]["start_ns"], stats=stats, count=len(block)))
    return reduced + [r for r in rows if r.get("kind") != "sample"]


def export(root, summary):
    pack(root, *portable(summary))
