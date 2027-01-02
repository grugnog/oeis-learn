"""Durable visible partitions and occurrence joins inside the writer transaction."""

from dataclasses import replace
import zlib

from . import rewrite, rewrite_failures
from .compact import publication_transaction
from .obligations import WorkPressure
from .publication import prepare


def _entries(request):
    return sorted({p["prompt"]["entry"] for p in request["proposals"]})


def _link(session, group, request):
    # Keep each admission separate. Sorting two batches together could
    # change the first supporting occurrence.
    link = replace(group, proposals=tuple(request["proposals"]))
    session.publisher.publish(prepare(link, {}, epoch=request["epoch"]))


def _founder(session, group, owner):
    from .evaluation import unpack

    lease = session.ledger.get(owner)
    if not lease:
        raise ValueError("missing unsealed screen owner")
    request = unpack(lease.results[0])
    first = request["proposals"][0]["id"]
    if not session.db.execute("SELECT 1 FROM fitted_proposals WHERE id=?", (first,)).fetchone():
        _link(session, group, request)
    return lease.state


def admit(session, group, payload):
    """Select exactly one universal owner. Return physical work admitted."""
    from .evaluation import address, pack, unpack

    db = session.db
    common = session.share_screens and payload.get("direct") and not payload["probes"]
    evaluation = payload["identity"]
    row = None
    if common:
        row = db.execute("""SELECT identity,requested,certificate,owner FROM screen_roots
                            WHERE evaluation=?""", (evaluation,)).fetchone()
        if row:
            if zlib.decompress(row[0]) != group.identity:
                raise ValueError("screen identity collision")
            if rewrite_failures.affected_selection(db, payload["proposals"]):
                common = False
                row = None
    entries = _entries(payload)
    if row:
        certificate = unpack(row[2]) if row[2] else None
        covered = certificate["origins"] if certificate else unpack(row[1])
        missing = sorted(set(entries).difference(covered))
        payload["origins_only"] = missing
    request = pack(payload)
    work = address(request)
    if row:
        session.count(screen_attachments=len(payload["proposals"]))
        parked = not certificate and _founder(session, group, row[3]) == "parked"
        _link(session, group, payload)
        session._reserve_visible(work, request)
        if not missing:
            for proposal in payload["proposals"]:
                if rewrite.changed(proposal):
                    db.execute("INSERT INTO rewrite_decisions VALUES(?, 'unchecked', '{}')",
                               (proposal["id"],))
                    session.count(**{"rewrite.training.selection_unchecked": 1})
            if certificate and certificate["complete"]:
                _deliver(session, work, evaluation, {})
                return 0
        # Save each request across suspension and partial corrections.
        order, = db.execute("SELECT rowid FROM proposals_seen WHERE id=?",
                            (payload["proposals"][0]["id"],)).fetchone()
        waiter = dict(request=payload, order=order, scores=None if missing else {}, done=not missing,
                      offset=0, sent=[])
        db.execute("INSERT INTO screen_waiters VALUES(?,?,?)", (work, evaluation, pack(waiter)))
        if parked:
            session._cancel_visible(work, unfinished=True)
        if not missing:
            if certificate:
                _notify(session, work, evaluation, waiter, certificate)
            return 0
        session.count(origin_jobs=1)
    elif common:
        db.execute("INSERT INTO screen_roots VALUES(?,?,?,?,NULL)",
                   (evaluation, work, zlib.compress(group.identity, 1), pack(entries)))
        session.count(screen_owners=1)
    session.ledger.submit(work, work.encode(), [(0, len(missing) if row else session.snapshot["coverage"]["available"])],
                          results=(request,), execution_key=group.identity)
    if not row:
        session._reserve_visible(work, request)
    return 1


def _deliver(session, work, evaluation, origins):
    session._store_visible(work, {"screen": evaluation, "origins": origins})


def _waiter(session, work, state):
    from .evaluation import pack

    session.db.execute("UPDATE screen_waiters SET origins=? WHERE work=?", (pack(state), work))


def _notify(session, work, key, state, proof):
    """Publish newly settled feedback and retain both independent gap owners."""
    from .evaluation import pack, unpack

    db = session.db
    if state["scores"] is None or proof is None:
        _waiter(session, work, state)
        return
    active = db.execute("SELECT delta FROM visible_order WHERE work=?", (work,)).fetchone()
    ready = proof["complete"] and state["done"]
    if active and ready and not state.get("released"):
        _deliver(session, work, key, state["scores"])
    else:
        # A repair before consumption replaces the pending interval. After
        # consumption start at the first undelivered hit.
        scores = {**proof["origins"], **state["scores"]}
        fresh = {e: scores[e] for e in _entries(state["request"]) if e in scores and e not in state["sent"]}
        first, end = state["offset"], len(proof["survivors"])
        if active and active[0]:
            pending = unpack(active[0])
            first = pending["interval"][0]
            fresh.update(pending["origins"])
        if active or not state.get("released") or fresh or first < end:
            delta = dict(screen=key, origins=fresh, interval=[first, end], complete=ready,
                         **{k: proof[k] for k in ("spans", "unresolved", "excluded")})
            if active:
                session._store_visible(work, delta)
            else:
                # A suspended occurrence no longer pins the FIFO. If its
                # repair does not fit, leave it durable for the next page.
                try:
                    with publication_transaction(db):
                        session._reserve_visible(work, pack(state["request"]), repair=True)
                        session._store_visible(work, delta)
                except WorkPressure:
                    state["deferred"] = True
                    _waiter(session, work, state)
                    session._repaired_screens = True
                    return
            state.update(offset=end, released=True, sent=sorted(set(state["sent"]) | fresh.keys()))
            state.pop("deferred", None)
    if ready:
        db.execute("DELETE FROM screen_waiters WHERE work=?", (work,))
    else:
        _waiter(session, work, state)


def suspended(session, work):
    """A parked reader cannot leave an unfillable reservation at the FIFO head."""
    db = session.db
    for key, in list(db.execute("""SELECT w.work FROM screen_roots r JOIN screen_waiters w USING(evaluation)
            WHERE r.owner=? AND r.certificate IS NULL""", (work,))):
        session._cancel_visible(key, unfinished=True)
    session._cancel_visible(work, unfinished=True)


def origin(session, work, delta):
    """Keep a joining origin's independent cursor through any number of retries."""
    from .evaluation import unpack

    row = session.db.execute("""SELECT w.evaluation,w.origins,r.certificate FROM screen_waiters w
                             JOIN screen_roots r USING(evaluation) WHERE w.work=?""", (work,)).fetchone()
    if not row:
        return False
    key, raw, proof = row
    state = unpack(raw)
    state.update(scores={**(state["scores"] or {}), **delta["origins"]}, done=delta["complete"])
    _notify(session, work, key, state, unpack(proof) if proof else None)
    return True


def settle(session, work, delta):
    """Maintain append-only hit order so pending references remain immutable."""
    from .evaluation import pack, unpack

    db = session.db
    row = db.execute("SELECT evaluation,certificate FROM screen_roots WHERE owner=?", (work,)).fetchone()
    if not row:
        return
    evaluation, previous = row
    hits = delta["survivors"]
    origins = delta["origins"].copy()
    prior = unpack(previous) if previous is not None else {}
    if prior:
        hits = prior["survivors"] + sorted(set(hits).difference(prior["survivors"]))
        origins.update(prior["origins"])
    if (len(hits) != len(set(hits)) or len(hits) + delta["excluded"] + delta["unresolved"]
            != session.snapshot["coverage"]["available"]
            or sum(end-first for _, first, end in delta["spans"]) != delta["unresolved"]):
        raise ValueError("invalid visible partition")
    proof = {k: delta[k] for k in ("excluded", "unresolved", "spans", "complete")}
    proof.update(origins=origins, survivors=hits)
    if "base_survivors" in delta or "base_survivors" in prior:
        # A later repair may close the final exclusion without adding
        # any hits. Keep the base permissions of earlier matches.
        base = prior.get("base_survivors", prior.get("survivors", ()))
        proof["base_survivors"] = sorted(set(base) | set(delta.get("base_survivors", delta["survivors"])))
    db.execute("UPDATE screen_roots SET certificate=? WHERE evaluation=?", (pack(proof), evaluation))
    waiting = [(key, unpack(raw)) for key, raw in db.execute(
        "SELECT work,origins FROM screen_waiters WHERE evaluation=?", (evaluation,))]
    for key, state in sorted(waiting, key=lambda pair: pair[1]["order"]):
        _notify(session, key, evaluation, state, proof)


def refill(session):
    """Only a repaired fan-out larger than one FIFO needs another page."""
    from .evaluation import unpack

    if getattr(session, "_repaired_screens", None) is False:
        return
    db = session.db
    pending = [(work, key, state) for work, key, raw in db.execute(
        "SELECT work,evaluation,origins FROM screen_waiters") if (state := unpack(raw)).get("deferred")]
    if not pending:
        session._repaired_screens = False
        return
    with publication_transaction(db):
        for work, key, state in sorted(pending, key=lambda row: row[2]["order"]):
            raw, = db.execute("SELECT certificate FROM screen_roots WHERE evaluation=?", (key,)).fetchone()
            _notify(session, work, key, state, unpack(raw))
            if state.get("deferred"):
                break


def expand(db, request, delta):
    from .evaluation import unpack

    key = delta.get("screen")
    if key is None:
        return delta
    row = db.execute("SELECT certificate FROM screen_roots WHERE evaluation=?", (key,)).fetchone()
    if key != request["identity"] or not row or not row[0]:
        raise ValueError("missing visible partition")
    proof = unpack(row[0])
    if "interval" in delta:
        first, end = delta["interval"]
        if not 0 <= first <= end <= len(proof["survivors"]):
            raise ValueError("damaged visible delivery interval")
        proof.update({k: delta[k] for k in ("origins", "complete", "spans", "unresolved", "excluded")})
        proof["survivors"] = sorted(proof["survivors"][first:end])
        if "base_survivors" in proof:
            proof["base_survivors"] = sorted(set(proof["base_survivors"]).intersection(proof["survivors"]))
    else:
        scores = proof["origins"]
        scores.update(delta["origins"])
        proof.update(origins={e: scores[e] for e in _entries(request) if e in scores},
                     survivors=sorted(proof["survivors"]))
    proof.update(reused_set=True, new_calls=0, calls=0)
    return proof
