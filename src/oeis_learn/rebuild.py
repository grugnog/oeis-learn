"""Requalify a pinned archive generation and publish a separate recovery point."""

import fcntl
import json
import os
import shutil
import sqlite3
import tempfile
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack, closing
from multiprocessing import get_context
from multiprocessing.util import Finalize
from pathlib import Path

from .archive_reader import capture
from .assessment import build_identity
from . import _native, compact, qualification
from .attribution import Attribution, DiscoveryEvents, historical, reference, validate
from .rewrite import COMPARISON_POLICY, review, withdrawal_rules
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
from .tested import TestedStore
from .rebuild_inventory import INPUT_STORAGE, WATCHED_ENTRIES, digest, inventory, publish_inputs, publish_receipt


class RebuildReader:
    """Keep blocking source reads and frozen executions outside the journal writer."""

    def __init__(self, catalog, worker):
        from .workers import AUDIT_WALL_SECONDS

        self.catalog = catalog
        self.revision = catalog.revision
        self.worker = worker
        self.wall_seconds = AUDIT_WALL_SECONDS
        self.timings = Counter()

    def reuse_identity(self, entry, revision):
        from .workers import RecoveryInterrupted
        try:
            return self.read("reuse_identity", entry, revision)
        except RecoveryInterrupted:
            return None

    def read(self, method, entry, *arguments, **options):
        return self.transfer(
            "rebuild_read",
            entry,
            wall_seconds=self.wall_seconds,
            method=method,
            arguments=(entry, *arguments),
            options=options,
        )

    def transfer(self, *args, **kwargs):
        start = time.monotonic()
        try:
            return self.worker.call(*args, **kwargs)
        finally:
            self.timings["native_round_trip"] += time.monotonic() - start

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

    def qualification_window(self, *args):
        return self.read("qualification_window", *args)

    def probe_extension(self, *args):
        return self.read("probe_extension", *args)

    def validate_evidence(self, *args):
        return self.read("validate_evidence", *args)

    def replay(self, *args):
        return self.read("replay", *args)

    def compare_pair(self, entry, *args):
        return self.transfer("rebuild_compare", entry, wall_seconds=self.wall_seconds, arguments=args)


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
    if evidence.archive_version == compact.VERSION:
        # Include conversion prefixes and discovery mirrors even when their
        # original is supplied by a different, retained publication.
        compact.require_links(db, generation)
    membership = evidence.validate_members(generation, verify_qualifications=False) if evidence.archive_version >= 3 else None
    checkpoint = directory / "checkpoint.pt" if directory else source / filename
    bundle = load_checkpoint(checkpoint, receipt["checkpoint_digest"])
    if (bundle["generation"], bundle["revision"]) != (generation, reader.revision):
        raise ValueError("incompatible pinned source checkpoint")
    if membership is not None and bundle.get("membership_digest", membership) != membership:
        raise ValueError("incompatible pinned discovery membership")
    audit_membership = None
    if evidence.has_qualifications:
        audit_membership = qualification.check_manifests(db, generation)
        qualification.admission_order(db, generation, bundle)
        if bundle.get("qualification_membership", audit_membership) != audit_membership:
            raise ValueError("incompatible pinned qualification membership")
    if bundle.get("clean_source") != status.get("clean_source"):
        raise ValueError("incompatible converted baseline publication")
    inventory = bundle.get("rebuild_inventory")
    if inventory != status.get("rebuild_inventory") or (inventory and
            inventory["digest"] != rebuild_inventory_digest(db, inventory["generation"])):
        raise ValueError("incompatible rebuilt input inventory")
    from .clean_state import file_digest
    return dict(
        receipt,
        snapshot_sha256=file_digest(directory / "source.sqlite") if directory else None,
        source=str(source),
        journal_version=3,
        withdrawal=bundle.get("withdrawal"),
        evaluator=build_identity(),
        membership=membership,
        qualification_membership=audit_membership,
        rules=rules,
        qualification_policy=qualification.POLICY,
        comparison_policy=COMPARISON_POLICY,
    )


def inputs(evidence, generation, entry, after_generation=0):
    db = evidence.db
    published = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='rebuild_inputs'").fetchone():
        _, status, _ = publication(db, generation)
        published = status.get("rebuild_inventory")
    if published and not after_generation:
        number = published["generation"]
        if published.get("input_storage") == INPUT_STORAGE:
            for identity, aid, raw in db.execute("""SELECT id,entry,data FROM rebuild_inputs
                    WHERE generation=? AND (? IS NULL OR entry=?)
                    ORDER BY json_extract(data,'$.source_generation'),json_extract(data,'$.source_ordinal'),id""", (number, entry, entry)):
                record = json.loads(raw)
                original_generation = record.pop("source_generation")
                yield identity, aid, original_generation, record.get("rule"), record, None
        else:
            # Older published inventories recorded the original generation in a
            # single JSON report. Join its rows to the indexed ledger once.
            for identity, aid, raw, original_generation in db.execute("""
                SELECT i.id,i.entry,i.data,json_extract(j.value,'$.generation')
                FROM rebuild_receipts r, json_each(r.report,'$.inputs') j
                CROSS JOIN rebuild_inputs i
                WHERE r.generation=? AND i.generation=r.generation AND i.id=json_extract(j.value,'$.input')
                  AND (? IS NULL OR i.entry=?)""", (number, entry, entry)):
                record = json.loads(raw)
                yield identity, aid, original_generation, record.get("rule"), record, None

    first_seen = {}
    first_for_entry = None
    if entry is not None and evidence.archive_version >= 4:
        first_for_entry = db.execute("""SELECT structure FROM discovery_members WHERE entry=? AND generation<=?
                ORDER BY generation,rowid LIMIT 1""", (entry,generation)).fetchone()
    options = {"after": after_generation} if after_generation else {}
    for row, seal, first, tags in evidence.records(generation, entry, **options):
        if after_generation and row.entry not in first_seen and db.execute(
                "SELECT 1 FROM discovery_members WHERE entry=? AND generation<=? LIMIT 1",
                (row.entry, after_generation)).fetchone():
            first_seen[row.entry] = None
        expected_first = (row.entry not in first_seen) if entry is None else first_for_entry == (row.structure,)
        if row.entry not in first_seen:
            first_seen[row.entry] = digest(row.structure) if entry is None else None
        if row.generation <= after_generation:
            continue
        identity = digest([row.revision, row.entry, row.structure, row.generation])
        mirror = None
        if evidence.has_qualifications and row.kind in qualification.BANDS:
            mirror = db.execute(
                """SELECT id,json_extract(payload,'$.rebuild_input') FROM qualification_audits WHERE generation=? AND entry=?
                               AND structure=? AND representative=1""",
                (row.generation, row.entry, row.structure),
            ).fetchone()
        if mirror:
            continue
        yield (
            identity,
            row.entry,
            row.generation,
            row.rule,
            (row, seal, tags, first, expected_first),
            None,
        )
    if evidence.has_qualifications:
        for audit in qualification.rows(db, generation, entry, after=after_generation):
            if audit.generation <= after_generation:
                continue
            payload = json.loads(audit.payload)
            if published and payload.get("rebuild_input"):
                continue
            identity, original_generation = audit.id, audit.generation
            if "source_generation" in payload:
                identity = payload["rebuild_input"]
                original_generation = payload["source_generation"]
            if audit.representative and db.execute(
                    """SELECT 1 FROM discoveries WHERE revision=? AND entry=? AND structure=?
                       AND generation=?""",
                    (evidence.reader.revision, audit.entry, audit.structure, audit.generation)).fetchone():
                # Respect the discovery stream's scope, but emit mirrors in
                # audit insertion order alongside non-representative events.
                if audit.entry not in first_seen:
                    continue
                mirror = next(evidence.records(audit.generation, audit.entry, structure=audit.structure), None)
                if mirror and mirror[0].generation == audit.generation:
                    row, seal, first, tags = mirror
                    expected = (first_seen[row.entry] == digest(row.structure) if entry is None
                                else first_for_entry == (row.structure,))
                    yield (identity, audit.entry, original_generation, audit.rule,
                           (row, seal, tags, first, expected), None)
                    continue
            yield identity, audit.entry, original_generation, audit.rule, None, audit
    if evidence.archive_version >= 3:
        for number, aid, structure in db.execute(
            """SELECT m.generation,m.entry,m.structure FROM discovery_members m
                  WHERE m.generation<=? AND m.generation>? AND (? IS NULL OR m.entry=?) AND NOT EXISTS (
                  SELECT 1 FROM discoveries d WHERE d.revision=? AND d.entry=m.entry AND d.structure=m.structure
                  AND d.generation=m.generation)""",
            (generation, after_generation, entry, entry, evidence.reader.revision),
        ):
            if number <= after_generation:
                continue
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


def recover(evidence, aid, rule, discovery, audit, previous=None):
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
                expected, = evidence.db.execute("""SELECT structure FROM discovery_members WHERE entry=?
                        ORDER BY generation,rowid LIMIT 1""", (aid,)).fetchone()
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
        rewrite = payload.get("rewrite", {})
        reference_key = rewrite.get("history_ref")
        if previous is not None and reference_key:
            previous["history_ref"] = reference_key
        if evidence.history is not None:
            from .rebuild_inventory import resolve_history
            rewrite = resolve_history(rewrite, evidence.history, readers=getattr(evidence, "history_readers", None))
        if previous is not None and "source_generation" not in payload:
            # Preserve the exact live event and its cold object before changing policy.
            previous["incoming_audit"] = dict(id=audit.id, generation=audit.generation,
                entry=aid, structure=audit.structure, rule=rule, wasm=list(wasm),
                payload=audit.payload, representative=audit.representative,
                history_ref=reference_key, rewrite=rewrite)
        if previous is not None and "source_generation" in payload:
            previous.update(rule=rule, prior_attempts=rewrite.pop("prior_attempts", []),
                            retired_audit=dict(id=audit.id, generation=audit.generation,
                                               history_ref=reference_key, representative=audit.representative))
            if "incoming_audit" in rewrite:
                previous["incoming_audit"] = rewrite.pop("incoming_audit")
            previous["dependency"] = payload.get("dependency")
            previous["prior_order"] = evidence.db.execute(
                "SELECT rowid FROM clean_events WHERE id=?", (audit.id,)).fetchone()[0]
            if payload.get("source_ordinal") is not None:
                previous["source_ordinal"] = payload["source_ordinal"]
            q = payload["qualification"]
            previous["evidence"] = dict(entry=aid, revision=evidence.reader.revision,
                structure=audit.structure, executable=dict(wasm=list(wasm), literals=literals, rules=rules),
                rewrite=rewrite, kind=q["band"], reserved_count=q["held_out"], checked_indices=q["checked_indices"],
                **{k: payload[k] for k in ("target", "assignment", "prompt", "qualification",
                                          "origin", "rebuild_input", "threshold_observations")})
        lineage = rewrite.get("original")
        if lineage:
            structure = lineage["structure"]
            recorded_binding = lineage["assignment"]
            frozen = lineage["executable"]
            if frozen["rules"] != rules:
                raise ValueError("archived original limits disagree")
            wasm, literals = bytes(frozen["wasm"]), frozen["literals"]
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


def evaluate_one(evidence, rules, cache, item):
    identity, aid, generation, rule, discovery, audit = item
    retry = None
    frozen = None
    previous = {}
    timings = evidence.reader.timings
    timings.clear()
    started = time.monotonic()
    before = cache.stats.copy() if cache else Counter()
    try:
        prompt, structure, binding, package, guest, origin = recover(
            evidence, aid, rule, discovery, audit, previous
        )
        frozen = dict(
            prompt=prompt, structure=structure, assignment=binding, executable=package, origin=origin
        )
        timings["history_and_binding"] = time.monotonic() - started
        if cache is None and not getattr(evidence, "share_execution", False):
            evidence.reader.worker.call("rebuild_clear", aid)
        d = review(
            evidence.reader,
            prompt,
            structure,
            binding,
            package,
            guest,
            rules=rules,
            cache=cache, reuse_normalization=cache is not None, timings=timings,
            compare_pair=lambda *args: evidence.reader.compare_pair(aid, *args),
        )
        if "qualification_start" in timings:
            timings["qualification"] = time.monotonic() - timings.pop("qualification_start")
        d.update(
            origin=dict(origin, reference=reference(aid, d["structure"], d["assignment"])),
            rebuild_input=identity,
        )
        retry = d["rewrite"]["retry"]
        q = d["qualification"]
        decision = "unresolved" if qualification.unresolved(q) else "reviewed"
        data = dict(evidence=d, rule=rule, dependency=d.pop("dependency"))
        if q["stop_reason"] == "worker_interrupted" and evidence.has_qualifications:
            record = evidence.db.execute("SELECT * FROM qualification_audits WHERE id=?", (identity,)).fetchone()
            if record:
                archived = qualification.AuditRow(*record)
                old_payload = qualification.read_record(archived, d["revision"])
                data.update(recorded=old_payload["qualification"], **replay_identity(archived, old_payload))
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, OSError) as exc:
        decision, data = "unresolved", dict(detail=str(exc), rule=rule, original=frozen)
    if decision == "unresolved":
        data["history_ref"] = previous.get("history_ref")
    previous.pop("history_ref", None)
    history = []
    if "incoming_audit" in previous:
        data["incoming_audit"] = previous["incoming_audit"]
    if previous and "prior_order" in previous:
        discovery = previous
    if isinstance(discovery, dict) and "source_ordinal" in discovery:
        data["source_ordinal"] = discovery["source_ordinal"]
    elif evidence.has_qualifications:
        table = "clean_events" if evidence.archive_version == compact.VERSION else "qualification_audits"
        ordinal = evidence.db.execute(f"SELECT rowid FROM {table} WHERE id=?", (identity,)).fetchone()
        if ordinal:
            data["source_ordinal"] = ordinal[0]
    if isinstance(discovery, dict):
        prior = dict(discovery)
        history = list(prior.pop("prior_attempts", []))
        prior_id = prior.pop("active_audit", None) or prior.pop("published_audit", None)
        # Metadata about the audit being replaced must not itself turn an
        # unchanged published result into a retired attempt.
        retired = prior.pop("retired_audit", None)
        if "prior_order" in prior:
            data["prior_order"] = prior["prior_order"]
        if "incoming_audit" in prior:
            data["incoming_audit"] = prior["incoming_audit"]
        if prior != data:
            if prior_id or retired:
                prior["retired_audit"] = retired or dict(id=prior_id)
            history.append(prior)
    return (identity, aid, generation, decision, qualification.encode(data), retry,
            [qualification.encode(attempt) for attempt in history],
            dict(timings), dict(cache.stats - before) if cache else {})


def evaluation_sources(stack, evidence, root, generation, rules, roots):
    """Visit sealed predecessors first, then only new admissions on each branch."""
    from .clean_state import conversion_snapshot
    from .rebuild_inventory import conversion_chain

    head = publication(evidence.db, generation)[0]
    sources = {head["checkpoint_digest"]: (evidence, root)}

    def previous(receipt):
        archive, path = sources[receipt["checkpoint_digest"]]
        db = archive.db
        _, status, _ = publication(db, receipt["generation"])
        if archive.archive_version == compact.VERSION:
            directories = compact.locate_history(db, path)
            archive.history = tuple(dict.fromkeys((*directories, *roots)))
        baseline = status.get("clean_source")
        if baseline:
            cold = conversion_snapshot(baseline, archive.history or roots)
            prior = stack.enter_context(closing(open_reader(cold, immutable=True)))
            actual = pin(prior, cold, None, baseline["generation"], rules, archive.reader)
            if any(actual[key] != value for key, value in baseline.items()):
                raise ValueError("converted baseline differs from its archived publication")
            sources[baseline["checkpoint_digest"]] = (ArchivedEvidence(prior, archive.reader), cold)
        return baseline

    for depth, receipt in enumerate(conversion_chain(head, previous)):
        archive, _ = sources[receipt["checkpoint_digest"]]
        archive.source_depth = depth
        if archive is not evidence:
            for key, in archive.db.execute("SELECT id FROM rules"):
                if not evidence.db.execute("SELECT 1 FROM rules WHERE id=?", (key,)).fetchone():
                    evidence.rules[key] = archive.assets(key)
        database = Path(archive.db.execute("PRAGMA database_list").fetchone()[2]).resolve()
        yield archive, database, receipt["generation"], int(depth > 0)


def population(sources, entry, sample, seed, journal):
    """Bounded bottom-k selection, independent of traversal and worker order."""
    import heapq
    from collections import Counter

    strata = Counter()
    def candidates():
        for archive, _, number, after in sources:
            for key, aid, generation, *_ in inputs(archive, number, entry, after):
                label = f"source-{archive.source_depth}/generation-{generation}"
                strata[label] += 1
                yield digest(["rebuild-sample/v1", seed, key]), key, label
    if sample is None:
        return None, dict(total=sum(1 for _ in candidates()))
    from .rebuild_inventory import INLINE_INPUT_LIMIT
    if sample <= INLINE_INPUT_LIMIT:
        chosen = heapq.nsmallest(sample, candidates())
        selected = Counter(row[2] for row in chosen)
        keys = {row[1] for row in chosen}
    else:
        # Large report-only samples can span the entire archive. Keep both
        # ordering and membership on the same temporary SQLite volume.
        class Selected:
            def __contains__(self, key):
                return journal.execute("SELECT 1 FROM sample_keys WHERE id=?", (key,)).fetchone() is not None

        journal.execute("CREATE TEMP TABLE candidates(rank,id,label)")
        journal.executemany("INSERT INTO candidates VALUES(?,?,?)", candidates())
        journal.execute("CREATE TEMP TABLE sample_keys(id PRIMARY KEY,label) WITHOUT ROWID")
        journal.execute("INSERT INTO sample_keys SELECT id,label FROM candidates ORDER BY rank,id,label LIMIT ?", (sample,))
        journal.execute("DROP TABLE candidates")
        selected = Counter(dict(journal.execute("SELECT label,count(*) FROM sample_keys GROUP BY label")))
        keys = Selected()
    return keys, dict(scope="sample", seed=seed, population=sum(strata.values()),
        total=sum(selected.values()), strata={k: dict(population=n, sampled=selected[k]) for k, n in strata.items()})


def settled_prefix(journal, reader):
    # A completed, authenticated prefix needs one identity check per distinct
    # source. Fall back to ordinary enumeration for repairs or changed bytes.
    if journal.execute("SELECT stage,pending,unresolved FROM progress").fetchone() != ("published", 0, 0):
        return False
    for entry, expected in journal.execute("SELECT DISTINCT entry,json_extract(data,'$.dependency') FROM inputs"):
        if not expected or expected != reader.reuse_identity(entry, reader.revision):
            return False
    return True


def verify_pin(path, receipt):
    from .clean_state import file_digest
    if (file_digest(path / "source.sqlite") != receipt["snapshot_sha256"]
            or file_digest(path / "checkpoint.pt") != receipt["checkpoint_digest"]):
        raise ValueError("changed retained rebuild pin")


def batch_digest(db, row, context):
    identity = row[1]
    return digest([context, row, list(db.execute(
        "SELECT rowid,data FROM retries WHERE id=? ORDER BY rowid", (identity,))),
        bool(db.execute("SELECT 1 FROM comparison_retries WHERE id=?", (identity,)).fetchone())])


def seal_input(db, identity, context):
    row = db.execute("SELECT rowid,* FROM inputs WHERE id=?", (identity,)).fetchone()
    db.execute("INSERT OR REPLACE INTO batch_seals VALUES(?,?,?)",
               (identity, context, batch_digest(db, row, context)))


def cursor_digest(db):
    return digest([db.execute("SELECT * FROM " + table).fetchall()
                   for table in ("progress", "advancing", "current_pin", "receipt")])


def seal_cursor(db):
    db.execute("INSERT OR REPLACE INTO cursor_seal VALUES(1,?)", (cursor_digest(db),))


def verify_dependencies(db, reader):
    """Bind *all* settled rows, including skipped intervals, to the final catalog."""
    for entry, dependency in db.execute("""SELECT DISTINCT entry,json_extract(data,'$.dependency')
            FROM inputs WHERE decision!='unresolved'"""):
        if dependency != reader.reuse_identity(entry, reader.revision):
            raise ValueError(f"catalog changed for {entry}, retry the pinned rebuild")


def verify_batches(db):
    if db.execute("SELECT digest FROM cursor_seal WHERE id=1").fetchone() != (cursor_digest(db),):
        raise ValueError("damaged rebuild journal cursor")
    # A row and its seal can agree with each other but belong to a different
    # policy or checkpoint. Accept only the current pin, a verified prefix or
    # the staged advance (which advance_pin rechecks before any reuse).
    receipt = json.loads(db.execute("SELECT value FROM receipt").fetchone()[0])
    contexts = {digest(receipt), *receipt.get("prefix_contexts", ())}
    staged = db.execute("SELECT requested FROM advancing").fetchone()
    if staged:
        contexts.add(digest(json.loads(staged[0])))
    count = 0
    for row in db.execute("""SELECT i.rowid,i.*,s.context,s.digest FROM inputs i
                             LEFT JOIN batch_seals s ON i.id=s.id"""):
        if row[-2] not in contexts or row[-1] != batch_digest(db, row[:-2], row[-2]):
            raise ValueError(f"damaged evaluation batch for {row[1]}")
        count += 1
    if (count != db.execute("SELECT originals FROM progress").fetchone()[0]
            or count != db.execute("SELECT count(*) FROM batch_seals").fetchone()[0]):
        raise ValueError("incomplete evaluation journal")


def pending_inputs(journal, evidence, generation, entry, after_generation=0, *, recheck=False, selection=None):
    # The coordinator reads a dependency once per entry, never one worker call per origin.
    from functools import lru_cache
    @lru_cache(maxsize=8192)
    def current(aid):
        return evidence.reader.catalog.reuse_identity(aid, evidence.reader.revision)
    for item in inputs(evidence, generation, entry, after_generation):
        if selection is not None and item[0] not in selection:
            continue
        row = journal.execute("""SELECT decision='unresolved' OR EXISTS(
            SELECT 1 FROM comparison_retries WHERE id=inputs.id) FROM inputs WHERE id=?""",
                              (item[0],)).fetchone()
        if row is None or row[0]:
            yield item
        elif recheck:
            (saved,) = journal.execute("SELECT json_extract(data,'$.dependency') FROM inputs WHERE id=?",
                                       (item[0],)).fetchone()
            if not saved or saved != current(item[1]):
                yield item


def save_evaluation(journal, result):
    identity, aid, generation, decision, encoded, retry, history = result[:7]
    old = journal.execute("SELECT data,decision FROM inputs WHERE id=?", (identity,)).fetchone()
    pending = journal.execute("SELECT 1 FROM comparison_retries WHERE id=?", (identity,)).fetchone()
    if retry:
        journal.execute("INSERT OR IGNORE INTO comparison_retries VALUES(?)", (identity,))
    elif retry is False:
        journal.execute("DELETE FROM comparison_retries WHERE id=?", (identity,))
    for data in (old[0] if old else None, encoded):
        if data:
            journal.execute("""INSERT OR IGNORE INTO dirty_groups
                            VALUES(?,json_extract(?,'$.evidence.structure'))""", (aid, data))
    if old is None:
        journal.executemany("INSERT INTO retries VALUES(?,?)", ((identity, attempt) for attempt in history))
    elif old[0] != encoded:
        journal.execute("INSERT INTO retries VALUES(?,?)", (identity, old[0]))
    # Preserve insertion order on repair. The cursor and both independent
    # retry counts are durable only together with this batch's evidence.
    journal.execute("""INSERT INTO inputs VALUES(?,?,?,?,?,NULL) ON CONFLICT(id) DO UPDATE
                       SET decision=excluded.decision,data=excluded.data,representative=NULL""",
                    (identity, aid, generation, decision, encoded))
    journal.execute("""UPDATE progress SET stage='evaluating',last_id=?,attempts=attempts+1,
                       originals=originals+?,unresolved=unresolved+?,pending=pending+?""",
                    (identity, old is None, (decision == "unresolved") - bool(old and old[1] == "unresolved"),
                     0 if retry is None else int(retry) - bool(pending)))


def initialize_evaluator(catalog, directory, rules, stopping, database, history, selective, tested_seed, share_execution):
    # Spawned evaluators share only the read-only pin and the concurrent tested
    # cache. Keep each audit's existing deadline and killable recovery process.
    from .workers import RecoveryWorker

    global _evaluator
    resources = ExitStack()
    Finalize(None, resources.close, exitpriority=10)
    snapshot = resources.enter_context(closing(sqlite3.connect(
        database.as_uri() + "?mode=ro&immutable=1", uri=True)))
    checker = resources.enter_context(RecoveryWorker(str(catalog), stopping.is_set))
    reader = RebuildReader(_native.CatalogReader(str(catalog)), checker)
    cache = resources.enter_context(closing(TestedStore(directory / "tested.sqlite", seed=tested_seed))) if selective else None
    evidence = ArchivedEvidence(snapshot, reader)
    evidence.history = history
    evidence.history_readers = compact.history_readers(resources, history or ())
    evidence.share_execution = share_execution
    _evaluator = evidence, rules, cache


def evaluate_in_process(item):
    return evaluate_one(*_evaluator, item)


def parallel_evaluations(items, workers, catalog, directory, rules, database, history, selective, tested_seed, share_execution):
    context = get_context("spawn")
    stopping = context.Event()
    with ProcessPoolExecutor(workers, mp_context=context, initializer=initialize_evaluator,
                             initargs=(catalog, directory, rules, stopping, database, history, selective, tested_seed, share_execution)) as pool:
        # Bound speculative work and commit a source-ordered prefix, even
        # when later workers complete before the first one.
        pending = deque()
        try:
            for item in items:
                pending.append(pool.submit(evaluate_in_process, item))
                if len(pending) >= 2 * workers:
                    yield pending.popleft().result()
            while pending:
                yield pending.popleft().result()
        finally:
            stopping.set()
            for future in pending:
                future.cancel()


def initialize_groups(journal):
    if journal.execute("SELECT 1 FROM sqlite_master WHERE name='dirty_groups'").fetchone():
        return
    with journal:
        journal.execute("""CREATE TABLE dirty_groups(entry TEXT,structure TEXT,
                        PRIMARY KEY(entry,structure)) WITHOUT ROWID""")
        journal.execute("""CREATE INDEX inputs_by_template ON inputs(
                        entry,json_extract(data,'$.evidence.structure'))""")
        journal.execute("""INSERT OR IGNORE INTO dirty_groups
                        SELECT entry,json_extract(data,'$.evidence.structure') FROM inputs""")


def group(journal, context=None):
    # Read each affected group in source order. The archive's live preference
    # keeps the earliest provenance on an exact tie, even for a fallback.
    members = """FROM inputs WHERE entry=? AND json_extract(data,'$.evidence.structure')=?
                 AND decision!='unresolved'"""
    with journal:
        for key in journal.execute("SELECT entry,structure FROM dirty_groups"):
            winner = None
            for identity, raw in journal.execute("SELECT id,data " + members + """
                    ORDER BY coalesce(json_extract(data,'$.source_depth'),0),
                    json_type(data,'$.prior_order') IS NULL,json_extract(data,'$.prior_order'),
                    generation,json_extract(data,'$.source_ordinal'),rowid""", key):
                d = json.loads(raw)["evidence"]
                if d["qualification"]["eligible"]:
                    rank = qualification.preference(d, identity)
                    if qualification.preferred(rank, winner):
                        winner = rank
            link = winner[-1] if winner else None
            journal.execute("""UPDATE inputs SET
                representative=CASE WHEN json_extract(data,'$.evidence.qualification.eligible') THEN ? END,
                decision=CASE
                    WHEN json_extract(data,'$.evidence.qualification.eligible') AND id!=? THEN 'alias'
                    WHEN json_extract(data,'$.evidence.rewrite.disposition') IN ('rejected','inconclusive')
                        THEN 'original_fallback'
                    WHEN id=? THEN 'representative' ELSE 'partial' END
                WHERE entry=? AND json_extract(data,'$.evidence.structure')=? AND decision!='unresolved'""",
                            (link, link, link, *key))
            if context:
                for identity, in journal.execute("SELECT id " + members, key):
                    seal_input(journal, identity, context)
        journal.execute("DELETE FROM dirty_groups")
        journal.execute("UPDATE progress SET stage='reconciled'")
        if context:
            seal_cursor(journal)


def materialize(directory, journal, evidence, receipt, report, catalog, target):
    from .run import Run
    from .state import saved_status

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
            prior = json.loads(saved[0]) if saved else {}
            if prior != receipt:
                if (any(prior.get(k) != receipt[k] for k in ("source", "run_id", "catalog_revision", "rules"))
                        or prior["generation"] >= receipt["generation"]):
                    raise ValueError("destination has advanced independently")
                from .clean_state import lock, promote_directory
                with lock(target / "writer.lock"), tempfile.TemporaryDirectory(dir=directory) as scratch:
                    if latest(existing) != head:
                        raise ValueError("destination has advanced independently")
                    stage = Path(scratch) / "active"
                    materialize(directory, journal, evidence, receipt, report, catalog, stage)
                    promote_directory(stage, target)
                return
    if not write_generation(directory, journal, evidence, receipt, report, catalog, target):
        return
    # Verify the published checkpoint and all sealed memberships through ordinary recovery.
    reopened = Run(catalog, target, "cpu", solver_workers=1, check_workers=1, inspect_only=True)
    reopened.close()
    if saved_status(target)["verified_structures"] != report["eligible_representatives"]:
        raise ValueError("published rebuild representative count mismatch")


def write_generation(directory, journal, evidence, receipt, report, catalog, target):
    from .run import Run

    run = Run(catalog, target, "cpu", solver_workers=1, check_workers=1, forensic=True)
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
                "SELECT receipt,json_extract(report,'$.journal_digest') FROM rebuild_receipts WHERE generation=?", (previous,)
            ).fetchone()
            if not prior or json.loads(prior[0]) != receipt:
                raise ValueError("destination has advanced independently")
            if prior[1] == report["journal_digest"]:
                return False
        n = previous + 1
        # A retried comparison may retire an otherwise eligible original.
        # Each rebuild publication derives its active set from this inventory.
        archive = run.archive
        run.tags = Attribution({}, 0)
        run.events = DiscoveryEvents(bundle.get("discovery_events"))
        run.events.seed_archive(evidence.db, receipt["generation"])
        run.events.events["retries"] += journal.execute("SELECT attempts-originals FROM progress").fetchone()[0]
        archive.examples.clear()
        archive.entry_ids.clear()
        archive.training_rows.clear()
        archive.stateful_candidates.clear()
        archive.stateful_examples.clear()
        archive.representatives.clear()
        archive.qualified_bands.clear()
        archive.full = archive.short = archive.reserved = archive.verified_structures = 0
        def record_audit(rule, discovery, representative):
            _, discovery["guest"] = evidence.assets(rule)
            if representative:
                run.verified(discovery)
                key = archive.representatives[discovery["entry"], discovery["structure"]][-1]
                field = "active_audit"
            else:
                key = archive.record_audit(discovery)
                field = "published_audit"
            del discovery["guest"]
            return field, key

        publish_inputs(db, journal, n, record_audit)
        # Rebuild the bounded parent pools on each publication in visible order.
        run.restore_visible(bundle, evidence.reader.worker)
        run.tags.milestones = bundle["pending_search"].get("milestones", {}).copy()
        previous_aid = None
        pinned_terms = None
        for aid, rowid in journal.execute("""SELECT entry,rowid FROM inputs
                WHERE json_type(data,'$.evidence')='object'
                ORDER BY entry,json_extract(data,'$.evidence.rewrite.original.structure'),
                json_extract(data,'$.evidence.rewrite.original.assignment'),
                json_extract(data,'$.evidence.prompt'),json_extract(data,'$.evidence.origin.operation'),
                json_extract(data,'$.evidence.origin.route'),json_extract(data,'$.evidence.origin.parents'),id"""):
            data, = journal.execute("SELECT data FROM inputs WHERE rowid=?", (rowid,)).fetchone()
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
        publish_receipt(db, n, receipt, report)
        db.commit()
        run.rebuild_inventory = dict(
            generation=n, active_audits=True,
            digest=rebuild_inventory_digest(db, n),
            **{k: v for k, v in report.items() if k not in ("inputs", "receipt")},
        )
        run.learn_due = False
        run.pending_training_draws.clear()
        if bundle.get("archive_format") == compact.VERSION and archive.entry_ids:
            search = bundle["pending_search"]
            draws = search.get("pending_training_examples", 0)
            if isinstance(draws, int):
                draws = [draws] if draws else []
            run.pending_training_draws.extend(min(size, len(archive.entry_ids)) for size in draws)
            run.learn_due = search["learn_due"]
        run.save()
        return True
    finally:
        run.close()


def verify_prefix(prior, current, receipt, target):
    """Legacy saves have no parent pointer. Compare every earlier publication."""
    first = receipt["generation"]
    parent = None
    for number in range(1, target + 1):
        actual, status, _ = publication(current, number)
        if any(actual[k] != receipt[k] for k in ("run_id", "catalog_revision")):
            raise ValueError(f"different source run at generation {number}")
        if number <= first:
            old = prior.execute("SELECT * FROM generations WHERE id=?", (number,)).fetchone()
            if old != current.execute("SELECT * FROM generations WHERE id=?", (number,)).fetchone():
                raise ValueError(f"source publication prefix differs at generation {number}")
        if number > 1 and status.get("parent_checkpoint_digest", parent) != parent:
            raise ValueError(f"broken parent receipt at generation {number}")
        parent = actual["checkpoint_digest"]
    if receipt.get("qualification_membership") is not None:
        if qualification.check_manifests(current, first) != receipt["qualification_membership"]:
            raise ValueError("source qualification prefix differs")
        if qualification.admission_order(current, first) != qualification.admission_order(prior, first):
            raise ValueError("source admission order prefix differs")
    if receipt.get("membership") is not None:
        membership = ArchivedEvidence(current, None).validate_members(first, verify_qualifications=False)
        if membership != receipt["membership"]:
            raise ValueError("source discovery prefix differs")


def open_pin(stack, path):
    return stack.enter_context(closing(sqlite3.connect(
        (path / "source.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)))


def advance_pin(stack, journal, directory, source, receipt, previous, target, reader):
    stage = directory / f"advance-{target}"
    if stage.is_symlink() or (stage.exists() and any(p.is_symlink() for p in stage.iterdir())):
        raise ValueError("redirected advance pin")
    stage.mkdir(exist_ok=True)
    saved = journal.execute("SELECT frontier,requested FROM advancing").fetchone()
    if not saved:
        with source_snapshot(source) as db:
            capture(db, source, stage, target)
        fsync_directory(stage)
    snapshot = open_pin(stack, stage)
    selected = pin(snapshot, source, stage, target, receipt["rules"], reader)
    if selected["withdrawal"] and (not receipt.get("withdrawal") or
            not set(selected["withdrawal"]["disabled"]) <= set(receipt["withdrawal"]["disabled"])):
        raise ValueError("changed withdrawal scope")
    selected["withdrawal"] = receipt["withdrawal"]
    selected["rewrite_version"] = receipt["rewrite_version"]
    verify_prefix(previous, snapshot, receipt, target)
    selected["prefix_contexts"] = [*receipt.get("prefix_contexts", ()), digest(receipt)]
    with source_snapshot(source) as db:
        if any(selected.get(k) != v for k, v in publication(db, target)[0].items()):
            raise ValueError("advance publication has changed")
    if saved:
        frontier, requested = saved
        if selected != json.loads(requested):
            raise ValueError("incompatible staged interval")
    else:
        frontier = receipt["generation"]
        with journal:
            journal.execute("INSERT INTO advancing VALUES(?,?)", (frontier, qualification.encode(selected)))
            seal_cursor(journal)
    return stage, snapshot, selected, frontier


def evaluate_interval(journal, sources, entry, recheck, workers, catalog, directory, receipt,
                      selective, tested_seed, cache, batch_size, after_batch, selection, progress):
    context = digest(receipt)
    batch = {}
    def commit_batch():
        for aid, dependency in batch.items():
            if dependency != archive.reader.catalog.reuse_identity(aid, archive.reader.revision):
                raise ValueError(f"catalog changed before journal commit for {aid}, resume pinned rebuild")
        seal_cursor(journal)
        journal.commit()
        batch.clear()

    processed = 0
    evaluated = progress.fields.get("evaluated", 0) if progress else 0
    def update():
        if progress:
            count, pending, unresolved = journal.execute("SELECT originals,pending,unresolved FROM progress").fetchone()
            repairs = pending + unresolved
            if pending and unresolved:
                repairs -= journal.execute("""SELECT count(*) FROM comparison_retries c
                    CROSS JOIN inputs i ON c.id=i.id WHERE decision='unresolved'""").fetchone()[0]
            progress("evaluating", processed=count, evaluated=evaluated + processed, repairs=repairs,
                     pending=pending, unresolved=unresolved)
    update()
    for archive, database, number, after in sources:
        items = pending_inputs(journal, archive, number, entry, after, recheck=recheck, selection=selection)
        if workers == 1:
            results = (evaluate_one(archive, receipt["rules"], cache, item) for item in items)
        else:
            results = parallel_evaluations(items, workers, catalog, directory, receipt["rules"],
                                           database, archive.history, selective, tested_seed, archive.share_execution)
        with closing(results):
            for result in results:
                if archive.source_depth:
                    raw = json.loads(result[4])
                    raw["source_depth"] = archive.source_depth
                    result = (*result[:4], qualification.encode(raw), *result[5:])
                if progress:
                    progress.worker_times.update(result[7])
                    progress.cache.update(result[8])
                if result[3] != "unresolved":
                    dependency = json.loads(result[4])["dependency"]
                    if batch.setdefault(result[1], dependency) != dependency:
                        raise ValueError("catalog changed within evaluation batch")
                save_evaluation(journal, result)
                seal_input(journal, result[0], context)
                processed += 1
                if processed % batch_size == 0:
                    commit_batch()
                    update()
                    if after_batch:
                        after_batch(processed)
    journal.execute("UPDATE progress SET stage='grouping'")
    commit_batch()
    update()
    if progress:
        progress("grouping")
    if after_batch and processed % batch_size:
        after_batch(processed)
    if after_batch:
        verify_batches(journal)
    group(journal, context)


def record_cost(directory, start, progress):
    """Charge finished and interrupted invocations after the batch transaction closes."""
    from .rebuild_inventory import allocated
    path = directory / "journal.sqlite"
    if path.is_file():
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS rebuild_cost(seconds REAL,peak_bytes INTEGER)")
            peak = sum(progress.peak.values()) if progress else sum(allocated((directory,)).values())
            db.execute("INSERT INTO rebuild_cost VALUES(?,?)", (time.monotonic()-start, peak))


def withdrawal_inventory(directory, journal, evidence, generation):
    """One row per original, retaining every known attempt and the pre-repair donor."""
    import hashlib
    path = directory / "withdrawal.jsonl"
    checksum = hashlib.sha256()
    count = attempts = 0
    # The discovery mirror is not necessarily the live preferred binding.
    # Compute the same rank as Archive.select_representative, including ties.
    journal.execute("CREATE TEMP TABLE exposed(input PRIMARY KEY,audit,template)")
    journal.execute("CREATE TEMP TABLE donors(template PRIMARY KEY,rank,reference)")
    if evidence.has_qualifications:
        for audit in qualification.rows(evidence.db, generation):
            payload = qualification.read_record(audit, evidence.reader.revision)
            template = digest([audit.entry, audit.structure])
            key = payload.get("rebuild_input") or audit.id
            journal.execute("INSERT OR REPLACE INTO exposed VALUES(?,?,?)", (key, audit.id, template))
            if not qualification.active_eligible(payload["qualification"]):
                continue
            winner = journal.execute("SELECT rank FROM donors WHERE template=?", (template,)).fetchone()
            rank = qualification.preference(payload, audit.id)
            if qualification.preferred(rank, tuple(json.loads(winner[0])) if winner else None):
                donor = reference(audit.entry, audit.structure, payload["assignment"])
                journal.execute("INSERT OR REPLACE INTO donors VALUES(?,?,?)",
                                (template, qualification.encode(rank), qualification.encode(donor)))

    def describe(record):
        audit = record.get("retired_audit", {})
        old = record.get("evidence", {}).get("rewrite", {})
        return dict(audit=audit.get("id"), generation=audit.get("generation"),
                    history_ref=audit.get("history_ref"), mirror=audit.get("representative"),
                    version=old.get("version"), trace=old.get("trace"), coverage=old.get("coverage"),
                    detail=record.get("detail"))

    with path.with_suffix(".pending").open("wb") as out:
        for identity, entry, data, decision, active, rank, donor in journal.execute("""
                SELECT i.id,i.entry,i.data,i.decision,e.audit,d.rank,d.reference FROM inputs i
                LEFT JOIN exposed e ON e.input=i.id LEFT JOIN donors d ON d.template=e.template
                ORDER BY i.rowid"""):
            record = json.loads(data)
            incoming = record.get("incoming_audit")
            history = []
            if incoming:
                history.append(describe(dict(retired_audit=incoming, evidence=incoming)))
            for raw, in journal.execute("SELECT data FROM retries WHERE id=? ORDER BY rowid", (identity,)):
                history.append(describe(json.loads(raw)))
            if not history or (active and not any(a["audit"] == active for a in history)):
                # An unchanged active result has no retired copy in retries.
                history.append(describe(dict(record, retired_audit=dict(id=active))))
            current = next((a for a in history if a["audit"] == active), history[-1])
            line = qualification.encode(dict(current, input=identity, entry=entry, active_audit=active,
                representative=json.loads(rank)[-1] if rank else None,
                donor=json.loads(donor) if donor else None, donor_withheld=True,
                attempts=history, decision=decision)).encode() + b"\n"
            out.write(line)
            checksum.update(line)
            count += 1
            attempts += len(history)
        out.flush()
        os.fsync(out.fileno())
    path.with_suffix(".pending").replace(path)
    return dict(path=str(path), count=count, attempts=attempts, sha256=checksum.hexdigest(), scope="all originals")


def rebuild(
    catalog,
    source,
    *,
    destination=None,
    generation=None,
    advance_to=None,
    after_interval=None,
    entry=None,
    sample=None,
    seed=None,
    progress=None,
    rules=None,
    watched_entries=None,
    withdraw_rules=(),
    details_file=None,
    after_batch=None,
    batch_size=32,
    workers=1,
    history_roots=(),
    clean=False,
    history=None,
    selective=True,
    share_execution=False,
    tested_seed=None,
):
    if ((sample is None) != (seed is None) or sample is not None and
            (type(sample) is not int or sample < 1 or destination is not None)):
        raise ValueError("sample requires report-only, a positive count and a seed")
    if advance_to is not None and (generation is not None or destination is None or
                                   type(advance_to) is not int or advance_to < 1):
        raise ValueError("advance requires an existing destination and no generation option")
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch size must be a positive integer")
    if type(workers) is not int or workers < 1:
        raise ValueError("rebuild workers must be a positive integer")
    if clean != (history is not None) or (clean and destination is None):
        raise ValueError("clean rebuild requires destination and separate writable history")
    if details_file and destination is not None:
        raise ValueError("details file requires report-only")
    withdrawal = withdrawal_rules(withdraw_rules) if withdraw_rules else None
    if withdrawal:
        if not clean or rules is not None:
            raise ValueError("withdrawal requires a separate clean rebuild without --rules")
        # Requalify every original, including incomplete traces, before exposing any donor.
        rules = []
    source = Path(source).resolve()
    if tested_seed and selective:
        tested_seed = Path(tested_seed).resolve(strict=True)
    extra = os.environ.get("OEIS_HISTORY_ROOTS", "").split(os.pathsep)
    history_roots = tuple(Path(p).resolve() for p in (*history_roots, *extra) if p)
    reader = _native.CatalogReader(str(catalog))
    if rules is None:
        rules = list(_native.REWRITE_RULES)
    rules = json.loads(_native.normalize("(program (return $index))", rules))["rules"]
    with ExitStack() as stack:
        if destination is None:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        else:
            if Path(destination).is_symlink():
                raise ValueError("rebuild destination is a symlink")
            destination = Path(destination).resolve()
            if (
                entry
                or destination == source
                or destination in source.parents
                or source in destination.parents
            ):
                raise ValueError("rebuild requires a separate destination and all entries")
            directory = destination.parent / ("." + destination.name + ".requalify")
            if advance_to is not None and not (directory / "journal.sqlite").is_file():
                raise ValueError("advance requires a pinned rebuild")
            if destination.exists() and not (directory / "journal.sqlite").is_file():
                if not destination.is_dir() or any(destination.iterdir()):
                    raise ValueError("destination already contains unrelated data")
            if tested_seed and selective and (tested_seed.is_relative_to(directory)
                                              or tested_seed.is_relative_to(destination)):
                raise ValueError("tested seed overlaps destination")
            if directory.is_symlink():
                raise ValueError("rebuild journal is a symlink")
            for root in (source, Path(catalog).resolve(), compact.history_directory(source).resolve(), *history_roots):
                for output in (destination, directory):
                    if output.is_relative_to(root) or root.is_relative_to(output):
                        raise ValueError("rebuild output overlaps input")
            if directory.exists() and (directory.stat().st_uid != os.geteuid()
                    or any(p.is_symlink() for p in directory.iterdir())):
                raise ValueError("unowned or redirected rebuild journal")
            if clean:
                from .clean_state import disjoint, lock
                if Path(history).is_symlink():
                    raise ValueError("redirected history")
                history = Path(history).resolve()
                disjoint(history, destination, directory)
                with source_snapshot(source) as live:
                    for root in (source, Path(catalog), *compact.locate_history(live, source), *history_roots):
                        for output in (history, destination, directory):
                            disjoint(root, output)
                if history.exists() and (history.stat().st_uid != os.geteuid()
                        or any(p.is_symlink() for p in history.iterdir())
                        or (any(history.iterdir()) and not (directory / "journal.sqlite").exists())):
                    raise ValueError("unowned or redirected rebuild history")
            directory.mkdir(parents=True, exist_ok=True)
            journal_lock = stack.enter_context((directory / "lock").open("a+b"))
            try:
                fcntl.flock(journal_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("another rebuild owns this destination") from exc
        if destination is not None:
            from .rebuild_inventory import preflight, allocated, sqlite_temp, Progress
            from tempfile import gettempdir
            # Budget simultaneous writable volumes. Retained source and previous
            # output already occupy their blocks. Never credit their eventual removal.
            database = (source / "archive.sqlite").stat().st_size
            wal = source / "archive.sqlite-wal"
            if wal.exists():
                database += wal.stat().st_size
            bundles = max((f.stat().st_size for f in source.glob("generation-*.pt")), default=0)
            estimate = max(65536, database)
            plan = {"journal, WAL and cache": (directory, estimate),
                    "temporary sort": (sqlite_temp(), estimate),
                    "checkpoint snapshot": (gettempdir(), bundles),
                    "staging and rollback": (destination.parent, estimate + bundles)}
            if clean:
                plan["history"] = (history, estimate)
            if not (directory / "journal.sqlite").exists() or advance_to:
                plan["capture"] = (directory, estimate + bundles)
            required = preflight(plan)
            if progress:
                progress.fields.update(planned_bytes=required, baseline_bytes=dict(allocated(
                    (source, compact.history_directory(source), *history_roots))))
        if clean:
            cost_monitor = progress or Progress()
            cost_monitor.roots = (directory, destination, history)
            stack.callback(record_cost, directory, time.monotonic(), cost_monitor)
        if progress:
            progress.roots = (directory, destination, history)
            progress("pinning", rollback=str(source), frontier=None, processed=0)
        journal = stack.enter_context(closing(sqlite3.connect(directory / "journal.sqlite")))
        if clean or progress:
            stack.enter_context((cost_monitor if clean else progress).watch(journal))
        journal.execute("PRAGMA temp_store=FILE")
        journal.executescript("""CREATE TABLE IF NOT EXISTS receipt(value TEXT);
            CREATE TABLE IF NOT EXISTS inputs(id TEXT PRIMARY KEY, entry TEXT, generation INTEGER,
                decision TEXT,data TEXT,representative TEXT);
            CREATE TABLE IF NOT EXISTS retries(id TEXT,data TEXT);
            CREATE INDEX IF NOT EXISTS retries_by_input ON retries(id);""")
        journal.execute("CREATE TABLE IF NOT EXISTS batch_seals(id TEXT PRIMARY KEY,context TEXT,digest TEXT)")
        initialize_groups(journal)
        journal.execute("CREATE TABLE IF NOT EXISTS comparison_retries(id TEXT PRIMARY KEY)")
        journal.execute("""CREATE TABLE IF NOT EXISTS progress(stage TEXT,last_id TEXT,
            attempts INTEGER,originals INTEGER,unresolved INTEGER,pending INTEGER)""")
        if not journal.execute("SELECT 1 FROM progress").fetchone():
            journal.execute("""INSERT INTO progress SELECT 'pinned',NULL,count(*)+(SELECT count(*) FROM retries),
                count(*),coalesce(sum(decision='unresolved'),0),(SELECT count(*) FROM comparison_retries) FROM inputs""")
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
        journal.execute("CREATE TABLE IF NOT EXISTS output_mode(history TEXT)")
        mode = journal.execute("SELECT history FROM output_mode").fetchone()
        if mode and mode != (str(history),):
            raise ValueError("incompatible output mode or writable history")
        if not mode:
            journal.execute("INSERT INTO output_mode VALUES(?)", (str(history),))
            journal.commit()
        if clean:
            history.mkdir(parents=True, exist_ok=True)
            stack.enter_context(lock(history / "rebuild.lock"))
        snapshot = None
        journal.execute("CREATE TABLE IF NOT EXISTS advancing(frontier INTEGER,requested TEXT)")
        journal.execute("CREATE TABLE IF NOT EXISTS current_pin(generation INTEGER)")
        journal.execute("CREATE TABLE IF NOT EXISTS cursor_seal(id INTEGER PRIMARY KEY,digest TEXT NOT NULL)")
        saved = journal.execute("SELECT value FROM receipt").fetchone()
        if not saved and advance_to is not None:
            raise ValueError("advance requires a completed source pin")
        if saved:
            receipt = json.loads(saved[0])
            with source_snapshot(source) as live:
                current = publication(live, receipt["generation"])[0]
            if any(receipt.get(k) != v for k, v in current.items()):
                raise ValueError("incompatible rebuild receipt for source publication")
            if (
                str(source) != receipt["source"]
                or rules != receipt["rules"]
                or withdrawal != receipt.get("withdrawal")
                or reader.revision != receipt["catalog_revision"]
                or generation not in (None, receipt["generation"])
                or receipt["qualification_policy"] != qualification.POLICY
                or receipt["comparison_policy"] != COMPARISON_POLICY
                or receipt.get("journal_version") != 3
                or receipt.get("evaluator") != build_identity()
            ):
                raise ValueError("incompatible rebuild receipt")
            if (
                receipt["rewrite_version"]
                != json.loads(_native.normalize("(program (return $index))", rules))["version"]
            ):
                raise ValueError("incompatible rewrite version")
        else:
            with source_snapshot(source) as db:
                captured = capture(db, source, directory, generation)
            fsync_directory(directory)
            snapshot = stack.enter_context(closing(sqlite3.connect(
                (directory / "source.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)))
            receipt = pin(snapshot, source, directory, captured["generation"], rules, reader)
            prior_policy = receipt["withdrawal"]
            if prior_policy and (not withdrawal or not set(prior_policy["disabled"]) <= set(withdrawal["disabled"])):
                raise ValueError("repeat all previous --withdraw-rule selections")
            receipt["withdrawal"] = withdrawal
            receipt["rewrite_version"] = json.loads(_native.normalize("(program (return $index))", rules))[
                "version"
            ]
            journal.execute("INSERT INTO receipt VALUES(?)", (qualification.encode(receipt),))
            seal_cursor(journal)
            journal.commit()
        current_pin = journal.execute("SELECT generation FROM current_pin").fetchone()
        location = directory if not current_pin else directory / f"advance-{current_pin[0]}"
        if snapshot is None:
            verify_pin(location, receipt)
            verify_batches(journal)
            if journal.execute("SELECT stage FROM progress").fetchone()[0] in ("evaluating", "grouping"):
                # An interrupted repair can move a winner out of its old group.
                # Reconstruct from every surviving member, never trust dirty hints.
                with journal:
                    journal.execute("DELETE FROM dirty_groups")
                    journal.execute("""INSERT OR IGNORE INTO dirty_groups
                        SELECT entry,json_extract(data,'$.evidence.structure') FROM inputs
                        WHERE decision!='unresolved'""")
            snapshot = open_pin(stack, location)
        unfinished = journal.execute("SELECT requested FROM advancing").fetchone()
        if unfinished and advance_to != json.loads(unfinished[0])["generation"]:
            raise ValueError(f"resume interrupted advance with --advance-to {json.loads(unfinished[0])['generation']}")
        if advance_to is not None and advance_to < receipt["generation"]:
            raise ValueError("cannot advance backwards")
        advancing = advance_to is not None and advance_to > receipt["generation"]
        if progress:
            progress("pinning", frontier=receipt["generation"])
        prefix = receipt["generation"] if saved and not unfinished and settled_prefix(journal, reader) else None
        if advancing:
            superseded = location
            location, snapshot, receipt, frontier = advance_pin(
                stack, journal, directory, source, receipt, snapshot, advance_to, reader)
        elif advance_to is not None:
            with source_snapshot(source) as live:
                live.execute("BEGIN")
                verify_prefix(snapshot, live, receipt, advance_to)
        from .workers import RecoveryWorker

        checker = stack.enter_context(RecoveryWorker(str(catalog), lambda: False))
        evidence = ArchivedEvidence(snapshot, RebuildReader(reader, checker))
        cache = stack.enter_context(closing(TestedStore(directory / "tested.sqlite", seed=tested_seed))) if selective and workers == 1 else None
        sources = list(evaluation_sources(stack, evidence, source, receipt["generation"],
                                          receipt["rules"], history_roots))
        for archive, *_ in sources:
            archive.share_execution = share_execution
            archive.history_readers = compact.history_readers(stack, archive.history or ())
        end = receipt["generation"]
        selection, scope = None, {}
        if progress:
            progress("inventory", frontier=frontier if advancing else end)
        if progress or sample is not None:
            if prefix:
                prior_count, = journal.execute("SELECT originals FROM progress").fetchone()
                added = sum(1 for _ in inputs(evidence, end, entry, prefix)) if end > prefix else 0
                scope = dict(total=prior_count + added)
            else:
                selection, scope = population(sources, entry, sample, seed, journal)
        if progress:
            progress("evaluating", total=scope["total"])
        start = min(frontier + 1, end) if advancing else end
        for interval in range(start, end + 1):
            # Revisit earlier dependencies once per request. Following intervals
            # scan only their new events from the same authenticated snapshot.
            archive, database, _, after = sources[-1]
            current = [*sources[:-1], (archive, database, interval, after)] if interval == start else [
                (archive, database, interval, interval - 1)]
            if prefix:
                if interval <= prefix:
                    continue
                current = [(archive, database, interval, interval - 1)]
            evaluate_interval(journal, current, entry, bool(saved) and interval == start,
                              workers, catalog, directory, receipt, selective, tested_seed, cache,
                              batch_size, after_batch, selection, progress)
            if advancing:
                with journal:
                    journal.execute("UPDATE advancing SET frontier=?", (interval,))
                    seal_cursor(journal)
                if progress:
                    progress("reconciled", frontier=interval)
                if after_interval and interval > frontier:
                    after_interval(interval)
        if advancing:
            with journal:
                journal.execute("DELETE FROM advancing")
                journal.execute("DELETE FROM current_pin")
                journal.execute("INSERT INTO current_pin VALUES(?)", (end,))
                journal.execute("UPDATE receipt SET value=?", (qualification.encode(receipt),))
                journal.execute("UPDATE publication_state SET status='staging'")
                seal_cursor(journal)
            # Close readers first. The replacement files and journal pointer are
            # durable. Never remove a user's other files from an old work directory.
            def retire_pin(path):
                for name in ("source.sqlite", "checkpoint.pt"):
                    (path / name).unlink(missing_ok=True)
                fsync_directory(path)
                if path != directory and not any(path.iterdir()):
                    path.rmdir()
                    fsync_directory(directory)
            stack.callback(retire_pin, superseded)
        if after_interval or after_batch:
            verify_pin(location, receipt)
            verify_batches(journal)
        if progress:
            progress("summarizing")
        report = inventory(journal, receipt, details=destination is None, progress=progress,
                           details_file=details_file,
                           watched_entries=WATCHED_ENTRIES if watched_entries is None else watched_entries)
        verify_dependencies(journal, reader)
        if withdrawal:
            report["withdrawal"] = withdrawal_inventory(directory, journal, evidence, receipt["generation"])
        if sample is not None:
            report.update(scope)
        if progress:
            if scope["total"] != report["original_rows"]:
                raise ValueError("rebuild population differs from ledger")
        if destination is not None and "inputs" not in report:
            from .rebuild_inventory import selection_report
            report["selections"] = selection_report(journal, directory, report)
        if progress:
            progress("publication", processed=report["original_rows"])
        if destination is not None:
            if clean:
                from .clean_state import publish_rebuild
                if report["dispositions"].get("unresolved"):
                    report["published"] = False
                    if progress:
                        progress("incomplete")
                        report.update(progress.summary())
                    return report
                publish_rebuild(location, journal, evidence, receipt, report, catalog, destination, history,
                                progress=cost_monitor)
            elif (destination / "archive.sqlite").exists():
                materialize(location, journal, evidence, receipt, report, catalog, destination)
            else:
                with tempfile.TemporaryDirectory(dir=directory) as scratch:
                    stage = Path(scratch) / "archive"
                    materialize(location, journal, evidence, receipt, report, catalog, stage)
                    stage.rename(destination)
                    fsync_directory(destination.parent)
            with closing(open_reader(destination)) as db:
                published_generation = latest(db)[0]
                if progress:
                    report["target"] = publication(db, published_generation)[0]
            journal.execute(
                "UPDATE publication_state SET status='published', generation=?", (published_generation,)
            )
            journal.commit()
            journal.execute("UPDATE progress SET stage='published'")
            seal_cursor(journal)
            journal.commit()
            report["published"] = True
        else:
            report["published"] = False
        if progress:
            progress("complete")
            report.update(progress.summary(), scope=report.get("scope", "entry" if entry else "complete"))
        return report


def withdraw(reader, panel, attempts, guest, version, implicated):
    """Reconcile an isolated inventory without mutating learning or audit history."""
    from .rewrite import withdrawal_policy
    from .state import safe_membership

    policy = withdrawal_policy(attempts, version, implicated)
    affected = set(policy["affected"])
    prior = safe_membership(attempts, affected)
    originals = {row["id"]: row for row in panel}
    repaired, unresolved = [], []
    for row in attempts:
        key = row["id"]
        if key not in affected:
            repaired.append(row)
            continue
        if key not in originals:
            unresolved.append(key)
            continue
        case = originals[key]
        r = review(reader, case["prompt"], **case["original"], guest=guest, rules=[])
        q = r["qualification"]
        if qualification.unresolved(q):
            unresolved.append(key)
            continue
        repaired.append(dict(id=key, entry=r["entry"], structure=r["structure"],
                             assignment=r["assignment"], matched=q["matched"], eligible=q["eligible"],
                             stop=q["stop_reason"], outcome="original", audit=r))
    winners = safe_membership(repaired, set())
    return dict(**policy, pending_donors=prior, pending_examples=prior, winners=winners,
                donors=winners, attempts=repaired, unresolved=unresolved)
