"""Independent, lossless small-fixture projection. Never used on an operator save."""

import hashlib
import json


def digest(value):
    def encode(item):
        if isinstance(item, bytes):
            return ["binary", item.hex()]
        import torch
        if isinstance(item, torch.Tensor):
            raw = item.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
            return ["tensor", str(item.dtype), list(item.shape), hashlib.sha256(bytes(raw.tolist())).hexdigest()]
        raise TypeError(type(item))
    wire = json.dumps(value, default=encode, sort_keys=True, separators=(",", ":"), allow_nan=False)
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
            raw, = source.history.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone()
            assert hashlib.sha256(raw).hexdigest() == key
            history = json.loads(raw)
        yield dict(key=row[:4], binding=binding, payload=data, history=history, guest=row[14],
                   rule=row[12], scope=row[15:], original=[row[4], *(obj(k) for k in row[5:12]), row[13]])


def capture(source):
    db, bundle = source.db, source.bundle
    continuation = {k: digest(bundle[k]) for k in ("learner", "rng", "catalog_order_cursor", "pending_search",
                                                   "allocation", "random_proposals") if k in bundle}
    result = dict(continuation=continuation, scope=source.receipt, summary=source.summary,
                  observer=bundle.get("random_proposals"))
    if source.publisher is None:
        result.update(events=list(legacy(source)), credit=list(db.execute("SELECT * FROM solution_tags ORDER BY rowid")),
                      roots=list(db.execute("SELECT * FROM discovery_members ORDER BY rowid")))
    else:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        result.update(events=list(db.execute("SELECT * FROM historical_audits ORDER BY rowid"))
                      if "historical_audits" in names else [],
                      credit=list(db.execute("SELECT * FROM learning_use ORDER BY verdict")),
                      roots=source.publisher.verify(),
                      verdicts=list(db.execute("SELECT * FROM recipient_verdicts ORDER BY id")))
        for name in ("fitted_proposals", "fitted_evaluations", "recipient_sources", "membership_events",
                     "current_examples", "learning_entries", "learning_state", "attested_links",
                     "selection_history", "work_items", "work_flow", "work_load", "work_gaps",
                     "work_repair", "review_items", "review_jobs", "visible_order", "visible_delivery",
                     "verdict_conflicts", "qualification_changes", "original_rechecks", "verdict_supplements"):
            if name in names:
                result[name] = sorted(db.execute(f"SELECT * FROM {name}"), key=digest)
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
    total = sum(int(digest([period, k]), 16) for k in members)
    assert saved["template_digest"] == commitment == digest([period, len(members), total % 2**256])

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
