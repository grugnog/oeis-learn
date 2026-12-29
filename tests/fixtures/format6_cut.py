"""Small, private diagnostic publications from a stopped archive. Never resume these for training."""

from contextlib import ExitStack, closing, contextmanager
from functools import partial
from itertools import batched
import json
from pathlib import Path
from random import Random
import re
import shutil
import sqlite3
import subprocess

import torch

from oeis_learn import _native, archive_reader, catalog_build, format6, learning, novelty
from .format6 import (
    _SAMPLE_SCHEMA, _train, _write_bundle, audit_digest, digest, encode, template_sample_size,
)
from .publication import IDENTITY
from .seals import format6_rows

_PRIOR_SIZES = (256, 1024)


def _stamp(path):
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"indirect sample input {path.name}")
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"expected a regular sample input {path.name}")
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def pinned(state, catalog, *, population=None):
    """Only seek in immutable images. The producer lock and file stamps cover both samples."""
    if (state/"recovery").exists() or (state/"history").is_symlink():
        raise ValueError("expected a standalone stopped format-6 state")
    paths = [state/"writer.lock", catalog/"snapshot.json"]
    images = [state/"archive.sqlite", state/"history/lineage.sqlite", catalog/"inventory.sqlite"]
    paths.extend(p.with_name(p.name+suffix) for p in images for suffix in ("", "-wal", "-journal"))
    with archive_reader.stopped(state, current=False), ExitStack() as stack:
        pins = {p: _stamp(p) for p in paths}

        def open_image(path):
            db = stack.enter_context(closing(archive_reader.immutable_image(path)))
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            return db

        db = open_image(images[0])
        receipt, status, filename = format6.publication(db)
        if db.execute("SELECT max(id) FROM generations").fetchone() != (receipt["generation"],):
            raise ValueError("unpublished format-6 generation")
        history = open_image(images[1]) if pins[images[1]] else None
        inventory = open_image(images[2])
        if population is not None:
            # Planning proxies only. SQLite's bare count(*) walks B-tree pages,
            # without materializing payloads or joining the full archive.
            head = receipt["generation"]
            learner, model = state/f"generation-{head:08d}.pt", state/f"model-{head:08d}.pt"
            pins.update({p: _stamp(p) for p in (learner, model)})
            if filename != learner.name or not pins[learner]:
                raise ValueError("missing or unexpected format-6 learner asset")
            templates = (status.get("random_proposals") or {}).get("distinct_canonical_submissions")
            if not db.execute("SELECT 1 FROM proposal_templates LIMIT 1").fetchone():
                templates = 0
            elif not db.execute("""SELECT 1 FROM pragma_index_list('proposal_templates') i
                    JOIN pragma_index_info(i.name) p ON p.seqno=0 AND p.name='period'
                    JOIN pragma_index_info(i.name) d ON d.seqno=1 AND d.name='digest'
                    WHERE NOT i.partial LIMIT 1""").fetchone():
                raise ValueError("expected a template index on (period,digest) for bounded sampling")
            elif type(templates) is not int or templates <= 0:
                # Some summaries omit this counter. Count the B-tree once,
                # without loading the learner or enumerating template keys.
                templates, = db.execute("SELECT count(*) FROM proposal_templates").fetchone()
            population.update(events=db.execute("SELECT count(*) FROM clean_events").fetchone()[0],
                              results=db.execute("SELECT count(*) FROM clean_results").fetchone()[0],
                              templates=templates,
                              rollback=sum(pins[p][2] for p in (*images[:2], learner, model) if pins[p]),
                              learner=pins[learner][2], prompts=pins[images[2]][2])
        yield db, history, inventory, receipt
        if any(_stamp(p) != stamp for p, stamp in pins.items()):
            raise ValueError("stopped sample inputs changed during capture")


def selections(db, size, seed, *, exclude=frozenset()):
    """Stratify by event rowid. Add real same-result admissions separately to measure reuse."""
    if size < 1:
        raise ValueError("expected a positive sample size")
    low, = db.execute("SELECT min(rowid) FROM clean_events").fetchone()
    high, = db.execute("SELECT max(rowid) FROM clean_events").fetchone()
    if low is None:
        raise ValueError("empty format-6 archive")
    span = high-low+1
    n = min(size, span)
    rng = Random(seed)
    rows = {}
    for i in range(n):
        start = low+rng.randrange(i*span//n, (i+1)*span//n)
        row = db.execute("SELECT rowid,result FROM clean_events WHERE rowid>=? ORDER BY rowid LIMIT 1",
                         (start,)).fetchone()
        if row and row[1] not in exclude:
            rows[row[0]] = row[1]
    if not rows:
        raise ValueError("no unused results at sampled positions")
    yield "spread", sorted(rows)
    if len(rows) == span or not db.execute("PRAGMA index_info(clean_event_result)").fetchone():
        return
    # Bound lookups even for a very common result. Rotate across results before
    # taking a second sibling. A scan per probe on the real archive is prohibitive.
    groups = []
    for key in sorted(set(rows.values())):
        siblings = db.execute("""SELECT rowid FROM clean_events INDEXED BY clean_event_result
            WHERE result=? ORDER BY rowid LIMIT 9""", (key,))
        groups.append([i for i, in siblings if i not in rows])
    extra = [g[i] for i in range(8) for g in groups if len(g) > i][:len(rows)]
    if extra:
        yield "reuse", sorted([*rows, *extra])


def _batches(db, keys):
    return batched(keys, min(256, db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)))


def _charge(progress, row):
    if progress:
        length = sum(len(v.encode()) if isinstance(v,str) else len(v) if isinstance(v,bytes) else 8 for v in row)
        progress.debit("capture rows", length)
    return row


def _copy(db, out, table, columns, key, keys, *, required=True, progress=None):
    """Fetch only indexed dependencies. Never import DDL from the source."""
    unique = sorted(set(keys))
    insert = f"INSERT INTO {table} ({columns}) VALUES({','.join('?'*len(columns.split(',')))})"
    for batch in _batches(db, unique):
        sql = f"SELECT {columns} FROM {table} WHERE {key} IN ({','.join('?'*len(batch))}) ORDER BY {key}"
        # Bound the number of keys per query, but transfer even large values one row at a time.
        copied = out.executemany(insert, (_charge(progress, row) for row in db.execute(sql, batch)))
        if required and copied.rowcount != len(batch):
            raise ValueError(f"missing or duplicate {table} dependency")


def _copy_archive(db, history, out, lineage, rowids, receipt, progress=None):
    copy = partial(_copy, db, out, progress=progress)
    copy("clean_events", "rowid,id,generation,entry,result,extra,representative", "rowid", rowids)
    copy("clean_results", "id,entry,program,prompt,verdict,held_out,band,stop_reason", "id",
          (r for r, in out.execute("SELECT result FROM clean_events")))
    copy("clean_programs", "id,structure,rule,wasm,assignment,literals,target", "id",
          (p for p, in out.execute("SELECT program FROM clean_results")))
    refs = [i for row in out.execute("SELECT structure,wasm,assignment,literals,target FROM clean_programs")
            for i in row]
    refs.extend(i for row in out.execute("SELECT prompt,verdict FROM clean_results") for i in row)
    copy("clean_objects", "id,fingerprint,value", "id", refs)
    copy("rules", "id,guest,payload", "id", (r for r, in out.execute("SELECT rule FROM clean_programs")))
    copy("guests", "id,bytes", "id", (g for g, in out.execute("SELECT guest FROM rules")))
    copy("discovery_members", "generation,entry,structure,audit_id", "audit_id",
          (i for i, in out.execute("SELECT id FROM clean_events WHERE representative=1")))
    for entry, structure in out.execute("SELECT entry,structure FROM discovery_members"):
        for table, fields in (("solution_tags", "first_solution,record"), ("evidence_seals", "digest")):
            key = (receipt["catalog_revision"], entry, structure)
            row = db.execute(f"SELECT {fields} FROM {table} WHERE revision=? AND entry=? AND structure=?", key).fetchone()
            if not row:
                raise ValueError(f"missing {table} dependency")
            out.execute(f"INSERT INTO {table} VALUES({','.join('?'*(3+len(row)))})", _charge(progress, key+row))

    entries = set()
    seen = set()
    for entry, raw in out.execute("SELECT entry,extra FROM clean_events"):
        entries.add(entry)
        payload = json.loads(raw)
        attempt = payload.get("attempt")
        attempt = attempt if isinstance(attempt, dict) else {}
        origin = payload.get("origin") or attempt.get("origin") or {}
        entries.add(_native.attempted_entry(origin, attempt, entry))
        record = payload.get("rewrite")
        while history and record and "history_ref" in record:
            key = record["history_ref"]
            if key in seen:
                break  # The independent graph check also detects cycles and missing history.
            seen.add(key)
            row = history.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
            if not row:
                break
            if digest(row[0]) != key:
                raise ValueError("corrupt sampled rewrite")
            lineage.execute("INSERT INTO rewrites VALUES(?,?)", _charge(progress, (key, row[0])))
            record = json.loads(row[0])
    return entries


def _original_entries(catalog, db, root, progress=None):
    """The native reader recovers some offsets and large terms from the original Git blob."""
    rows = db.execute("""SELECT aid, entry_oid FROM entries WHERE error IN
                         ('malformed explicit offset', 'non-integer or oversized main-entry term')
                         ORDER BY aid""").fetchall()
    if not rows:
        return 0
    source, dest = catalog/"oeisdata.git", root/"oeisdata.git"
    if source.resolve() != source or not source.is_dir():
        raise ValueError(f"retryable catalog read for {rows[0][0]}: missing or indirect {source}")
    # An independent object store works for packed sources too. Never copy
    # repository configuration, install alternates or depend on a live mount.
    subprocess.run(["git", "init", "--bare", "--quiet", "--template=", "--object-format=sha1", dest], check=True)
    for aid, oid in rows:
        if not isinstance(oid, str) or not re.fullmatch("[0-9a-f]{40}", oid):
            raise ValueError(f"invalid original main entry identity for {aid}")
        if progress:
            length = subprocess.check_output(["git","--no-replace-objects","--git-dir",source,"cat-file","-s",oid])
            progress.check("capture original entry", int(length)+(4<<20))
        with subprocess.Popen(["git", "--no-replace-objects", "--git-dir", source, "cat-file", "blob", oid],
                              stdout=subprocess.PIPE) as blob:
            actual = subprocess.check_output(["git", "--git-dir", dest, "hash-object", "-w", "--stdin"],
                                             stdin=blob.stdout)
        if blob.returncode:
            raise ValueError(f"retryable catalog read for {aid}: missing original main entry in {source}")
        if actual.strip() != oid.encode():
            raise ValueError(f"main-entry blob digest mismatch for {aid}")
    return len(rows)


def _valid_bfile_path(relative, bfile):
    if relative.is_absolute() or ".." in relative.parts or len(relative.parts) < 2:
        return False
    if relative.parts[0] != "oeisdata.git":
        return True
    # Git LFS shares the bare repository with the recovered main entries.
    # Only the declared object's exact path may be written inside that store.
    if not isinstance(bfile, dict) or bfile.get("storage") != "lfs":
        return False
    oid = bfile.get("oid")
    return (isinstance(oid, str) and re.fullmatch("[0-9a-f]{64}", oid) is not None
            and relative == catalog_build.object_path(Path("oeisdata.git/lfs/objects"), oid))


def _catalog(catalog, inventory, root, entries, progress=None):
    """Preserve visible, original and attempted-entry inputs, including object pinning."""
    if progress:
        progress.check("capture catalog", (catalog/"snapshot.json").stat().st_size+(4<<20))
    root.mkdir()
    shutil.copyfile(catalog/"snapshot.json", root/"snapshot.json")
    with closing(sqlite3.connect(root/"inventory.sqlite")) as db, db:
        db.executescript("""
            CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
            CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
        """)
        copy = partial(_copy, inventory, db, progress=progress)
        copy("entries", "aid,entry_oid,metadata,main_terms,error", "aid", entries, required=False)
        copy("processed", "aid,result", "aid", entries, required=False)
        originals = _original_entries(catalog, db, root, progress)
        tables = {k for k, in inventory.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if "identity" in tables:
            db.execute("CREATE TABLE identity(value)")
            db.executemany("INSERT INTO identity VALUES(?)",
                           (_charge(progress, row) for row in inventory.execute("SELECT value FROM identity")))
        if "objects" in tables:
            db.execute("CREATE TABLE objects(path TEXT PRIMARY KEY,oid,storage,error)")
            copy("objects", "path,oid,storage,error", "path",
                  (f"files/{a[:4]}/b{a[1:]}.txt" for a in entries), required=False)
        for aid, row in db.execute("SELECT aid,result FROM processed WHERE result IS NOT NULL"):
            result = json.loads(row)
            raw = result.get("raw_path")
            if not raw:
                continue
            relative = Path(raw)
            if not _valid_bfile_path(relative, result.get("bfile")):
                raise ValueError(f"invalid sampled b-file path for {aid}: {raw!r}")
            old, new = catalog/relative, root/relative
            stamp = _stamp(old)
            if stamp is None or new.exists():
                continue  # Keep missing files missing and shared files shared.
            if progress:
                progress.check("capture original file", stamp[2]+(4<<20))
            new.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(old, new)
            if _stamp(old) != stamp:
                raise ValueError("catalog original changed during sampling")
    return _native.CatalogReader(str(root)).revision, originals


def _template_draws(db, period, count, generation, seed):
    rng = Random(seed)
    for _ in range(template_sample_size(count)):
        lower = f"{rng.getrandbits(256):064x}"
        row = db.execute("""SELECT digest,generation FROM proposal_templates WHERE period=? AND digest>=?
                            ORDER BY digest LIMIT 1""", (period, lower)).fetchone()
        if row and row[1] <= generation:
            yield row


def _templates(db, out, count, generation, seed, period, exclude, progress=None):
    # A repeatable stream of index seeks keeps the smaller key set nested in the larger one.
    observer = novelty.Novelty(dict(policy="observe", version=novelty.POLICY_VERSION,
                                    template_period=period if period is not None else "empty"))
    if period is not None:
        for row in _template_draws(db, period, count, generation, seed):
            if row[0] not in exclude:
                inserted = out.execute("INSERT OR IGNORE INTO proposal_templates VALUES(?,?,?)",
                                       _charge(progress, (period, *row)))
                if inserted.rowcount:
                    observer.template_count += 1
                    observer.template_sum += novelty.template_term(period, row[0])
    return observer.snapshot()


def _seal(db, path, receipt, observer, *, streaming=False):
    """Issue subset-only manifests and a fresh test optimizer. Never load the operator's checkpoint."""
    head, revision = receipt["generation"], receipt["catalog_revision"]
    db.executemany("INSERT INTO info VALUES(?,?)", [("revision", revision), ("head", str(head))])
    membership = audits = order = ""
    for n in range(1, head+1):
        members = db.execute("SELECT entry,structure FROM discovery_members WHERE generation=? ORDER BY 1,2", (n,))
        membership = format6.membership_digest(membership, n, members)
        events = db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY id", (n,))
        audits = audit_digest(audits, n, events)
        db.execute("INSERT INTO qualification_manifests VALUES(?,?)", (n, audits))
        for key, first in db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY rowid", (n,)):
            order = digest(f"{order}/{n}/{key}/{first}")
        db.execute("INSERT INTO generations(id,format,membership) VALUES(?,1,?)", (n, membership))

    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(321)
        learner = learning.Learner("cpu")
        prompt = dict(entry="A001477", revision=revision, terms=[[str(i), str(i)] for i in range(20)])
        model = _train(learner, prompt, *learning.targets([json.loads(_native.tokens(IDENTITY))], "cpu"))
        rng = dict(search=Random(321).getstate(), learning=Random(567).getstate(), torch=torch.get_rng_state(), hip=None)
    bundle = dict(format=1, archive_format=6, generation=head, revision=revision, membership_digest=membership,
                  qualification_membership=audits, admission_order=order, learner=model, rng=rng,
                  catalog_order_cursor=("", 0, 0), best_visible={}, random_proposals=observer,
                  pending_search=dict(learn_due=False, submitted=0, worker_failures=0, parent_blocks=[],
                                      parent_format="visible-parents/v1", jobs=[], pending_training_examples=0))
    name, checkpoint = _write_bundle(path, bundle)
    entries, programs = db.execute("SELECT count(DISTINCT entry),count(*) FROM discovery_members").fetchone()
    full, = db.execute("""SELECT count(DISTINCT e.entry) FROM clean_events e JOIN clean_results r ON r.id=e.result
                          WHERE e.representative AND r.band IN ('100-999','1000-10001')""").fetchone()
    # The independent fixture encoder joins whole 16,384-row seal blocks in memory.
    rows = _native.training_seal(db) if streaming else format6_rows(db)
    counts = dict(save_generation=head, model_version=model["version"], training_metrics=dict(optimizer_steps=1),
                  qualification_policy=format6.POLICY, verified_structures=programs, sequences_solved=entries,
                  solved_full=full, solved_short=entries-full, visible_terms_matched=0,
                  compact_weights_sha256=learning.compact_weights_digest(model), run_id="storage-sample",
                  source_revision="diagnostic", catalog_revision=revision, rewrite_metrics={}, cross_target_mode="disabled",
                  training_seal=digest(f"{format6.TRAINING_VERSION}/{checkpoint}/{rows}"))
    summary = dict(counts, elapsed_seconds=1., new_full_solves_per_hour=full*3600.)
    db.execute("UPDATE generations SET bundle=?,digest=?,counts=?,summary=? WHERE id=?",
               (name, checkpoint, encode(counts), encode(summary), head))


def _exclusions(db, period, generation, controls):
    """Replay each prior cut against the same publication, excluding all earlier cuts in order."""
    excluded, templates, fingerprints = set(), set(), []
    for seed, count in enumerate(_PRIOR_SIZES[:controls], 10073):
        previous = dict(selections(db, count, seed, exclude=excluded))
        fingerprints.append({name: digest(encode(ids)) for name, ids in previous.items()})
        # The larger selection contains every spread event. Its template draws
        # start at the same seed, so this stream contains the shorter one too.
        ids = previous.get("reuse", previous["spread"])
        for batch in _batches(db, ids):
            excluded.update(r for r, in db.execute(
                f"SELECT result FROM clean_events WHERE rowid IN ({','.join('?'*len(batch))})", batch))
        if period is not None:
            templates.update(key for key, _ in _template_draws(db, period, len(ids), generation, seed))
    return excluded, templates, fingerprints


def capture(state, catalog, root, *, size=256, seed=10073, held_out=False, rehearsal=False, progress=None):
    """Hold the lock only for capture, then run both writers on the private, sealed inputs."""
    if held_out and rehearsal:
        raise ValueError("held-out and rehearsal samples are mutually exclusive")
    root = root.absolute()
    if root.resolve() != root or any(root.is_relative_to(p) or p.is_relative_to(root) for p in (state, catalog)):
        raise ValueError("expected direct, disjoint sample paths")
    samples = {}
    population = {} if rehearsal else None
    with pinned(state, catalog, population=population) as (db, history, inventory, receipt):
        low, = db.execute("SELECT min(rowid) FROM clean_events").fetchone()
        high, = db.execute("SELECT max(rowid) FROM clean_events").fetchone()
        first = db.execute("SELECT period FROM proposal_templates ORDER BY period,digest LIMIT 1").fetchone()
        period = first[0] if first else None
        controls = 2 if rehearsal else 1 if held_out else 0
        excluded, templates_seen, prior = _exclusions(db, period, receipt["generation"], controls)
        seed += controls
        for name, ids in selections(db, size, seed, exclude=excluded):
            thirds = [0, 0, 0]
            for key in ids:
                thirds[3*(key-low)//(high-low+1)] += 1
            if progress:
                progress.check("capture databases")
            folder = root/str(len(ids))
            folder.mkdir(parents=True)
            path = folder/"source"
            (path/"history").mkdir(parents=True)
            (path/"writer.lock").touch()
            with (closing(sqlite3.connect(path/"archive.sqlite")) as out, out,
                  closing(sqlite3.connect(path/"history/lineage.sqlite")) as lineage, lineage):
                out.executescript(_SAMPLE_SCHEMA)
                lineage.execute("CREATE TABLE rewrites(id TEXT PRIMARY KEY,data BLOB)")
                entries = _copy_archive(db, history, out, lineage, ids, receipt, progress)
                target, originals = _catalog(catalog, inventory, folder/"catalog", entries, progress)
                templates = _templates(db, out, len(ids), receipt["generation"], seed, period, templates_seen, progress)
                if progress:
                    learner = (state/f"generation-{receipt['generation']:08d}.pt").stat().st_size
                    progress.check("capture learner", learner+(4<<20))
                _seal(out, path, receipt, templates, streaming=rehearsal)
                samples[name] = dict(events=len(ids), requested=size, seed=seed, main_entry_blobs=originals,
                                     held_out=held_out, rowid_thirds=thirds, calibration_rows=prior[0] if prior else {},
                                     excluded_results=len(excluded), excluded_templates=len(templates_seen),
                                     largest_result_group=out.execute("""SELECT max(n) FROM
                                         (SELECT count(*) n FROM clean_events GROUP BY result)""").fetchone()[0],
                                     sampled_rows=digest(encode(ids)), publication=digest(encode(receipt)),
                                     head=receipt["generation"], target_matches_source=target == receipt["catalog_revision"],
                                     generations=out.execute("SELECT count(DISTINCT generation) FROM clean_events").fetchone()[0],
                                     entries=out.execute("SELECT count(DISTINCT entry) FROM clean_events").fetchone()[0],
                                     payloads=_payloads(out, lineage))
                if rehearsal:
                    sample = samples[name]
                    sample.update(rehearsal=True, held_out_rows=prior[1])
                    if name == "spread":
                        sample["population"] = population
                    for field, sql, previous in (("results", "SELECT id FROM clean_results", excluded),
                                                 ("templates", "SELECT digest FROM proposal_templates", templates_seen)):
                        actual = {k for k, in out.execute(sql)}
                        if actual & previous:
                            raise ValueError(f"sampled {field} overlap an earlier cut")
                        sample[field] = len(actual)
                        sample[f"sampled_{field}"] = digest(encode(sorted(actual)))
                        sample[f"excluded_{field}_digest"] = digest(encode(sorted(previous)))
    return samples


def _payloads(db, lineage):
    """Logical sizes for interpretation only. Keep even very large values in SQLite."""
    def lengths(owner, query):
        n, size, largest = owner.execute(f"SELECT count(*),sum(n),max(n) FROM ({query})").fetchone()
        return dict(count=n, bytes=size or 0, largest=largest or 0)

    sizes = dict(extra=lengths(db, "SELECT length(CAST(extra AS BLOB)) n FROM clean_events"),
                 rewrites=lengths(lineage, "SELECT length(data) n FROM rewrites"))
    for field in ("structure", "wasm", "assignment", "verdict", "prompt"):
        table = "clean_results" if field in ("verdict", "prompt") else "clean_programs"
        sizes[field] = lengths(db, f"""SELECT length(CAST(value AS BLOB)) n FROM clean_objects
                                      WHERE id IN (SELECT {field} FROM {table})""")
    return sizes
