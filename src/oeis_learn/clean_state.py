"""Publish a compact training state from an immutable, qualified checkpoint."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from . import _native, compact, qualification
from .attribution import DiscoveryEvents
from .rewrite import COMPARISON_POLICY, rule_version
from .learning import compact_weights_digest
from .tested import LIVE_CACHE
from .state import (Archive, ArchivedEvidence, FORMAT, evidence_digest, fsync_directory,
                    latest, load_checkpoint, membership_digest, open_reader, publication, rebuild_inventory_digest,
                    source_snapshot, timed_summary, validate_model_publication)


BATCH = 64


def file_digest(path, status=None):
    with path.open("rb") as stream:
        if status is None:
            return hashlib.file_digest(stream, "sha256").hexdigest()
        total = os.fstat(stream.fileno()).st_size
        digest = hashlib.sha256()
        last = time.monotonic()
        while chunk := stream.read(8 << 20):
            digest.update(chunk)
            now = time.monotonic()
            if now - last >= 30:
                done = stream.tell()
                status("hashing", file=path.name, bytes_processed=done, total_bytes=total,
                       percent=round(100*done/max(1, total), 2))
                last = now
        return digest.hexdigest()


def write_json(path, body):
    write_bytes(path, (json.dumps(body, sort_keys=True, allow_nan=False) + "\n").encode())


def write_bytes(path, data):
    with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as out:
        pending = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    fsync_directory(path.parent)


def read_json(path):
    return json.loads(path.read_bytes())


def size(root):
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file() and not p.is_symlink())


def disjoint(*paths):
    resolved = [p.resolve() for p in paths]
    for i, a in enumerate(resolved):
        if any(a == b or a in b.parents or b in a.parents for b in resolved[:i]):
            raise ValueError(f"overlapping clean-state paths at {a}")


@contextmanager
def lock(path, *, shared=False):
    with path.open("rb" if shared else "a+b") as handle:
        try:
            fcntl.flock(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f"another writer owns {path.parent}") from exc
        yield handle


def selected(state, generation):
    with source_snapshot(state) as db:
        if generation is None:
            head = latest(db)
            if head is None:
                raise ValueError(f"no completed publication in {state}")
            generation = head[0]
        return publication(db, generation)


def qualified(db, summary, generation, rules):
    if (summary.get("qualification_policy") != qualification.POLICY or summary.get("historical_structures")
            or summary.get("clean_source")):
        return False
    source = summary.get("rebuild_source")
    if source:
        if (source.get("rewrite_version"), source.get("rules"), source.get("comparison_policy")) != (
                rule_version(rules), rules, COMPARISON_POLICY):
            return False
        if (summary.get("rebuild_inventory") or {}).get("generation") == generation:
            return True
    # A forensic training archive can have admissions from several executables.
    # Missing inline rule evidence requires evaluation of the preserved originals.
    mismatch = db.execute("""SELECT 1 FROM qualification_audits WHERE generation<=? AND (
        json_extract(payload,'$.rewrite.version') IS NOT ? OR
        json_extract(payload,'$.rewrite.rules') IS NOT json(?) OR
        json_extract(payload,'$.rewrite.policy') IS NOT ?) LIMIT 1""",
        (generation, rule_version(rules), json.dumps(rules), COMPARISON_POLICY)).fetchone()
    return mismatch is None


def source_cache(source, modern):
    # An offline rebuild journal can contain a very large legacy cache. Keep
    # its recomputable tests out of newly sealed training histories.
    companion = (compact.history_directory(source) / LIVE_CACHE,) if modern else ()
    paths = (*companion, source / LIVE_CACHE)
    return next((path for path in paths if path.is_file()), None)


@contextmanager
def stopped_sqlite(path, scratch):
    """Read a locked WAL database even on a read-only bind mount."""
    uri = path.resolve().as_uri() + "?mode=ro"
    wal = path.with_name(path.name + "-wal")
    if not wal.is_file() or not wal.stat().st_size:
        with closing(sqlite3.connect(uri + "&immutable=1", uri=True)) as db:
            yield db
    elif path.with_name(path.name + "-shm").is_file():
        with closing(sqlite3.connect(uri, uri=True)) as db:
            yield db
    else:
        with tempfile.TemporaryDirectory(dir=scratch) as temp:
            copy = Path(temp) / path.name
            shutil.copyfile(path, copy)
            shutil.copyfile(wal, copy.with_name(copy.name + "-wal"))
            with closing(sqlite3.connect(copy)) as db:
                yield db


def snapshot(source, target, receipt, *, pin=None, status=None):
    """A stopped WAL snapshot, its retained bundles and any recorded live comparison history."""
    if target.exists():
        manifest = read_json(target / "snapshot.json")
        if manifest["publication"] != receipt:
            raise ValueError("archived snapshot belongs to a different publication")
        return
    dest = target.parent / f".{target.name}-{receipt['checkpoint_digest']}.pending"
    if dest.is_symlink():
        raise ValueError("snapshot staging path is a symlink")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir()
    try:
        filename = f'generation-{receipt["generation"]:08d}.pt'
        with ExitStack() as scopes:
            if pin:
                db = scopes.enter_context(closing(sqlite3.connect((pin / "source.sqlite").as_uri() + "?mode=ro", uri=True)))
                cp = pin / "checkpoint.pt"
            else:
                scopes.enter_context(lock(source / "writer.lock", shared=True))
                db = scopes.enter_context(source_snapshot(source))
                cp = source / filename
            if publication(db, receipt["generation"])[0] != receipt:
                raise ValueError("snapshot publication changed")
            with closing(sqlite3.connect(dest / "archive.sqlite")) as output:
                last = 0.0

                def pages(_code, remaining, total):
                    nonlocal last
                    now = time.monotonic()
                    if status and total and (not remaining or now - last >= 30):
                        status("archiving", snapshot=target.name, pages_copied=total-remaining,
                               pages_total=total, percent=round(100*(total-remaining)/total, 2))
                        last = now

                db.backup(output, pages=4096, progress=pages)
                output.execute("PRAGMA journal_mode=DELETE")
            files = {filename: cp}
            if not pin:
                for path in source.iterdir():
                    m = re.fullmatch(r"(generation|model)-(\d{8})\.pt", path.name)
                    if m and int(m[2]) <= receipt["generation"]:
                        files[path.name] = path
                cache = source_cache(source, db.execute("PRAGMA user_version").fetchone()[0] == compact.VERSION)
                if cache is not None:
                    with stopped_sqlite(cache, dest) as prior, closing(sqlite3.connect(dest / "tested.sqlite")) as out:
                        last = 0.0
                        prior.backup(out, pages=4096, progress=pages)
                        out.execute("PRAGMA journal_mode=DELETE")
            if db.execute("PRAGMA user_version").fetchone()[0] == compact.VERSION:
                for lineage in compact.history_file(compact.locate_history(db, source)[:-1]):
                    with stopped_sqlite(lineage, dest) as live, closing(sqlite3.connect(dest / "lineage.sqlite")) as out:
                        live.backup(out)
                    break
            for name, path in files.items():
                with path.open("rb") as inp, (dest / name).open("xb") as out:
                    shutil.copyfileobj(inp, out, 1 << 20)
                    out.flush()
                    os.fsync(out.fileno())
        if file_digest(dest / filename) != receipt["checkpoint_digest"]:
            raise ValueError("archived checkpoint digest mismatch")
        (dest / "writer.lock").touch()
        checksums = {p.name:file_digest(p, status) for p in dest.iterdir() if p.name != "writer.lock"}
        write_json(dest / "snapshot.json", dict(publication=receipt, sha256=checksums))
        dest.rename(target)
        fsync_directory(target.parent)
    finally:
        if dest.exists():
            shutil.rmtree(dest)


def verify_source(db, directory, generation, catalog, work, status):
    source, summary, filename = publication(db, generation)
    bundle = load_checkpoint(directory / filename, source["checkpoint_digest"])
    reader = _native.CatalogReader(str(catalog))
    if (bundle["generation"], bundle["revision"]) != (generation, reader.revision) or source["catalog_revision"] != reader.revision:
        raise ValueError("source checkpoint or catalog identity mismatch")
    # An unchanged closed snapshot can resume at its last committed batch. ctime changes
    # on writes and on timestamp restoration. Final verification hashes the archive files.
    stat = (directory / "archive.sqlite").stat()
    stamp = dict(publication=source, manifest=file_digest(directory / "snapshot.json"),
                 device=stat.st_dev, inode=stat.st_ino, bytes=stat.st_size, ctime_ns=stat.st_ctime_ns)
    checked = work / "verified-source.json"
    if checked.is_file() and read_json(checked) == stamp:
        return source, summary, bundle
    if file_digest(directory / "archive.sqlite", status) != read_json(directory/"snapshot.json")["sha256"]["archive.sqlite"]:
        raise ValueError("qualified archive differs from its snapshot checksum")
    evidence = ArchivedEvidence(db, reader)
    if bundle.get("membership_digest") != evidence.validate_members(generation, verify_qualifications=False):
        raise ValueError("source membership mismatch")
    if bundle.get("qualification_membership") != qualification.check_manifests(db, generation):
        raise ValueError("source qualification membership mismatch")
    qualification.admission_order(db, generation, bundle)
    inventory = bundle.get("rebuild_inventory")
    def checked_originals(processed):
        total = inventory["original_rows"]
        status("checking_inventory", processed=processed, total=total, percent=round(100*processed/max(1, total), 2))

    if summary.get("rebuild_inventory") != inventory or (inventory and
            inventory["digest"] != rebuild_inventory_digest(db, inventory["generation"], progress=checked_originals)):
        raise ValueError("source inventory digest mismatch")
    seen = set()
    count = 0
    from .attribution import validate
    expected, = db.execute("SELECT count(*) FROM discovery_members WHERE generation<=?", (generation,)).fetchone()
    for row, seal, first, tags in evidence.records(generation):
        evidence.check(row, seal, execute=False)
        if tags is None or bool(first) != (row.entry not in seen):
            raise ValueError(f"invalid original discovery tags for {row.entry}")
        validate(json.loads(tags))
        seen.add(row.entry)
        count += 1
        if count % 4096 == 0:
            status("checking_source", processed=count, total=expected, percent=round(100*count/expected, 2))
    if count != expected:
        raise ValueError("missing original discovery member")
    write_json(checked, stamp)
    return source, summary, bundle


def import_rows(db, generation, cursor, newer):
    table = ("clean_events e CROSS JOIN qualification_audits a ON a.id=e.id" if newer
             else "qualification_audits e")
    columns = "a.*" if newer else "e.*"
    return db.execute(f"SELECT e.rowid,{columns} FROM {table} WHERE e.rowid>? AND e.generation<=? ORDER BY e.rowid",
                      (cursor, generation))


def initialize_import(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='conversion_cursor'").fetchone():
        return
    with db:
        db.execute("INSERT INTO generations(id,format,counts,membership) VALUES(1,?,'{}','')", (FORMAT,))
        db.execute("CREATE TABLE conversion_cursor(cursor INTEGER,processed INTEGER)")
        db.execute("INSERT INTO conversion_cursor VALUES(0,0)")
        db.execute("""CREATE TABLE conversion_winners(entry TEXT,structure TEXT,matched INTEGER,length INTEGER,
            binding TEXT,id TEXT,first_row INTEGER,PRIMARY KEY(entry,structure)) WITHOUT ROWID""")
        db.execute("""CREATE TABLE conversion_prior(entry TEXT,structure TEXT,id TEXT,
            PRIMARY KEY(entry,structure)) WITHOUT ROWID""")
        db.execute("CREATE INDEX conversion_first ON conversion_winners(first_row,id)")
        db.execute("""CREATE TABLE IF NOT EXISTS proposal_templates(period TEXT,digest TEXT,
            generation INTEGER REFERENCES generations(id) ON DELETE CASCADE,PRIMARY KEY(period,digest)) WITHOUT ROWID""")


def copy_events(source, gen, summary, archive, history, status, after_batch):
    db = archive.db
    initialize_import(db)
    cursor, processed = db.execute("SELECT cursor,processed FROM conversion_cursor").fetchone()
    modern = source.execute("PRAGMA user_version").fetchone()[0] == compact.VERSION
    table = "clean_events" if modern else "qualification_audits"
    total, = source.execute(f"SELECT count(*) FROM {table} WHERE generation<=?", (gen,)).fetchone()
    inventory = summary.get("rebuild_inventory")
    if inventory and not inventory.get("active_audits"):
        raise ValueError("source has an unsupported rebuild selection policy")
    origin_dirs = (history.directory / "qualified", *compact.locate_history(source))
    revision = archive.revision
    evidence = ArchivedEvidence(source, None)
    start = time.monotonic()
    initial = processed
    copied_rules = set()
    rows = import_rows(source, gen, cursor, modern)
    while batch := rows.fetchmany(BATCH):
        with db:
            for rowid, *record in batch:
                row = qualification.AuditRow(*record)
                p = qualification.read_record(row, revision)
                former_winner = False
                if inventory and (key := p.get("rebuild_input")):
                    saved = source.execute("SELECT data FROM rebuild_inputs WHERE generation=? AND id=?",
                                           (inventory["generation"], key)).fetchone()
                    if saved is None:
                        raise ValueError(f"missing original disposition {key}")
                    item = json.loads(saved[0])
                    if row.id not in (item.get("active_audit"), item.get("published_audit")):
                        continue
                    former_winner = item.get("active_audit") == row.id
                    if item.get("evidence", {}).get("qualification") != p["qualification"]:
                        raise ValueError(f"archived verdict differs for {key}")
                if row.rule not in copied_rules:
                    rules, guest = evidence.assets(row.rule)
                    guest_id = hashlib.sha256(guest).hexdigest()
                    db.execute("INSERT OR IGNORE INTO guests VALUES(?,?)", (guest_id, guest))
                    db.execute("INSERT OR IGNORE INTO rules VALUES(?,?,?)", (row.rule, guest_id, json.dumps(rules, sort_keys=True)))
                    copied_rules.add(row.rule)
                rewrite = p.get("rewrite")
                if rewrite:
                    p["rewrite"] = history.store(compact.expand(rewrite, origin_dirs),
                                                 source_audit=None if modern else row.id)
                p.pop("rebuild_input", None)
                p.pop("previous_audit", None)
                p["storage_format"] = compact.VERSION
                encoded = qualification.encode(p)
                key = qualification.identifier(row.entry, row.structure, row.rule, row.wasm, encoded)
                if not db.execute("SELECT 1 FROM clean_events WHERE id=?", (key,)).fetchone():
                    compact.put(db, row._replace(id=key, generation=1, payload=encoded, representative=0))
                q = p["qualification"]
                if former_winner:
                    db.execute("INSERT OR REPLACE INTO conversion_prior VALUES(?,?,?)", (row.entry, row.structure, key))
                if qualification.active_eligible(q):
                    db.execute("""INSERT INTO conversion_winners VALUES(?,?,?,?,?,?,?)
                        ON CONFLICT(entry,structure) DO UPDATE SET matched=excluded.matched,length=excluded.length,
                        binding=excluded.binding,id=excluded.id
                        WHERE (-excluded.matched,excluded.length,excluded.binding)<(-matched,length,binding)""",
                        (row.entry, row.structure, q["matched"], len(p["target"]), qualification.encode(p["assignment"]), key, rowid))
            cursor = batch[-1][0]
            processed += len(batch)
            history.flush()
            db.execute("UPDATE conversion_cursor SET cursor=?,processed=?", (cursor, processed))
        rate = (processed-initial) / max(time.monotonic()-start, 0.001)
        status("importing", processed=processed, total=total, percent=round(processed*100/max(1, total), 2),
               rows_per_second=round(rate, 1), eta_seconds=round((total-processed)/rate),
               active_bytes=(archive.root/"archive.sqlite").stat().st_size)
        if after_batch:
            after_batch(processed)


def seal(archive, bundle, source, summary, pin, status, *, rebuild=None):
    db = archive.db
    status("sealing")
    with db:
        db.execute("UPDATE clean_events SET representative=1 WHERE id IN (SELECT id FROM conversion_winners)")
        events = DiscoveryEvents(bundle.get("discovery_events"))
        loop_pool = bundle.get("loop_pool")
        fresh_loops = rebuild and rebuild.get("winner_only")
        if fresh_loops:
            from .workers import WITNESS_POLICY
            loop_pool = dict(policy=WITNESS_POLICY, records=[])
        loops = {(row[0], row[1]): row for row in loop_pool["records"]} if loop_pool else {}
        converted_loops = []
        first_entries = set()
        bands = Counter()
        reserved = 0
        count = 0
        for record in db.execute("""SELECT a.* FROM conversion_winners w CROSS JOIN qualification_audits a
                ON a.id=w.id ORDER BY w.first_row,w.id"""):
            row = qualification.AuditRow(*record)
            p = qualification.read_record(row, archive.revision)
            q = p["qualification"]
            if rebuild:
                events.record(row.entry, q["band"], {}, None, rebuilt=True)
            else:
                events.inherit(row.entry, q["band"])
            if loop_pool and "(loop " in row.structure:
                signature = compact.loop_signature(row, p)
                prior = loops.get((row.entry, row.structure))
                if fresh_loops and p.get("loop_witness_policy") == WITNESS_POLICY:
                    converted_loops.append([row.entry, row.structure, row.id, signature,
                                            count if p["loop_witness"] else None, None, False])
                elif prior and signature == prior[3]:
                    converted_loops.append([row.entry, row.structure, row.id, *prior[3:]])
                else:
                    converted_loops.append([row.entry, row.structure, row.id, signature, None,
                                            len(loops) + count, False])
            new_entry = row.entry not in first_entries
            if new_entry:
                first_entries.add(row.entry)
                reserved += q["held_out"]
                bands[q["band"]] += 1
            d = compact.discovery(archive.revision, row, p)
            db.execute("INSERT INTO evidence_seals VALUES(?,?,?,?)", (archive.revision, row.entry, row.structure, evidence_digest(d)))
            db.execute("INSERT INTO discovery_members VALUES(1,?,?,?)", (row.entry, row.structure, row.id))
            from .attribution import historical
            db.execute("INSERT INTO solution_tags VALUES(?,?,?,?,?)",
                       (archive.revision, row.entry, row.structure, new_entry, json.dumps(p.get("origin") or historical())))
            count += 1
            if count % 4096 == 0:
                total = summary["verified_structures"]
                status("sealing", processed=count, total=total, percent=round(100*count/max(total, 1), 2))
        if count != summary["verified_structures"] or len(first_entries) != summary["sequences_solved"]:
            raise ValueError("converted representatives differ from selected qualified publication")
        audit_digest = qualification.membership_digest("", 1, db.execute("SELECT id,representative FROM clean_events ORDER BY id"))
        membership = membership_digest("", 1, db.execute("SELECT entry,structure FROM discovery_members ORDER BY entry,structure"))
        db.execute("INSERT INTO qualification_manifests VALUES(1,?)", (audit_digest,))
        db.execute("UPDATE generations SET membership=? WHERE id=1", (membership,))
        db.execute("INSERT OR REPLACE INTO info VALUES('conversion_history',?)", (pin["history"],))
        writable = pin["history"] if rebuild else pin["destination"] + ".history"
        db.execute("UPDATE info SET value=? WHERE key='lineage_directory'", (writable,))
        # A failure in checkpoint serialization can safely replay this transaction.
        bundle.update(generation=1, archive_format=compact.VERSION, membership_digest=membership, qualification_membership=audit_digest,
                      rebuild_source=source if rebuild else None, rebuild_inventory=None,
                      clean_source=None if rebuild else source)
        if rebuild:
            bundle["requalification"] = rebuild
            bundle["withdrawal"] = source.get("withdrawal")
        bundle["admission_order"] = qualification.admission_order(db, 1)
        if loop_pool:
            bundle["loop_pool"] = dict(loop_pool, records=converted_loops)
        events.events["conversions"] += 1
        bundle["discovery_events"] = events.snapshot()
        name, digest = archive.write_bundle(1, bundle)
        counts = dict(summary, discovery_events=events.summary())
        # A conversion combines multiple source generations into a new G1.
        counts.pop("rewrite_metrics", None)
        if not rebuild:
            counts.pop("discovery_clock", None)
        for key in ("checkpoint_digest", "elapsed_seconds", "new_full_solves_per_hour", "rebuild_source", "rebuild_inventory",
                    "random_proposals", "qualified_entries_at_source_end"):
            counts.pop(key, None)
        # Many events and programs share one interned verdict. Visit each matching
        # verdict once, including those below the training eligibility threshold.
        for entry, encoded in db.execute("""
                SELECT r.entry,v.value FROM (SELECT DISTINCT entry,verdict FROM clean_results
                WHERE stop_reason IN (?,?,?)) r CROSS JOIN clean_objects v ON v.id=r.verdict""",
                qualification.FULL_MATCH_STOPS):
            archive.observe_match(entry, json.loads(encoded))
        band_stops = Counter()
        stops = Counter()
        for band, stop, n in db.execute("""SELECT r.band,r.stop_reason,count(*) FROM clean_events e JOIN clean_results r ON r.id=e.result GROUP BY 1,2"""):
            band_stops[band or "below-20"] += n
            stops[stop] += n
        if rebuild:
            if dict(band_stops) != rebuild["bands"] or dict(stops) != rebuild["stop_reasons"]:
                raise ValueError("qualification totals differ from journal")
            counts.update(rebuild_source=source, requalification=rebuild, qualification_policy=qualification.POLICY)
        if "random_proposals" in summary:
            counts["random_proposals"] = summary["random_proposals"]
        counts.update(save_generation=1, clean_source=bundle["clean_source"], historical_structures=0,
                      full_matches=len(archive.full_matches), possible_extensions=len(archive.possible_extensions),
                      qualified_entries_by_band={b:bands[b] for b in qualification.BANDS}, reserved_terms_verified=reserved,
                      solved_short=bands[qualification.BANDS[0]], solved_full=sum(bands[b] for b in qualification.BANDS[1:]),
                      qualification_bands=dict(band_stops), qualification_stop_reasons=dict(stops))
        counts["compact_weights_sha256"] = compact_weights_digest(bundle["learner"])
        if summary.get("compact_weights_sha256", counts["compact_weights_sha256"]) != counts["compact_weights_sha256"]:
            raise ValueError("learner weights changed during conversion")
        db.execute("UPDATE generations SET bundle=?,digest=?,counts=?,summary=? WHERE id=1",
                   (name, digest, json.dumps(counts), json.dumps(timed_summary(counts, summary["elapsed_seconds"]))))
        db.execute("UPDATE info SET value='1' WHERE key='head'")
        changes, = db.execute("""SELECT count(*) FROM conversion_prior p JOIN conversion_winners w
            USING(entry,structure) WHERE p.id!=w.id""").fetchone()
        db.execute("INSERT INTO info VALUES('conversion_tie_changes',?)", (str(changes),))
        db.execute("DROP TABLE conversion_prior")
        db.execute("DROP TABLE conversion_cursor")
        db.execute("DROP TABLE conversion_winners")
    archive.try_export(bundle["learner"], 1, digest, counts)
    return digest


def original_snapshot(state, original, expected):
    if original and (original / f'generation-{expected["generation"]:08d}.pt').is_file():
        return original, selected_original(original, expected), None
    journal = state.parent / ("." + state.name + ".requalify")
    advanced = journal / f"advance-{expected['generation']}"
    if advanced.is_dir() and not advanced.is_symlink():
        journal = advanced
    if (journal/"checkpoint.pt").is_file() and (journal/"source.sqlite").is_file():
        with closing(sqlite3.connect((journal/"source.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
            receipt = publication(db, expected["generation"])[0]
        check_original(receipt, expected)
        return original or state, receipt, journal
    raise ValueError("original checkpoint unavailable: supply --original-state or retain the pinned rebuild journal")


def clean_state(catalog, state, destination, history, *, generation=None, original_state=None,
                dry_run=False, verify_only=False, after_batch=None, rules=None):
    started = time.monotonic()
    if Path(destination).is_symlink() or Path(history).is_symlink():
        raise ValueError("clean-state output is a symlink")
    catalog, state, dest, history = (Path(p).resolve() for p in (catalog, state, destination, history))
    original = Path(original_state).resolve() if original_state else None
    work = dest.parent / ("." + dest.name + ".cleaning")
    extra = [original] if original and original != state else []
    disjoint(catalog, state, dest, history, work, *extra)
    source_history = compact.history_directory(state).resolve()
    original_history = compact.history_directory(original).resolve() if original else None
    for companion in {source_history, original_history} - {None}:
        if companion.is_dir():
            disjoint(companion, dest, work, history)
    if not dest.parent.is_dir() or not history.parent.is_dir():
        raise ValueError("destination and history require existing parent directories")
    if rules is None:
        rules = list(_native.REWRITE_RULES)
    rules = json.loads(_native.normalize("(program (return $index))", rules))["rules"]
    request = dict(rules=rules, format=compact.VERSION, conversion_policy="clean-state/v1",
                   qualification_policy=qualification.POLICY, comparison_policy=COMPARISON_POLICY,
                   rewrite_version=rule_version(rules), source=str(state), destination=str(dest), catalog=str(catalog),
                   history=str(history), original=str(original) if original else None, learner="continue")
    for path in (work, history / "original", history / "qualified", history / "lineage.sqlite"):
        if path.is_symlink():
            raise ValueError(f"unexpected symlink at {path}")
    pin_file = work / "pin.json"
    if pin_file.is_file():
        pin = read_json(pin_file)
        if verify_only and "rules" not in pin and (dest / "conversion.receipt.json").is_file():
            request.pop("rules")  # Verify the exact, already published pre-rule-pin receipt.
        if any(pin.get(k) != v for k, v in request.items()) or generation not in (None, pin["publication"]["generation"]):
            raise ValueError("clean-state resume inputs differ from the pinned request")
    else:
        receipt, _, _ = selected(state, generation)
        pin = dict(request, publication=receipt, catalog_snapshot=file_digest(catalog / "snapshot.json"))
    receipt = pin["publication"]
    if file_digest(catalog / "snapshot.json") != pin["catalog_snapshot"]:
        raise ValueError("pinned catalog snapshot changed")
    if (dest / "conversion.receipt.json").is_file():
        done = read_json(dest / "conversion.receipt.json")
        if done["pin"] != pin:
            raise ValueError("clean destination belongs to another conversion")
        with source_snapshot(dest) as db:
            current = publication(db, 1)[0]
            if current["checkpoint_digest"] != done["checkpoint_digest"]:
                raise ValueError("converted generation identity changed")
        if verify_only:
            for name, digest in done["history_seals"].items():
                if not (history/name).is_file() or file_digest(history/name) != digest:
                    raise ValueError(f"missing or changed historical seal {name}")
                if name.endswith("snapshot.json"):
                    path = (history/name).parent
                    for filename, expected in read_json(path/"snapshot.json")["sha256"].items():
                        if file_digest(path/filename) != expected:
                            raise ValueError(f"changed archived file {path/filename}")
            verify_active(catalog, dest, inspect_only=True)
        return done
    if verify_only:
        raise ValueError("no completed conversion to verify")
    if dest.exists():
        raise ValueError("clean-state destination already exists")
    if dry_run:
        with source_snapshot(state) as db:
            _, summary, _ = publication(db, receipt["generation"])
            reuse = qualified(db, summary, receipt["generation"], rules)
            modern = db.execute("PRAGMA user_version").fetchone()[0] == compact.VERSION
        if receipt["catalog_revision"] != _native.CatalogReader(str(catalog)).revision:
            raise ValueError("source catalog identity mismatch")
        old = summary.get("rebuild_source")
        original_pin = original_snapshot(state, original, old)[1] if old else None
        input_bytes = size(state)
        cache = source_cache(state, modern)
        external_cache_bytes = cache.stat().st_size if cache and state not in cache.parents else 0
        return dict(pin=pin, status="dry-run", original_publication=original_pin,
                    reuse_qualified=reuse, external_cache_bytes=external_cache_bytes, verified_structures=summary.get("verified_structures"),
                    original_rows=(summary.get("rebuild_inventory") or {}).get("original_rows"),
                    source_bytes=input_bytes, estimated_history_bytes=input_bytes+external_cache_bytes+(size(original) if original and original != state else 0),
                    active_space_reference_bytes=input_bytes,
                    free_destination_bytes=shutil.disk_usage(dest.parent).free, free_history_bytes=shutil.disk_usage(history.parent).free)

    if work.is_symlink() or (work.exists() and not pin_file.exists() and any(work.iterdir())):
        raise ValueError("unrecognized clean-state staging directory")
    work.mkdir(exist_ok=True)

    progress_file = work / "progress.json"
    peak_bytes = read_json(progress_file).get("peak_workspace_bytes", 0) if progress_file.is_file() else 0
    last_disk_check = 0.0
    previous_stage = None

    def status(stage, **fields):
        nonlocal peak_bytes, last_disk_check, previous_stage
        now = time.monotonic()
        if stage != previous_stage or now - last_disk_check >= 30:
            peak_bytes = max(peak_bytes, size(work) + size(history))
            last_disk_check, previous_stage = now, stage
        record = dict(stage=stage, peak_workspace_bytes=peak_bytes, **fields)
        write_json(progress_file, record)
        if stage != "importing" or fields.get("processed", 0) % (BATCH*64) == 0:
            print(json.dumps(record), file=sys.stderr, flush=True)

    with lock(work/"writer.lock"):
        if pin_file.exists() and read_json(pin_file) != pin:
            raise ValueError("clean-state inputs changed while acquiring the lock")
        write_json(pin_file, pin)
        if history.is_dir() and any(history.iterdir()) and (not (history/"clean-pin.json").is_file() or read_json(history/"clean-pin.json") != pin):
            raise ValueError("history directory belongs to another conversion")
        history.mkdir(exist_ok=True)
        fsync_directory(history.parent)
        write_json(history/"clean-pin.json", pin)
        status("archiving")
        qualified_path = history/"qualified"
        if not qualified_path.exists():
            with source_snapshot(state) as db:
                _, summary, _ = publication(db, receipt["generation"])
                reuse = qualified(db, summary, receipt["generation"], rules)
            if reuse:
                snapshot(state, qualified_path, receipt, status=status)
            else:
                from .rebuild import rebuild
                snapshot(state, history/"original", receipt, status=status)
                rebuilt = work/"requalified"
                rebuild(catalog, history/"original", destination=rebuilt, generation=receipt["generation"], rules=rules)
                snapshot(rebuilt, qualified_path, selected(rebuilt, None)[0], status=status)
        qp = read_json(qualified_path/"snapshot.json")["publication"]
        active = work/"active"
        if active.is_symlink():
            raise ValueError("active staging path is a symlink")
        with closing(open_reader(qualified_path, immutable=True)) as db:
            db.execute("BEGIN")
            status("checking_source")
            src, summary, bundle = verify_source(db, qualified_path, qp["generation"], catalog, work, status)
            old = bundle.get("rebuild_source")
            if src != qp:
                raise ValueError("archived qualified snapshot differs from its manifest")
            if qp != receipt:
                if not old:
                    raise ValueError("archived qualified snapshot differs from requested checkpoint")
                check_original(receipt, old)
            if old and (history/"original").is_dir():
                check_original(read_json(history/"original"/"snapshot.json")["publication"], old)
            if old and not (history/"original").exists():
                base, archived, journal = original_snapshot(state, original, old)
                snapshot(base, history/"original", archived, pin=journal, status=status)
            elif original and not old and original != state:
                raise ValueError("selected state has no recorded link to the supplied original")
            archive = Archive(active, src["catalog_revision"])
            lineage = compact.Lineage(history)
            try:
                head = latest(archive.db)
                if head:
                    digest = publication(archive.db, 1)[0]["checkpoint_digest"]
                else:
                    copy_events(db, qp["generation"], summary, archive, lineage, status, after_batch)
                    # Only our own unpublished staging files can be left by a killed writer.
                    for name in ("generation-00000001.pt.pending", "model-00000001.pt.pending"):
                        (active/name).unlink(missing_ok=True)
                    transfer_templates(db, archive.db, bundle)
                    digest = seal(archive, bundle, src, summary, pin, status)
            finally:
                archive.close()
                lineage.close()
        del bundle
        status("verifying")
        recovery_seconds = verify_active(catalog, active)
        inventory = summary.get("rebuild_inventory") or {}
        with closing(open_reader(active)) as db:
            tie_changes = int(db.execute("SELECT value FROM info WHERE key='conversion_tie_changes'").fetchone()[0])
            counts = {name:db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for name, table in
                      (("events", "clean_events"), ("distinct_evaluations", "clean_results"), ("bound_programs", "clean_programs"))}
        history_seals = {str(p.relative_to(history)):file_digest(p) for p in
                         (history/"qualified"/"snapshot.json", history/"original"/"snapshot.json", history/"lineage.sqlite")
                         if p.is_file()}
        active_bytes, history_bytes = size(active), size(history)
        peak_bytes = max(peak_bytes, size(work) + history_bytes)
        done = dict(converter_revision=_native.build_revision(), image_digest=os.environ.get("OEIS_IMAGE_DIGEST"),
                    recovery_seconds=round(recovery_seconds, 3), invocation_seconds=round(time.monotonic()-started, 3),
                    peak_workspace_bytes=peak_bytes, peak_extra_bytes=max(0, peak_bytes-active_bytes-history_bytes),
                    changed_rebuild_winners=tie_changes, dispositions=inventory.get("dispositions", {}), by_entry=inventory.get("by_entry", {}),
                    history_seals=history_seals, original_publication=old, status="complete", pin=pin, checkpoint_digest=digest, model_version=src["model_version"],
                    eligible_representatives=summary["verified_structures"], original_rows=inventory.get("original_rows"),
                    comparison_retries=inventory.get("comparison_retries", 0), **counts,
                    active_bytes=active_bytes, history_bytes=history_bytes)
        write_json(active/"conversion.receipt.json", done)
        fsync_directory(active)
        active.rename(dest)
        fsync_directory(dest.parent)
        status("complete", active_bytes=done["active_bytes"], history_bytes=done["history_bytes"])
        return done


def selected_original(path, expected):
    actual = selected(path, expected["generation"])[0]
    check_original(actual, expected)
    return actual


def check_original(actual, expected):
    if any(actual.get(k) != expected.get(k) for k in actual):
        raise ValueError("original publication differs from rebuilt checkpoint provenance")


def verify_active(catalog, state, *, inspect_only=False):
    import torch
    from .rebuild import RebuildReader
    from .run import Run
    from .workers import RecoveryWorker

    # Run.__exit__ saves. Recovery validation closes the selected generation directly.
    with closing(Run(catalog, state, "cpu", fast_workers=1, solver_workers=1, check_workers=1, inspect_only=inspect_only)) as run:
        recovery_seconds = run.recovery_seconds["total"]
    del run
    with source_snapshot(state) as db:
        companion = Path(state) / "model-00000001.pt"
        if companion.is_file():
            model = torch.load(companion, map_location="cpu", weights_only=True)
            validate_model_publication(db, model)
            del model
        sample = db.execute("""SELECT a.* FROM discovery_members m CROSS JOIN qualification_audits a
            ON a.id=m.audit_id WHERE m.generation=1 ORDER BY m.entry,m.structure LIMIT 1""").fetchone()
        if sample:
            with RecoveryWorker(str(catalog), lambda: False) as worker:
                reader = RebuildReader(_native.CatalogReader(str(catalog)), worker)
                verdict = ArchivedEvidence(db, reader).replay_audit(qualification.AuditRow(*sample), reader.revision)
                if verdict["outcome"] != "pass" or verdict.get("replay_changed"):
                    raise ValueError(f"selected program failed independent replay: {sample[2]}")
    return recovery_seconds


def conversion_snapshot(baseline, roots):
    """Find the sealed predecessor by publication, independently of mount order."""
    found = False
    for path in dict.fromkeys(roots):
        cold = path / "qualified"
        if not (cold / "snapshot.json").is_file():
            continue
        found = True
        manifest = read_json(cold / "snapshot.json")
        if manifest["publication"] != baseline:
            continue
        if file_digest(cold / "archive.sqlite") != manifest["sha256"]["archive.sqlite"]:
            raise ValueError("changed qualified archive in conversion history")
        return cold
    if found:
        raise ValueError("conversion history belongs to a different publication")
    raise ValueError("missing qualified snapshot, set OEIS_CONVERSION_HISTORY or supply a history root")


def promote_directory(stage, target):
    """Exchange whole generations in one filesystem operation on Linux."""
    if target.exists():
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if not hasattr(libc, "renameat2"):
            raise RuntimeError("atomic directory exchange unavailable")
        if libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(target), 2):
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
    else:
        stage.rename(target)
    fsync_directory(target.parent)


def import_selected(archive, lineage, journal, evidence, report):
    db = archive.db
    initialize_import(db)
    totals = journal.execute("SELECT originals,unresolved,pending FROM progress").fetchone()
    if report["donors"] != report["sequences_solved"] or totals != (
            report["original_rows"], 0, report["comparison_retries"]):
        raise ValueError("unsettled or inconsistent rebuild totals")
    rows = journal.execute("""SELECT id,generation,data,id=representative FROM inputs ORDER BY
                            coalesce(json_extract(data,'$.source_depth'),0),
                            json_type(data,'$.prior_order') IS NULL,json_extract(data,'$.prior_order'),
                            generation,json_extract(data,'$.source_ordinal'),rowid""")
    copied = set()
    processed = 0
    while batch := rows.fetchmany(BATCH):
        with db:
            for identity, generation, raw, winner in batch:
                record = json.loads(raw)
                rule, d = record["rule"], record["evidence"]
                if rule not in copied:
                    rules, guest = evidence.assets(rule)
                    guest_id = hashlib.sha256(guest).hexdigest()
                    db.execute("INSERT OR IGNORE INTO guests VALUES(?,?)", (guest_id, guest))
                    db.execute("INSERT INTO rules VALUES(?,?,?)", (rule, guest_id, json.dumps(rules, sort_keys=True)))
                    copied.add(rule)
                if d["rebuild_input"] != identity or d["executable"]["rules"] != evidence.assets(rule)[0]:
                    raise ValueError(f"inconsistent original {identity}")
                prior = [json.loads(r[0]) for r in journal.execute(
                    "SELECT data FROM retries WHERE id=? ORDER BY rowid", (identity,))]
                key = compact.put_selected(db, lineage, record, identity, generation, prior)
                if winner:
                    q = d["qualification"]
                    if not qualification.active_eligible(q):
                        raise ValueError(f"ineligible winner {identity}")
                    db.execute("INSERT INTO conversion_winners VALUES(?,?,?,?,?,?,?)",
                               (d["entry"], d["structure"], q["matched"], len(d["target"]),
                                qualification.encode(d["assignment"]), key, processed))
                processed += 1
            lineage.flush()
            db.execute("UPDATE conversion_cursor SET cursor=?,processed=?", (processed, processed))
    if processed != totals[0]:
        raise ValueError("compact origin count mismatch")


def check_lineage(db, history, total):
    """Check every sealed cold reference, including non-representatives."""
    if not total:
        return
    path = history / "lineage.sqlite"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as cold:
        checked = 0
        for identity, key in db.execute("""SELECT id,json_extract(extra,'$.rewrite.history_ref')
                                        FROM clean_events WHERE generation=1"""):
            row = cold.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
            if not row or hashlib.sha256(row[0]).hexdigest() != key:
                raise ValueError(f"missing or corrupt rebuilt origin {identity} at {key}")
            checked += 1
        if checked != total:
            raise ValueError("rebuilt history count mismatch")


def restart_admissions(bundle):
    for stage, job in bundle["pending_search"]["jobs"]:
        if stage in ("admit", "cross_admit"):
            if not job.get("fit") or not job.get("executable"):
                raise ValueError(f"missing original admission fit at cursor {job.get('cursor')}")
            # Slot progress is relative to a policy. The original fit is on the job.
            for key in ("rewrite_fallback", "audit_selected", "confirmed_indices", "audit_source",
                        "projection_receipt"):
                job.pop(key, None)


def transfer_continuation(source, db, bundle, summary):
    """Leave the final learner and ordered search queues intact. Run.restore
    validates the resulting work using inspect_only before it can be selected.
    """
    if (bundle["generation"] != summary["save_generation"] or
            bundle["learner"]["version"] != summary["model_version"] or
            sum(bundle["best_visible"].values()) != summary["visible_terms_matched"]):
        raise ValueError("incompatible continuation summary")
    restart_admissions(bundle)
    transfer_templates(source, db, bundle)


def transfer_templates(source, db, bundle):
    from .novelty import POLICY_VERSION, verify_templates
    novelty = bundle.get("random_proposals")
    if novelty:
        if novelty.get("version") != POLICY_VERSION or novelty.get("policy") != "observe":
            raise ValueError("unsupported novelty continuation")
        period = novelty.get("template_period")
        if period:
            rows = source.execute("""SELECT period,digest,1 FROM proposal_templates
                                     WHERE period=? AND generation<=?""", (period, bundle["generation"]))
            with db:
                db.execute("DELETE FROM proposal_templates")
                db.executemany("INSERT INTO proposal_templates VALUES(?,?,?)", rows)
                verify_templates(novelty, db, 1)


def publish_rebuild(directory, journal, evidence, receipt, report, catalog, target, history, *, progress=None):
    """A clean rebuild is self-contained with its writable lineage, even after remount."""
    from .rebuild import verify_dependencies
    meta = {k: report[k] for k in ("journal_digest", "original_rows", "comparison_retries",
                                   "bands", "stop_reasons", "eligible_representatives", "dispositions")}
    with ExitStack() as stack:
        if (target / "archive.sqlite").exists():
            owner = stack.enter_context(lock(target / "writer.lock"))
            with closing(open_reader(target)) as db:
                if latest(db)[0] != 1:
                    raise ValueError("destination has advanced independently")
                old, saved, name = publication(db, 1)
                prior = saved.get("rebuild_source") or {}
                if any(prior.get(k) != receipt[k] for k in ("source", "run_id", "catalog_revision", "rules")):
                    raise ValueError("destination belongs to another archive")
                current = load_checkpoint(target / name, old["checkpoint_digest"])
                if current.get("rebuild_source") == receipt and current.get("requalification") == meta:
                    if ArchivedEvidence(db, None).validate_members(1) != current["membership_digest"]:
                        raise ValueError("changed rebuild membership")
                    check_lineage(db, history, meta["original_rows"])
                    try:
                        fcntl.flock(owner, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        verify_active(catalog, target, inspect_only=True)
                    except (ValueError, RuntimeError) as exc:
                        raise ValueError(f"invalid published candidate: {exc}") from exc
                    verify_dependencies(journal, evidence.reader.catalog)
                    return
        elif target.exists() and any(target.iterdir()):
            raise ValueError("unrelated data in clean destination")
        scratch = stack.enter_context(tempfile.TemporaryDirectory(dir=directory))
        stage = Path(scratch) / "active"
        bundle = load_checkpoint(directory / "checkpoint.pt", receipt["checkpoint_digest"])
        summary = publication(evidence.db, receipt["generation"])[1]
        counts, = evidence.db.execute("SELECT counts FROM generations WHERE id=?", (receipt["generation"],)).fetchone()
        if timed_summary(json.loads(counts), summary["elapsed_seconds"]) != summary:
            raise ValueError("incompatible source continuation summary")
        summary.update(verified_structures=report["eligible_representatives"],
                       sequences_solved=report["sequences_solved"])
        with closing(Archive(stage, receipt["catalog_revision"])) as archive, closing(compact.Lineage(history)) as lineage:
            if progress:
                progress("writing")
            import_selected(archive, lineage, journal, evidence, report)
            check_lineage(archive.db, history, meta["original_rows"])
            events = DiscoveryEvents(bundle.get("discovery_events"))
            events.seed_archive(evidence.db, receipt["generation"])
            events.events["retries"] += journal.execute("SELECT attempts-originals FROM progress").fetchone()[0]
            bundle["discovery_events"] = events.snapshot()
            transfer_continuation(evidence.db, archive.db, bundle, summary)
            pin = dict(history=str(history), destination=str(target))
            if progress:
                progress("sealing")
            seal(archive, bundle, receipt, summary, pin, lambda *a, **kw: None, rebuild=meta)
        del bundle
        if progress:
            progress("verifying")
        verify_active(catalog, stage, inspect_only=True)
        if progress:
            progress("promoting")
        verify_dependencies(journal, evidence.reader.catalog)
        promote_directory(stage, target)


def same_checkpoint_value(left, right):
    """Compare optimizer and RNG tensors as well as nested search state."""
    import torch
    if type(left) is not type(right):
        return False
    if isinstance(left, torch.Tensor):
        return left.dtype == right.dtype and torch.equal(left, right)
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_checkpoint_value(left[k], right[k]) for k in left)
    if isinstance(left, (tuple, list)):
        return len(left) == len(right) and all(same_checkpoint_value(a, b) for a, b in zip(left, right))
    return left == right


def verified_head(root, expected):
    actual, status, name = selected(root, None)
    if actual != expected or name != f"generation-{actual['generation']:08d}.pt":
        raise ValueError(f"head changed or advanced at {root}")
    return status, load_checkpoint(root / name, actual["checkpoint_digest"])


def check_continuation(source, candidate, expected, target, report):
    prior, original = verified_head(source, expected)
    status, active = verified_head(candidate, target)
    if (active.get("rebuild_source") != report["receipt"] or status.get("rebuild_source") != report["receipt"]
            or any(report["receipt"].get(k) != v for k, v in expected.items())):
        raise ValueError("candidate differs from final source")
    meta = active.get("requalification")
    if (not meta or meta != status.get("requalification") or meta["dispositions"].get("unresolved")
            or any(report.get(k) != v for k, v in meta.items())):
        raise ValueError("unresolved or unauthenticated candidate selection")
    restart_admissions(original)
    for key in ("learner", "rng", "pending_search", "catalog_order_cursor", "best_visible",
                "metadata", "random_proposals"):
        if not same_checkpoint_value(original.get(key), active.get(key)):
            raise ValueError(f"continuation differs at {key}")
    for key in ("model_version", "training_metrics", "strategy_metrics", "transfer_metrics", "matching_metrics",
                "recipient_audits", "proposal_sources", "worker_failure_causes", "elapsed_seconds"):
        if prior.get(key) != status.get(key):
            raise ValueError(f"continuation summary differs at {key}")
    novelty = active.get("random_proposals") or {}
    if period := novelty.get("template_period"):
        from itertools import zip_longest
        with source_snapshot(source) as old, source_snapshot(candidate) as new:
            query = "SELECT digest FROM proposal_templates WHERE period=? AND generation<=? ORDER BY digest"
            if any(a != b for a, b in zip_longest(old.execute(query, (period, expected["generation"])),
                                                  new.execute(query, (period, 1)))):
                raise ValueError("continuation proposal templates differ")


@contextmanager
def private_history(directory, history):
    # Run resolves cache and lineage locations from the process environment.
    # The maintenance command is single-process and never shares writable paths.
    overrides = dict(OEIS_HISTORY_DIR=str(directory), OEIS_CONVERSION_HISTORY=str(history), OEIS_TESTED_SEED="")
    prior = {k: os.environ.get(k) for k in overrides}
    try:
        os.environ.update(overrides)
        yield
    finally:
        for key, value in prior.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def validate_clone(catalog, candidate, history, scratch, target, device, continuation):
    from .run import Run

    clone = scratch / "canary"
    clone.mkdir()
    with source_snapshot(candidate) as db, closing(sqlite3.connect(clone / "archive.sqlite")) as out:
        db.backup(out)
    name = "generation-00000001.pt"
    shutil.copyfile(candidate / name, clone / name)
    with private_history(scratch / "private-history", history):
        with closing(Run(catalog, clone, device, fast_workers=1, solver_workers=1, check_workers=1)) as run:
            if run.archive.generation != 1 or not run.archive.entry_ids:
                raise ValueError("candidate has no eligible continuation draw")
            run.update_learner(1)
            run.save()
        with closing(Run(catalog, clone, device, inspect_only=True)) as reopened:
            if reopened.archive.generation != 2 or reopened.writer.version != target["model_version"] + 1:
                raise ValueError("continuation failed to save and reopen one update")
        if continuation is not None and not continuation(clone):
            raise ValueError("continuation check failed")
    trained = selected(clone, 2)[0]
    return dict(device=device, baseline=target["checkpoint_digest"], trained=trained["checkpoint_digest"],
                model_version=trained["model_version"])


def prepared_rebuild(directory, history):
    with closing(sqlite3.connect((directory / "journal.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        mode = db.execute("SELECT history FROM output_mode").fetchone()
        if not mode or mode[0] == "None" or (history and Path(history).resolve() != Path(mode[0])):
            raise ValueError("expected prepared clean destination with matching history")
        receipt = json.loads(db.execute("SELECT value FROM receipt").fetchone()[0])
        cost = db.execute("SELECT sum(seconds),max(peak_bytes) FROM rebuild_cost").fetchone()
        return receipt, Path(mode[0]), cost


@contextmanager
def pause_guard(seconds):
    """Interrupt a blocked clone/copy as well as Python loops in the maintenance CLI."""
    import signal
    if not seconds > 0:
        raise TimeoutError("cutover pause budget expired")
    if signal.getitimer(signal.ITIMER_REAL)[0]:
        raise ValueError("maintenance needs an unused process timer")
    def expire(*_):
        raise TimeoutError("cutover pause budget expired")
    previous = signal.signal(signal.SIGALRM, expire)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def image_identity(image):
    import subprocess
    def inspect(field):
        return subprocess.check_output(["podman", "image", "inspect", "--format", field, image],
                                       text=True, timeout=15).strip()
    return inspect("{{.Id}}"), inspect('{{ index .Config.Labels "org.opencontainers.image.revision" }}')


def verify_image(selection):
    image, revision = selection.get("image"), selection.get("revision")
    if (not re.fullmatch("sha256:[0-9a-f]{64}", image or "")
            or not re.fullmatch("[0-9a-f]{40}", revision or "")
            or image_identity(image) != (image, revision)):
        raise ValueError("launch image ID or revision differs from validated selection")


def cutover(catalog, source, candidate, launch, *, expected=None, history=None, history_roots=(),
            authorize=False, device="cpu", image=None, continuation=None, pause_seconds,
            max_extra_bytes=None, minimum_free_bytes=0, max_bulk_seconds=None, workers=1, selective=True):
    """Called only by explicit maintenance. Never start or stop the trainer."""
    import math
    from .rebuild import rebuild, verify_prefix
    from .rebuild_inventory import allocated, Progress

    start = time.monotonic()
    if not authorize:
        raise ValueError("cutover requires explicit authorization")
    if not re.fullmatch("sha256:[0-9a-f]{64}", image or ""):
        raise ValueError("cutover requires a pinned image digest")
    if (not math.isfinite(pause_seconds) or not max_extra_bytes or max_extra_bytes < 0
            or minimum_free_bytes < 0):
        raise ValueError("missing or invalid time or space budget")
    if any(Path(p).is_symlink() for p in (source, candidate, launch)):
        raise ValueError("redirected maintenance path")
    catalog, source, candidate, launch = (Path(p).resolve(strict=True) for p in (catalog, source, candidate, launch))
    roots = [Path(p).resolve(strict=True) for p in history_roots]
    directory = candidate.with_name("." + candidate.name + ".requalify")
    receipt, history, (bulk, peak) = prepared_rebuild(directory, history)
    if max_bulk_seconds is not None and (not math.isfinite(max_bulk_seconds) or bulk > max_bulk_seconds):
        raise ValueError("rebuild exceeded bulk time budget")
    if peak > max_extra_bytes:
        raise ValueError("rebuild exceeded space budget")
    disjoint(launch, candidate, directory, source, history, catalog)
    if not (candidate / "archive.sqlite").is_file():
        raise ValueError("build a clean candidate before stopping")

    if pause_seconds <= 0:
        raise TimeoutError("cutover pause budget expired")
    pause_start = None

    def deadline(_=None):
        if pause_start is not None and time.monotonic() - pause_start >= pause_seconds:
            raise TimeoutError("cutover pause budget expired")

    def budget(extra=0):
        deadline()
        used = sum(allocated((candidate, directory, history)).values())
        if used + extra > max_extra_bytes or any(shutil.disk_usage(p).free < minimum_free_bytes + extra
                                                 for p in (launch.parent, candidate, history)):
            raise ValueError("cutover space budget exceeded")
        return used

    with ExitStack() as stack:
        # Online bulk work is a separate rebuild. Charge every operation
        # that excludes a launch, even a same-head reconciliation.
        pause_start = time.monotonic()
        timer = stack.enter_context(ExitStack())
        timer.enter_context(pause_guard(pause_seconds))
        stack.enter_context(lock(launch.with_name(launch.name + ".lock")))
        stack.enter_context(lock(source / "writer.lock"))
        previous = launch.read_bytes()
        old = json.loads(previous)
        if (Path(old["state"]).resolve() != source or Path(old["catalog"]).resolve() != catalog
                or not re.fullmatch("sha256:[0-9a-f]{64}", old.get("image", ""))):
            raise ValueError("launch selection does not match stopped source")
        retained = [old["history"], *old["history_roots"]]
        if old.get("conversion_history"):
            retained.append(old["conversion_history"])
        roots = list(dict.fromkeys([*roots, *(Path(p).resolve(strict=True) for p in retained)]))
        for p in (source, catalog, candidate, history, *roots):
            if not p.is_dir() or any(c in str(p) for c in "\n\r:,"):
                raise ValueError(f"invalid launch directory {p}")
        budget()
        head = selected(source, None)[0]
        if expected is not None and expected != head:
            raise ValueError("unexpected stopped head")
        if receipt["run_id"] != head["run_id"] or receipt["source"] != str(source):
            raise ValueError("unrelated prepared source")
        progress = Progress(deadline, max_bytes=max_extra_bytes)
        report = rebuild(catalog, source, destination=candidate, history=history, history_roots=roots,
                         clean=True, rules=None if receipt.get("withdrawal") else receipt["rules"],
                         withdraw_rules=(receipt.get("withdrawal") or {}).get("disabled", ()),
                         workers=workers, selective=selective, advance_to=head["generation"],
                         progress=progress)
        if not report["published"] or report["unresolved"]:
            raise ValueError("unresolved qualifications prevent cutover")
        if sum(progress.peak.values()) > max_extra_bytes:
            raise ValueError("reconciliation exceeded space budget")
        bulk += time.monotonic() - start
        if max_bulk_seconds is not None and bulk > max_bulk_seconds:
            raise ValueError("rebuild exceeded bulk time budget")
        if selected(source, None)[0] != head:
            raise ValueError("head changed during preparation")
        stack.enter_context(progress.watch())
        stack.enter_context(lock(directory / "lock"))
        stack.enter_context(lock(history / "rebuild.lock"))
        stack.enter_context(lock(candidate / "writer.lock", shared=True))
        target = report["target"]
        budget(size(candidate))
        check_continuation(source, candidate, head, target, report)
        scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=directory)))
        validation_start = time.monotonic()
        validation = validate_clone(catalog, candidate, history, scratch, target, device, continuation)
        validation["seconds"] = time.monotonic() - validation_start
        deadline()
        verify_active(catalog, candidate, inspect_only=True)
        predecessor = launch.with_name(launch.name + "." + hashlib.sha256(previous).hexdigest() + ".previous")
        write_bytes(predecessor, previous)
        # Recheck both publications and all live identities while the source and
        # launcher remain excluded. The canary directory is never a launch target.
        check_continuation(source, candidate, head, target, report)
        with source_snapshot(candidate) as db:
            check_lineage(db, history, report["original_rows"])
        with closing(sqlite3.connect((directory / "journal.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            from .rebuild import verify_dependencies, verify_batches
            verify_batches(db)
            verify_dependencies(db, _native.CatalogReader(str(catalog)))
            pin = db.execute("SELECT generation FROM current_pin").fetchone()
        prior = directory / f"advance-{pin[0]}" if pin else directory
        with closing(sqlite3.connect((prior / "source.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)) as pinned:
            with source_snapshot(source) as live:
                verify_prefix(pinned, live, report["receipt"], head["generation"])
        if (launch.read_bytes() != previous or validation["baseline"] != target["checkpoint_digest"]
                or selected(source, None)[0] != head or selected(candidate, None)[0] != target):
            raise ValueError("launch selection or validated head changed")
        revision = _native.build_revision()
        verify_image(old)
        verify_image(dict(image=image, revision=revision))
        progress.check()
        used = budget()
        selection = dict(state=str(candidate), history=str(history), history_roots=list(map(str, roots)),
                         catalog=str(catalog), image=image, revision=revision, source=head, target=target,
                         validation=validation, predecessor=str(predecessor), extra_bytes=used, peak_extra_bytes=dict(progress.peak), bulk_seconds=bulk,
                         elapsed_seconds=time.monotonic()-pause_start)
        # Do not interrupt the atomic selection write after it has committed.
        timer.close()
        deadline()
        write_json(launch, selection)
        return selection


def rollback(launch, *, authorize=False, max_extra_bytes=None):
    if not authorize:
        raise ValueError("rollback requires explicit authorization")
    launch = Path(launch).resolve(strict=True)
    with ExitStack() as stack:
        stack.enter_context(lock(launch.with_name(launch.name + ".lock")))
        current = read_json(launch)
        previous = Path(current["predecessor"]).read_bytes()
        expected = launch.with_name(launch.name + "." + hashlib.sha256(previous).hexdigest() + ".previous")
        if expected != Path(current["predecessor"]):
            raise ValueError("changed predecessor selection")
        old = json.loads(previous)
        source, candidate = Path(old["state"]), Path(current["state"])
        stack.enter_context(lock(candidate / "writer.lock"))
        stack.enter_context(lock(source / "writer.lock", shared=True))
        from .rebuild_inventory import Progress
        monitor = Progress(max_bytes=max_extra_bytes)
        stack.enter_context(monitor.watch())
        verified_head(candidate, current["target"])
        _, bundle = verified_head(source, current["source"])
        with source_snapshot(source) as db:
            if ArchivedEvidence(db, None).validate_members(current["source"]["generation"]) != bundle["membership_digest"]:
                raise ValueError("predecessor membership changed")
        from .run import Run
        with closing(Run(old["catalog"], source, "cpu", inspect_only=True)) as verified:
            if verified.archive.generation != current["source"]["generation"]:
                raise ValueError("predecessor failed verification")
        verify_image(old)
        if read_json(launch) != current:
            raise ValueError("launch changed during rollback")
        monitor.check()
        write_bytes(launch, previous)
        return dict(old, rollback_peak_extra_bytes=dict(monitor.peak))
