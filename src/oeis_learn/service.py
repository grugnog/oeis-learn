"""Bind native recipient turns to authenticated, immutable membership pages."""

from . import matching


def _cursors(rows):
    from .evaluation import pack

    return [(entry, depth, extent, pack(cursor)) for entry, depth, extent, cursor in rows]


def initialize(db, ledger, index, snapshot):
    """Rebuild disposable priority indexes on the publisher connection.

    Only a freshly installed, verified predecessor may need the old page
    cursor expanded. Existing v2 work never backfills missing recipients.
    A parked or partially repaired owner keeps the explicit gap traversal.
    """
    from .evaluation import address, unpack

    if not ledger._limits.service_start(db):
        return
    verified, owner = {}, None
    for key, queue in db.execute("""SELECT id,queue FROM work_items
            WHERE queue IN ('check','rare') AND length(id)=64 ORDER BY execution,born,id"""):
        lease = ledger.get(key)
        if len(lease.results) != 2:
            continue
        request, saved = lease.results
        if address(request).encode() != lease.versions:
            raise ValueError("damaged inherited check identity")
        payload, state = unpack(request), unpack(saved)
        if state.get("audit"):
            ledger._limits.service_open(db, key, payload["identity"], True, [], [])
            continue
        if queue != "check" or "after" in state or "visible" not in state:
            continue
        group = matching.reopen_group(index, snapshot, payload)
        # A page seal binds all members, the exact executable, projection
        # and policy. Reuse only identical bytes under that full identity,
        # independently of which proposal supplied the visible origin.
        if owner != group.identity:
            verified.clear()
            owner = group.identity
        active = set(state.get("active", ()))
        cursors = group.work.split_cursors(state["checkpoint"]) if active else []
        if {row[0] for row in cursors} != active:
            raise ValueError("incomplete inherited recipient cursor")
        first, offset = state.get("next", (0, 0))
        pages = []
        current = state.get("page") if active else None
        for page, data in db.execute("""SELECT page,data FROM work_pages WHERE work=?1 AND page>=?2
                UNION ALL SELECT page,data FROM work_pages WHERE work=?1 AND page=?3 AND page<?2
                ORDER BY page""", (key, first, current)):
            if data not in verified:
                entries, seal = unpack(data)
                group.work.open_membership(entries, seal)
                if len(verified) == 256:
                    verified.clear()
                verified[data] = entries
            entries = verified[data]
            members = [e for i, e in enumerate(entries)
                       if (page, i) >= (first, offset) or (page == state.get("page") and e in active)]
            if members:
                pages.append((page, members))
        blocked, = db.execute("SELECT count(*) FROM work_gaps WHERE work=?", (key,)).fetchone()
        if sum(len(members) for _, members in pages) + blocked != state["remaining"]:
            raise ValueError("incomplete inherited recipient schedule")
        ledger._limits.service_open(db, key, payload["identity"], False, pages, _cursors(cursors))


def open_turns(ledger, lease, reply):
    from .evaluation import unpack

    work = lease.work_id
    audit = reply.get("detach", False)
    if audit:
        ledger._limits.service_open(ledger.db, work, unpack(lease.results[0])["identity"], True, [], [])
    elif reply.get("opening"):
        # Guarded matches can have written their pages several turns ago.
        first, count = reply["opening"]
        pages = [(page, members) for page, members, _ in reply["pages"]]
        if not pages:
            pages = [(page, unpack(data)[0]) for page, data in ledger.db.execute(
                "SELECT page,data FROM work_pages WHERE work=? AND page>=? ORDER BY page", (work, first))]
        if sum(len(members) for _, members in pages) != count:
            raise ValueError("incomplete opened recipient schedule")
        ledger._limits.service_open(ledger.db, work, reply["publication"]["evaluation"], False, pages, [])


def assignment(reader, lease, owner, state):
    from .evaluation import unpack

    rows = list(reader.execute("""SELECT a.entry,r.page,r.cursor,a.decision IS NOT NULL AS selected
        FROM service_assignment a JOIN service_recipient r USING(work,entry)
        WHERE a.work=? AND a.epoch=? ORDER BY selected DESC,a.entry""", (lease.work_id, lease.epoch)))
    if not rows:
        if state.get("service"):
            raise ValueError("missing scheduled recipient")
        return None
    if not rows[0][3] or any(selected for *_, selected in rows[1:]):
        raise ValueError("invalid scheduled recipient")
    active = [row[0] for row in rows]
    cursors = [unpack(row[2]) for row in rows if row[2] is not None]
    if "service" not in state:
        # A predecessor's first post-transition lease. Preserve the original
        # work payload until this exact assignment commits successfully.
        state["service"], = reader.execute("SELECT count(*) FROM service_recipient WHERE work=?",
                                           (lease.work_id,)).fetchone()
        state["next"] = [state["pages"], 0]
    return active, rows[0][1], owner.merge_cursors(cursors) if cursors else None


def commit(ledger, lease, result):
    elapsed, beneficiaries, settled, pending = result
    ledger._limits.service_commit(ledger.db, lease, elapsed, beneficiaries, settled, _cursors(pending))


def summary(db):
    """Current gauges and sealed cumulative counters for the active writer."""
    row = db.execute("""SELECT c.turn,dispatched,oldest,charged_ns,
        (SELECT count(*) FROM screen_runnable),
        (SELECT ready FROM screen_capacity),
        (SELECT count(*) FROM screen_waiters),
        (SELECT count(*) FROM service_recipient),
        (SELECT count(*) FROM service_assignment),
        (SELECT count(*) FROM screen_runnable WHERE leased AND n>0),
        CASE WHEN EXISTS(SELECT 1 FROM work_items w
            WHERE w.state='ready' AND w.queue='check'
              AND EXISTS(SELECT 1 FROM service_recipient r WHERE r.work=w.id)
              AND NOT EXISTS(SELECT 1 FROM work_items h WHERE h.execution=w.execution AND h.state='leased'))
        THEN coalesce(c.tick-(SELECT r.waiting FROM service_recipient r INDEXED BY service_fifo
            CROSS JOIN work_items w ON w.id=r.work
            WHERE w.state='ready' AND w.queue='check' AND NOT EXISTS (
                SELECT 1 FROM work_items h WHERE h.execution=w.execution AND h.state='leased')
            ORDER BY r.waiting,r.work,r.entry LIMIT 1),0) ELSE 0 END
        FROM service_clock CROSS JOIN work_clock c""").fetchone()
    return dict(zip(("claims", "check_claims", "oldest_claims", "charged_ns",
                     "pending_executions", "ready_executions",
                     "pending_screen_waiters",
                     "pending_recipients", "assigned_recipients", "leased_peers",
                     "recipient_wait_ticks"), row, strict=True))
