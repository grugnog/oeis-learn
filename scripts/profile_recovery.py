"""Read-only recovery and trace regrouping from stopped HIP profiles."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import sqlite3
import tempfile
from types import SimpleNamespace

import profile_capture as host
import profile_report as report
import profile_review as review


def read(path):
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or redirected profile record {path}")
    return review.json_record(path.read_bytes())


def checked_profile(root, dest):
    profile = read(root / "manifest.json")
    summary = read(root / "summary.json")
    inputs = profile["inputs"]
    if (profile["schema"] != 1 or profile["id"] != host.digest(inputs)
            or summary["profile_id"] != profile["id"] or summary["modes"] != inputs["schedule"]
            or summary["revision"] != inputs["revision"] or summary["image"] != inputs["image"]
            or summary["device"] != inputs["options"][inputs["options"].index("--device") + 1]
            or summary["source_verified"] is not True):
        raise ValueError("Missing source verification or inconsistent profile identity")
    decision = host.selection(inputs["source"])
    if summary.get("generation_decision", decision) != decision:
        raise ValueError("Selection differs from the capture manifest")
    if decision:
        summary["generation_decision"] = decision
    for path in (root, Path(inputs["source"]["state"]), Path(inputs["source"]["root"])):
        if dest.is_relative_to(path) or path.is_relative_to(dest):
            raise ValueError("Use a separate destination outside the profile, state and catalog")
    return profile, summary


def selected(root, dest):
    profile, summary = checked_profile(root, dest)
    inputs = profile["inputs"]
    base = root / "attempts/system"
    choice = read(base / "selected.json")
    attempt = base / f"{choice['number']:04d}"
    receipt = read(attempt / "receipt.json")
    if (receipt["status"] not in ("failed", "interrupted") or receipt["kind"] != "system"
            or receipt["number"] != choice["number"] or host.digest(receipt) != choice["sha256"]
            or receipt["key"] != host.attempt_key(profile["id"], "system")
            or summary["passes"]["system"] != {k: v for k, v in receipt.items() if k != "result"}
            or summary["results"]):
        raise ValueError("Expected the selected failed or interrupted system attempt")
    return summary, attempt / "system", inputs


def records(path, entry, limitations):
    """Hash the bytes actually read. A crash may leave one unterminated fragment."""
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or redirected profile stream {path}")
    digest = hashlib.sha256()
    last = entry["start_ns"]
    with path.open("rb") as stream:
        for line in stream:
            digest.update(line)
            try:
                row = review.json_record(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                if line.endswith(b"\n"):
                    raise
                if "truncated final record" not in limitations:
                    limitations.append("truncated final record")
                break
            now = row["monotonic_ns"]
            if type(now) is not int or not last < now <= entry["end_ns"]:
                raise ValueError(f"Inconsistent attempt clock in {path.name}")
            last = now
            yield row
        entry["artifacts"][path.name] = dict(size=stream.tell(), sha256=digest.hexdigest())


def interval(summary, folder, inputs):
    entry = summary["passes"]["system"]
    limitations = ["interval only"]
    entry["artifacts"] = {}
    samples = list(review.sample_records(records(folder / "samples.jsonl", entry, limitations)))
    stages = [review.SAMPLE_STAGES.index(s["stage"]) for s in samples]
    begin = next((s["start_ns"] for s in samples if s["stage"] == "measure"), None)
    if begin is None or any(a > b for a, b in zip(stages, stages[1:])):
        raise ValueError("Missing or inconsistent measurement samples")
    end = next((s["start_ns"] for s in samples if s["stage"] == "save"), entry["end_ns"])
    rows = []
    session = None
    terminal = False
    for row in records(folder / "progress.jsonl", entry, limitations):
        if "queued_by_stage" not in row:
            terminal = True
            continue
        identity = (row["run_id"], row["catalog_revision"], row["worker_occupancy"]["session_start_ns"])
        if session is None:
            session = identity
            generation = row["save_generation"]
            inventory = inputs["source"]["files"]
            if "verification" in row:
                candidates = [name for name, item in inventory.items()
                              if name.startswith(f"recovery/{generation:016}-")
                              and name.endswith(".commit") and len(item.get("sha256", "")) == 64
                              and name == f"recovery/{generation:016}-{item['sha256']}.commit"]
                if len(candidates) != 1:
                    raise ValueError("Opening generation absent from the capture inventory")
                publication = inputs["source"].get("publication")
                if publication and (generation != publication.get("generation") or any(
                        row.get(k) != publication.get(k) for k in (
                            "run_id", "catalog_revision", "catalog_snapshot", "policy_epoch", "qualification_policy"))):
                    raise ValueError("Opening generation has incompatible publication receipts")
            elif f"generation-{generation:08d}.pt" not in inventory:
                raise ValueError("Opening generation absent from the capture inventory")
        if terminal or session != identity or row["source_revision"] != summary["revision"]:
            raise ValueError("Mixed learner sessions or revisions")
        # The live report that opens the gate immediately precedes the first
        # measure sample. The host's polled stage timestamp arrives later.
        if row["monotonic_ns"] <= begin:
            rows = [row]
        elif rows and row["monotonic_ns"] < end:
            if row["save_generation"] < rows[-1]["save_generation"]:
                raise ValueError("Generation went backwards during measurement")
            rows.append(row)
    if len(rows) < 2 or not rows[0].get("worker_scaling", {}).get("settled", True):
        raise ValueError("Need two live reports from a settled measurement interval")

    # Load the same stdlib counters used in the image, bypassing the installed
    # package initializer (which requires Z3 on a normal learner installation).
    windows = SimpleNamespace(**runpy.run_path(str(host.ROOT / "src/oeis_learn/discovery_windows.py")))
    work = report.training(rows, windows=windows)
    if len(work["segments"]) != 1 or work["active_seconds"] <= 0:
        raise ValueError("Incompatible reports or reset counters in the measurement interval")
    return dict(training=work, recovered_samples=samples, limitations=limitations,
                start_ns=rows[0]["monotonic_ns"], end_ns=rows[-1]["monotonic_ns"])


def regroup_traces(root, dest):
    """Replace only trace reductions. Keep the original compact ordinary evidence."""
    profile, summary = checked_profile(root, dest)
    archive = root / "review.zip"
    if archive.resolve() != archive:
        raise ValueError("Redirected review archive")
    manifest, tables = review.read(archive)
    if (manifest["profile_id"] != profile["id"] or not manifest["source_verified"]
            or manifest["revision"] != summary["revision"]):
        raise ValueError("Review does not match this capture")
    split = summary["results"].get("system", {}).get("split")
    regrouped = False
    for name in ("rocm", "training"):
        result = summary["results"].get(name, {})
        if "gpu" not in result:
            continue
        entry = summary["passes"][name]
        meta = manifest["passes"][name]
        folder = root / "attempts" / name / f"{entry['number']:04d}" / name
        if folder.resolve() != folder:
            raise ValueError("Redirected trace folder")
        receipt = host.reusable(root, name, host.attempt_key(profile["id"], name, split=split))
        if (not receipt or receipt != dict(entry, result=result) or meta["attempt"] != receipt["number"]
                or sorted(meta["raw"], key=review.encode) != sorted(receipt["artifacts"].values(), key=review.encode)):
            raise ValueError(f"Missing or changed {name} attempt or artifacts")
        gate = read(folder / "window.json")
        gate["lost"] = result["gpu"]["lost"]
        gpu = (report.rocm(folder / "trace", gate, sealed=True) if name == "rocm"
               else report.kineto(folder / "activity.json", gate))
        for field in ("start_ns", "end_ns", "busy_ns", "kernel_ns", "copy_ns", "idle_ns", "unknown_ns"):
            if gpu[field] != result["gpu"][field]:
                raise ValueError(f"Regrouping changed {name} {field}")
        new = {key: [] for key in review.TABLES}
        review.add_pass(None, name, {}, dict(gpu=gpu), new)
        for table in ("timeline", "diagnostics"):
            # Existing samples, publications and diagnostics outside the trace stay intact.
            replace = {"device", "update", "gpu", "autograd", "gap"}
            rows = [r for r in tables[table] if r["pass"] != name or
                    (r["kind"] not in replace and r.get("population") != "launch")]
            rows.extend(new[table])
            for i, row in enumerate(r for r in rows if r["pass"] == name):
                row["id"] = f"{name}.{table}.{i}"
            tables[table] = rows
        meta["regrouped"] = regrouped = True
    if not regrouped:
        raise ValueError("No completed trace pass to regroup")
    return manifest, tables


def recover(root, dest, *, regroup=False):
    root, dest = root.expanduser().absolute(), dest.expanduser().absolute()
    if dest.exists() or dest.resolve() != dest or root.resolve() != root:
        raise ValueError("Use an unredirected profile and a fresh output directory")
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Profile still running") from exc
        if regroup:
            manifest, tables = regroup_traces(root, dest)
        else:
            summary, folder, inputs = selected(root, dest)
            summary["results"]["system"] = interval(summary, folder, inputs)
            manifest, tables = review.portable(summary)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, sqlite3.Error) as exc:
        raise ValueError("Incomplete or incompatible profile records") from exc
    finally:
        os.close(fd)

    # Build and verify a separate handoff. Never publish a receipt, restore a
    # copy, or touch the original summary, archive or resume state.
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        archive = Path(tmp) / "review.zip"
        review.pack(Path(tmp), manifest, tables)
        result = review.rebuild(archive, dest)
        archive.replace(dest / "review.zip")
    return result


def qualification_result(root, arm, entry, identity):
    """Only a sealed result belonging to this exact private experiment is reusable."""
    directory = Path(entry["path"])
    if directory.parts[:2] != ("attempts", arm) or len(directory.parts) != 3 or not directory.name.isdecimal():
        raise ValueError("invalid qualification attempt path")
    path = root / directory / "result.json"
    if (entry["identity"] != identity or not path.is_file() or path.resolve() != path
            or host.file_digest(path) != entry["result"]):
        raise ValueError("changed qualification result or input")
    data = read(path)
    if (data["before"]["generation"] != entry["generation"] or
            data["after"]["generation"] <= entry["generation"] or
            data["before"]["run_id"] != data["after"]["run_id"] or
            data.get("qualification_arm") != arm or data.get("study_identity") != identity):
        raise ValueError("incompatible qualification boundary")
    return data
