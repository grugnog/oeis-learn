"""Requalify a pinned archive generation and publish a separate recovery point."""

import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path

from . import _native, qualification
from .attribution import Attribution, historical, reference, validate
from .rewrite import COMPARISON_POLICY, review
from .state import (
    ArchivedEvidence,
    fsync_directory,
    latest,
    load_checkpoint,
    open_reader,
    source_snapshot,
    rebuild_inventory_digest,
    replay_identity,
    publication,
)
from .tested import TestedStore, encode


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


class RebuildReader:
    """Keep blocking source reads and frozen executions outside the journal writer."""

    def __init__(self, catalog, worker):
        from .workers import AUDIT_WALL_SECONDS

        self.catalog = catalog
        self.revision = catalog.revision
        self.worker = worker
        self.wall_seconds = AUDIT_WALL_SECONDS

    def reuse_identity(self, entry, revision):
        from .workers import RecoveryInterrupted
        try:
            return self.read("reuse_identity", entry, revision)
        except RecoveryInterrupted:
            return None

    def read(self, method, entry, *arguments, **options):
        return self.worker.call(
            "rebuild_read",
            entry,
            wall_seconds=self.wall_seconds,
            method=method,
            arguments=(entry, *arguments),
            options=options,
        )

    def qualify(self, entry, revision, executable, guest, report=None, *, policy, prompt):
        from .workers import RecoveryInterrupted

        try:
            return self.read("qualify", entry, revision, executable, guest, policy=policy, prompt=prompt)
        except RecoveryInterrupted as exc:
            indices, source, receipt = exc.progress
            return qualification.encode(qualification.interrupted(entry, revision, prompt, policy, indices,
                                                                  source, receipt, exc))

    def comparison_inputs(self, *args):
        return self.read("comparison_inputs", *args)

    def validate_evidence(self, *args):
        return self.read("validate_evidence", *args)

    def replay(self, *args):
        return self.read("replay", *args)

    def compare_pair(self, entry, *args):
        return self.worker.call("rebuild_compare", entry, wall_seconds=self.wall_seconds, arguments=args)


def pin(db, source, directory, generation, rules, reader):
    db.execute("BEGIN")
    head = latest(db)
    if head is None:
        raise ValueError("no completed source generation")
    generation = head[0] if generation is None else generation
    receipt, status, filename = publication(db, generation)
    if receipt["catalog_revision"] != reader.revision:
        raise ValueError("catalog revision mismatch")
    if filename != f"generation-{generation:08d}.pt":
        raise ValueError("invalid source bundle path")
    evidence = ArchivedEvidence(db, reader)
    membership = evidence.validate_members(generation) if evidence.archive_version >= 3 else None
    checkpoint = source / filename
    if directory is not None:
        # Pin bytes before the live archive retires an older bundle.
        with checkpoint.open("rb") as original, (directory / "checkpoint.pt").open("wb") as out:
            shutil.copyfileobj(original, out)
            out.flush()
            os.fsync(out.fileno())
        checkpoint = directory / "checkpoint.pt"
    bundle = load_checkpoint(checkpoint, receipt["checkpoint_digest"])
    if (bundle["generation"], bundle["revision"]) != (generation, reader.revision):
        raise ValueError("incompatible pinned source checkpoint")
    if membership is not None and bundle.get("membership_digest", membership) != membership:
        raise ValueError("incompatible pinned discovery membership")
    audit_membership = None
    if evidence.has_qualifications:
        audit_membership = qualification.check_manifests(db, generation)
        if bundle.get("qualification_membership", audit_membership) != audit_membership:
            raise ValueError("incompatible pinned qualification membership")
    inventory = bundle.get("rebuild_inventory")
    if inventory != status.get("rebuild_inventory") or (inventory and
            inventory["digest"] != rebuild_inventory_digest(db, inventory["generation"])):
        raise ValueError("incompatible rebuilt input inventory")
    if directory is not None:
        with closing(sqlite3.connect(directory / "source.sqlite")) as copy:
            db.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")
    return dict(
        receipt,
        source=str(source),
        membership=membership,
        qualification_membership=audit_membership,
        rules=rules,
        qualification_policy=qualification.POLICY,
        comparison_policy=COMPARISON_POLICY,
    )


def inputs(evidence, generation, entry):
    db = evidence.db
    published = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='rebuild_inputs'").fetchone():
        _, status, _ = publication(db, generation)
        published = status.get("rebuild_inventory")
    if published:
        number = published["generation"]
        summary, = db.execute("SELECT report FROM rebuild_receipts WHERE generation=?", (number,)).fetchone()
        generations = {r["input"]: r["generation"] for r in json.loads(summary)["inputs"]}
        for identity, aid, raw in db.execute("""SELECT id,entry,data FROM rebuild_inputs
                WHERE generation=? AND (? IS NULL OR entry=?) ORDER BY id""", (number, entry, entry)):
            record = json.loads(raw)
            yield identity, aid, generations[identity], record.get("rule"), record, None

    seen = set()
    first_for_entry = None
    if entry is not None and evidence.archive_version >= 4:
        first_for_entry = db.execute("""SELECT structure FROM discoveries WHERE revision=? AND entry=?
                AND generation<=? ORDER BY generation,rowid LIMIT 1""",
                (evidence.reader.revision, entry, generation)).fetchone()
    for row, seal, first, tags in evidence.records(generation, entry):
        expected_first = (row.entry not in seen) if entry is None else first_for_entry == (row.structure,)
        seen.add(row.entry)
        identity = digest([row.revision, row.entry, row.structure, row.generation])
        mirror = None
        if evidence.has_qualifications and row.kind in qualification.BANDS:
            mirror = db.execute(
                """SELECT id,json_extract(payload,'$.rebuild_input') FROM qualification_audits WHERE generation=? AND entry=?
                               AND structure=? AND representative=1""",
                (row.generation, row.entry, row.structure),
            ).fetchone()
        if published and mirror and mirror[1]:
            continue
        yield (
            (mirror[0] if mirror else identity),
            row.entry,
            row.generation,
            row.rule,
            (row, seal, tags, first, expected_first),
            None,
        )
    if evidence.has_qualifications:
        for audit in qualification.rows(db, generation, entry):
            if published and json.loads(audit.payload).get("rebuild_input"):
                continue
            if (
                audit.representative
                and db.execute(
                    """SELECT 1 FROM discoveries WHERE revision=? AND entry=? AND structure=?
                      AND generation=?""",
                    (evidence.reader.revision, audit.entry, audit.structure, audit.generation),
                ).fetchone()
            ):
                continue
            yield audit.id, audit.entry, audit.generation, audit.rule, None, audit
    if evidence.archive_version >= 3:
        for number, aid, structure in db.execute(
            """SELECT m.generation,m.entry,m.structure FROM discovery_members m
                  WHERE m.generation<=? AND (? IS NULL OR m.entry=?) AND NOT EXISTS (
                  SELECT 1 FROM discoveries d WHERE d.revision=? AND d.entry=m.entry AND d.structure=m.structure
                  AND d.generation=m.generation)""",
            (generation, entry, entry, evidence.reader.revision),
        ):
            # A surviving audit already identifies a damaged mirror.
            if (
                evidence.has_qualifications
                and db.execute(
                    """SELECT 1 FROM qualification_audits WHERE
                    entry=? AND structure=? AND generation=? AND representative=1""",
                    (aid, structure, number),
                ).fetchone()
            ):
                continue
            yield digest([evidence.reader.revision, aid, structure, number]), aid, number, None, None, None


def recover(evidence, aid, rule, discovery, audit):
    if isinstance(discovery, dict):
        # The sealed ledger has one row per original, including unreadable rows
        # without an audit mirror. Recheck the archived original for this run.
        saved = discovery.get("evidence")
        original = (saved["rewrite"]["original"] if saved else discovery.get("original"))
        if not original:
            raise ValueError(discovery["detail"])
        stored_id = discovery.get("active_audit") or discovery.get("published_audit")
        if stored_id:
            stored = evidence.db.execute("SELECT * FROM qualification_audits WHERE id=?", (stored_id,)).fetchone()
            if not stored:
                raise ValueError("missing published qualification audit")
            stored = qualification.AuditRow(*stored)
            payload = qualification.read_record(stored, evidence.reader.revision)
            if (stored.entry != aid or stored.rule != rule or payload.get("rebuild_input") != saved["rebuild_input"]
                    or payload["qualification"] != saved["qualification"]):
                raise ValueError("published disposition differs from its qualification audit")
            if stored.representative:
                mirror = next(evidence.records(stored.generation, aid, structure=stored.structure), None)
                if mirror is None or mirror[0].generation != stored.generation:
                    raise ValueError("missing published discovery mirror")
                row, seal, first, tags = mirror
                expected, = evidence.db.execute("""SELECT structure FROM discoveries WHERE revision=? AND entry=?
                        ORDER BY generation,rowid LIMIT 1""", (row.revision, aid)).fetchone()
                if tags is None or bool(first) != (row.structure == expected):
                    raise ValueError("incompatible published solution tags")
                validate(json.loads(tags))
                evidence.check(row, seal, execute=False)
        rules, guest = evidence.assets(rule)
        package = original["executable"]
        if package["rules"] != rules:
            raise ValueError("published original limits disagree")
        if saved:
            prompt = dict(entry=aid, revision=evidence.reader.revision, terms=saved["prompt"])
            origin = saved["origin"]
        else:
            prompt, origin = original["prompt"], original["origin"]
        validate(origin)
        return prompt, original["structure"], original["assignment"], package, guest, origin
    if not discovery and not audit:
        raise ValueError("missing source discovery")
    rules, guest = evidence.assets(rule)
    recorded_binding = None
    if discovery is not None:
        row, seal, tags, first, expected_first = discovery
        if evidence.archive_version >= 4:
            if tags is None:
                raise ValueError("missing saved solution tags")
            if bool(first) != expected_first:
                raise ValueError("inconsistent first solution marker")
            validate(json.loads(tags))
        prompt, _, verdict = evidence.check(row, seal, execute=False)
        if evidence.needs_replay and verdict["outcome"] != "pass":
            raise ValueError("historical replay failed")
        structure, wasm, literals = row.structure, row.wasm, json.loads(row.literals)
        if (
            evidence.archive_version >= 3
            and not evidence.db.execute(
                "SELECT 1 FROM discovery_members WHERE generation=? AND entry=? AND structure=?",
                (row.generation, aid, row.structure),
            ).fetchone()
        ):
            raise ValueError("unexpected archived discovery membership")
        origin = json.loads(tags) if tags else historical()
        if row.kind in qualification.BANDS:
            record = evidence.db.execute(
                """SELECT * FROM qualification_audits WHERE generation=?
                       AND entry=? AND structure=? AND representative=1""",
                (row.generation, aid, structure),
            ).fetchone()
            if record is None:
                raise ValueError("missing qualification representative")
            audit = qualification.AuditRow(*record)
    if audit is not None:
        if audit.representative and discovery is None and not evidence.db.execute(
            """SELECT 1 FROM discoveries WHERE revision=? AND entry=? AND structure=?
               AND generation<? AND kind IN ('short','full')""",
            (evidence.reader.revision, aid, audit.structure, audit.generation),
        ).fetchone():
            raise ValueError("missing archived discovery mirror")
        payload = qualification.read_record(audit, evidence.reader.revision)
        prompt = payload["prompt"]
        recorded_binding = payload["assignment"]
        structure, wasm, literals = audit.structure, audit.wasm, payload["literals"]
        origin = payload.get("origin") or historical()
        lineage = payload.get("rewrite", {}).get("original")
        if lineage:
            structure = lineage["structure"]
            recorded_binding = lineage["assignment"]
            frozen = lineage["executable"]
            if frozen["rules"] != rules:
                raise ValueError("archived original limits disagree")
            wasm, literals = bytes(frozen["wasm"]), frozen["literals"]
    if discovery is None and audit is None:
        raise ValueError("missing source discovery")
    validate(origin)
    if recorded_binding is None:
        binding = _native.recover_assignment(structure, wasm, literals)
    else:
        binding = recorded_binding
        frozen = json.loads(_native.frozen_package(structure, binding))
        if bytes(frozen["wasm"]) != wasm or frozen["literals"] != literals:
            raise ValueError("incompatible archived fitted binding")
    package = dict(wasm=list(wasm), literals=literals, rules=rules)
    return (
        dict(entry=aid, revision=evidence.reader.revision, terms=prompt),
        structure,
        binding,
        package,
        guest,
        origin,
    )


def evaluate(journal, evidence, receipt, entry, cache, after_batch=None, batch_size=32):
    total = 0
    for identity, aid, generation, rule, discovery, audit in inputs(evidence, receipt["generation"], entry):
        decision_row = journal.execute("SELECT decision FROM inputs WHERE id=?", (identity,)).fetchone()
        if decision_row and decision_row[0] != "unresolved" and not journal.execute(
            "SELECT 1 FROM comparison_retries WHERE id=?", (identity,)
        ).fetchone():
            continue
        old = (
            journal.execute("SELECT data FROM inputs WHERE id=?", (identity,)).fetchone()
            if decision_row
            else None
        )
        frozen = None
        try:
            prompt, structure, binding, package, guest, origin = recover(
                evidence, aid, rule, discovery, audit
            )
            frozen = dict(
                prompt=prompt, structure=structure, assignment=binding, executable=package, origin=origin
            )
            d = review(
                evidence.reader,
                prompt,
                structure,
                binding,
                package,
                guest,
                rules=receipt["rules"],
                cache=cache,
                compare_pair=lambda *args: evidence.reader.compare_pair(aid, *args),
            )
            d.update(
                origin=dict(origin, reference=reference(aid, d["structure"], d["assignment"])),
                rebuild_input=identity,
            )
            if d["rewrite"]["disposition"] == "inconclusive":
                journal.execute("INSERT OR IGNORE INTO comparison_retries VALUES(?)", (identity,))
            else:
                journal.execute("DELETE FROM comparison_retries WHERE id=?", (identity,))
            q = d["qualification"]
            transient = q["stop_reason"] in (
                "source_conflict",
                "source_unavailable",
                "worker_failure",
                "worker_interrupted",
            )
            decision = "unresolved" if transient else "reviewed"
            data = dict(evidence=d, rule=rule)
            if q["stop_reason"] == "worker_interrupted" and evidence.has_qualifications:
                record = evidence.db.execute("SELECT * FROM qualification_audits WHERE id=?", (identity,)).fetchone()
                if record:
                    archived = qualification.AuditRow(*record)
                    old_payload = qualification.read_record(archived, d["revision"])
                    data.update(recorded=old_payload["qualification"], **replay_identity(archived, old_payload))
        except (ValueError, TypeError, KeyError, IndexError, OverflowError, OSError) as exc:
            decision, data = "unresolved", dict(detail=str(exc), rule=rule, original=frozen)
        encoded = qualification.encode(data)
        if isinstance(discovery, dict) and not old:
            prior = dict(discovery)
            history = list(prior.pop("prior_attempts", []))
            prior.pop("active_audit", None)
            prior.pop("published_audit", None)
            if prior != data:
                history.append(prior)
            journal.executemany("INSERT INTO retries VALUES(?,?)",
                                [(identity, qualification.encode(attempt)) for attempt in history])
        if old and old[0] != encoded:
            journal.execute("INSERT INTO retries VALUES(?,?)", (identity, old[0]))
        journal.execute(
            "INSERT OR REPLACE INTO inputs VALUES(?,?,?,?,?,NULL)",
            (identity, aid, generation, decision, encoded),
        )
        total += 1
        if total % batch_size == 0:
            journal.commit()
            if after_batch:
                after_batch(total)
    journal.commit()


def group(journal):
    # Rank after every original binding has its own verdict. The SQLite sort
    # can spill to disk without retaining the checked index lists in Python.
    ranked = journal.execute("""SELECT id,entry,json_extract(data,'$.evidence.structure'),
                json_extract(data,'$.evidence.qualification.eligible'),
                json_extract(data,'$.evidence.rewrite.disposition'),decision FROM inputs
                ORDER BY entry,3,4 DESC,json_extract(data,'$.evidence.qualification.matched') DESC,
                json_array_length(data,'$.evidence.target'),id""")
    last = winner = None
    for identity, aid, structure, eligible, rewrite, decision in ranked:
        key = aid, structure
        if key != last:
            last, winner = key, None
        if decision == "unresolved":
            continue
        if eligible:
            if winner is None:
                winner = identity
            decision = "representative" if identity == winner else "alias"
        else:
            decision = "partial"
        if rewrite in ("rejected", "inconclusive") and decision != "alias":
            decision = "original_fallback"
        journal.execute(
            "UPDATE inputs SET decision=?,representative=? WHERE id=?", (decision, winner, identity)
        )
    journal.commit()


def inventory(db, receipt, *, details=False):
    journal_digest = hashlib.sha256()
    counts = Counter()
    bands, stops = Counter(), Counter()
    templates, packages = set(), set()
    representatives = 0
    selected_entries = {}
    rows = []
    for identity, aid, generation, decision, data, link in db.execute("SELECT * FROM inputs ORDER BY id"):
        journal_digest.update(encode([identity, decision, link, data]))
        record = json.loads(data)
        counts[decision] += 1
        row = dict(
            input=identity, entry=aid, generation=generation, disposition=decision, representative=link
        )
        if "evidence" in record:
            d = record["evidence"]
            q = d["qualification"]
            templates.add((aid, d["structure"]))
            packages.add((aid, record["rule"], digest(d["executable"])))
            stops[q["stop_reason"]] += 1
            bands[q["band"] or "below-20"] += 1
            representatives += identity == link
            if aid in ("A055642", "A004925"):
                totals = selected_entries.setdefault(aid, (set(), set(), Counter(), Counter(), 0))
                totals[0].add(d["structure"])
                totals[1].add((record["rule"], digest(d["executable"])))
                totals[2][q["band"] or "below-20"] += 1
                totals[3][q["stop_reason"]] += 1
                selected_entries[aid] = (*totals[:4], totals[4] + (identity == link))
            if details:
                row["rewrite_evidence"] = d["rewrite"]
                row["archived_rule"] = record["rule"]
            if details and "recorded" in record:
                row.update({k: record[k] for k in ("recorded", "audit_id", "audit_context")})
            if decision == "unresolved":
                row["detail"] = q.get("detail") or q["stop_reason"]
            row.update(
                rewrite=d["rewrite"]["disposition"], stop_reason=q["stop_reason"], matched=q["matched"]
            )
        else:
            row["detail"] = record["detail"]
        rows.append(row)
    for retry in db.execute("SELECT id,data FROM retries ORDER BY id,rowid"):
        journal_digest.update(encode(retry))
    return dict(
        journal_digest=journal_digest.hexdigest(),
        comparison_retries=db.execute("SELECT count(*) FROM comparison_retries").fetchone()[0],
        receipt=receipt,
        original_rows=len(rows),
        canonical_templates=len(templates),
        distinct_fitted_programs=len(packages),
        eligible_representatives=representatives,
        dispositions=dict(counts),
        bands=dict(bands),
        stop_reasons=dict(stops),
        inputs=rows,
        by_entry={aid: dict(canonical_templates=len(templates), distinct_fitted_programs=len(packages),
                            bands=dict(bands), stop_reasons=dict(stops), eligible_representatives=count)
                  for aid, (templates, packages, bands, stops, count) in selected_entries.items()},
    )


def materialize(directory, journal, evidence, receipt, report, catalog, target):
    from .run import Run
    from .state import rebuild_inventory_digest, saved_status

    if (target / "archive.sqlite").exists():
        with closing(open_reader(target)) as existing:
            head = latest(existing)
            if (
                not head
                or not existing.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='rebuild_receipts'"
                ).fetchone()
            ):
                raise ValueError("destination belongs to another archive")
            saved = existing.execute(
                "SELECT receipt FROM rebuild_receipts WHERE generation=?", (head[0],)
            ).fetchone()
            if not saved or json.loads(saved[0]) != receipt:
                raise ValueError("destination has advanced independently")
    run = Run(catalog, target, "cpu", solver_workers=1, check_workers=1)
    try:
        bundle = load_checkpoint(directory / "checkpoint.pt", receipt["checkpoint_digest"])
        if run.archive.generation == 0:
            if (bundle["generation"], bundle["revision"]) != (
                receipt["generation"],
                receipt["catalog_revision"],
            ):
                raise ValueError("incompatible source bundle")
            run.restore_rebuilt_checkpoint(bundle, receipt)
        db = run.archive.db
        db.execute("""CREATE TABLE IF NOT EXISTS rebuild_inputs(generation INTEGER,id TEXT,entry TEXT,
                   decision TEXT,representative TEXT,data TEXT,PRIMARY KEY(generation,id))""")
        db.execute(
            "CREATE TABLE IF NOT EXISTS rebuild_receipts(generation INTEGER PRIMARY KEY, receipt TEXT,report TEXT)"
        )
        previous = run.archive.generation
        if previous:
            prior = db.execute(
                "SELECT receipt,report FROM rebuild_receipts WHERE generation=?", (previous,)
            ).fetchone()
            if not prior or json.loads(prior[0]) != receipt:
                raise ValueError("destination has advanced independently")
            if json.loads(prior[1]) == report:
                return
        n = previous + 1
        # A retried comparison may retire an otherwise eligible original.
        # Each rebuild publication derives its active set from this inventory.
        archive = run.archive
        run.tags = Attribution({}, 0)
        run.trial_structures.clear()
        run.trial_loops.clear()
        run.trial_entries.clear()
        archive.examples.clear()
        archive.entry_ids.clear()
        archive.training_rows.clear()
        archive.representatives.clear()
        archive.qualified_bands.clear()
        archive.full = archive.short = archive.reserved = archive.verified_structures = 0
        for identity, aid, _, decision, data, link in journal.execute("""SELECT * FROM inputs
                 ORDER BY entry,(id=representative) DESC,id"""):
            db.execute(
                "INSERT OR REPLACE INTO rebuild_inputs VALUES(?,?,?,?,?,?)",
                (n, identity, aid, decision, link, data),
            )
            record = json.loads(data)
            history = [
                json.loads(r[0])
                for r in journal.execute("SELECT data FROM retries WHERE id=? ORDER BY rowid", (identity,))
            ]
            if history:
                record["prior_attempts"] = history
                db.execute(
                    "UPDATE rebuild_inputs SET data=? WHERE generation=? AND id=?",
                    (qualification.encode(record), n, identity),
                )
            if "evidence" not in record:
                continue
            d = record["evidence"]
            _, d["guest"] = evidence.assets(record["rule"])
            if identity == link:
                run.verified(d)
                record["active_audit"] = archive.representatives[aid, d["structure"]][-1]
            else:
                record["published_audit"] = archive.record_audit(d)
            del d["guest"]
            db.execute("UPDATE rebuild_inputs SET data=? WHERE generation=? AND id=?",
                       (qualification.encode(record), n, identity))
        # Rebuild the bounded parent pools on each publication in visible order.
        run.restore_visible(bundle, evidence.reader.worker)
        run.tags.milestones = bundle["pending_search"].get("milestones", {}).copy()
        previous_aid = None
        pinned_terms = None
        for aid, data in journal.execute("""SELECT entry,data FROM inputs
                WHERE json_type(data,'$.evidence')='object'
                ORDER BY entry,json_extract(data,'$.evidence.rewrite.original.structure'),
                json_extract(data,'$.evidence.rewrite.original.assignment'),
                json_extract(data,'$.evidence.prompt'),json_extract(data,'$.evidence.origin.operation'),
                json_extract(data,'$.evidence.origin.route'),json_extract(data,'$.evidence.origin.parents')"""):
            d = json.loads(data)["evidence"]
            if aid != previous_aid:
                previous_aid = aid
                try:
                    pinned_terms = json.loads(evidence.reader.read("prompt", aid))["terms"]
                except ValueError:
                    pinned_terms = None
            if pinned_terms != d["prompt"]:
                continue
            original = d["rewrite"]["original"]
            ground = _native.validate_assignment(original["structure"], original["assignment"])
            ((_, score),) = json.loads(_native.visible_batch([(ground, d["prompt"])]))
            score.pop("failures", None)
            run.record_visible(aid, original, score, d["origin"], max(1, run.ordinal))
            run.counts.update([(aid, score["exact"])])
        db.execute(
            "INSERT OR REPLACE INTO rebuild_receipts VALUES(?,?,?)",
            (n, qualification.encode(receipt), qualification.encode(report)),
        )
        db.commit()
        run.rebuild_inventory = dict(
            generation=n, active_audits=True,
            digest=rebuild_inventory_digest(db, n),
            **{k: v for k, v in report.items() if k not in ("inputs", "receipt")},
        )
        run.learn_due = False
        run.pending_training_draws.clear()
        run.save()
    finally:
        run.close()
    # Verify the published checkpoint and all sealed memberships through ordinary recovery.
    reopened = Run(catalog, target, "cpu", solver_workers=1, check_workers=1)
    reopened.close()
    if saved_status(target)["verified_structures"] != report["eligible_representatives"]:
        raise ValueError("published rebuild representative count mismatch")


def rebuild(
    catalog,
    source,
    *,
    destination=None,
    generation=None,
    entry=None,
    rules=None,
    after_batch=None,
    batch_size=32,
):
    source = Path(source).resolve()
    reader = _native.CatalogReader(str(catalog))
    rules = json.loads(_native.normalize("(program (return $index))", rules))["rules"]
    with ExitStack() as stack:
        if destination is None:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        else:
            destination = Path(destination).resolve()
            if (
                entry
                or destination == source
                or destination in source.parents
                or source in destination.parents
            ):
                raise ValueError("rebuild requires a separate destination and all entries")
            directory = destination.parent / ("." + destination.name + ".requalify")
            if destination.exists() and not (directory / "journal.sqlite").is_file():
                if not destination.is_dir() or any(destination.iterdir()):
                    raise ValueError("destination already contains unrelated data")
            if directory.resolve() == source or source in directory.resolve().parents:
                raise ValueError("rebuild journal overlaps source")
            directory.mkdir(parents=True, exist_ok=True)
            lock = stack.enter_context((directory / "lock").open("a+b"))
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("another rebuild owns this destination") from exc
        journal = stack.enter_context(closing(sqlite3.connect(directory / "journal.sqlite")))
        journal.executescript("""CREATE TABLE IF NOT EXISTS receipt(value TEXT);
            CREATE TABLE IF NOT EXISTS inputs(id TEXT PRIMARY KEY, entry TEXT, generation INTEGER,
                decision TEXT,data TEXT,representative TEXT);
            CREATE TABLE IF NOT EXISTS retries(id TEXT,data TEXT);
            CREATE INDEX IF NOT EXISTS retries_by_input ON retries(id);""")
        journal.execute("CREATE TABLE IF NOT EXISTS comparison_retries(id TEXT PRIMARY KEY)")
        journal.execute("CREATE TABLE IF NOT EXISTS publication_state(status TEXT, generation INTEGER)")
        if not journal.execute("SELECT 1 FROM publication_state").fetchone():
            journal.execute("INSERT INTO publication_state VALUES('staging',NULL)")
        journal.execute("CREATE TABLE IF NOT EXISTS destination(path TEXT PRIMARY KEY)")
        target_path = str(destination) if destination is not None else ""
        recorded_target = journal.execute("SELECT path FROM destination").fetchone()
        if recorded_target and recorded_target != (target_path,):
            raise ValueError("incompatible rebuild destination")
        if not recorded_target:
            journal.execute("INSERT INTO destination VALUES(?)", (target_path,))
            journal.commit()
        snapshot = None
        saved = journal.execute("SELECT value FROM receipt").fetchone()
        if saved:
            receipt = json.loads(saved[0])
            if (
                str(source) != receipt["source"]
                or rules != receipt["rules"]
                or reader.revision != receipt["catalog_revision"]
                or generation not in (None, receipt["generation"])
                or receipt["qualification_policy"] != qualification.POLICY
                or receipt["comparison_policy"] != COMPARISON_POLICY
            ):
                raise ValueError("incompatible rebuild receipt")
            if (
                receipt["rewrite_version"]
                != json.loads(_native.normalize("(program (return $index))", rules))["version"]
            ):
                raise ValueError("incompatible rewrite version")
        else:
            if destination is None:
                snapshot = stack.enter_context(source_snapshot(source))
                receipt = pin(snapshot, source, None, generation, rules, reader)
            else:
                with source_snapshot(source) as db:
                    receipt = pin(db, source, directory, generation, rules, reader)
            receipt["rewrite_version"] = json.loads(_native.normalize("(program (return $index))", rules))[
                "version"
            ]
            journal.execute("INSERT INTO receipt VALUES(?)", (qualification.encode(receipt),))
            journal.commit()
        if snapshot is None:
            snapshot = stack.enter_context(
                closing(sqlite3.connect((directory / "source.sqlite").as_uri() + "?mode=ro", uri=True))
            )
        from .workers import RecoveryWorker

        checker = stack.enter_context(RecoveryWorker(str(catalog), lambda: False))
        evidence = ArchivedEvidence(snapshot, RebuildReader(reader, checker))
        cache = stack.enter_context(closing(TestedStore(directory / "tested.sqlite")))
        evaluate(journal, evidence, receipt, entry, cache, after_batch, batch_size)
        group(journal)
        report = inventory(journal, receipt, details=destination is None)
        if destination is not None:
            if (destination / "archive.sqlite").exists():
                materialize(directory, journal, evidence, receipt, report, catalog, destination)
            else:
                with tempfile.TemporaryDirectory(dir=directory) as scratch:
                    stage = Path(scratch) / "archive"
                    materialize(directory, journal, evidence, receipt, report, catalog, stage)
                    stage.rename(destination)
                    fsync_directory(destination.parent)
            with closing(open_reader(destination)) as db:
                published_generation = latest(db)[0]
            journal.execute(
                "UPDATE publication_state SET status='published', generation=?", (published_generation,)
            )
            journal.commit()
            report["published"] = True
        else:
            report["published"] = False
        return report
