"""Independent, lossless small-fixture projection. Never used on an operator save."""

import hashlib
import json


def inventory(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def digest(value):
    def encode(item):
        if item is None or type(item) in (str, bool, int, float):
            return item
        if isinstance(item, (list, tuple)):
            return ["tuple" if isinstance(item, tuple) else "list", [encode(v) for v in item]]
        if isinstance(item, dict):
            return ["map", sorted(((encode(k), encode(v)) for k, v in item.items()),
                                  key=lambda pair: json.dumps(pair[0]))]
        if isinstance(item, bytes):
            return ["binary", item.hex()]
        import torch
        if isinstance(item, torch.Tensor):
            raw = item.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
            # Chunk the independent byte projection even on hosts without NumPy.
            h = hashlib.sha256()
            for chunk in raw.split(65536):
                try:
                    h.update(chunk.numpy())
                except RuntimeError:
                    h.update(bytes(chunk.tolist()))
            return ["tensor", str(item.dtype), list(item.shape), h.hexdigest()]
        raise TypeError(type(item))
    wire = json.dumps(encode(value), separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(wire.encode()).hexdigest()


def legacy(source):
    db = source.db

    def obj(key):
        raw, = db.execute("SELECT value FROM clean_objects WHERE id=?", (key,)).fetchone()
        return raw

    for row in db.execute("""SELECT e.id,e.generation,e.entry,e.representative,e.extra,
                           p.structure,p.assignment,p.wasm,p.literals,p.target,r.prompt,r.verdict,
                           p.rule,s.payload,g.bytes,r.band,r.held_out,r.stop_reason
                           FROM clean_events e JOIN clean_results r ON e.result=r.id
                           JOIN clean_programs p ON r.program=p.id JOIN rules s ON p.rule=s.id
                           JOIN guests g ON g.id=s.guest ORDER BY e.generation,e.rowid"""):
        data = json.loads(row[4])
        for key, ref in zip(("assignment", "literals", "target", "prompt", "qualification"),
                            (row[6], *row[8:12]), strict=True):
            data[key] = json.loads(obj(ref))
        package = dict(wasm=list(obj(row[7])), literals=data["literals"], rules=json.loads(row[13]))
        binding = dict(structure=obj(row[5]), assignment=data["assignment"], executable=package)
        history = data.get("rewrite")
        seen = set()
        while history and "history_ref" in history:
            key = history["history_ref"]
            if key in seen:
                raise ValueError("cyclic history")
            seen.add(key)
            rewrite = source.history and source.history.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
            if not rewrite:
                history = None
                break
            raw, = rewrite
            assert hashlib.sha256(raw).hexdigest() == key
            history = json.loads(raw)
        yield dict(key=row[:4], binding=binding, payload=data, history=history, guest=row[14],
                   rule=row[12], scope=row[15:], original=[row[4], *(obj(k) for k in row[5:12]), row[13]])


def capture(source):
    db, bundle = source.db, source.bundle
    continuation = {k: digest(value) for k, value in bundle.items()}
    result = dict(continuation=continuation, scope=source.receipt, summary=source.summary,
                  observer=bundle.get("random_proposals"))
    if source.publisher is None:
        result.update(events=list(legacy(source)), credit=list(db.execute("SELECT * FROM solution_tags ORDER BY rowid")),
                      roots=list(db.execute("SELECT * FROM discovery_members ORDER BY rowid")))
    else:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        bindings, offers, verdicts = db.publication_tables()
        logical = {"fitted_proposals": offers, "fitted_evaluations": bindings}
        result.update(events=list(db.execute("""SELECT id,generation,entry,representative,status,reason,
                              prefix,matched,data,verdict FROM historical_audits ORDER BY rowid"""))
                      if "historical_audits" in names else [],
                      credit=list(db.execute("SELECT * FROM learning_use ORDER BY verdict")),
                      roots=source.publisher.verify(),
                      verdicts=list(db.execute(f"SELECT id,evaluation,entry,proposal,result,digest FROM {verdicts} ORDER BY id")))
        for name in ("fitted_proposals", "fitted_evaluations", "recipient_sources", "membership_events",
                     "current_examples", "learning_entries", "learning_state", "attested_links",
                     "selection_history", "work_items", "work_flow", "work_load", "work_gaps",
                     "work_repair", "review_items", "review_jobs", "visible_order", "visible_delivery",
                     "verdict_conflicts", "qualification_changes", "original_rechecks", "verdict_supplements",
                     "work_clock", "work_intake", "work_pages", "work_objects", "visible_load", "replay_inputs",
                     "learning_baseline", "learning_supports", "learning_coverage", "origin_summary", "review_queue",
                     "revoked_proposals", "comparison_log", "rewrite_decisions", "proposal_templates"):
            if name in names:
                columns = [col[1] for col in db.execute(f"PRAGMA table_info({name})") if col[1] != "rowid"]
                if name == "fitted_evaluations" and "first_shape" in columns:
                    columns.remove("first_shape")
                    # The partial index is physical. Verify the actual first
                    # use of every structure separately before projecting it.
                    if db.execute("""SELECT 1 FROM fitted_evaluations GROUP BY structure
                                HAVING sum(first_shape)!=1 OR
                                min(rowid)!=min(CASE WHEN first_shape THEN rowid END)""").fetchone():
                        raise ValueError("wrong first use of an evaluation shape")
                order = "rowid" if name in ("fitted_proposals", "membership_events") else ",".join(columns)
                result[name] = [dict(zip(columns, row, strict=True)) for row in db.execute(
                    f"SELECT {','.join(columns)} FROM {logical.get(name, name)} ORDER BY {order}")]
        if "proposals_seen" in names:
            # The ordinal is logical. The legacy table uses insertion order.
            result["receipts"] = [(ordinal, *[k.hex() if isinstance(k, bytes) else k for k in (key, stamp)], failure)
                                  for ordinal, (key, stamp, failure) in enumerate(db.execute(
                                      "SELECT id,digest,failed FROM proposals_seen ORDER BY rowid"), 1)]
        if "learning_steps" in names:
            header = "learning_boundary_v1 CROSS JOIN " if "learning_boundary_v1" in names else ""
            result["steps"] = list(db.execute(f"""SELECT step,consumed,produced,snapshot,epoch,generation,draws,refs
                                                  FROM {header}learning_steps ORDER BY step"""))
    return result


def compare(reference, candidate):
    assert reference.keys() == candidate.keys()
    for key, value in reference.items():
        assert digest(value) == digest(candidate[key]), key


def compare_reporting(reference, candidate, keys, *, period, generation, method, commitment):
    """Allow only the independently reconstructed observer at a pinned logical cut."""
    from fixtures.storage_variety import estimate, registers

    saved = reference["observer"]
    assert reference["scope"]["generation"] == generation
    assert reference["continuation"]["random_proposals"] == digest(saved)
    assert saved["template_period"] == period and method == "hll-v1"
    assert "template_method" not in saved and "template_variety" not in saved
    members = set(keys)
    assert saved["template_count"] == len(members)
    def protocol(values):
        return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()
    total = sum(int(protocol([period, k]), 16) for k in members)
    assert saved["template_digest"] == commitment == protocol([period, len(members), total % 2**256])

    # Build the expected bytes from the independent oracle, never the native reader.
    data = registers(members)
    tag = period.encode()
    wire = b"hll-v1\0\x0f" + len(tag).to_bytes(2, "big") + tag + data
    state = dict(saved)
    del state["template_count"], state["template_digest"]
    state.update(template_method=method, template_variety=wire + hashlib.sha256(wire).digest())
    report = dict(reference["summary"]["random_proposals"])
    assert report.pop("distinct_canonical_submissions") == len(members)
    assert "estimated_canonical_submissions" not in report and "variety" not in report
    report.update(estimated_canonical_submissions=estimate(data),
                  variety=dict(method=method, period=period, estimated=True,
                               scope="independent pre-fit templates",
                               validation="experimental, no per-run error guarantee"))
    expected = dict(reference, observer=state,
                    continuation=dict(reference["continuation"], random_proposals=digest(state)),
                    summary=dict(reference["summary"], random_proposals=report))
    compare(expected, candidate)


def observer_cut(points, generation, keys, *, method, period):
    """Project an actual saved observer onto exact membership for cross-arm comparison."""
    marker, reasons = points.record(generation)
    assert not reasons
    saved = points._load_learner(marker)
    bundle = saved["bundle"]
    report = saved["summary"]["random_proposals"]
    actual = bundle["random_proposals"]
    assert actual["template_period"] == period
    members = set(keys)
    def term(value):
        return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()
    total = sum(int(term([period, k]), 16) for k in members)
    commitment = term([period, len(members), total % 2**256])
    exact = {k: v for k, v in actual.items() if k not in ("template_method", "template_variety")}
    exact.update(template_count=len(members), template_digest=commitment)
    counts = {k: v for k, v in report.items() if k not in ("variety", "estimated_canonical_submissions")}
    counts["distinct_canonical_submissions"] = len(members)

    def cut(observer, summary):
        fields = ("learner", "rng", "catalog_order_cursor", "pending_search", "allocation", "best_visible")
        continuation = {k: digest(bundle[k]) for k in fields}
        continuation["random_proposals"] = digest(observer)
        return dict(scope=dict(generation=generation), continuation=continuation,
                    summary=dict(random_proposals=summary), observer=observer)

    base, candidate = cut(exact, counts), cut(actual, report)
    if method == "estimated":
        compare_reporting(base, candidate, members, period=period, generation=generation,
                          method="hll-v1", commitment=commitment)
    else:
        compare(base, candidate)
    return digest(base)


def opening_digest(archive):
    """Stream durable continuation tables in logical order on a stopped writer copy."""
    db = archive.db
    names = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    roots = {}
    for name in ("work_clock", "work_items", "work_load", "work_pages", "work_gaps", "work_objects",
                 "work_flow", "work_intake", "work_repair", "review_jobs", "review_items", "visible_order",
                 "visible_delivery", "discovery_epoch", "learning_entries", "learning_use", "learning_state",
                 "original_rechecks", "revoked_proposals", "replay_inputs"):
        if name not in names:
            continue
        columns = list(db.execute(f"PRAGMA table_info({name})"))
        primary = sorted((column[5], column[1]) for column in columns if column[5])
        order = ",".join(key for _, key in primary) or "rowid"
        h = hashlib.sha256()
        for row in db.execute(f"SELECT * FROM {name} ORDER BY {order}"):
            h.update(bytes.fromhex(digest(row)))
        roots[name] = h.hexdigest()
    saved = archive.points._load_learner(archive.points.head)
    return digest([saved["bundle"], archive.points.head["inputs"], roots])


def verify_format6_import(before, after):
    """Independent projection of the unchanged facts for the matched-catalog fixture."""
    for field in ("learner", "rng", "catalog_order_cursor", "random_proposals", "best_visible"):
        assert before["continuation"][field] == after["continuation"][field], field
    links = {row["audit"]: (row["verdict"], row["proposal"]) for row in after["attested_links"]}
    verdicts = {row[0]: row for row in after["verdicts"]}
    proposals = {row["id"]: json.loads(row["data"]) for row in after["fitted_proposals"]}
    assert len(before["events"]) == len(after["events"])
    for old, row in zip(before["events"], after["events"], strict=True):
        assert row[:4] == old["key"], "occurrence order"
        audit, _, entry, _ = old["key"]
        original = old["payload"]
        saved = json.loads(row[8])
        assert saved["binding"] == old["binding"]
        assert saved["history"] == old["history"]
        assert saved["guest_sha256"] == hashlib.sha256(old["guest"]).hexdigest()
        assert saved["rule"] == old["rule"]
        for field in ("qualification", "origin", "prompt"):
            assert saved[field] == original[field], field
        assert row[7] == original["qualification"]["matched"]
        if original["qualification"]["eligible"]:
            assert row[4] == "reusable"
            verdict, supplier = links.pop(audit)
            assert row[9] == verdict and verdicts[verdict][2] == entry
            assert proposals[supplier]["rng_ref"] == audit
        else:
            assert row[4] == "pending" and row[9] is None and audit not in links
    assert not links


def historical_inventory(db):
    """Raw producer fields. Keep null, absent and present values distinguishable."""
    return {table: list(db.execute(f"SELECT * FROM {table} ORDER BY {order}"))
            for table, order in (
                ("info", "key"), ("generations", "id"), ("discovery_members", "generation,entry,structure"),
                ("evidence_seals", "revision,entry,structure"), ("qualification_manifests", "generation"),
                ("solution_tags", "revision,entry,structure"), ("proposal_templates", "period,digest"))}


def source_graph(source):
    """Count reachable source identities in disposable scratch, independent of target sharing."""
    from contextlib import closing
    import sqlite3

    db, history = source.db, source.history
    generation = source.receipt["generation"]
    if source.publisher is not None or source.receipt.get("archive_format") != 6:
        raise ValueError("expected stopped format-6 input")
    tables = dict(objects="clean_objects", programs="clean_programs", results="clean_results",
                  rules="rules", guests="guests", history="rewrites")
    events = representatives = missing = 0
    order = hashlib.sha256()
    with closing(sqlite3.connect("")) as reachable:
        reachable.execute("CREATE TABLE refs(kind TEXT,ref,PRIMARY KEY(kind,ref)) WITHOUT ROWID")

        def touch(kind, key):
            if key is None:
                raise ValueError("dangling format-6 dependency")
            return reachable.execute("INSERT OR IGNORE INTO refs VALUES (?,?)", (kind, key)).rowcount

        # LEFT JOIN preserves the distinction between a missing object and an absent event.
        rows = db.execute("""SELECT e.id,e.generation,e.entry,e.representative,e.extra,
                   r.id,p.id,s.id,g.id,p.structure,p.assignment,p.wasm,p.literals,p.target,r.prompt,r.verdict
            FROM clean_events e LEFT JOIN clean_results r ON e.result=r.id
            LEFT JOIN clean_programs p ON r.program=p.id LEFT JOIN rules s ON p.rule=s.id
            LEFT JOIN guests g ON s.guest=g.id WHERE e.generation<=? ORDER BY e.generation,e.rowid""",
                          (generation,))
        for row in rows:
            events += 1
            representatives += row[3]
            order.update(bytes.fromhex(digest(row[:4])))
            if touch("results", row[5]):
                if touch("programs", row[6]):
                    touch("rules", row[7])
                    touch("guests", row[8])
                    for key in row[9:14]:
                        touch("objects", key)
                for key in row[14:]:
                    touch("objects", key)
            record = json.loads(row[4]).get("rewrite")
            seen = set()
            while record and "history_ref" in record:
                key = record["history_ref"]
                if key in seen:
                    raise ValueError("cyclic history")
                seen.add(key)
                item = history and history.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
                if not item:
                    missing += 1
                    break
                if hashlib.sha256(item[0]).hexdigest() != key:
                    raise ValueError("changed history dependency")
                touch("history", key)
                record = json.loads(item[0])
        counts = dict(reachable.execute("SELECT kind,count(*) FROM refs GROUP BY kind"))
        unused = {}
        for kind, table in tables.items():
            owner = history if kind == "history" else db
            total = owner.execute(f"SELECT count(*) FROM {table}").fetchone()[0] if owner else 0
            extra = total - counts.setdefault(kind, 0)
            if extra:
                unused[table] = extra
        # Check the leaf IDs even when a removed object is replaced by a different one.
        for key, in reachable.execute("SELECT ref FROM refs WHERE kind='objects'"):
            if not db.execute("SELECT 1 FROM clean_objects WHERE id=?", (key,)).fetchone():
                raise ValueError("missing format-6 object")
    if db.execute("SELECT 1 FROM clean_events WHERE generation>? OR generation IS NULL", (generation,)).fetchone():
        raise ValueError("event outside publication")
    return dict(events=events, representatives=representatives, missing=missing, order=order.hexdigest(),
                unreferenced=unused, **counts)


def _delivery_key(run, cursor):
    """Frame proposal/v1 independently of the native proposer and admission reader."""
    def field(raw):
        return len(raw).to_bytes(8, "big") + raw
    return hashlib.sha256(b"oeis-id\x01" + field(b"proposal/v1") + (2).to_bytes(8, "big")
                          + field(run.encode()) + field(str(cursor).encode())).hexdigest()


def retention_deliveries(arrivals, prompts, revision, rules):
    """Build the expected wire from the supplied trace, before any insertion.

    Each fixture arrival is one publication. The frozen compiler and selection
    policy are shared, but none of the batch, proposal, receipt or state readers.
    """
    from oeis_learn import _native, evidence, rewrite

    for item in arrivals:
        delivery = dict(item)
        entry = delivery.pop("entry")
        delivery["prompt"] = dict(entry=entry, revision=revision, terms=prompts[entry])
        delivery["id"] = _delivery_key(item["run"], item["cursor"])
        failed = item["assignment"] is None
        if not failed:
            source, assignment = item["structure"], item["assignment"]
            package = json.loads(_native.frozen_package(source, assignment))
            guest = _native.guest_bytes()
            binding, lineage = rewrite.select_bound(source, assignment, package, guest, rules=rules)
            original = bytes(evidence.binding_identity(source, assignment, json.dumps(package), guest))
            lineage.update(selected=binding, preconditions=dict(
                assignment=assignment, rules=package["rules"], original=hashlib.sha256(original).hexdigest()))
            delivery["rewrite"] = lineage
        yield failed, json.dumps(delivery, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def verify_deliveries(db, trace):
    """Reject lost, altered, duplicated or reordered commitments in either layout."""
    import zlib

    marker = db.execute("SELECT 1 FROM sqlite_schema WHERE name='storage_trial'").fetchone()
    version, binary = (db.execute("SELECT version,receipts FROM storage_trial").fetchone()
                       if marker else (0, 0))
    if version not in (0, 1, 2) or version == 2 and binary != 1:
        raise ValueError("unsupported delivery version")
    expected, unique, logical = [], {}, []
    reduced = {"inconsistent", "invalid_source", "invalid_operation", "resource_exhausted",
               "indeterminate", "unsupported", "timeout"}
    for event in trace:
        failed, wire = event[:2]
        generation = event[2] if len(event) == 3 else 0
        message = json.loads(wire)
        run, cursor = message["run"], message["cursor"]
        key = _delivery_key(run, cursor)
        if message.get("id") != key or type(failed) is not bool:
            raise ValueError("invalid delivery identity")
        if key in unique:
            if unique[key] != (failed, wire):
                raise ValueError("changed delivery in trace")
            continue
        unique[key] = failed, wire
        data = zlib.compress(wire, 1)
        stamp = hashlib.sha256(data)
        reason = message.get("terminal_reason")
        compactable = (failed and "assignment" in message and message["assignment"] is None
                       and not {"rewrite", "executable"}.intersection(message)
                       and message.get("solver") in ("fast", "solver") and reason in reduced)
        reduced_row = version == 2 and compactable
        ordinal = len(unique)
        row = (ordinal, bytes.fromhex(key) if binary else key,
               stamp.digest() if binary else stamp.hexdigest(), data if failed and not reduced_row else None)
        if version == 2:
            row += (2 if reduced_row else int(failed), len(data),
                    reason if reduced_row else None, run if reduced_row else None,
                    cursor if reduced_row else None, generation)
        expected.append(row)
        logical.append((ordinal, generation, key, run, cursor, failed, reason, len(data), stamp.hexdigest()))
    extra = ",codec,encoded_bytes,outcome,run,cursor,generation" if version == 2 else ""
    rows = list(db.execute(f"SELECT rowid,id,digest,failed{extra} FROM proposals_seen ORDER BY rowid"))
    if rows != expected:
        raise ValueError("missing, reordered or altered delivery receipt")
    return logical


def verify_signed_occurrences(producer, envelopes):
    """Reference for the pinned 32-pair format-6 cut, with two new signed neighbors.

    Read legacy facts directly from producer tables. Both current layouts
    share conversion helpers, so their agreement alone is insufficient.
    """
    expected_rows = []
    members, suppliers = {}, {}
    for old, exported in zip(legacy(producer), envelopes, strict=True):
        (key, data, decision, prepared), guest, extra = exported
        assert key == old["key"], "producer occurrence order"
        assert (extra, guest) == (old["original"][0], old["guest"]), "producer source bytes"
        audit, _, entry, representative = key
        assert data["history"] == old["history"] and data["binding"] == old["binding"]
        assert data["rule"] == old["rule"] and data["guest_sha256"] == hashlib.sha256(guest).hexdigest()
        for name in ("origin", "qualification", "prompt", "attempt"):
            assert data[name] == old["payload"].get(name), "producer " + name
        prior = old["payload"]["qualification"]
        assert entry == "A000001" and prior["checked_indices"] == list(map(str, range(prior["executed"])))
        assert old["payload"]["prompt"] == [[str(i), str(i)] for i in range(16)]
        if prior["eligible"]:
            assert old["history"] and prior["matched"] == 32 and prior["source_end"]
            expected = "reusable", "verified_end", 32
            supplier = _delivery_key(f"reattest/{audit}/{entry}", 0)
            assert prepared[1] == supplier
            suppliers[audit] = supplier
            binding = old["binding"]
            member = entry, binding["structure"]
            members.setdefault(member, []).append(binding["assignment"])
        else:
            assert prior["matched"] == 1 and prior["stop_reason"] == "mismatch"
            expected = "pending", "incomplete_coverage", 1
            assert prepared is None
        assert (decision["status"], decision["reason"], decision["prefix"]) == expected, "target decision"
        expected_rows.append((-representative, audit, entry, expected[0]))
    assert len(expected_rows) == 5 and len(members) == 3
    return expected_rows, members, suppliers


def verify_signed_import(producer, candidate, reviews):
    expected_rows, members, suppliers = verify_signed_occurrences(producer, candidate.evidence.envelopes())
    rows = [(k, e, s) for _, k, e, s in sorted(expected_rows)]
    assert reviews["simplify"] == rows and reviews["qualify"] == [r for r in rows if r[2] == "pending"]
    db = candidate.db
    assert dict(db.execute("SELECT audit,proposal FROM attested_links")) == suppliers
    actual = {(e, s): json.loads(raw)["assignment"] for e, s, raw in db.execute("""
        SELECT c.entry,c.structure,f.binding FROM current_examples c
        JOIN recipient_verdicts v ON v.id=c.verdict JOIN fitted_evaluations f ON f.id=v.evaluation""")}
    assert actual == {k: min(v) for k, v in members.items()}, "current membership"
    keys = list(producer.db.execute("SELECT period,digest,generation FROM proposal_templates ORDER BY 1,2"))
    assert len(keys) == 6
    assert keys == list(db.execute("SELECT period,digest,source_generation FROM template_history ORDER BY 1,2"))
    for name in ("learner", "rng", "catalog_order_cursor", "random_proposals", "best_visible"):
        assert digest(producer.bundle[name]) == digest(candidate.bundle[name]), name
    (stage, job), = producer.bundle["pending_search"]["jobs"]
    prompt = dict(job["prompt"], revision="extended")
    # The source stores the head version, but no proposing version for this job.
    assert "model_version" not in job
    legacy = dict(job, prompt=prompt, model_version=2,
                  origin=dict(job["origin"], model_version_unknown=True))
    assert candidate.bundle["pending_search"]["jobs"] == [(stage, legacy)]
    weights = set()
    for path, expected, counts in producer.db.execute("SELECT bundle,digest,counts FROM generations"):
        with (candidate.root / "history" / "epoch-0" / path).open("rb") as reader:
            assert hashlib.file_digest(reader, "sha256").hexdigest() == expected
        weights.add(json.loads(counts)["compact_weights_sha256"])
    assert len(weights) == 2


class SignedTraining:
    """Draw from producer facts plus the one newly eligible signed recipient."""

    revision = "extended"

    def __init__(self, producer):
        self.examples = {}
        for fact in legacy(producer):
            original = fact["payload"]
            if not original["qualification"]["eligible"]:
                continue
            key = fact["binding"]["structure"]
            prompt, target = tuple(map(tuple, original["prompt"])), tuple(original["target"])
            self.examples.setdefault("A000001", {})[key] = prompt, target, 16 / 96
            if key == "(program (return $index))":
                signed = tuple((str(i), str(i)) for i in range(-16, 0))
                self.examples["A000003"] = {key: (signed, target, 16 / 96)}

    def sample_batch(self, rng, sizes, version):
        choices = sorted(self.examples)
        rows = []
        for size in sizes:
            for entry in rng.sample(choices, min(size, len(choices))):
                group = self.examples[entry]
                rows.append((entry, group[rng.choice(sorted(group))]))
        return version, rows

    def apply(self, sampled, version, optimizer_step):
        assert sampled == version
        optimizer_step()
        return True
