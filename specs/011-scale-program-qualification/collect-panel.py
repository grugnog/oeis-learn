#!/usr/bin/env python3
"""Read-only planning sample. Run from a checkout or the documented Git archive."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from time import monotonic, time_ns
import zipfile
import zlib

# Use the producer's standalone image checks for the pinned catalog only.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "oeis_learn"))
import archive_reader

CONTROLS = """A000027 A001477 A016825 A093178 A317440 A317439 A000004 A000012
A361338 A296900 A069782 A296906 A317108 A371149 A396710 A016288 A081208""".split()
NOTICE = "OEIS Foundation, https://oeis.org/, CC BY-SA 4.0. Visible projection and unmodified b-file samples."
MIB = 1 << 20


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_file(path, root, expected, limit=None):
    check(path.resolve().is_relative_to(root) and path.is_file(), "missing or indirect catalog object")
    if limit and path.stat().st_size > limit:
        return None
    data = path.read_bytes()
    check(sha(data) == expected, f"digest mismatch on {path.name}")
    return data


def sample_verdicts(db):
    # Mix the last rowids with blocks spread through the physical table.
    # This is a biased test panel. Compaction can change row order.
    end = db.execute("SELECT max(rowid) FROM recipient_verdicts").fetchone()[0] or 0
    rows = {}
    for start, size in [(max(1, end - 2047), 2048)] + [(1 + i * end // 16, 128) for i in range(16)]:
        for n, key, entry, result in db.execute(
                "SELECT rowid,evaluation,entry,result FROM recipient_verdicts "
                "WHERE rowid>=? ORDER BY rowid LIMIT ?", (start, size)):
            if n in rows:
                continue
            r = json.loads(result)
            rows[n] = (entry, key, r["matched"], r["stop_reason"], r["eligible"])
    programs = {}
    for key in sorted({row[1] for row in rows.values()}):
        structure, assignment = db.execute(
            "SELECT structure,assignment FROM fitted_evaluations WHERE id=?", (key,)).fetchone()
        programs[key] = [structure, json.loads(assignment)]
    return dict(last_rowid=end, observations=list(rows.values()), programs=programs)


def frame_header(domain, count):
    return b"oeis-id\x01" + len(domain).to_bytes(8, "big") + domain + count.to_bytes(8, "big")


def pending_checks(db):
    # Sample the oldest continuations including leased work. The v1
    # obligation ends in three references and a checksum for these rows.
    # Keep only validated, size-bounded compressed data during the read.
    rows = db.execute(
        "SELECT execution,state,tick-born,tick-waiting,recipients,allowance,manifest "
        "FROM work_items JOIN work_load USING(id) CROSS JOIN work_clock "
        "WHERE queue='check' AND state IN ('leased','ready') "
        "ORDER BY state,waiting,id LIMIT 128")
    selected = []
    header = frame_header(b"obligation/v1", 8)
    for execution, state, age, wait, remaining, tiers, manifest in rows:
        row = dict(execution=execution.hex(), state=state, age=age, wait=wait,
                   recipients=remaining, allowance=tiers)
        body = manifest[:-32]
        refs = (3 * 32).to_bytes(8, "big") + execution
        if (body.startswith(header) and body[:-64].endswith(refs)
                and hashlib.sha256(body).digest() == manifest[-32:]):
            for name, digest in (("request", body[-64:-32]), ("progress", body[-32:])):
                item = db.execute("SELECT payload FROM work_objects WHERE digest=? AND length(payload)<=?",
                                  (digest, MIB // 4)).fetchone()
                if item:
                    row[name] = (item[0], digest)
        selected.append(row)
    return selected


def decode_check(row):
    # Never export raw work objects, model inputs or checkpoint bytes.
    def decode(item):
        data, digest = item
        frame = frame_header(b"obligation-result/v1", 1) + len(data).to_bytes(8, "big")
        check(hashlib.sha256(frame + data).digest() == digest, "work object mismatch")
        stream = zlib.decompressobj()
        decoded = stream.decompress(data, 4 * MIB)
        check(stream.eof and not stream.unused_data, "unsupported work object")
        return json.loads(decoded)

    request = row.pop("request", None)
    progress = row.pop("progress", None)
    try:
        if progress:
            cursor = decode(progress)
            active = cursor.get("active", [])
            check(isinstance(active, list) and all(isinstance(e, str) and re.fullmatch(r"A[0-9]{6}", e)
                                                  for e in active), "invalid active entries")
            row["active"] = active
        if request:
            payload = decode(request)
            binding = payload["proposals"][0]["rewrite"]["selected"]
            row["program"] = [binding["structure"], binding["assignment"], binding["executable"]["rules"]]
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, zlib.error):
        row["decode_error"] = True
    return row


def state_sample(root, snapshot):
    # Never open a changing publication as immutable. A normal WAL reader sees
    # one committed transaction, including frames that have not been checkpointed.
    path = root / "current.sqlite"
    images = [path, root / "current.sqlite-wal", root / "current.sqlite-shm"]
    check(all(p.is_file() and not p.is_symlink() for p in images), "active WAL unavailable")
    before = path.stat()
    started = monotonic()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        # Limit WAL retention by this optional reader. A slow read simply
        # omits the sample. No expensive hashing or ZIP writing holds a snapshot.
        db.set_progress_handler(lambda: int(monotonic() - started > 10), 10000)
        db.execute("BEGIN")
        check(db.execute("PRAGMA journal_mode").fetchone() == ("wal",), "WAL required")
        observed_ns = time_ns()
        epoch = db.execute("SELECT snapshot,epoch,generation FROM discovery_epoch").fetchone()
        check(epoch and epoch[0] == snapshot, "different projection in current.sqlite")
        cfg = json.loads(db.execute("SELECT config FROM replay_inputs").fetchone()[0])
        sample = sample_verdicts(db)
        sample.update(epoch=epoch[1], generation=epoch[2], guest=cfg["guest"], policy=cfg["policy"],
                      structures=dict(db.execute("SELECT entry,count(*) FROM current_examples GROUP BY entry")),
                      learning=list(db.execute("SELECT entry,sampled,used FROM learning_entries ORDER BY entry")))
        sample["queue"] = list(db.execute(
            "SELECT queue,state,reason,count(*),count(DISTINCT execution),sum(recipients),sum(bytes+extra),"
            "max(tick-born),max(tick-waiting) FROM work_items JOIN work_load USING(id) CROSS JOIN work_clock "
            "GROUP BY queue,state,reason ORDER BY queue,state,reason"))
        sample["gaps"] = list(db.execute(
            "SELECT entry,reason,count(*) FROM work_gaps GROUP BY entry,reason ORDER BY 3 DESC,1,2 LIMIT 512"))
        sample["clock"] = db.execute("SELECT tick,turn FROM work_clock").fetchone()
        checks = pending_checks(db)
        db.rollback()
    after = path.stat()
    check((before.st_dev, before.st_ino) == (after.st_dev, after.st_ino), "publication replaced")
    sample.update(observed_ns=observed_ns, read_seconds=round(monotonic() - started, 4))
    sample["checks"] = [decode_check(row) for row in checks]
    return sample


def select_entries(visible, sample):
    # Rotate across observed depths, including unsolved and successful cases.
    strata = defaultdict(set)
    for entry, _, matched, _, eligible in sample.get("observations", []):
        band = sum(matched >= n for n in (20, 100, 1000, 10000))
        strata[eligible, band].add(entry)
    seen = set()
    active = Counter(e for row in sample.get("checks", []) for e in row.get("active", ()))
    for group in [CONTROLS, [e for e, _ in active.most_common(16)], [x[0] for x in sample.get("gaps", [])[:16]]]:
        for entry in group:
            if entry not in seen:
                seen.add(entry)
                yield entry
    ids = [json.loads(line)[0] for line in visible.splitlines()]
    strata["catalog"] = set(ids)
    if sample:
        strata["supported"] = set(sample["structures"])
    groups = [sorted(xs, key=lambda x: sha(("panel/v1/" + x).encode()))[:512] for xs in strata.values()]
    for i in range(512):
        for group in groups:
            if i < len(group) and group[i] not in seen:
                seen.add(group[i])
                yield group[i]


def export(args):
    root, catalog, out = (p.expanduser().resolve() for p in (args.state, args.catalog, args.output))
    check(not any(out.is_relative_to(p) for p in (root, catalog)), "choose an output outside both inputs")
    prompts = root / "prompts"
    manifest = prompts / "projection.json"
    before = manifest.read_bytes()
    meta = json.loads(before)
    snapshot = meta.pop("snapshot", None)
    check(snapshot == sha(b"visible-projection/v1\0" + encode(meta)), "projection manifest mismatch")
    check(json.loads((catalog / "snapshot.json").read_bytes())["commit"] == meta["revision"],
          "different catalog revision")
    check(re.fullmatch("[0-9a-f]{64}", meta["visible"]), "invalid projection address")
    visible = read_file(prompts / meta["visible"], root, meta["visible"])
    sample = {}
    state_status = "catalog only"
    if args.live:
        try:
            sample = state_sample(root, snapshot)
            state_status = "live WAL sample, one committed snapshot"
        except (ValueError, OSError, sqlite3.Error, KeyError, TypeError) as exc:
            state_status = f"state sample skipped ({type(exc).__name__})"
            print(f"Optional state sample unavailable. {exc}", file=sys.stderr)
    print(state_status, flush=True)
    index = catalog / "inventory.sqlite"
    archive_reader.standalone(index)
    stamp = index.stat()
    print("Checking catalog fingerprint and selecting complete sources", flush=True)
    with index.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == meta["inventory"], "different catalog inventory")
    out.mkdir(exist_ok=False)
    with zipfile.ZipFile(out / "visible.zip", "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr("visible.jsonl", visible)
        z.writestr("projection.json", before)
        z.writestr("manifest.json", encode(dict(snapshot=snapshot, revision=meta["revision"],
                    visible=meta["visible"], split=meta["split"], attribution=NOTICE)))
    files, skipped, invalid = {}, Counter(), []
    with closing(archive_reader.immutable_image(index)) as db, zipfile.ZipFile(
            out / "panel.zip", "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr("sample.json", encode(sample))
        for entry in select_entries(visible, sample):
            check(re.fullmatch(r"A[0-9]{6}", entry), "invalid sequence ID")
            row = db.execute("SELECT result FROM processed WHERE aid=?", (entry,)).fetchone()
            r = json.loads(row[0]) if row and row[0] else {}
            if not r.get("raw_path") or not r.get("bfile"):
                skipped["no_bfile"] += 1
                continue
            digest = r["bfile"]["oid"]
            try:
                raw = read_file(catalog / r["raw_path"], catalog, digest, 32 * MIB)
            except (OSError, ValueError):
                invalid.append(entry)
                continue
            if raw is None or z.fp.tell() + len(zlib.compress(raw)) > 26 * MIB:
                skipped["sample_bytes"] += 1
                continue
            z.writestr(entry + ".txt", raw)
            files[entry] = digest
            if len(files) >= 256:
                break
        archive_reader.standalone(index)
        after = index.stat()
        check((stamp.st_ino, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns) ==
              (after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
              and before == manifest.read_bytes(), "source changed during sampling")
        missing = sorted(set(CONTROLS) - files.keys())
        z.writestr("manifest.json", encode(dict(snapshot=snapshot, revision=meta["revision"],
                   visible=meta["visible"], inventory=meta["inventory"], state=state_status, files=files,
                   skipped=skipped, excluded_invalid=invalid, missing_controls=missing, attribution=NOTICE)))
    for name in ("visible.zip", "panel.zip"):
        with zipfile.ZipFile(out / name) as z:
            check(z.testzip() is None, "archive failed CRC")
    print(f"{len(files)} whole files, {len(invalid)} invalid or unavailable, missing controls {missing}."
          f" Inspect both ZIPs in {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path.home() / "oeis-state")
    parser.add_argument("--catalog", type=Path, default=Path.home() / "oeis-corpus-001")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="try a short read-only WAL sample while training")
    export(parser.parse_args())
