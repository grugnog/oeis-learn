"""Maintenance is explicit. Only the training publisher may advance a review cursor."""

from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from . import _native, matching, rewrite_failures
from .compact import publication_transaction
from .evaluation import CurrentArchive, address, group_payload, pack
from .obligations import WorkPressure
from .migration_io import locked_directory
from .state import RecoveryPoints, RecoveryUnavailable
from .tested import encode

OPERATIONS = ("qualify", "simplify", "both")
ENROLL_PAGE = 64
CHECKPOINT_SLICES = 32
REPAIRS = "original-rechecks"
EMPTY = (0, 0, 0, 0)


class _Mailbox(sqlite3.Connection):
    """Hold a shared directory lock even before requests.sqlite exists."""

    def close(self):
        try:
            super().close()
        finally:
            self.locks.close()


def controls(root):
    with ExitStack() as locks:
        locks.enter_context(locked_directory(root, shared=True))
        path = Path(root) / "requests.sqlite"
        if path.is_symlink() or path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError("indirect review mailbox")
        db = sqlite3.connect(path, isolation_level=None, factory=_Mailbox)
        db.locks = locks.pop_all()
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS requests(
            id TEXT PRIMARY KEY, catalog TEXT, snapshot TEXT, operation TEXT, scope TEXT, requested TEXT,
            workers INTEGER, budget INTEGER, created REAL, report TEXT);
        CREATE TABLE IF NOT EXISTS request_scope(id TEXT PRIMARY KEY, generation INTEGER, digest TEXT, through TEXT);
    """)
    except BaseException:
        db.close()
        raise
    db.row_factory = sqlite3.Row
    return db


def exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone() is not None


def watermark(db):
    return tuple(_native.review_watermark(db))


def index_history(db, *, temporary=False):
    _native.review_index(db, temporary=temporary)


def sources(db, operation, after=EMPTY, *, through=None):
    """Read-only preview streams the same bounded pages used by enrollment."""
    through = through or watermark(db)
    cursor = None
    while True:
        page, cursor = _native.review_page(db, operation, after, through, ENROLL_PAGE, cursor)
        yield from page
        if cursor is None:
            break


def review_identity(config, epoch, operation):
    return address(encode([config["snapshot"], epoch, config, operation]))


def _scope_digest(record, identity, through):
    return address(encode([record["work"], record["generation"], identity, through]))


def preview(state, catalog, operation):
    if operation not in OPERATIONS:
        raise ValueError("unknown review operation")
    points = RecoveryPoints(state)
    snapshot = matching.read_projection(Path(state) / "prompts")
    root = Path(catalog)
    with points._select() as (saved, publisher, warnings, _):
        if (snapshot["revision"] != _native.CatalogReader(str(root)).revision
                or snapshot["inventory"] != matching._digest(root / "inventory.sqlite")
                or snapshot["snapshot"] != saved["inputs"]["configuration"]["snapshot"]):
            raise ValueError("activate this catalog before reviewing it")
        db = publisher.db
        available = unavailable = 0
        epoch, = db.execute("SELECT epoch FROM discovery_epoch").fetchone()
        identity = review_identity(saved["inputs"]["configuration"], epoch, operation)
        history = exists(db, "review_history")
        through = watermark(db)
        if through[0] and not exists(db, "audit_order"):
            index_history(db, temporary=True)
        for source, _, status in sources(db, operation, through=through):
            if history and db.execute("SELECT 1 FROM review_history WHERE receipt=?",
                                      (address(encode([identity, source])),)).fetchone():
                continue
            if status in ("unavailable", "quarantined"):
                unavailable += 1
            else:
                available += 1
        return dict(recovery_warnings=warnings, operation=operation, snapshot=snapshot["snapshot"], generation=saved["generation"],
                    cursor=None, through=through, stale=available, unavailable=unavailable,
                    eligible=db.execute("SELECT count(DISTINCT entry) FROM current_examples").fetchone()[0],
                    digest=_scope_digest(saved, identity, through))


def request(db, identity, root, snapshot, operation, scope, workers, budget, *, inputs=None):
    if operation not in OPERATIONS or scope not in ("once", "follow"):
        raise ValueError("invalid maintenance operation or scope")
    if min(workers, budget) <= 0:
        raise ValueError("review limits must be positive")
    with publication_transaction(db):
        db.execute("INSERT INTO requests VALUES(?,?,?,?,?,'running',?,?,?,NULL)",
                   (identity, str(Path(root).resolve()), snapshot, operation, scope, workers, budget, time.time()))
        if inputs is not None:
            db.execute("INSERT INTO request_scope VALUES(?,?,?,?)",
                       (identity, inputs["generation"], inputs["digest"], json.dumps(inputs["through"])))


def _scope_available(session, identity, generation, digest, through):
    """Authenticate the pinned image and its place on the restored branch."""
    if generation > session.generation:
        return False
    points = session.points
    try:
        # A mailbox digest is reproducible by any writer of that database.
        # Bind the entire requested cut to the actual rows of the sealed image.
        with points._select(generation, require_learner=False) as (pin, publisher, _, _):
            if digest != _scope_digest(pin, identity, through) or tuple(through) != watermark(publisher.db):
                return False
            # Recovery can skip a damaged generation, then reuse its rowids
            # under a higher generation. Follow content-addressed parents only.
            current, work = points.head["generation"], points.head["work"]
            for marker in points._records():
                if current == generation:
                    return work == pin["work"]
                if int(marker.name[:16]) != current:
                    continue
                row = points._marker(marker)
                if row["work"] != work:
                    return False
                parent, work = row["parent"]
                if not generation <= parent < current:
                    return False
                current = parent
    except RecoveryUnavailable:
        raise
    except (ValueError, KeyError, TypeError, FileNotFoundError):
        # Only a missing or inconsistent input can invalidate a review.
        # A transient read error must roll back the tick and allow a retry.
        return False
    return False


def status(row):
    return dict(json.loads(row["report"] or '{"state":"submitted"}'), requested=row["requested"],
                id=row["id"], scope=row["scope"], operation=row["operation"],
                workers=row["workers"], budget=row["budget"], age_seconds=max(0, time.time()-row["created"]))


def command(action, state, *, catalog=None, operation="both", scope="once", identity=None,
            workers=None, budget=None):
    if action == "preview":
        return preview(state, catalog, operation)
    if not Path(state).is_dir():
        raise ValueError("unknown training state")
    with closing(controls(state)) as db:
        if action == "start":
            inputs = preview(state, catalog, operation)
            identity = uuid4().hex
            request(db, identity, catalog, inputs["snapshot"], operation, scope,
                    1 if workers is None else workers, 64 << 20 if budget is None else budget, inputs=inputs)
        elif action in ("pause", "resume", "cancel"):
            if identity == REPAIRS and action != "resume":
                raise ValueError("required original repairs cannot be canceled or paused")
            if any(n is not None and n <= 0 for n in (workers, budget)):
                raise ValueError("review limits must be positive")
            effective = {"pause": "paused", "resume": "running", "cancel": "canceled"}[action]
            db.execute("""UPDATE requests SET requested=?,workers=coalesce(?,workers),
                           budget=coalesce(?,budget) WHERE id=? AND requested!='canceled'""",
                       (effective, workers, budget, identity))
        elif action != "status":
            raise ValueError("unknown review action")
        row = db.execute("SELECT * FROM requests WHERE id=?", (identity,)).fetchone()
        if row is None:
            raise ValueError("unknown review")
        if action == "status":
            return committed_status(state, row)
    try:
        session = CurrentArchive(row["catalog"], state)
    except BlockingIOError:
        return committed_status(state, row)
    with session:
        service = Service(session)
        # Isolate the check worker. Use the training transport watchdog and
        # interrupted-lease handling without making any training proposals.
        from .workers import Workers
        with ExitStack() as resources:
            pool = None
            steps = 0
            deadline = time.monotonic() + 30
            while True:
                started = service.tick(only=identity)
                lease = session.claim("offline", only_review=identity)
                if lease is not None:
                    if pool is None:
                        pool = Workers(str(session.catalog), fast_workers=1, solver_workers=1, check_workers=1)
                        resources.callback(pool.close)
                    pool.submit("evaluation", session.job(lease))
                    pool.dispatch_checks()
                    while pool.depth():
                        for _, job, result, error in pool.poll(0.1):
                            session.complete(job, result, error)
                        pool.dispatch_checks()
                steps += 1
                finished = session.storage_blocked or (lease is None and not started and identity not in service.scanning)
                if finished or steps >= CHECKPOINT_SLICES or time.monotonic() >= deadline:
                    checkpoint(session)
                    if finished:
                        return service.report(identity)
                    steps = 0
                    deadline = time.monotonic() + 30


def checkpoint(session):
    from . import attribution, qualification, state

    session.refresh()
    saved = session.saved
    progress = dict(saved["summary"], solved_full=session.full, solved_short=session.short,
                    sequences_solved=len(session.entry_ids), verified_structures=session.verified_structures,
                    reserved_terms_verified=session.reserved)
    progress.update(qualification.current_progress(session.db, session.stats()))
    progress.update(session.rewrite_settings(), rewrite_checks=session.rewrite_report())
    progress["current_discovery"] = attribution.CurrentDiscovery(session.db).report()
    progress["first_verified_entry"] = session.entry_ids[0] if session.entry_ids else None
    progress = state.timed_summary(progress, progress.get("elapsed_seconds", 0))
    if hasattr(session, "service"):
        progress["reviews"] = [session.service.report(job) for job, in session.db.execute(
            "SELECT id FROM review_jobs WHERE state!='complete'")]
    bundle = saved["bundle"]
    # Review changes the work image and summary. Keep the restored learner
    # segment unless withdrawal also changed pending draw sizes.
    unchanged = True
    if search := bundle.get("pending_search"):
        draws = search.get("pending_training_examples", [])
        sizes = state.reconcile_draws(draws, len(session.entry_ids))
        unchanged = sizes == (draws if isinstance(draws, list) else [draws] if draws else [])
        if not unchanged:
            search["pending_training_examples"] = sizes
    session.publish(bundle, progress, lambda: progress.get("elapsed_seconds", 0), reuse_learner=unchanged)


def committed_status(root, row):
    """The control database is a mailbox. Recover reports from the sealed pair."""
    points = RecoveryPoints(root)
    if not points.has_publication():
        return status(dict(row, report=None))
    with points._select() as (saved, publisher, warnings, _):
        db = publisher.db
        result = status(dict(row, report=None))
        if exists(db, "review_jobs"):
            result.update(summary(db, row) or {})
        if "input_generation" not in result:
            with closing(controls(root)) as mailbox:
                pin = mailbox.execute("SELECT generation,digest,through FROM request_scope WHERE id=?",
                                      (row["id"],)).fetchone()
                if pin:
                    result.update(input_generation=pin[0], input_digest=pin[1], through=json.loads(pin[2]))
        result["generation"] = saved["generation"]
        result["recovery_warnings"] = warnings
        return result


def summary(db, row):
    job = row["id"]
    info = db.execute("SELECT state FROM review_jobs WHERE id=?", (job,)).fetchone()
    if info is None:
        return None
    counts = dict(db.execute("SELECT key,n FROM review_totals WHERE id=?", (job,)))
    cost = dict(db.execute("SELECT key,n FROM review_usage WHERE id=?", (job,)))
    latest = (db.execute("SELECT number,receipt FROM review_last WHERE id=?", (job,)).fetchone()
              if exists(db, "review_last") else None)
    if latest is None:
        latest = db.execute("""SELECT number,receipt FROM review_items WHERE id=? AND state='done'
                               ORDER BY number DESC LIMIT 1""", (job,)).fetchone()
    space, parked, leased = db.execute("""SELECT coalesce(sum(i.reserved),0),
        count(*) FILTER(WHERE w.state='parked'),count(*) FILTER(WHERE w.state='leased')
        FROM review_items i JOIN work_items w ON w.id=i.work WHERE i.id=? AND i.state='sent'""", (job,)).fetchone()
    report = dict(state=info[0], cursor=latest[0] if latest else None, completed=counts.get("done", 0),
                  last_commit=latest[1] if latest else None, active=leased,
                  stage=row["operation"] if info[0]=="running" else info[0], cost=cost,
                  remaining=counts.get("queued", 0) + counts.get("sent", 0),
                  unavailable=counts.get("unavailable", 0) + parked, stale=counts.get("stale", 0),
                  reserved=space, blocked=parked, waiting=None)
    if parked:
        gaps = dict(db.execute("""SELECT w.reason,count(*) FROM review_items i
            JOIN work_items w ON w.id=i.work WHERE i.id=? AND i.state='sent'
            AND w.state='parked' AND w.reason!='paused' GROUP BY w.reason""", (job,)))
        if exists(db, "work_load"):
            for reason, n in db.execute("""SELECT g.key,sum(g.value) FROM review_items i
                JOIN work_items w ON w.id=i.work JOIN work_load l ON l.id=w.id JOIN json_each(l.gaps) g
                WHERE i.id=? AND i.state='sent' AND w.state='parked' GROUP BY g.key""", (job,)):
                gaps[reason] = gaps.get(reason, 0) + n
        if exists(db, "work_gaps"):
            for reason, n in db.execute("""SELECT g.reason,count(*) FROM review_items i
                JOIN work_items w ON w.id=i.work JOIN work_gaps g ON g.work=w.id
                WHERE i.id=? AND i.state='sent' AND w.state='parked' GROUP BY g.reason""", (job,)):
                gaps[reason] = gaps.get(reason, 0) + n
        report["failures"] = gaps
    if exists(db, "review_scans"):
        scan = db.execute("""SELECT generation,digest,through,cursor,waiting FROM review_scans
                             WHERE id=?""", (job,)).fetchone()
        if scan:
            report.update(input_generation=scan[0], input_digest=scan[1], through=json.loads(scan[2]),
                          enrolling=bool(scan[3]), waiting=scan[4])
    return report


class Service:
    """Advance a review cursor atomically with its proof or refusal."""

    def __init__(self, session):
        self.session, self.db = session, session.db
        self.inbox = controls(session.root)
        session._resources.callback(self.inbox.close)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS review_jobs(id TEXT PRIMARY KEY, input TEXT, state TEXT);
            CREATE TABLE IF NOT EXISTS review_runnable(id TEXT,work TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS review_turn(id TEXT PRIMARY KEY,entry TEXT,due INTEGER);
            CREATE TABLE IF NOT EXISTS review_totals(
                id TEXT,key TEXT,n INTEGER NOT NULL,PRIMARY KEY(id,key));
            CREATE TABLE IF NOT EXISTS review_usage(
                id TEXT,key TEXT,n INTEGER NOT NULL,PRIMARY KEY(id,key));
            CREATE TABLE IF NOT EXISTS review_items(
                id TEXT, number INTEGER, source TEXT, entry TEXT, receipt TEXT, state TEXT, work TEXT UNIQUE,
                reserved INTEGER DEFAULT 0, PRIMARY KEY(id,number));
            CREATE INDEX IF NOT EXISTS review_ready ON review_items(id,state,number);
            CREATE INDEX IF NOT EXISTS review_by_entry ON review_items(id,entry,number) WHERE state='queued';
            CREATE INDEX IF NOT EXISTS review_sent ON review_items(id) WHERE state='sent';
            CREATE TRIGGER IF NOT EXISTS enroll_review AFTER INSERT ON review_items BEGIN
                INSERT INTO review_totals VALUES(NEW.id,NEW.state,1)
                    ON CONFLICT(id,key) DO UPDATE SET n=n+1;
            END;
            CREATE TRIGGER IF NOT EXISTS advance_review AFTER UPDATE OF state ON review_items
                WHEN NEW.state!=OLD.state BEGIN
                UPDATE review_totals SET n=n-1 WHERE id=OLD.id AND key=OLD.state;
                INSERT INTO review_totals VALUES(NEW.id,NEW.state,1)
                    ON CONFLICT(id,key) DO UPDATE SET n=n+1;
            END;
            CREATE TABLE IF NOT EXISTS review_history(
                receipt TEXT PRIMARY KEY, source TEXT, operation TEXT, data BLOB);
            CREATE INDEX IF NOT EXISTS review_receipts ON review_items(receipt,state);
            CREATE TABLE IF NOT EXISTS review_scans(
                id TEXT PRIMARY KEY, generation INTEGER, digest TEXT, through TEXT, cursor TEXT,
                previous TEXT, next_number INTEGER, waiting TEXT, rotate INTEGER DEFAULT -1);
            CREATE TABLE IF NOT EXISTS review_last(
                id TEXT PRIMARY KEY, number INTEGER, receipt TEXT);
            CREATE TRIGGER IF NOT EXISTS latest_review AFTER UPDATE OF state ON review_items
                WHEN NEW.state='done' AND OLD.state!='done' BEGIN
                INSERT INTO review_last VALUES(NEW.id,NEW.number,NEW.receipt)
                    ON CONFLICT(id) DO UPDATE SET number=excluded.number,receipt=excluded.receipt;
            END;
            CREATE TABLE IF NOT EXISTS review_settled(
                receipt TEXT, entry TEXT, verdict TEXT, PRIMARY KEY(receipt,entry));
        """)
        session.service = self
        self.scanning = set()
        self.drained = set()
        self.bound = set()

    def _check_request(self, row):
        if row is None:
            raise ValueError("missing review request")
        job = row["id"]
        if (row["operation"] not in OPERATIONS or row["scope"] not in ("once", "follow")
                or row["requested"] not in ("running", "paused", "canceled")
                or any(type(row[k]) is not int or row[k] <= 0 for k in ("workers", "budget"))
                or job == REPAIRS and (row["operation"], row["scope"], row["requested"]) !=
                ("both", "follow", "running")):
            raise ValueError("invalid review request")
        if row["snapshot"] != self.session.snapshot["snapshot"]:
            raise ValueError("changed maintenance inputs")
        identity = review_identity(self.session.configuration, self.session.publisher.epoch, row["operation"])
        prior = self.db.execute("SELECT input FROM review_jobs WHERE id=?", (job,)).fetchone()
        if prior and prior[0] != identity:
            raise ValueError("review belongs to an older policy epoch")
        return identity, prior

    def _enrollment_scope(self, row, identity):
        """Bind an external request once. A follow scan advances its own cut."""
        job = row["id"]
        scan = self.db.execute("SELECT generation,digest,through FROM review_scans WHERE id=?",
                               (job,)).fetchone()
        pin = None
        if not scan or job not in self.bound:
            pin = self.inbox.execute("SELECT generation,digest,through FROM request_scope WHERE id=?",
                                     (job,)).fetchone()
            if pin and (not scan or row["scope"] == "once"):
                generation, digest, through = pin
                if ((scan and scan != tuple(pin)) or not _scope_available(
                        self.session, identity, generation, digest, json.loads(through))):
                    self.db.execute("UPDATE review_jobs SET state='unavailable' WHERE id=?", (job,))
                    self.db.execute("""INSERT INTO review_scans(id,generation,digest,through,waiting)
                        VALUES(?,?,?,?,'generation') ON CONFLICT(id) DO UPDATE SET waiting='generation'""",
                        (job, generation, digest, through))
                    self.db.execute("DELETE FROM review_runnable WHERE id=?", (job,))
                    return None
            self.bound.add(job)
        if scan or pin:
            generation, digest, through = scan or pin
            return generation, digest, tuple(json.loads(through))
        generation, through = self.session.admission_generation, watermark(self.db)
        return generation, address(encode([generation, identity, through])), through

    def enroll(self, row, draining=False):
        job = row["id"]
        identity, prior = self._check_request(row)
        if not prior:
            self.db.execute("INSERT INTO review_jobs VALUES(?,?,'running')", (job, identity))
        if row["requested"] != "running":
            return
        scope = self._enrollment_scope(row, identity)
        if scope is None:
            return
        follow = row["scope"] == "follow" and (not draining or job not in self.drained or job == REPAIRS)
        if _native.review_enroll(self.db, job, row["operation"], identity,
                                 scope, follow, ENROLL_PAGE):
            self.scanning.add(job)
        elif draining:
            self.drained.add(job)

    def account(self, job, counts, number=None):
        if number is not None:
            job = self._owner(job, number)[0]
        self.db.executemany("""INSERT INTO review_usage VALUES(?,?,?)
            ON CONFLICT(id,key) DO UPDATE SET n=n+excluded.n""",
            ((job, k, counts.get(k, 0)) for k in ("slices", "guest_calls", "pairs", "fuel", "reused",
                                                 "comparison_positions", "visible_comparison_positions")))

    def report(self, job):
        row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
        return dict(status(dict(row, report=None)), **(summary(self.db, row) or {}))

    def checkpoint_reports(self):
        # Bind status to the captured cut before subsequent jobs advance.
        return [(job, self.report(job)) for job, in self.db.execute("SELECT id FROM review_jobs")]

    def committed(self, generation, reports=None):
        # Status also reads the sealed image directly, so a crash between
        # publishing the commit marker and updating this mailbox is harmless.
        if reports is None:
            reports = self.checkpoint_reports()
        for job, report in reports:
            text = json.dumps(dict(report, generation=generation))
            self.inbox.execute("UPDATE requests SET report=? WHERE id=?", (text, job))

    def _input(self, source):
        """Resolve exactly one historical audit or one linked, active origin."""
        if source.startswith("revoked/"):
            proposal = source.split("/")[1]
            saved = self.db.execute("SELECT data FROM original_rechecks WHERE proposal=? AND NOT completed",
                                    (proposal,)).fetchone()
            if not saved:
                return None
            attempt = json.loads(saved[0])
            history = attempt["rewrite"]
            return dict(binding=history["original"], history=history, attempt=attempt)
        reader = getattr(getattr(self.session, "points", None), "evidence", None)
        if source.startswith("current/"):
            # Earlier verdict-only leases cannot identify an original.
            # Never substitute whichever proposal happens to be current.
            parts = source.split("/")
            if len(parts) != 3:
                return None
            _, verdict, proposal = parts
            bindings, offers, _ = self.db.publication_tables()
            saved = self.db.execute(f"""SELECT e.binding,p.data,
                (SELECT history FROM selection_history WHERE proposal=?2) FROM current_support c
                JOIN recipient_verdicts v ON v.id=c.verdict
                JOIN {bindings} e ON e.id=v.evaluation
                JOIN {offers} p ON p.evaluation=v.evaluation
                WHERE c.verdict=+?1 AND p.id=+?2
                AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)""",
                (verdict, proposal)).fetchone()
            if not saved:
                return None
            attempt = json.loads(saved[1])
            from .retained import selection_history

            binding = json.loads(saved[0])
            history = selection_history(saved[2], proposal, reader, binding=binding) if saved[2] else attempt["rewrite"]
            # A qualification-only review may carry an earlier selection.
            # Check that dependency again when publishing a pending lease.
            if rewrite_failures.blocked(self.db, history):
                return None
            return dict(binding=binding, history=history, attempt=attempt, verdict=verdict)
        from .historical_audit import for_review

        saved = for_review(self.db, reader, source)
        if saved is None:
            return None
        data, verdict = saved
        if data.get("revoked") or rewrite_failures.blocked(self.db, data.get("history")):
            return None
        if verdict:
            if not self.db.execute("SELECT 1 FROM current_support WHERE verdict=?", (verdict,)).fetchone():
                return None
            data["verdict"] = verdict
        return data

    def activate(self, row, item, space):
        from .migration import provenance

        number, source, entry, receipt = item
        op = row["operation"]
        revoked = source.startswith("revoked/")
        data = self._input(source)
        if data is None:
            self.finish(row["id"], number, {}, "stale")
            return True
        selected = data["binding"]
        history = data.get("history")
        if op != "qualify" and not (history and history.get("original")):
            self.finish(row["id"], number, {}, "unavailable")
            return True
        original = selected if op == "qualify" else history["original"]
        # A changed source can retain a verified prefix with direct
        # attempts. Resume only under its recorded verification policy.
        checkpoint = data.get("checkpoint")
        grants = json.loads(checkpoint)[1]["pending"][entry].get("grants") if checkpoint else None
        policy = grants[-1]["grants"][-1]["policy"] if grants else self.session.configuration["policy"]
        batch = matching.FittedBatch(self.session.index, self.session.snapshot,
                    policy=policy, rules=() if revoked or op == "qualify" else self.session.rules)
        origin, version, attempted = provenance(data, self.session.index, entry)
        # A canceled comparison remains replayable. Only its surviving
        # subscribers may continue this exact proposal and its proof.
        dependency = address(encode(data))
        proposal = batch.register(run=f"review/{row['id']}/{receipt}/{dependency}", cursor=number, entry=attempted,
                      origin=origin, model_version=version, solver="review", policy=op, rng_ref=receipt,
                      structure=original["structure"], assignment=original["assignment"], executable=original["executable"])
        group, = batch.start()
        if op == "simplify" and group.binding == original:
            self.finish(row["id"], number, dict(staged=group.binding), "done")
            return True
        target = dict(job=row["id"], number=number, entry=entry, generation=self.session.publisher.generation,
                      receipt=receipt, source=source, dependency=dependency, stage_only=op == "simplify",
                      checkpoint=checkpoint if group.binding == selected else None,
                      universal=revoked or group.binding != selected)
        request = dict(group_payload(group, group.proposals), review=target,
                       compare=op in ("simplify", "both") and not revoked,
                       epoch=self.session.publisher.epoch)
        if grants:
            request["direct_fuel"] = True
        payload = pack(request)
        size = len(payload)
        if size > space:
            return False
        work = address(payload)
        self.session.ledger.submit(work, work.encode(), [(0, 1)], queue="maintenance",
                                   results=(payload,), execution_key=group.identity)
        if op == "qualify":
            self.db.execute("INSERT OR REPLACE INTO selection_history VALUES(?,?)",
                            (proposal, encode(history).decode()))
        self.db.execute("UPDATE review_items SET state='sent',work=?,reserved=? WHERE id=? AND number=?",
                        (work, size, row["id"], number))
        return True

    def replace_work(self, previous, replacement, cost):
        self.db.execute("DELETE FROM review_runnable WHERE work=?", (previous,))
        self.db.execute("UPDATE review_items SET work=?,reserved=? WHERE work=?", (replacement, cost, previous))

    def _owner(self, job, number):
        # A shared lease may outlive its initiating job. Transferring its
        # reservation leaves the frozen worker payload and cursor intact.
        receipt, source = self.db.execute("SELECT receipt,source FROM review_items WHERE id=? AND number=?",
                                         (job, number)).fetchone()
        owner = self.db.execute("""SELECT id,number,work FROM review_items
                                WHERE receipt=? AND state='sent'""", (receipt,)).fetchone()
        return (*(owner or (job, number, None)), receipt, source)

    def progress(self, target, receipts, *, status):
        job, number, work, receipt, _ = self._owner(target["job"], target["number"])
        self.db.execute("""INSERT OR REPLACE INTO review_turn
            SELECT id,entry,? FROM review_items WHERE id=? AND number=?""", (status == "ready", job, number))
        self.db.executemany("INSERT OR IGNORE INTO review_settled VALUES(?,?,?)",
                            ((receipt, e, verdict) for e, verdict in receipts.items()))
        if status == "finished":
            settled = dict(self.db.execute("SELECT entry,verdict FROM review_settled WHERE receipt=?", (receipt,)))
            self.finish(job, number, settled, "done")
        else:
            # The unsettled remainder, including a parked job, retains its
            # ownership until repair or explicit cancellation.
            lease = self.session.ledger.get(work)
            extra, = self.db.execute("SELECT extra FROM work_load WHERE id=?", (work,)).fetchone()
            self.replace_work(work, work, sum(map(len, lease.results)) + extra)

    def _subscribers(self, ids, intent):
        selected = []
        for job, in ids:
            row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
            self._check_request(row)
            if row["requested"] == intent:
                selected.append(job)
        return selected

    def finish(self, job, number, evidence, status):
        job, number, _, receipt, source = self._owner(job, number)
        row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
        self._check_request(row)
        if status == "stale":
            if row["requested"] == "canceled":
                status = "canceled"
            elif self._input(source) is not None:
                # The input was replaced but still needs checking. Re-read it
                # on a later tick, preserving independent completed evidence.
                status = "queued"
        canceled, data = [], b""
        if status in ("done", "stale"):
            subscribers = self.db.execute("SELECT id FROM review_items WHERE receipt=? AND state='queued'",
                                          (receipt,))
            canceled = self._subscribers(subscribers, "canceled")
            data = pack(evidence)
        _native.review_finish(self.db, (job, number), row["operation"], status, data, canceled)

    def valid(self, target):
        job, number, work, receipt, source = self._owner(target["job"], target["number"])
        if not work or target.get("receipt", receipt) != receipt:
            return False
        row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
        self._check_request(row)
        if row["requested"] == "canceled":
            # The cancellation can arrive between tick and publication.
            # An uncanceled subscriber still owns the same active proof.
            self._suspend(row)
            successor, _, remaining, _, _ = self._owner(job, number)
            if not remaining or successor == job:
                return False
        if self.db.execute("SELECT 1 FROM review_history WHERE receipt=?", (receipt,)).fetchone():
            return False
        # Unrelated admissions (including a second binding for this entry)
        # cannot invalidate an immutable proof. Check this specific input.
        data = self._input(source)
        return data is not None and ("dependency" not in target or target["dependency"] == address(encode(data)))

    def _price(self, row):
        ledger = self.session.ledger
        return _native.review_price(self.db, row["id"], row["requested"] == "running",
                                    (row["workers"], row["budget"]), (ledger.max_pending, ledger.max_bytes))

    def before_claim(self, only=None):
        """Re-price against in-flight work and live operator limits before every lease."""
        jobs = [job for job, in self.db.execute(
            """SELECT DISTINCT i.id FROM review_items i JOIN review_jobs j ON i.id=j.id
               WHERE i.state='sent' AND j.state='running'""") if not only or only == job]
        for job in jobs:
            row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
            with publication_transaction(self.db):
                self._check_request(row)
                if row["requested"] == "running" and job not in self.bound:
                    self.enroll(row)
                    if job not in self.bound:
                        continue
                if row["requested"] == "running" and self.db.execute(
                        "SELECT 1 FROM review_turn WHERE id=? AND due", (job,)).fetchone():
                    self._schedule(row)
                    continue
                _, _, waiting = self._price(row)
                if waiting:
                    self.db.execute("UPDATE review_scans SET waiting=? WHERE id=?", (waiting, job))

    def _suspend(self, row):
        job = row["id"]
        canceled = row["requested"] == "canceled"
        subscribers = self.db.execute("""SELECT DISTINCT other.id
            FROM review_items owner JOIN review_items other ON other.receipt=owner.receipt
            WHERE owner.id=? AND owner.state='sent' AND other.state='queued'""", (job,))
        running = self._subscribers(subscribers, "running")
        for work, number in _native.review_transfer(self.db, job, canceled, running):
            if self.session.ledger.discard_ready(work):
                self.finish(job, number, {}, "canceled")

    def _schedule(self, row):
        job = row["id"]
        slots, space, items = _native.review_candidates(
            self.db, job, (row["workers"], row["budget"]), ENROLL_PAGE)
        waiting = "space" if space < 0 else None
        started = 0
        if items:
            for item in items:
                number, _, _, receipt = item
                self.db.execute("UPDATE review_scans SET rotate=? WHERE id=?", (number, job))
                if self.db.execute("SELECT 1 FROM review_history WHERE receipt=?", (receipt,)).fetchone():
                    self.db.execute("UPDATE review_items SET state='done' WHERE id=? AND number=?", (job, number))
                    continue
                if self.db.execute("SELECT 1 FROM review_items WHERE receipt=? AND state='sent'", (receipt,)).fetchone():
                    waiting = waiting or "coalesced"
                    continue
                try:
                    if not self.activate(row, item, space):
                        waiting = "space"
                        continue
                except WorkPressure:
                    waiting = "queue"
                    break
                except (ValueError, KeyError, TypeError):
                    self.finish(job, number, {}, "unavailable")
                started += 1
                if started >= slots:
                    break
                space -= self.db.execute("SELECT reserved FROM review_items WHERE id=? AND number=?",
                                         (job, number)).fetchone()[0]
            if (len(items) == ENROLL_PAGE and not started and waiting != "queue"
                    and self.db.execute("""SELECT 1 FROM review_items
                            WHERE id=? AND state='queued' AND number>? LIMIT 1""",
                            (job, items[-1][0])).fetchone()):
                self.scanning.add(job)
        _, _, dispatch = self._price(row)
        self.db.execute("UPDATE review_scans SET waiting=? WHERE id=?", (waiting or dispatch, job))
        if job not in self.scanning and not self.db.execute("""SELECT 1 FROM review_items
                WHERE id=? AND state IN ('queued','sent') LIMIT 1""", (job,)).fetchone():
            state = "complete" if row["scope"] == "once" else "following"
            self.db.execute("UPDATE review_jobs SET state=? WHERE id=?", (state, job))
        return started

    def tick(self, only=None, *, draining=False):
        started = 0
        self.scanning.clear()
        if (self.db.execute("SELECT 1 FROM original_rechecks WHERE NOT completed LIMIT 1").fetchone()
                and not self.inbox.execute("SELECT 1 FROM requests WHERE id=?", (REPAIRS,)).fetchone()):
            request(self.inbox, REPAIRS, self.session.catalog, self.session.snapshot["snapshot"],
                    "both", "follow", 1, 64 << 20)
        for row in self.inbox.execute("SELECT * FROM requests ORDER BY created"):
            job = row["id"]
            if only and only != job:
                continue
            if self.db.execute("SELECT 1 FROM review_jobs WHERE id=? AND state='complete'", (job,)).fetchone():
                continue
            with publication_transaction(self.db):
                if self.db.execute("SELECT 1 FROM review_scans WHERE id=? AND waiting='generation'",
                                   (job,)).fetchone():
                    if row["requested"] == "canceled":
                        self._suspend(row)
                        self.db.execute("UPDATE review_jobs SET state='canceled' WHERE id=?", (job,))
                    continue
                self.enroll(row, draining)
                if self.db.execute("SELECT 1 FROM review_jobs WHERE id=? AND state='unavailable'", (job,)).fetchone():
                    continue
                self.db.execute("UPDATE review_jobs SET state=? WHERE id=? AND state!='complete'",
                                (row["requested"], job))
                if row["requested"] == "running":
                    started += self._schedule(row)
                else:
                    self._suspend(row)
                    self.db.execute("DELETE FROM review_runnable WHERE id=?", (job,))
        return started


def register(commands, integer):
    parser = commands.add_parser("review", help="maintain historical discoveries")
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("preview", "start", "status", "pause", "resume", "cancel"):
        sub = actions.add_parser(action)
        sub.add_argument("--state", required=True)
        if action in ("preview", "start"):
            sub.add_argument("--catalog", required=True)
            sub.add_argument("--operation", required=True, choices=OPERATIONS)
        else:
            sub.add_argument("--id", required=True, dest="identity")
        if action == "start":
            sub.add_argument("--scope", choices=("once", "follow"), required=True)
        if action in ("start", "resume"):
            sub.add_argument("--review-workers", type=integer, dest="workers")
            sub.add_argument("--review-bytes", type=integer, dest="budget")


def dispatch(args):
    try:
        print(json.dumps(command(**{k: v for k, v in vars(args).items() if k != "command"})))
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        import sys
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def configure(session, saved, mode, workers, budget):
    """An explicit follow request persists across launches until switched off."""
    service = Service(session)
    prior = (saved or {}).get("maintenance", {})
    explicit = mode is not None
    mode = mode if mode is not None else prior.get("mode", "off")
    workers = prior.get("workers", 1) if workers is None else workers
    budget = prior.get("budget", 64 << 20) if budget is None else budget
    if mode not in ("off", "follow") or min(workers, budget) < 1:
        raise ValueError("invalid maintenance controls")
    inbox = service.inbox
    identity = "follow-" + session.snapshot["snapshot"]
    canceled = inbox.execute("SELECT 1 FROM requests WHERE id=? AND requested='canceled'", (identity,)).fetchone()
    if not explicit and canceled:
        mode = "off"
    if mode == "follow":
        if inbox.execute("SELECT 1 FROM requests WHERE id=?", (identity,)).fetchone():
            # An explicit new opt-in may resume the automatic service. Do not
            # resurrect canceled manual requests or redo successful receipts.
            with publication_transaction(session.db):
                session.db.execute("UPDATE review_items SET state='queued' WHERE id=? AND state='canceled'",
                                   (identity,))
            inbox.execute("""UPDATE requests SET workers=?,budget=?,requested=CASE WHEN requested='paused'
                             THEN requested ELSE 'running' END WHERE id=?""", (workers, budget, identity))
        else:
            request(inbox, identity, session.catalog, session.snapshot["snapshot"], "both", "follow", workers, budget)
    else:
        inbox.execute("UPDATE requests SET requested='canceled' WHERE id=?", (identity,))
    return service, dict(mode=mode, workers=workers, budget=budget)
