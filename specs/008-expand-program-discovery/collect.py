"""Read a completed format-6 publication and write bounded, standalone research ZIPs.

Run with Python 3.11+ on the workstation. No learner, accelerator or network required.
The last 30 hours of log samples are relative to the most recently written log.
"""

import argparse
import hashlib
import heapq
import json
import os
import random
import sqlite3
import sys
import zipfile
from collections import Counter, defaultdict
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path

MIB = 1 << 20
FOCUS = {
    "A342168",
    "A108982",
    "A123680",
    "A213190",
    "A092038",
    "A225686",
    "A305459",
    "A096053",
    "A317439",
    "A317440",
    "A397776",
    "A345887",
    "A277614",
    "A362276",
    "A362281",
}


def read_db(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    db.execute("PRAGMA query_only=ON")
    return closing(db)


def keep(obj, fields):
    return {k: obj[k] for k in fields.split() if k in obj}


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode() + b"\n"


@contextmanager
def stream(folder, name):
    """Bound memory and keep each part separately readable with standard unzip."""
    part = chunk = 0
    data = bytearray()
    archive = None

    def finish():
        if archive:
            archive.close()
            path = Path(archive.filename)
            with zipfile.ZipFile(path) as check:
                if path.stat().st_size >= 30 * MIB or check.testzip() is not None:
                    raise ValueError(f"Check archive {path}")
            print(f"  {path.name}  {path.stat().st_size / MIB:.2f} MiB", flush=True)

    def flush():
        nonlocal archive, part, chunk
        if not data:
            return
        if not archive or archive.fp.tell() + len(data) > 29 * MIB:
            finish()
            part += 1
            archive = zipfile.ZipFile(folder / f"{name}-{part:03}.zip", "x", zipfile.ZIP_DEFLATED, compresslevel=5)
        chunk += 1
        archive.writestr(f"{name}-{chunk:05}.jsonl", data)
        data.clear()

    def send(record):
        line = encode(record)
        if len(line) > 25 * MIB:
            raise ValueError(f"Unexpectedly large {name} record")
        if len(data) + len(line) > MIB:
            flush()
        data.extend(line)

    try:
        yield send
        flush()
    finally:
        finish()


METRICS = """
save_generation run_id source_revision catalog_revision model_version elapsed_seconds
unix_ns monotonic_ns discovery_clock discovery_policy qualification_policy
fast_workers solver_workers check_workers proposal_batch_size training_batch_size
solver_fit_seconds independent_draw_rate archive_transfer cross_target_mode cross_target_matching
verified_structures sequences_solved solved_full solved_short proposal_sources strategy_metrics
discovery_events transfer_metrics matching_metrics recipient_audits indexed_ids_in_probed_layouts
visible_index tested_signatures random_proposals training_metrics decoded_tokens decoder_steps
visible_terms_matched reserved_terms_verified qualified_entries_by_band full_matches
possible_extensions qualification_bands qualification_stop_reasons rewrite_metrics pending_rewrite_metrics
worker_failures worker_failure_causes source_errors execution_failures proposal_deferrals
proposal_deferral_seconds proposal_deferral_depths proposal_deferrals_from_generation
solver_capacity_skips solver_capacity_recoveries pending_by_stage queued_by_stage worker_occupancy
worker_scaling worker_handoffs archive_recovery_path archive_recovery_seconds recovery_seconds compact_weights_sha256
profile_solver profile_draws profile_flow profile_position catalog_cost coordinator_timing shutdown_timing
"""


def metrics(db, state, info, send):
    saves = db.execute(
        """SELECT id,summary FROM generations WHERE id<=? AND summary IS NOT NULL
        ORDER BY id DESC LIMIT 33""",
        (info["generation"],),
    ).fetchall()
    if not saves or saves[0][0] != info["generation"]:
        raise ValueError("No completed head publication")
    for generation, raw in reversed(saves):
        row = json.loads(raw)
        if row.get("save_generation") != generation or row.get("catalog_revision") != info["revision"]:
            raise ValueError(f"Inconsistent generation {generation}")
        send({"kind": "save", "metrics": keep(row, METRICS + " settings_history")})
    info["first_save"] = saves[-1][0]
    logs = sorted((state / "progress").glob("*.jsonl"), key=lambda f: f.stat().st_mtime)
    counts = Counter()
    cutoff = logs[-1].stat().st_mtime - 30 * 3600 if logs else 0
    for path in logs:
        if path.stat().st_mtime < cutoff:
            continue
        last = prev = None
        with path.open("rb") as f:
            size = os.fstat(f.fileno()).st_size
            while f.tell() < size:
                line = f.readline()
                if not line.endswith(b"\n"):
                    counts["incomplete"] += 1
                    break
                try:
                    row = json.loads(line)
                except ValueError:
                    counts["malformed"] += 1
                    continue
                if row.get("catalog_revision") != info["revision"] or not row.get("unix_ns"):
                    counts["other_or_unidentified"] += 1
                    continue
                if row["unix_ns"] < cutoff * 1e9:
                    continue
                last = keep(row, METRICS)
                if (
                    prev is None
                    or last["unix_ns"] - prev["unix_ns"] >= 60e9
                    or last.get("save_generation") != prev.get("save_generation")
                ):
                    send({"kind": "progress", "log": path.stem, "metrics": last})
                    counts["samples"] += 1
                    prev = last
        if last is not None and last != prev:
            send({"kind": "progress", "log": path.stem, "metrics": last})
            counts["samples"] += 1
    info["progress"] = counts
    if not counts["samples"]:
        print("No recent progress samples. Using saved summaries only.", flush=True)


def sample(db, info, send):
    rng = random.Random(8)
    pools = defaultdict(list)
    seen = Counter()

    def consider(name, key, size):
        seen[name] += 1
        i = rng.randrange(seen[name]) if seen[name] > size else seen[name] - 1
        if i >= size:
            return
        if len(pools[name]) < size:
            pools[name].append(key)
        else:
            pools[name][i] = key

    longest = []
    head = info["generation"]
    for gen, entry, structure, key in db.execute(
        """SELECT generation,entry,structure,audit_id
            FROM discovery_members WHERE generation<=? ORDER BY generation,rowid""",
        (head,),
    ):
        send([gen, entry, structure])
        consider("uniform", key, 12000)
        if "(loop " in structure:
            consider("loops", key, 6000)
        if "(to_control " in structure and "(select " in structure:
            consider("casts", key, 2000)
        if entry in FOCUS:
            consider(entry, key, 100)
        heapq.heappush(longest, (len(structure), key))
        if len(longest) > 1500:
            heapq.heappop(longest)
        if seen["uniform"] % 100000 == 0:
            print(f"  {seen['uniform']:,} archive members scanned", flush=True)
    pools["long"] = [k for _, k in longest]
    # Limit the scan of non-representative events to recent publications.
    start = min(head, info["first_save"] + 1)
    for key, extra, rep in db.execute(
        """SELECT id,extra,representative FROM clean_events
            INDEXED BY clean_event_order WHERE generation BETWEEN ? AND ? ORDER BY generation,rowid""",
        (start, head),
    ):
        rewrite = json.loads(extra).get("rewrite") or {}
        disposition = rewrite.get("disposition", "unknown")
        consider("recent", key, 4000)
        if seen["recent"] % 100000 == 0:
            print(f"  {seen['recent']:,} recent audits scanned", flush=True)
        if rep:
            consider("recent_members", key, 3000)
        if disposition in {"rejected", "inconclusive", "unchecked", "improvement"}:
            consider(disposition, key, 1500)
    info.update(populations=seen, recent_first=start)
    chosen = defaultdict(list)
    for name, keys in pools.items():
        for key in keys:
            chosen[key].append(name)
    return chosen


def lineage(history, reference):
    visited = set()
    while reference.get("history_ref"):
        key = reference["history_ref"]
        if key in visited:
            raise ValueError("Cycle in rewrite history")
        visited.add(key)
        row = history.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone() if history else None
        if not row:
            return {"missing": True, **reference}
        if hashlib.sha256(row[0]).hexdigest() != key:
            raise ValueError(f"Corrupt rewrite history {key}")
        reference = json.loads(row[0])
    result = keep(reference, "disposition version trace policy slot_map coverage declined")
    for side in ("original", "proposed"):
        if reference.get(side):
            result[side] = keep(reference[side], "structure assignment")
    if reference.get("comparison"):
        result["comparison"] = keep(reference["comparison"], "executed stop_reason first_difference improvements")
    return result


def programs(db, history, info, chosen, send):
    counts = Counter()
    targets = set()
    for key, strata in chosen.items():
        row = db.execute(
            """SELECT e.generation,e.entry,e.representative,e.extra,s.value,b.value,
                 p.rule,q.value,v.value FROM clean_events e
            JOIN clean_results r ON r.id=e.result AND r.entry=e.entry
            JOIN clean_programs p ON p.id=r.program JOIN clean_objects s ON s.id=p.structure
            JOIN clean_objects b ON b.id=p.assignment JOIN clean_objects q ON q.id=r.verdict
            JOIN clean_objects v ON v.id=r.prompt WHERE e.id=? AND e.generation<=?""",
            (key, info["generation"]),
        ).fetchone()
        if not row:
            raise ValueError("Incomplete sampled event")
        gen, entry, rep, extra, structure, assignment, rule, verdict, prompt = row
        payload = json.loads(extra)
        rewrite = lineage(history, payload.get("rewrite") or {})
        q = keep(
            json.loads(verdict), "matched eligible held_out band stop_reason executed first_failure policy source_end"
        )
        if q.get("stop_reason") == "cap":
            targets.add(entry)
        # Keep a structure and all of its bindings in the same evaluation partition.
        partition = "holdout" if hashlib.sha256(structure.encode()).digest()[0] < 51 else "explore"
        send(
            {
                "entry": entry,
                "generation": gen,
                "sampled": strata,
                "partition": partition,
                "representative": rep,
                "structure": structure,
                "assignment": json.loads(assignment),
                "prompt": json.loads(prompt),
                "rule": rule,
                "origin": payload.get("origin"),
                "qualification": q,
                "rewrite": rewrite,
            }
        )
        counts["sampled"] += 1
        counts["missing_history"] += int(bool(rewrite.get("missing")))
        counts[partition] += 1
        if counts["sampled"] % 5000 == 0:
            print(f"  {counts['sampled']:,} programs read", flush=True)
    info["programs"] = counts
    return targets


def canonical(value):
    return str(int(value))


def digest(values):
    h = hashlib.sha256()
    for v in values:
        data = v.encode()
        h.update(len(data).to_bytes(8, "big") + data)
    return h.digest()


def original(root, record):
    relative = record.get("raw_path")
    if not relative:
        return
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size > 16 * MIB:
        return
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != (record.get("bfile") or {}).get("oid"):
        return
    return raw


def pairs(raw):
    for line in raw.splitlines():
        fields = line.partition(b"#")[0].split()
        if fields:
            i, v = fields
            yield canonical(i), canonical(v)


def visible(root, state, info, targets, send):
    counts = Counter()
    length_counts = Counter()
    tails = []
    # The existing visible index is authoritative for the actual split, including
    # sparse, short and recovered entries. Never assume the first 20 are visible.
    if not (state / "visible-index.sqlite").is_file():
        print("No visible index. Skipping the corpus export.", flush=True)
        info["visible"] = {"missing_index": True}
        return []
    with read_db(state / "visible-index.sqlite") as index:
        meta = index.execute("SELECT format,revision,indexed_ids FROM metadata").fetchone()
        if not meta or meta[:2] != (2, info["revision"]):
            raise ValueError("Expected the matching format-2 visible index")
        layouts = {i: json.loads(s) for i, s in index.execute("SELECT id,indices FROM layouts")}
        members = {e: (l, h) for e, l, h in index.execute("SELECT entry,layout,digest FROM members")}
        if len(members) != meta[2]:
            raise ValueError("Unexpected visible index size")
    info["indexed"] = len(members)
    with read_db(root / "inventory.sqlite") as db:
        for entry, raw in db.execute("SELECT aid,result FROM processed"):
            if entry not in members:
                continue
            layout, expected = members.pop(entry)
            indices = layouts[layout]
            record = json.loads(raw)
            projected = dict(zip(record.get("indices") or [], record.get("values") or [], strict=True))
            if not all(i in projected for i in indices):
                source = original(root, record)
                if source:
                    projected = {i: v for i, v in pairs(source) if i in indices}
            if not all(i in projected for i in indices):
                counts["unavailable"] += 1
                continue
            values = [canonical(projected[i]) for i in indices]
            if digest(values) != expected:
                counts["digest_mismatch"] += 1
                continue
            send([entry, indices, values])
            counts["exported"] += 1
            if counts["exported"] % 50000 == 0:
                print(f"  {counts['exported']:,} visible prompts", flush=True)
            length = record.get("available_terms") or 0
            length_counts[str(length)] += 1
            if length > 10001 or entry in FOCUS:
                counts["reported_over_10001"] += int(length > 10001)
                if record.get("raw_path"):
                    priority = (entry not in FOCUS, entry not in targets, hashlib.sha256(entry.encode()).digest())
                    tails.append((priority, entry, length, keep(record, "raw_path bfile")))
    counts["not_processed"] = len(members)
    info["visible"] = counts
    info["inventory_length_histogram"] = length_counts
    if counts["exported"] != info["indexed"]:
        print("Visible export has gaps. See manifest counts.", flush=True)
    return sorted(tails)


def sources(root, tails, info, send):
    # Qualification-only data is deliberately outside the visible prompt ZIP.
    total = 0
    counts = Counter()
    for _, entry, length, record in tails:
        if counts["files"] >= 32:
            break
        raw = original(root, record)
        if raw is None or total + len(raw) > 36 * MIB:
            counts["skipped_unavailable_or_budget"] += 1
            continue
        total += len(raw)
        counts["files"] += 1
        send({"entry": entry, "available": length, "sha256": record["bfile"]["oid"]})
        for i, v in pairs(raw):
            send([entry, i, v])
    info["qualification_only"] = counts


def weights(state, folder, info):
    # Copy only the optional compact scoring companion. Never deserialize a checkpoint.
    path = state / f"model-{info['generation']:08d}.pt"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 20 * MIB:
        print("No small scoring companion for this generation. Skipping.", flush=True)
        return
    target = folder / "06-scoring-model.zip"
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as z:
        z.write(path, path.name)
    with zipfile.ZipFile(target) as z:
        if z.testzip() is not None:
            raise ValueError("Bad model export")
    print(f"  {target.name}  {target.stat().st_size / MIB:.2f} MiB", flush=True)


def collect(state, catalog, folder, with_model):
    info = {
        "format": 1,
        "attribution": "OEIS Foundation, https://oeis.org/, CC BY-SA 4.0. Selected records and derived data.",
    }
    with read_db(state / "archive.sqlite") as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone() != (6,):
            raise ValueError("Expected archive format 6")
        meta = dict(db.execute("SELECT key,value FROM info WHERE key IN ('head','revision')"))
        info.update(generation=int(meta["head"]), revision=meta["revision"])
        if json.loads((catalog / "snapshot.json").read_bytes())["commit"] != info["revision"]:
            raise ValueError("Selected catalog does not match the archive")
        info["checkpoint_digest"] = db.execute(
            "SELECT digest FROM generations WHERE id=?", (info["generation"],)
        ).fetchone()[0]
        print(f"Reading completed generation {info['generation']} and progress logs", flush=True)
        with stream(folder, "01-metrics") as send:
            metrics(db, state, info, send)
            for key, guest, payload in db.execute("SELECT id,guest,payload FROM rules"):
                send({"kind": "rules", "id": key, "guest": guest, "rules": json.loads(payload)})
        if with_model:
            weights(state, folder, info)
        print("Sampling discoveries and recent audits", flush=True)
        with stream(folder, "02-structures") as send:
            chosen = sample(db, info, send)
        path = state / "history/lineage.sqlite"
        reader = read_db(path) if path.is_file() else nullcontext(None)
        with stream(folder, "03-programs") as send, reader as history:
            targets = programs(db, history, info, chosen, send)
    print("Reading indexed visible prompts", flush=True)
    with stream(folder, "04-visible") as send:
        tails = visible(catalog, state, info, targets, send)
    print("Sampling long qualification sources", flush=True)
    with stream(folder, "05-qualification-only") as send:
        sources(catalog, tails, info, send)
    info["files"] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(folder.glob("*.zip"))}
    with stream(folder, "00-manifest") as send:
        send(info)
    print("Complete. Upload the ZIPs from", folder, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    home = Path.home()
    parser.add_argument("--state", type=Path, default=os.getenv("OEIS_RUN", home / "oeis-state"))
    parser.add_argument("--catalog", type=Path, default=os.getenv("OEIS_CATALOG"))
    parser.add_argument(
        "--with-model", action="store_true", help="include the latest compact scoring weights in a separate ZIP"
    )
    parser.add_argument("--out", type=Path, default=home / datetime.now(UTC).strftime("oeis-008-%Y%m%dT%H%M%SZ"))
    args = parser.parse_args()
    launch = args.state / "launch.json"
    catalog = args.catalog or (
        Path(json.loads(launch.read_bytes())["catalog"]) if launch.is_file() else home / "oeis-corpus-001"
    )
    state, catalog, folder = (path.expanduser().resolve() for path in (args.state, catalog, args.out))
    if folder.is_relative_to(state) or folder.is_relative_to(catalog):
        parser.error("choose an output outside the state and catalog")
    folder.mkdir(mode=0o700, parents=True)
    print("Writing new research archives in", folder, flush=True)
    if hasattr(sys, "set_int_max_str_digits"):
        sys.set_int_max_str_digits(0)
    collect(state, catalog, folder, args.with_model)


if __name__ == "__main__":
    main()
