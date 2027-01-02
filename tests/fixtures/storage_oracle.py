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


def capture(source):
    db, bundle = source.db, source.bundle
    continuation = {k: digest(value) for k, value in bundle.items()}
    result = dict(continuation=continuation, scope=source.receipt, summary=source.summary,
                  observer=bundle.get("random_proposals"))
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
        result["receipts"] = [(ordinal, *[k.hex() if isinstance(k, bytes) else k for k in (key, stamp)], failure)
                              for ordinal, (key, stamp, failure) in enumerate(db.execute(
                                  "SELECT id,digest,failed FROM proposals_seen ORDER BY rowid"), 1)]
    if "learning_steps" in names:
        result["steps"] = list(db.execute("""SELECT step,consumed,produced,snapshot,epoch,generation,draws,refs
                                           FROM learning_steps ORDER BY step"""))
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
    """Reject lost, altered, duplicated or reordered delivery commitments."""
    import zlib

    expected, unique, logical = [], {}, []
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
        ordinal = len(unique)
        expected.append((ordinal, key, stamp.hexdigest(), data if failed else None))
        logical.append((ordinal, generation, key, run, cursor, failed, reason, len(data), stamp.hexdigest()))
    rows = list(db.execute("SELECT rowid,id,digest,failed FROM proposals_seen ORDER BY rowid"))
    if rows != expected:
        raise ValueError("missing, reordered or altered delivery receipt")
    return logical
