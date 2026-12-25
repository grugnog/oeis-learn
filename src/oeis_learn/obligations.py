"""Single-publisher continuation storage for the native work scheduler.

A work ID identifies a demand under the caller's frozen input versions.
Spans are half-open ordinal ranges in that version. The opaque result objects
are ordered by their references in a manifest, even if a payload repeats.
The ledger stores only outstanding work. Evidence owns completed receipts.
"""

from itertools import chain
from dataclasses import dataclass, field, replace

from . import _native
from .compact import publication_transaction


StaleLease = _native.StaleLease
WorkPressure = _native.WorkPressure


@dataclass(frozen=True, slots=True)
class Lease:
    work_id: str
    versions: bytes
    queue: str
    spans: tuple[tuple[int, int], ...]
    cursor: int
    results: tuple[bytes, ...]
    owner: str | None
    state: str
    reason: str
    epoch: int
    attempt: int
    allowance: int
    limit: int
    age: int = field(compare=False)  # time passes while a worker holds this lease


@dataclass(frozen=True, slots=True)
class _Item:
    manifest: _native.Obligation
    size: int
    born: int
    waiting: int
    owner: str | None
    state: str
    reason: str
    epoch: int
    attempt: int
    allowance: int
    limit: int


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS work_clock(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), tick INTEGER NOT NULL,
        turn INTEGER NOT NULL, used INTEGER NOT NULL CHECK(used>=0)) STRICT""",
    "INSERT OR IGNORE INTO work_clock VALUES(1,0,0,0)",
    """CREATE TABLE IF NOT EXISTS work_items(
        id TEXT PRIMARY KEY, demand TEXT NOT NULL, execution BLOB NOT NULL,
        queue TEXT NOT NULL, manifest BLOB NOT NULL,
        born INTEGER NOT NULL, waiting INTEGER NOT NULL, owner TEXT,
        state TEXT NOT NULL CHECK(state IN ('ready','leased','parked')),
        reason TEXT NOT NULL, epoch INTEGER NOT NULL, attempt INTEGER NOT NULL,
        allowance INTEGER NOT NULL, slice_limit INTEGER NOT NULL,
        CHECK((state='leased')=(owner IS NOT NULL))) STRICT""",
    "CREATE UNIQUE INDEX IF NOT EXISTS work_lease ON work_items(execution) WHERE state='leased'",
    "CREATE INDEX IF NOT EXISTS work_demand ON work_items(demand)",
    "CREATE INDEX IF NOT EXISTS parked_items ON work_items(id) WHERE state='parked'",
    "CREATE INDEX IF NOT EXISTS checking_owner ON work_items(execution,born) WHERE state='ready' AND queue='check'",
    """CREATE TABLE IF NOT EXISTS work_load(
        id TEXT PRIMARY KEY, bytes INTEGER NOT NULL, recipients INTEGER NOT NULL DEFAULT 0,
        unresolved INTEGER NOT NULL DEFAULT 0, gaps TEXT NOT NULL DEFAULT '{}') STRICT""",
    """CREATE TRIGGER IF NOT EXISTS forget_load AFTER DELETE ON work_items BEGIN
         DELETE FROM work_load WHERE id=old.id;
       END""",
    """CREATE TABLE IF NOT EXISTS work_pages(
        work TEXT, page INTEGER, data BLOB, PRIMARY KEY(work,page)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS work_gaps(
        work TEXT, entry TEXT, page INTEGER, reason TEXT, cursor BLOB, PRIMARY KEY(work,entry)) WITHOUT ROWID""",
    """CREATE TRIGGER IF NOT EXISTS forget_pages AFTER DELETE ON work_items BEGIN
         DELETE FROM work_pages WHERE work=old.id;
         DELETE FROM work_gaps WHERE work=old.id;
       END""",
    "CREATE INDEX IF NOT EXISTS work_fifo ON work_items(waiting,id) WHERE state='ready'",
    "CREATE INDEX IF NOT EXISTS work_class ON work_items(queue,waiting,id) WHERE state='ready'",
    """CREATE TABLE IF NOT EXISTS work_objects(
        digest BLOB PRIMARY KEY, payload BLOB NOT NULL, pins INTEGER NOT NULL CHECK(pins>0)) STRICT""",
)


# work_clock.used measures distinct durable objects. Capacity instead
# reserves every active owner's full working set, including pins shared
# with suspended siblings. All deltas roll back with the lease transition.
_ACCOUNTING = (
    """CREATE TABLE IF NOT EXISTS work_flow(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        active INTEGER NOT NULL CHECK(active>=0), charge INTEGER NOT NULL CHECK(charge>=0),
        added INTEGER NOT NULL, removed INTEGER NOT NULL, parked INTEGER NOT NULL,
        reactivated INTEGER NOT NULL, discarded INTEGER NOT NULL) STRICT""",
    """INSERT OR IGNORE INTO work_flow
       SELECT 1,count(*),coalesce(sum(bytes+extra),0),0,0,0,0,0
       FROM work_items JOIN work_load USING(id) WHERE state!='parked'""",
    """CREATE TRIGGER IF NOT EXISTS admit_work AFTER INSERT ON work_items BEGIN
         UPDATE work_flow SET active=active+(new.state!='parked'),added=added+1;
       END""",
    """CREATE TRIGGER IF NOT EXISTS retire_work BEFORE DELETE ON work_items BEGIN
         UPDATE work_flow SET active=active-(old.state!='parked'),removed=removed+1,
           discarded=discarded+(old.state='parked'),
           charge=charge-CASE WHEN old.state='parked' THEN 0 ELSE
             (SELECT bytes+extra FROM work_load WHERE id=old.id) END;
       END""",
    """CREATE TRIGGER IF NOT EXISTS suspend_work AFTER UPDATE OF state ON work_items
       WHEN (new.state='parked')!=(old.state='parked') BEGIN
         UPDATE work_flow SET active=active+(old.state='parked')-(new.state='parked'),
           parked=parked+(new.state='parked'),reactivated=reactivated+(old.state='parked'),
           charge=charge+((old.state='parked')-(new.state='parked'))*(SELECT bytes+extra FROM work_load WHERE id=new.id);
       END""",
    """CREATE TRIGGER IF NOT EXISTS open_load AFTER INSERT ON work_load
       WHEN EXISTS(SELECT 1 FROM work_items WHERE id=new.id AND state!='parked') BEGIN
         UPDATE work_flow SET charge=charge+new.bytes+new.extra;
       END""",
    """CREATE TRIGGER IF NOT EXISTS resize_load AFTER UPDATE OF bytes,extra ON work_load
       WHEN EXISTS(SELECT 1 FROM work_items WHERE id=new.id AND state!='parked') BEGIN
         UPDATE work_flow SET charge=charge+new.bytes+new.extra-old.bytes-old.extra;
       END""",
    """CREATE INDEX IF NOT EXISTS live_queues ON work_items(queue,execution) WHERE state!='parked'""",
    """CREATE TABLE IF NOT EXISTS work_intake(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), prior INTEGER NOT NULL, next_turn INTEGER NOT NULL) STRICT""",
    """CREATE INDEX IF NOT EXISTS repair_order ON work_items(waiting,id) WHERE state='parked'""",
    """CREATE TABLE IF NOT EXISTS work_repair(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), through INTEGER NOT NULL,
        visited INTEGER NOT NULL, tiers INTEGER NOT NULL) STRICT""",
)


def _address(payload):
    content = _native.identity_bytes("obligation-result/v1", [payload])
    return bytes.fromhex(_native.identity_digest(content))


class WorkLedger:
    """Use the publisher's SQLite connection. Begin an outer transaction to
    combine transitions with evidence. A standalone operation is atomic too.
    Call recover() only when taking over a stopped publisher's outstanding work.

    Ages are logical publisher ticks. Durable bytes include encoded manifests
    and distinct pins, excluding SQLite overhead. Active capacity charges
    each runnable owner for its full set of pins, including shared ones.
    The slice limit caps cursor progress per claim. The evaluator supplies
    exact residual state, including any sparse work, in the result objects.
    """

    def __new__(cls, db, **limits):
        # Only the native owner may touch the live file. Standalone sqlite3
        # connections retain their existing savepoint and fixture semantics.
        if cls is WorkLedger and isinstance(db, _native.Store):
            return super().__new__(_LiveLedger)
        return super().__new__(cls)

    def __init__(self, db, *, max_pending=4096, max_bytes=256 << 20, slice_limit=256, allowances=(1, 2, 4, 8)):
        self.db = db
        self.handoffs = None
        self.allowances = tuple(allowances)
        limits = (max_pending, max_bytes, slice_limit, *self.allowances)
        if (not self.allowances or any(type(n) is not int or not 0 < n < 1 << 63 for n in limits)
                or tuple(sorted(set(self.allowances))) != self.allowances):
            raise ValueError("expected positive limits and strictly increasing allowances")
        self.max_pending, self.max_bytes, self.slice_limit = max_pending, max_bytes, slice_limit
        with publication_transaction(self.db):
            for statement in _SCHEMA:
                db.execute(statement)
            db.execute("PRAGMA recursive_triggers=ON")
            if "extra" not in {row[1] for row in db.execute("PRAGMA table_info(work_load)")}:
                db.execute("ALTER TABLE work_load ADD COLUMN extra INTEGER DEFAULT 0")
            for table, cost in (("work_pages", "length({}.data)"), ("work_gaps", "coalesce(length({}.cursor),0)")):
                for op, obj, sign in (("INSERT", "new", "+"), ("DELETE", "old", "-")):
                    charge = cost.format(obj)
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS charge_{table}_{op} AFTER {op} ON {table} BEGIN
                        UPDATE work_clock SET used=used{sign}{charge};
                        UPDATE work_load SET extra=extra{sign}{charge} WHERE id={obj}.work;
                        END""")
            for work_id, in db.execute("SELECT id FROM work_items EXCEPT SELECT id FROM work_load").fetchall():
                self._load_size(self._item(work_id).manifest)
            for statement in _ACCOUNTING:
                db.execute(statement)

    def _load_size(self, manifest):
        # A parked item reserves its own pins even when another owner shares them.
        # The dispatch and pin paths authenticate the content. Size accounting
        # can read SQLite's BLOB length without bringing each payload into Python.
        size = len(manifest.to_bytes())
        for ref in set(manifest.refs):
            row = self.db.execute("SELECT length(payload) FROM work_objects WHERE digest=?", (ref,)).fetchone()
            if row is None:
                raise ValueError("missing obligation result")
            size += 32 + row[0]
        self.db.execute("""INSERT INTO work_load(id,bytes) VALUES(?,?)
                        ON CONFLICT(id) DO UPDATE SET bytes=excluded.bytes""", (manifest.work_id, size))

    def _active(self):
        count, charge = self.db.execute("SELECT active,charge FROM work_flow").fetchone()
        # Only maintenance can be ready and operator-paused. Use its
        # partial queue index instead of walking the parked history.
        if self.db.execute("SELECT 1 FROM work_items WHERE state='ready' AND queue='maintenance' LIMIT 1").fetchone():
            if self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='review_runnable'").fetchone():
                paused, held = self.db.execute("""SELECT count(*),coalesce(sum(bytes+extra),0)
                    FROM work_items w JOIN work_load USING(id) WHERE state='ready' AND queue='maintenance'
                    AND NOT EXISTS(SELECT 1 FROM review_runnable WHERE work=w.id)""").fetchone()
                return count - paused, charge - held
        return count, charge

    def available(self):
        """Capacity that an operator can return to service beside active owners."""
        count, charge = self._active()
        return self.max_pending - count, self.max_bytes - charge

    def observe_waits(self, handoffs):
        self.handoffs = handoffs
        if handoffs is not None:
            # Monotonic stamps belong to this process. Exclude time spent offline.
            for work_id, in self.db.execute("SELECT id FROM work_items WHERE state='ready' AND queue!='maintenance'"):
                handoffs.check_ready(work_id)

    def _clock(self):
        return self.db.execute("SELECT tick,turn,used FROM work_clock").fetchone()

    def _tick(self, claim=False):
        return self.db.execute("UPDATE work_clock SET tick=tick+1,turn=turn+? RETURNING tick", (claim,)).fetchone()[0]

    def ready_training(self):
        # The lease index admits only one worker per execution. Count that
        # capacity once even if a common program has many pending proposals.
        return self.db.execute("""SELECT count(DISTINCT execution) FROM work_items w
            WHERE state='ready' AND queue!='maintenance' AND NOT EXISTS(
                SELECT 1 FROM work_items l WHERE l.execution=w.execution AND l.state='leased')""").fetchone()[0]

    def fresh_pending(self):
        return self.db.execute("""SELECT 1 FROM work_items w WHERE state!='parked' AND queue='fresh'
            AND (state='leased' OR (state='ready' AND NOT EXISTS(
                SELECT 1 FROM work_items l WHERE l.execution=w.execution AND l.state='leased')))
            LIMIT 1""").fetchone() is not None

    def record_intake(self, admitted):
        # One slow check must not prevent new fits forever. When saturated,
        # allow another batch once this intake has been offset by retirements
        # or the pool has issued one round of claims for the active owners.
        count, _ = self._active()
        self.db.execute("INSERT OR REPLACE INTO work_intake VALUES(1,?,?)",
                        (count - admitted, self._clock()[1] + count))

    def awaiting_service(self):
        prior = self.db.execute("SELECT prior,next_turn FROM work_intake").fetchone()
        return bool(prior and self._clock()[1] < prior[1] and self._active()[0] > prior[0])

    def pending(self):
        return self.db.execute("SELECT count(*) FROM work_items").fetchone()[0]

    def _draining(self, pending, used):
        # Reserve headroom for the successor of an admitted evaluation.
        return pending >= self.max_pending or 4 * used >= 3 * self.max_bytes

    def draining(self):
        return self._draining(*self._active())

    def stats(self):
        now, _, used = self._clock()
        counts = dict(ready=0, leased=0, parked=0)
        oldest = now
        for state, count, born in self.db.execute("SELECT state,count(*),min(born) FROM work_items GROUP BY state"):
            counts[state] = count
            oldest = min(oldest, born)
        pending = sum(counts.values())
        runnable, charge = self._active()
        total = self.db.execute("SELECT coalesce(sum(bytes+extra),0) FROM work_load").fetchone()[0]
        added, removed, parked, reactivated, discarded = self.db.execute(
            "SELECT added,removed,parked,reactivated,discarded FROM work_flow").fetchone()
        repairs = self.db.execute("""SELECT count(*) FROM work_repair CROSS JOIN work_items
            WHERE state='parked' AND waiting>visited AND waiting<=through""").fetchone()[0]
        return dict(counts, pending=pending, bytes=used, oldest_age=now - oldest,
                    blocked=pending-runnable, blocked_bytes=total-charge, runnable=runnable, active_bytes=charge,
                    work_added=added, work_removed=removed, work_parked=parked, work_reactivated=reactivated,
                    work_discarded_parked=discarded, pending_repairs=repairs, draining=self._draining(runnable, charge))

    def _item(self, work_id):
        row = self.db.execute("""SELECT demand,queue,manifest,execution,born,waiting,owner,state,reason,
                                 epoch,attempt,allowance,slice_limit FROM work_items WHERE id=?""",
                              (work_id,)).fetchone()
        if row is None:
            return None
        manifest = _native.Obligation.restore(row[2])
        if (not manifest.refs or (manifest.work_id, manifest.demand, manifest.queue, manifest.refs[0])
                != (work_id, row[0], row[1], row[3])):
            raise ValueError("mismatched obligation manifest")
        return _Item(manifest, len(row[2]), *row[4:])

    def _payloads(self, results):
        refs, values, used = [], {}, 0
        for payload in results:
            if not isinstance(payload, bytes):
                raise TypeError("expected opaque result bytes")
            if len(payload) > self.max_bytes or 32 * (len(refs) + 1) > self.max_bytes:
                raise WorkPressure("work result exceeds storage budget")
            key = _address(payload)
            if key not in values:
                used += 32 + len(payload)
                if used > self.max_bytes:
                    raise WorkPressure("result objects exceed storage budget")
            if values.setdefault(key, payload) != payload:
                raise ValueError("conflicting result bytes")
            refs.append(key)
        return refs, values

    def _read(self, key):
        row = self.db.execute("SELECT payload FROM work_objects WHERE digest=?", (key,)).fetchone()
        if row is None or _address(row[0]) != key:
            raise ValueError("missing or corrupt obligation result")
        return row[0]

    def _snapshot(self, item):
        manifest = item.manifest
        refs = manifest.refs
        payloads = {key: self._read(key) for key in set(refs)}
        return Lease(manifest.work_id, manifest.versions, manifest.queue, tuple(manifest.spans),
                     manifest.cursor, tuple(payloads[key] for key in refs[1:]), item.owner, item.state,
                     item.reason, item.epoch, item.attempt, item.allowance, item.limit, self._clock()[0] - item.born)

    def get(self, work_id):
        item = self._item(work_id)
        return self._snapshot(item) if item else None

    def _owned(self, lease):
        item = self._item(lease.work_id)
        if not item or item.state != "leased" or item.epoch != lease.epoch or self._snapshot(item) != lease:
            raise StaleLease(f"stale lease for {lease.work_id!r} owner={lease.owner!r} epoch={lease.epoch}")
        return item

    def _pins(self, before, after, values):
        """Pin once per consuming manifest. Never accept an address hit as equality."""
        delta = 0
        for key in before - after:
            removed = self.db.execute("DELETE FROM work_objects WHERE digest=? AND pins=1 RETURNING length(payload)",
                                      (key,)).fetchone()
            if removed:
                delta -= 32 + removed[0]
            elif not self.db.execute("UPDATE work_objects SET pins=pins-1 WHERE digest=?", (key,)).rowcount:
                raise ValueError("missing obligation result")
        for key in (after - before) | values.keys():
            row = self.db.execute("SELECT payload FROM work_objects WHERE digest=?", (key,)).fetchone()
            if not row:
                if key not in values or key in before:
                    raise ValueError("missing obligation result")
                self.db.execute("INSERT INTO work_objects VALUES(?,?,1)", (key, values[key]))
                delta += 32 + len(values[key])
                continue
            if (key in values and row[0] != values[key]) or _address(row[0]) != key:
                raise ValueError("conflicting result bytes")
            if key not in before:
                self.db.execute("UPDATE work_objects SET pins=pins+1 WHERE digest=?", (key,))
        return delta

    def check_storage(self):
        if self._active()[1] > self.max_bytes:
            raise WorkPressure("work store full, retain the previous owner")

    def _store(self, old, new, values=None):
        before = set(old.manifest.refs) if old else set()
        after = set(new.manifest.refs) if new else set()
        delta = self._pins(before, after, values or {}) - (old.size if old else 0)
        if new is None:
            self.db.execute("DELETE FROM work_items WHERE id=?", (old.manifest.work_id,))
        else:
            manifest = new.manifest
            encoded = manifest.to_bytes()
            delta += len(encoded)
            self.db.execute("""INSERT INTO work_items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET queue=excluded.queue, manifest=excluded.manifest,
                waiting=excluded.waiting, owner=excluded.owner, state=excluded.state,
                reason=excluded.reason, epoch=excluded.epoch, attempt=excluded.attempt,
                allowance=excluded.allowance, slice_limit=excluded.slice_limit""",
                (manifest.work_id, manifest.demand, manifest.refs[0], manifest.queue, encoded,
                 new.born, new.waiting, new.owner,
                 new.state, new.reason, new.epoch, new.attempt, new.allowance, new.limit))
        if new and (not old or old.manifest.refs != new.manifest.refs or old.size != len(encoded)):
            self._load_size(new.manifest)
        if delta:
            self.db.execute("UPDATE work_clock SET used=used+?", (delta,))
        if new and new.state != "parked" and (not old or old.state == "parked" or old.manifest is not new.manifest):
            self.check_storage()

        if self.handoffs is not None:
            if new and new.state == "ready" and new.manifest.queue != "maintenance":
                if old is None or old.state != "ready":
                    self.handoffs.check_ready(new.manifest.work_id)
            elif not new or new.state != "leased":
                self.handoffs.check_waiting.pop((old or new).manifest.work_id, None)

    def _demand(self, work_id):
        return self.db.execute("SELECT id FROM work_items WHERE demand=? LIMIT 1", (work_id,)).fetchone()

    def submit(self, work_id, versions, spans, *, queue="fresh", cursor=0, results=(), execution_key=None, successor=False, allowance=None):
        """Coalesce equal requests. False means the full request was already admitted."""
        # Reference zero pins the exact execution identity across origin
        # batches, splits and yields. Keep it out of the worker payload.
        if execution_key is None:
            execution = _native.identity_bytes("work-id/v1", [work_id.encode()])
        elif not isinstance(execution_key, bytes) or not execution_key:
            raise ValueError("expected opaque execution identity")
        else:
            execution = _native.identity_bytes("work-execution/v1", [execution_key])
        refs, values = self._payloads(chain((execution,), results))
        request = _native.Obligation(work_id, versions, queue, cursor, list(spans), refs)
        with publication_transaction(self.db):
            existing = self._demand(work_id)
            old = self._item(existing[0] if existing else work_id)
            if old:
                if old.manifest.refs[0] != refs[0]:
                    raise ValueError("incompatible execution key")
                if old.manifest.contains(request):
                    for key in set(old.manifest.refs) & values.keys():
                        if self._read(key) != values[key]:
                            raise ValueError("conflicting result bytes")
                    if not old.attempt and len(refs) > 1 and old.manifest.refs != refs:
                        raise ValueError("conflicting initial result references")
                    return False
                if old.attempt or old.manifest.work_id != work_id or self.db.execute(
                        "SELECT 1 FROM work_items WHERE demand=? AND id!=?", (work_id, work_id)).fetchone():
                    raise WorkPressure("drain prior slices before extending their scope")
                # The root can be pristine even when a split child has already
                # finished. Only an unsplit scope may accept a larger request.
                manifest = old.manifest
                complete = _native.Obligation(work_id, versions, manifest.queue, manifest.cursor,
                                              manifest.spans, manifest.refs)
                if complete.to_bytes() != manifest.to_bytes():
                    raise WorkPressure("drain the remaining split before extending its scope")
                self._store(old, replace(old, manifest=manifest.combine(request)), values)
            else:
                if not successor and self.draining():
                    raise WorkPressure("drain outstanding work before intake")
                if allowance is not None and (not successor or allowance not in self.allowances):
                    raise ValueError("invalid successor allowance")
                now = self._tick()
                self._store(None, _Item(request, 0, now, now, None, "ready", "submitted", 0, 0,
                                        allowance or self.allowances[0], self.slice_limit), values)
            return True

    def _transition(self, item, event, owner=None):
        previous = (item.state, item.reason, item.epoch, item.attempt, item.allowance)
        now = self._tick(event == "claim")
        state, reason, epoch, attempt, allowance = _native.work_transition(previous, event, now, self.allowances)
        if epoch == item.epoch:
            return item
        return replace(item, state=state, reason=reason, epoch=epoch, attempt=attempt, allowance=allowance,
                       waiting=now, owner=owner, limit=item.limit if event == "claim" else self.slice_limit)

    def discard_ready(self, work_id):
        with publication_transaction(self.db):
            item = self._item(work_id)
            if item and item.manifest.queue == "maintenance" and item.state != "leased":
                self._store(item, None)
                return True
        return False

    def claim(self, owner, *, review=False, only_review=None):
        if not isinstance(owner, str) or not 0 < len(owner.encode()) <= 256:
            raise ValueError("expected bounded worker identity")
        with publication_transaction(self.db):
            queue = _native.reserved_queue(self._clock()[1])
            # Skip blocked siblings using the same partial unique index which
            # enforces single ownership. Unused reservations serve the oldest.
            query = """SELECT id FROM work_items AS w WHERE state='ready'
                       AND NOT EXISTS(SELECT 1 FROM work_items AS other
                                      WHERE other.execution=w.execution AND other.state='leased')
                       AND (w.queue!='check' OR NOT EXISTS(
                            SELECT 1 FROM work_items o WHERE o.execution=w.execution
                            AND o.queue='check' AND o.state='ready' AND o.born<w.born))"""
            args = ()
            if review:
                active = "SELECT i.work FROM review_runnable i WHERE 1"
                if only_review:
                    query += " AND w.id IN (" + active + " AND i.id=?)"
                    args = (only_review,)
                else:
                    query += " AND (w.queue!='maintenance' OR w.id IN (" + active + "))"
            order = " ORDER BY waiting,id LIMIT 1"
            row = queue and self.db.execute(query + " AND queue=?" + order, (*args, queue)).fetchone()
            if not row:
                row = self.db.execute(query + order, args).fetchone()
            if not row:
                return None
            item = self._item(row[0])
            claimed = self._transition(item, "claim", owner)
            self._store(item, claimed)
            return self._snapshot(claimed)

    def yield_work(self, lease, *, cursor, spans=None, results=None, queue=None, reason="yielded"):
        if reason not in ("yielded", "exhausted", "missing_source", "paused"):
            raise ValueError("invalid yield reason")
        with publication_transaction(self.db):
            item = self._owned(lease)
            refs, values = item.manifest.refs, {}
            if results is not None:
                updated, values = self._payloads(results)
                refs = [refs[0], *updated]
            manifest = item.manifest.continued(cursor, item.limit, lease.queue if queue is None else queue,
                                               lease.spans if spans is None else list(spans), refs)
            new = self._transition(item, reason)
            self._store(item, replace(new, manifest=manifest), values)

    def finish(self, lease):
        with publication_transaction(self.db):
            self._store(self._owned(lease), None)

    def interrupt(self, lease):
        with publication_transaction(self.db):
            item = self._owned(lease)
            self._store(item, self._transition(item, "interrupted"))

    def failed(self, lease, reason):
        """Shrink a failed handoff. A full store needs repair at the same cursor."""
        with publication_transaction(self.db):
            item = self._owned(lease)
            retry = self._transition(item, "interrupted")
            if reason == "execution_full":
                self._store(item, replace(retry, state="parked", reason=reason))
                return
            if item.limit == 1 and item.attempt > 1:
                retry = replace(retry, state="parked")
            self._store(item, replace(retry, reason=reason, limit=max(1, item.limit // 2)))

    def recover(self):
        """Invalidate outstanding epochs before redispatch, retaining committed cursors."""
        with publication_transaction(self.db):
            rows = self.db.execute("SELECT id FROM work_items WHERE state='leased' ORDER BY epoch,id").fetchall()
            for (work_id,) in rows:
                item = self._item(work_id)
                self._store(item, self._transition(item, "interrupted"))
            return len(rows)

    def request_repair(self, extra_tiers):
        """Freeze one explicit repair pass, including its budget, across saves."""
        if extra_tiers not in range(4):
            raise ValueError("invalid extra fuel tiers")
        with publication_transaction(self.db):
            # A parked transition receives a new, unique clock tick. Work
            # parked again during this pass is beyond the frozen watermark.
            self.db.execute("INSERT OR REPLACE INTO work_repair VALUES(1,?,-1,?)",
                            (self._clock()[0], extra_tiers))
            total = self.db.execute("SELECT count(*) FROM work_items WHERE state='parked'").fetchone()[0]
            self.refill_repair()
            return total

    def refill_repair(self):
        """Return at most one additional owner to service per claim."""
        if not self.db.execute("SELECT 1 FROM work_repair").fetchone():
            return
        with publication_transaction(self.db):
            while not self.draining():
                row = self.db.execute("""SELECT id,waiting,tiers FROM work_repair CROSS JOIN work_items
                        WHERE state='parked' AND waiting>visited AND waiting<=through
                        ORDER BY waiting,id LIMIT 1""").fetchone()
                if row is None:
                    self.db.execute("DELETE FROM work_repair")
                    return
                key, tick, tiers = row
                try:
                    activated = self.activate(key, extra_tiers=tiers)
                except WorkPressure:
                    # A busy pool can release its reservation on the next
                    # reply. An oversized owner stays parked for repair.
                    if self._active()[0]:
                        return
                    activated = False
                self.db.execute("UPDATE work_repair SET visited=?", (tick,))
                if activated:
                    return

    def activate(self, work_id, *, extra_tiers=None):
        with publication_transaction(self.db):
            item = self._item(work_id)
            if not item or item.state != "parked":
                return False
            new = self._transition(item, "activate")
            if new.state == "parked":
                return False
            if extra_tiers is not None:
                if extra_tiers not in range(4):
                    raise ValueError("invalid extra fuel tiers")
                new = replace(new, allowance=max(item.allowance, 1 << extra_tiers))
            self._store(item, new)
            return True

    def _ready(self, work_id):
        item = self._item(work_id)
        if not item or item.state != "ready":
            raise StaleLease(f"obligation {work_id!r} is not ready")
        return item

    def split(self, work_id, child_id, count):
        """Keep count ordinals here and move the rest into a ready sibling."""
        with publication_transaction(self.db):
            item = self._ready(work_id)
            if self._item(child_id) or self._demand(child_id):
                raise ValueError("work ID already in use")
            if self._active()[0] >= self.max_pending:
                raise WorkPressure("drain work before splitting")
            left, right = item.manifest.partition(child_id, count)
            self._store(item, replace(item, manifest=left))
            self._store(None, replace(item, manifest=right))

    def merge(self, work_id, other_id):
        with publication_transaction(self.db):
            item, other = self._ready(work_id), self._ready(other_id)
            if work_id == other_id or (item.attempt, item.allowance) != (other.attempt, other.allowance):
                raise ValueError("incompatible obligation attempts")
            merged = item.manifest.combine(other.manifest)
            self._store(other, None)
            self._store(item, replace(item, manifest=merged, waiting=min(item.waiting, other.waiting)))


def _lease(snapshot):
    if snapshot is None:
        return None
    (work, versions, queue, spans, cursor, results), state = snapshot
    return Lease(work, versions, queue, tuple(spans), cursor, tuple(results), *state)


class _LiveLedger(WorkLedger):
    """Translate only boundary values. Rust owns all live transitions."""

    _settings = None
    _adaptive = False

    @property
    def _limits(self):
        # Restarts and explicit operator actions may change these settings.
        settings = self.max_pending, self.max_bytes, self.slice_limit, self.allowances
        if self._settings != settings:
            self._policy = _native.WorkLimits(*settings)
            self._settings = settings
        return self._policy

    def _observe(self, work_id):
        if self.handoffs is None or work_id is None:
            return
        row = self.db.execute("SELECT state,queue FROM work_items WHERE id=?", (work_id,)).fetchone()
        if row and row[0] == "ready" and row[1] != "maintenance":
            self.handoffs.check_ready(work_id)
        else:
            self.handoffs.check_waiting.pop(work_id, None)

    def _active(self):
        return self._limits.active(self.db)

    def ready_training(self):
        return self._limits.ready_training(self.db)

    def fresh_pending(self):
        return self._limits.fresh_pending(self.db)

    def record_intake(self, admitted):
        self._limits.record_intake(self.db, admitted)

    def awaiting_service(self):
        return self._limits.awaiting_service(self.db)

    def training_room(self, idle, queued, refill):
        return self._limits.training_room(self.db, idle, queued, refill)

    def get(self, work_id):
        return _lease(self._limits.get(self.db, work_id))

    def submit(self, work_id, versions, spans, *, queue="fresh", cursor=0, results=(),
               execution_key=None, successor=False, allowance=None):
        if execution_key is not None and not isinstance(execution_key, bytes):
            raise ValueError("expected opaque execution identity")
        added = self._limits.submit(self.db, work_id, versions, list(spans), queue, cursor, list(results),
                                    execution_key, successor, allowance)
        if added:
            self._observe(work_id)
        return added

    def discard_ready(self, work_id):
        dropped = self._limits.discard_ready(self.db, work_id)
        if dropped:
            self._observe(work_id)
        return dropped

    def claim(self, owner, *, review=False, only_review=None):
        if not isinstance(owner, str):
            raise ValueError("expected bounded worker identity")
        return _lease(self._limits.claim(self.db, owner, review, only_review))

    def yield_work(self, lease, *, cursor, spans=None, results=None, queue=None, reason="yielded", positions=0):
        policy = (positions,) if self._adaptive else ()
        self._limits.yield_work(self.db, lease, cursor, lease.spans if spans is None else list(spans),
                                None if results is None else list(results),
                                lease.queue if queue is None else queue, reason, *policy)
        self._observe(lease.work_id)

    def finish(self, lease):
        self._limits.finish(self.db, lease)
        self._observe(lease.work_id)

    def interrupt(self, lease):
        self._limits.interrupt(self.db, lease, None)
        self._observe(lease.work_id)

    def failed(self, lease, reason):
        self._limits.interrupt(self.db, lease, reason)
        self._observe(lease.work_id)

    def recover(self):
        ids = self._limits.recover(self.db)
        if self.handoffs is not None:
            for work_id in ids:
                self._observe(work_id)
        return len(ids)

    def request_repair(self, extra_tiers):
        if extra_tiers not in range(4):
            raise ValueError("invalid extra fuel tiers")
        total, activated = self._limits.request_repair(self.db, extra_tiers)
        self._observe(activated)
        return total

    def refill_repair(self):
        self._observe(self._limits.refill_repair(self.db))

    def activate(self, work_id, *, extra_tiers=None):
        if extra_tiers is not None and extra_tiers not in range(4):
            raise ValueError("invalid extra fuel tiers")
        activated = self._limits.activate(self.db, work_id, extra_tiers)
        if activated:
            self._observe(work_id)
        return activated

    def split(self, work_id, child_id, count):
        self._limits.split(self.db, work_id, child_id, count)
        self._observe(child_id)

    def merge(self, work_id, other_id):
        self._limits.merge(self.db, work_id, other_id)
        self._observe(other_id)

    def update_load(self, key, pages, resolved, gaps, recipients, unresolved, reasons):
        self._limits.update_load(self.db, key, pages, resolved, gaps, recipients, unresolved, reasons)
