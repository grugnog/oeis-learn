"""Independent, lossless small-fixture projection. Never used on an operator save."""

import hashlib
import json

import torch


def digest(value):
    def encode(item):
        if isinstance(item, torch.Tensor):
            raw = item.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
            return ["tensor", str(item.dtype), list(item.shape), hashlib.sha256(bytes(raw.tolist())).hexdigest()]
        if isinstance(item, bytes):
            return ["binary", item.hex()]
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
    result = dict(continuation=continuation, scope=source.receipt)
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
