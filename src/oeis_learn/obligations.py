"""Single-publisher continuation storage for the native work scheduler.

A work ID identifies a demand under the caller's frozen input versions.
Spans are half-open ordinal ranges in that version. The opaque result objects
are ordered by their references in a manifest, even if a payload repeats.
The ledger stores only outstanding work. Evidence owns completed receipts.
"""

from dataclasses import dataclass, field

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


def _lease(snapshot):
    if snapshot is None:
        return None
    (work, versions, queue, spans, cursor, results), state = snapshot
    return Lease(work, versions, queue, tuple(spans), cursor, tuple(results), *state)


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

    def __init__(self, db, *, max_pending=4096, max_bytes=256 << 20, slice_limit=256, allowances=(1, 2, 4, 8)):
        self.db = db
        self.handoffs = None
        self.allowances = tuple(allowances)
        limits = (max_pending, max_bytes, slice_limit, *self.allowances)
        if (not self.allowances or any(type(n) is not int or not 0 < n < 1 << 63 for n in limits)
                or tuple(sorted(set(self.allowances))) != self.allowances):
            raise ValueError("expected positive limits and strictly increasing allowances")
        self.max_pending, self.max_bytes, self.slice_limit = max_pending, max_bytes, slice_limit
        self._settings = None
        with publication_transaction(self.db):
            tables = {name for name, in db.execute(
                "SELECT name FROM sqlite_schema WHERE name IN ('work_clock','work_items','work_flow')")}
            if "work_items" in tables and "work_clock" not in tables:
                raise ValueError("missing obligation clock")
            for statement in _SCHEMA:
                db.execute(statement)
            if "extra" not in {row[1] for row in db.execute("PRAGMA table_info(work_load)")}:
                db.execute("ALTER TABLE work_load ADD COLUMN extra INTEGER DEFAULT 0")
            for table, cost in (("work_pages", "length({}.data)"), ("work_gaps", "coalesce(length({}.cursor),0)")):
                for op, obj, sign in (("INSERT", "new", "+"), ("DELETE", "old", "-")):
                    charge = cost.format(obj)
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS charge_{table}_{op} AFTER {op} ON {table} BEGIN
                        UPDATE work_clock SET used=used{sign}{charge};
                        UPDATE work_load SET extra=extra{sign}{charge} WHERE id={obj}.work;
                        END""")
            # Early images predate per-owner reservations. Migrate them before
            # establishing the first flow baseline. Modern rows are verified
            # on open and must already agree with that baseline.
            if "work_items" in tables and "work_flow" not in tables:
                self._limits.backfill(db)
            for statement in _ACCOUNTING:
                db.execute(statement)

    def available(self):
        """Capacity that an operator can return to service beside active owners."""
        count, charge, _ = self._limits.active(self.db)
        return self.max_pending - count, self.max_bytes - charge

    def observe_waits(self, handoffs):
        self.handoffs = handoffs
        if handoffs is not None:
            # Monotonic stamps belong to this process. Exclude time spent offline.
            for work_id, in self.db.execute("SELECT id FROM work_items WHERE state='ready' AND queue!='maintenance'"):
                handoffs.check_ready(work_id)

    def _clock(self):
        return self.db.execute("SELECT tick,turn,used FROM work_clock").fetchone()

    def pending(self):
        return self.db.execute("SELECT count(*) FROM work_items").fetchone()[0]

    def draining(self):
        return self._limits.active(self.db)[2]

    def stats(self):
        now, _, used = self._clock()
        counts = dict(ready=0, leased=0, parked=0)
        oldest = now
        for state, count, born in self.db.execute("SELECT state,count(*),min(born) FROM work_items GROUP BY state"):
            counts[state] = count
            oldest = min(oldest, born)
        pending = sum(counts.values())
        runnable, charge, draining = self._limits.active(self.db)
        total = self.db.execute("SELECT coalesce(sum(bytes+extra),0) FROM work_load").fetchone()[0]
        added, removed, parked, reactivated, discarded = self.db.execute(
            "SELECT added,removed,parked,reactivated,discarded FROM work_flow").fetchone()
        repairs = self.db.execute("""SELECT count(*) FROM work_repair CROSS JOIN work_items
            WHERE state='parked' AND waiting>visited AND waiting<=through""").fetchone()[0]
        return dict(counts, pending=pending, bytes=used, oldest_age=now - oldest,
                    blocked=pending-runnable, blocked_bytes=total-charge, runnable=runnable, active_bytes=charge,
                    work_added=added, work_removed=removed, work_parked=parked, work_reactivated=reactivated,
                    work_discarded_parked=discarded, pending_repairs=repairs, draining=draining)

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
            self._forget_wait(work_id)

    def _forget_wait(self, work_id):
        if self.handoffs is not None:
            self.handoffs.check_waiting.pop(work_id, None)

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
        added = self._limits.submit(self.db, work_id, versions, tuple(spans), queue, cursor, tuple(results),
                                    execution_key, successor, allowance)
        if added and self.handoffs is not None and work_id not in self.handoffs.check_waiting:
            self._observe(work_id)
        return added

    def discard_ready(self, work_id):
        dropped = self._limits.discard_ready(self.db, work_id)
        if dropped:
            self._forget_wait(work_id)
        return dropped

    def claim(self, owner, *, review=False, only_review=None):
        if not isinstance(owner, str):
            raise ValueError("expected bounded worker identity")
        return _lease(self._limits.claim(self.db, owner, review, only_review))

    def yield_work(self, lease, *, cursor, spans=None, results=None, queue=None, reason="yielded"):
        self._limits.yield_work(self.db, lease, cursor, lease.spans if spans is None else tuple(spans),
                                None if results is None else tuple(results),
                                lease.queue if queue is None else queue, reason)
        self._observe(lease.work_id)

    def finish(self, lease):
        self._limits.finish(self.db, lease)
        self._forget_wait(lease.work_id)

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
        self._forget_wait(other_id)

    def update_load(self, key, pages, resolved, gaps, recipients, unresolved, reasons):
        self._limits.update_load(self.db, key, pages, resolved, gaps, recipients, unresolved, reasons)
