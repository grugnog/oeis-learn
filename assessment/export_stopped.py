"""Export the two stopped Spec 002 windows. Run with python3 -m assessment.export_stopped."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import ExitStack, closing

from .collector import atomic_output, compare_status, compare_windows, conditioning_pairs, file_digest, publication_key, read, save


def reader(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def check_publication(db, status, *, latest=False):
    row = db.execute("""SELECT g.id,g.digest,g.summary FROM generations g
        WHERE g.id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)
          AND g.summary IS NOT NULL AND (? OR g.id=?) ORDER BY g.id DESC LIMIT 1""",
                     (latest, status["save_generation"])).fetchone()
    if row is None:
        raise ValueError("missing completed source publication")
    generation, digest, summary = row
    if generation != status["save_generation"] or dict(json.loads(summary), checkpoint_digest=digest) != status:
        raise ValueError(f"source publication differs from the supplied G{status['save_generation']} status")


def write_line(stream, row):
    print(json.dumps(row, separators=(",", ":"), allow_nan=False), file=stream)


def first_solutions(db, revision, head):
    # Multiple structures can arrive for an ID in the same save. Use the production first-solution tag.
    rows = db.execute("""SELECT d.generation,d.entry,d.kind,d.reserved,d.structure,d.literals,
        d.prompt,d.target,d.checked,t.record FROM solution_tags t
        JOIN discoveries d USING(revision,entry,structure) WHERE t.first_solution=1
        AND t.revision=? AND d.generation<=? ORDER BY d.generation,d.entry""", (revision, head))
    for gen, entry, kind, n, structure, literals, prompt, target, checked, tags in rows:
        yield dict(generation=gen, entry=entry, kind=kind, reserved_count=n, structure=structure,
                   literals=json.loads(literals), visible_pairs=json.loads(prompt), target_tokens=json.loads(target),
                   checked_indices=json.loads(checked), origin=json.loads(tags))


def archive_tables(db, output, ending):
    """Adapt the attached collector's generation and membership exports for tagged Spec 002 archives."""
    head, revision = ending["save_generation"], ending["catalog_revision"]
    first = {}
    structures = 0
    with (output / "generations.jsonl").open("w") as out:
        for gen, digest, summary in db.execute("""SELECT id,digest,summary FROM generations
                WHERE id<=? AND summary IS NOT NULL ORDER BY id""", (head,)):
            status = json.loads(summary)
            if status["save_generation"] != gen:
                raise ValueError(f"inconsistent generation {gen}")
            write_line(out, dict(status, checkpoint_digest=digest))
    with (output / "entry-generations.jsonl").open("w") as out:
        for gen, entry, count in db.execute("""SELECT generation,entry,count(*) FROM discovery_members
                WHERE generation<=? GROUP BY generation,entry ORDER BY generation,entry""", (head,)):
            write_line(out, dict(generation=gen, entry=entry, new_structures=count,
                                 first_generation=first.setdefault(entry, gen)))
            structures += count
    full = short = reserved = 0
    with (output / "first-solutions.jsonl").open("w") as out:
        for row in first_solutions(db, revision, head):
            gen, entry, kind = row["generation"], row["entry"], row["kind"]
            if first.pop(entry, None) != gen or kind not in ("full", "short"):
                raise ValueError(f"inconsistent first solution for {entry} at G{gen}")
            full += kind == "full"
            short += kind == "short"
            reserved += row["reserved_count"]
            write_line(out, row)
    counts = dict(sequences_solved=full + short, solved_full=full, solved_short=short,
                  reserved_terms_verified=reserved, verified_structures=structures)
    if first or any(ending[key] != value for key, value in counts.items()):
        raise ValueError("archive membership and first solutions disagree with the trial publication")
    return counts


def sqlite_copy(db, path, ending):
    size = db.execute("PRAGMA page_size").fetchone()[0] * db.execute("PRAGMA page_count").fetchone()[0]
    if shutil.disk_usage(path.parent).free < size + 64 * 1024**2:
        raise OSError(f"standalone SQLite backup needs about {size:,} free bytes before compression")
    with closing(sqlite3.connect(path)) as target:
        db.backup(target, pages=512, sleep=.05)
        if target.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
            raise ValueError("could not make the private SQLite snapshot standalone")
        check_publication(target, ending, latest=True)


def payload(directory, name, command, limit):
    """Stream the compressed output into checksummed pieces, as in collect-oeis-assessment.py."""
    parts = []
    with tempfile.TemporaryDirectory(dir=directory, prefix=".packing-") as tmp:
        stage = Path(tmp)
        with subprocess.Popen(command, stdout=subprocess.PIPE) as proc, proc.stdout as src:
            block = src.read(min(1024**2, limit))
            while block:
                path = stage / f"{name}.part-{len(parts) + 1:05}"
                digest, size = hashlib.sha256(), 0
                with path.open("xb") as dst:
                    while block and size < limit:
                        piece = block[:limit - size]
                        dst.write(piece)
                        digest.update(piece)
                        size += len(piece)
                        block = block[len(piece):] or src.read(min(1024**2, limit))
                parts.append(dict(name=path.name, bytes=size, sha256=digest.hexdigest()))
            if proc.wait() or not parts:
                raise RuntimeError(f"compression failed for {name}")
        if len(parts) == 1:
            (stage / parts[0]["name"]).rename(stage / name)
            parts[0]["name"] = name
        for part in parts:
            (stage / part["name"]).rename(directory / part["name"])
    return dict(stream=name, parts=parts)


def window_log(report, arm, status):
    log = report / f"{arm}.log"
    exit_file = report / f"{arm}.log-exit"
    count = 0
    first = last = None
    if log.is_file():
        with log.open("rb") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if (isinstance(row, dict) and row.get("run_id") == status["run_id"]
                        and row.get("catalog_revision") == status["catalog_revision"]
                        and row.get("source_revision") == status["source_revision"]
                        and row.get("discovery_policy") == arm and isinstance(row.get("elapsed_seconds"), (int, float))):
                    last = row["elapsed_seconds"]
                    if count == 0:
                        first = last
                    count += 1
    spans_window = (bool(count) and first <= read(report / f"{arm}-first-live.json")["elapsed_seconds"]
                    and last >= read(report / f"{arm}-stop-trigger.json")["elapsed_seconds"])
    return dict(records=count, first_elapsed_seconds=first, last_elapsed_seconds=last, includes_trigger=spans_window,
                podman_exit=int(exit_file.read_text()) if exit_file.is_file() else None)


def record_manifest(directory, manifest):
    save(directory / "manifest.json", manifest)
    with atomic_output(directory / "SHA256SUMS") as out:
        out.write(f"{file_digest(directory / 'manifest.json')}  manifest.json\n".encode())
        for stream in manifest["payloads"]:
            for part in stream["parts"]:
                out.write(f"{part['sha256']}  {part['name']}\n".encode())


def report_files(report):
    folders = {"capture", "publications", "probe-rows"}
    names = {"source-revision", "measurement-tools-revision", "g58-panel-source"}
    suffixes = {".json", ".jsonl", ".md", ".log", ".log-exit", ".exit", ".container", ".finished-unix",
                ".sha256", ".iid", ".txt"}
    for p in sorted(report.iterdir()):
        if p.is_symlink():
            continue
        if (p.is_dir() and p.name in folders) or (p.is_file() and (p.name in names or p.suffix in suffixes)):
            yield "./" + p.name


def copy_model(report, models, source, status, receipt_file):
    receipt = read(report / receipt_file)
    key = publication_key(status)
    if any(receipt[k] != v for k, v in key.items()):
        raise ValueError(f"{receipt_file} disagrees with its publication")
    name = f"model-{key['generation']:08d}.pt"
    copied = models / name
    shutil.copyfile(source / name, copied)
    if file_digest(copied) != receipt["snapshot_sha256"]:
        copied.unlink()
        raise ValueError(f"{name} disagrees with its validated SHA-256")
    return receipt


def export(report, state, parent, part_limit):
    report, state, parent = (p.resolve(strict=True) for p in (report, state, parent))
    anchor = report / "pre-trial-state"
    catalog_mounts = [Path(m["Source"]).resolve() for m in read(report / "trial-end.json.container")["Mounts"]
                      if m["Destination"] == "/catalog"]
    if any(parent.is_relative_to(p) for p in (state, anchor, *catalog_mounts)):
        raise ValueError("put the evidence outside the source state and catalog")
    opening, baseline, trial = [read(report / name) for name in
                                ("baseline-opening.json", "baseline-end.json", "trial-end.json")]
    if (read(report / "trial-opening.json") != baseline or read(report / "baseline-start.json") != opening
            or len({(s["run_id"], s["catalog_revision"]) for s in (opening, baseline, trial)}) != 1
            or not opening["save_generation"] < baseline["save_generation"] < trial["save_generation"]):
        raise ValueError("window endpoints do not form one advancing main run")
    criteria = read(report / "criteria.json")
    if criteria.get("after_trial") != "stop_and_export":
        raise ValueError("the report does not contain a stopped-evidence measurement plan")
    sources = (("opening", opening, anchor, "maintenance-model.json"),
               ("baseline", baseline, anchor, "baseline-model.json"), ("trial", trial, state, "trial-model.json"))
    panel_digest = file_digest(report / "panel.json")
    panel = read(report / "panel.json")
    panel_receipt = read(report / "panel-receipt.json")
    if (panel["publication"] != publication_key(opening) or any(panel_receipt.get(k) != v for k, v in panel["publication"].items())
            or panel_receipt["panel_sha256"] != panel_digest):
        raise ValueError("frozen panel differs from its opening publication or receipt")
    with ExitStack() as stack:
        for source in (state, anchor):
            lock = stack.enter_context((source / "writer.lock").open("rb"))
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        db = stack.enter_context(closing(reader(state / "archive.sqlite")))
        base_db = stack.enter_context(closing(reader(anchor / "archive.sqlite")))
        check_publication(db, trial, latest=True)
        check_publication(base_db, baseline, latest=True)
        check_publication(db, baseline)
        check_publication(db, opening)
        directory = Path(tempfile.mkdtemp(dir=parent, prefix="oeis-evidence-"))
        print(f"Evidence directory: {directory}", flush=True)
        manifest = dict(format=1, status="collecting", training="stopped", payloads=[], issues=[],
                        publications={label: publication_key(s) for label, s, _, _ in sources},
                        models={}, panel_sha256=panel_digest, tools_revision=criteria["handoff_revision"],
                        trainer_revision=criteria["source_revision"])
        record_manifest(directory, manifest)
        try:
            with tempfile.TemporaryDirectory(dir=directory) as tmp:
                work = Path(tmp)
                data = work / "evidence"
                models = data / "models"
                models.mkdir(parents=True)
                manifest["archive_counts"] = archive_tables(db, data, trial)
                comparison = compare_windows(report, criteria)
                for arm in ("baseline", "trial"):
                    actual = compare_status(report / f"{arm}-opening.json", report / f"{arm}-end.json")
                    if comparison["rates"][arm] != actual:
                        raise ValueError(f"{arm} rates do not reproduce from its published endpoints")
                save(data / "window-comparison.json", comparison)
                manifest["logs"] = {arm: window_log(report, arm, s) for arm, s in (("baseline", baseline), ("trial", trial))}
                for arm, log in manifest["logs"].items():
                    if not log["includes_trigger"] or log["podman_exit"] != 0:
                        manifest["issues"].append(f"{arm} console coverage is incomplete; see its log and publication statuses")
                for label, s, source, receipt_file in sources:
                    try:
                        manifest["models"][label] = copy_model(report, models, source, s, receipt_file)
                    except (FileNotFoundError, ValueError, KeyError) as exc:
                        manifest["issues"].append(f"{label} compact evidence unavailable: {exc}")
                probe = read(report / "frozen.json") if (report / "frozen.json").is_file() else {}
                expected_pairs = [(target["entry"], prompt["entry"], pairing)
                                  for target, prompt, pairing in conditioning_pairs(panel["older"])] if panel["older"] else []
                for arm, s in (("baseline", baseline), ("trial", trial)):
                    rows = probe.get("arms", {}).get(arm)
                    if rows and (probe["panel_sha256"] != panel_digest or rows["publication"] != publication_key(s)):
                        raise ValueError(f"{arm} frozen probe refers to a different panel or endpoint")
                    if (not rows or rows["older"]["completed"] != rows["older"]["expected"]
                            or rows["fresh"]["all"]["completed"] != rows["fresh"]["all"]["expected"]):
                        manifest["issues"].append(f"{arm} frozen probe has unavailable rows")
                    result = report / f"{arm}-conditioning.json"
                    conditioning = read(result) if result.is_file() else {}
                    observed_pairs = [(row.get("target_entry"), row.get("prompt_entry"), row.get("pairing"))
                                      for row in conditioning.get("rows", [])]
                    if (not expected_pairs or observed_pairs != expected_pairs or conditioning.get("precision") != "float32"
                            or conditioning.get("panel_sha256") != panel_digest
                            or conditioning.get("snapshot_sha256") != manifest["models"].get(arm, {}).get("snapshot_sha256")
                            or conditioning.get("publication") != publication_key(s)):
                        manifest["issues"].append(f"{arm} matched/shuffled prompt scores unavailable or misaligned")
                command = ["tar", "-I", "zstd -q -3 -T1", "-cf", "-", "-C", str(report),
                           *report_files(report), "-C", str(work), "evidence"]
                manifest["payloads"].append(payload(directory, "core.tar.zst", command, part_limit))
                record_manifest(directory, manifest)
                snapshot = work / "archive.sqlite"
                sqlite_copy(db, snapshot, trial)
                archive = payload(directory, "archive.sqlite.zst", ["zstd", "-q", "-3", "-T1", "-c", str(snapshot)], part_limit)
                archive.update(uncompressed_bytes=snapshot.stat().st_size, uncompressed_sha256=file_digest(snapshot))
                manifest["payloads"].append(archive)
            manifest["status"] = "complete_with_notes" if manifest["issues"] else "complete"
        except BaseException as exc:
            manifest["status"] = "incomplete"
            manifest["issues"].append(str(exc) or type(exc).__name__)
            raise
        finally:
            record_manifest(directory, manifest)
    print(f"{manifest['status']}. Verify with sha256sum -c SHA256SUMS in {directory}.\n"
          "Return manifest.json, SHA256SUMS and every listed payload together.", flush=True)
    return directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--out", type=Path, help="existing output parent, defaults to the report directory")
    parser.add_argument("--part-mb", type=int, default=450, choices=range(1, 500), metavar="1..499")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        export(args.report, args.state, args.out or args.report, args.part_mb * 1_000_000)
    except (OSError, sqlite3.Error, KeyError, ValueError, RuntimeError) as exc:
        print(f"Stopped evidence export failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
