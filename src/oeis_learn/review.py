"""Maintenance is explicit. Only the training publisher may advance a review cursor."""

from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from . import archive_reader, checkpoint_pages, matching, rewrite_failures
from .compact import publication_transaction
from .evaluation import CurrentArchive, address, group_payload, pack
from .obligations import WorkPressure
from .state import RecoveryPoints
from .tested import encode

OPERATIONS = ("qualify", "simplify", "both")
ENROLL_PAGE = 64
CHECKPOINT_SLICES = 32
REPAIRS = "original-rechecks"
EMPTY = (0, 0, 0, 0)


def controls(root):
    db = sqlite3.connect(Path(root) / "requests.sqlite", isolation_level=None)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS requests(
            id TEXT PRIMARY KEY, catalog TEXT, snapshot TEXT, operation TEXT, scope TEXT, requested TEXT,
            workers INTEGER, budget INTEGER, created REAL, report TEXT);
        CREATE TABLE IF NOT EXISTS request_scope(id TEXT PRIMARY KEY, generation INTEGER, digest TEXT, through TEXT);
    """)
    db.row_factory = sqlite3.Row
    return db


def exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone() is not None


def watermark(db):
    return tuple(db.execute(f"SELECT coalesce(max(rowid),0) FROM {table}").fetchone()[0]
                 if exists(db, table) else 0 for table in
                 ("historical_audits", "recipient_verdicts", "original_rechecks", "fitted_proposals"))


def _links(db, first, last, after, previous, through, by_proposal):
    """Visit verdict/proposal links once, including origins arriving after the verdict."""
    left, right = ("p", "v") if by_proposal else ("v", "p")
    maximum = previous[1] if by_proposal else through[3]
    # Re-attestations are already covered by the historical rows. A review
    # of an active fallback may itself fall back. Do not recursively enroll
    # that review under the same epoch, even during partial publication.
    reviewed = ""
    if exists(db, "review_items"):
        reviewed = """AND NOT (json_extract(p.data,'$.solver')='review'
                      AND EXISTS (SELECT 1 FROM review_items i
                                  WHERE i.receipt=json_extract(p.data,'$.rng_ref')
                                    AND i.source LIKE 'current/%'))"""
    original = "json_extract(p.data,'$.rewrite.original')"
    if exists(db, "selection_history"):
        original = """json_extract(coalesce((SELECT s.history FROM selection_history s WHERE s.proposal=p.id),
                                  json_extract(p.data,'$.rewrite')),'$.original')"""
    return db.execute(f"""SELECT {left}.rowid,{right}.rowid,v.id,p.id,v.entry,
             CASE WHEN EXISTS(SELECT 1 FROM current_support c WHERE c.verdict=v.id)
                  AND json_extract(e.rules,'$[1]') !=
                    json_extract((SELECT config FROM replay_inputs WHERE id=1),'$.rules')
                  AND json_extract(p.data,'$.solver')!='reattest' {reviewed}
                  AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)
             THEN CASE WHEN {original} IS NULL THEN 'unavailable' ELSE 'current' END
             END AS eligible
        FROM recipient_verdicts v JOIN fitted_proposals p ON p.evaluation=v.evaluation
        JOIN fitted_evaluations e ON e.id=v.evaluation
        WHERE {left}.rowid BETWEEN ? AND ? AND ({left}.rowid>? OR {right}.rowid>?)
            AND {right}.rowid<=?
        ORDER BY {left}.rowid,{right}.rowid LIMIT ?""", (first, last, first, after, maximum, ENROLL_PAGE))


# Rank the immutable historical input once at activation. Qualification
# omits reusable rows before ranking so they never consume an entry's turn.
_HISTORY_ORDER = """
    WITH candidates AS (
        SELECT rowid AS source,id,entry,representative,
            CASE WHEN reason LIKE '%cap%' AND json_extract(data,'$.coverage.count')>matched THEN 2
                 WHEN reason LIKE '%cap%' OR reason='extension' THEN 1 ELSE 0 END AS priority
        FROM historical_audits WHERE rowid>:previous AND rowid<=:through
        AND (:qualify=0 OR status!='reusable')),
    ranked AS (
        SELECT *,row_number() OVER(
            PARTITION BY entry ORDER BY priority DESC,representative DESC,id) AS ordinal FROM candidates)
    SELECT :qualify, row_number() OVER(ORDER BY ordinal,priority DESC,entry,id) AS position, source
    FROM ranked"""


def index_history(db, *, temporary=False):
    through, = db.execute("SELECT coalesce(max(rowid),0) FROM historical_audits").fetchone()
    mode = "TEMP" if temporary else ""
    db.execute(f"""CREATE {mode} TABLE audit_order(qualify INTEGER,position INTEGER,source INTEGER,
                  PRIMARY KEY(qualify,position)) WITHOUT ROWID""")
    for qualify in (0, 1):
        db.execute("INSERT INTO audit_order " + _HISTORY_ORDER,
                   dict(previous=0, through=through, qualify=qualify))


def _historical_page(db, operation, previous, through, position):
    # Read-only previews of older epochs and appended follow inputs can
    # derive the same order directly over their captured range.
    indexed = not previous and (exists(db, "audit_order") or db.execute(
        "SELECT 1 FROM temp.sqlite_schema WHERE name='audit_order'").fetchone()) and db.execute(
        "SELECT max(position) FROM audit_order WHERE qualify=0").fetchone() == (through,)
    order = "SELECT * FROM audit_order WHERE qualify=:qualify" if indexed else _HISTORY_ORDER
    blocked = ""
    if exists(db, "rewrite_revocations"):
        blocked = """OR EXISTS(SELECT 1 FROM rewrite_revocations r
            WHERE r.version=json_extract(original,'$.history.version')
            AND r.rule IN (SELECT value FROM json_each(original,'$.history.trace')))"""
    rows = db.execute(f"""WITH page AS MATERIALIZED (
            SELECT position,source FROM ({order}) WHERE position>:position ORDER BY position LIMIT :size),
        selected AS (
            SELECT page.position,a.*,coalesce(h.data,a.data) AS original
            FROM page JOIN historical_audits a ON a.rowid=page.source
            LEFT JOIN historical_audits h ON h.id=json_extract(a.data,'$.original_ref'))
        SELECT id,entry,
            CASE WHEN reason='revoked_proof' OR json_extract(data,'$.revoked') {blocked}
                   OR (verdict IS NOT NULL AND NOT EXISTS(
                        SELECT 1 FROM current_support c WHERE c.verdict=selected.verdict))
                   OR (:qualify=0 AND json_extract(original,'$.history.original') IS NULL)
                 THEN 'unavailable' ELSE status END
        FROM selected ORDER BY position""",
        dict(qualify=int(operation == "qualify"), previous=previous, through=through,
             position=position, size=ENROLL_PAGE + 1)).fetchall()
    return rows[:ENROLL_PAGE], position + ENROLL_PAGE if len(rows) > ENROLL_PAGE else through


def _page(db, operation, previous, through, cursor=None, *, repairs=False):
    """Consume a bounded range per table. Keep the position within a fanout."""
    scanned = list(cursor or previous)
    offset = 0 if cursor is None else scanned.pop()
    page = []
    if operation == "both" and scanned[2] < through[2]:
        # Completed repairs must not hide the first outstanding obligation
        # from activation's preview of normal restore.
        pending = db.execute("""SELECT rowid,'revoked/'||proposal,json_extract(data,'$.prompt.entry'),'revoked'
            FROM original_rechecks WHERE rowid>? AND rowid<=? AND NOT completed ORDER BY rowid LIMIT ?""",
            (scanned[2], through[2], ENROLL_PAGE + 1)).fetchall()
        page.extend(row[1:] for row in pending[:ENROLL_PAGE])
        scanned[2] = pending[-2][0] if len(pending) > ENROLL_PAGE else through[2]
    else:
        scanned[2] = through[2]
    if not repairs and scanned[0] < through[0]:
        history, scanned[0] = _historical_page(db, operation, previous[0], through[0],
                                               scanned[0] if cursor else 0)
        page.extend(history)
    else:
        scanned[0] = through[0]
    if operation == "qualify" or repairs:
        scanned[1], scanned[3] = through[1], through[3]
    else:
        # Read all captured proposals for new verdicts, then visit new
        # proposals for earlier verdicts omitted from that first pass.
        for index in (1, 3):
            if scanned[index] >= through[index]:
                continue
            if index == 3 and not previous[1]:
                scanned[index] = through[index]
                break
            end = min(through[index], scanned[index] + ENROLL_PAGE)
            pairs = _links(db, scanned[index] + 1, end, offset, previous, through, index == 3)
            for count, (left, right, verdict, proposal, entry, eligible) in enumerate(pairs, 1):
                if eligible:
                    page.append((f"current/{verdict}/{proposal}", entry, eligible))
                if count == ENROLL_PAGE:
                    scanned[index], offset = left - 1, right
                    break
            else:
                scanned[index], offset = end, 0
            if scanned[index] != through[index]:
                break
    return page, None if tuple(scanned) == through else [*scanned, offset]


def sources(db, operation, after=EMPTY, *, through=None):
    """Read-only preview streams the same bounded pages used by enrollment."""
    through = through or watermark(db)
    cursor = None
    while True:
        page, cursor = _page(db, operation, after, through, cursor)
        yield from page
        if cursor is None:
            break


def review_identity(config, epoch, operation):
    return address(encode([config["snapshot"], epoch, config, operation]))


def preview(state, catalog, operation):
    from . import _native

    if operation not in OPERATIONS:
        raise ValueError("unknown review operation")
    points = RecoveryPoints(state)
    saved, warnings = points.record()
    snapshot = matching.read_projection(Path(state) / "prompts")
    root = Path(catalog)
    if (snapshot["revision"] != _native.CatalogReader(str(root)).revision
            or snapshot["inventory"] != matching._digest(root / "inventory.sqlite")
            or snapshot["snapshot"] != saved["inputs"]["configuration"]["snapshot"]):
        raise ValueError("activate this catalog before reviewing it")
    with (checkpoint_pages.readable(points.root / saved["work"]) as image,
          closing(archive_reader.immutable_image(image)) as db):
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
                    digest=address(encode([saved["work"], saved["generation"], identity, through])))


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
        pin, _ = points.record(generation, require_learner=False)
        if digest != address(encode([pin["work"], generation, identity, through])):
            return False
        # Recovery can skip a damaged generation, then reuse its rowids
        # under a higher generation. Follow content-addressed parents only.
        current, work = points.head["generation"], points.head["work"]
        for marker in points._records():
            if current == generation:
                return work == pin["work"]
            if int(marker.name[:16]) != current:
                continue
            raw = marker.read_bytes()
            if marker.is_symlink() or address(raw) != marker.stem[17:]:
                return False
            row = json.loads(raw)
            if row["generation"] != current or row["work"] != work:
                return False
            parent, work = row["parent"]
            if not generation <= parent < current:
                return False
            current = parent
    except (ValueError, KeyError, TypeError, OSError):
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
    if action == "start":
        inputs = preview(state, catalog, operation)
    with closing(controls(state)) as db:
        if action == "start":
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
    if not points._records():
        return status(dict(row, report=None))
    saved, warnings = points.record()
    with (checkpoint_pages.readable(points.root / saved["work"]) as image,
          closing(archive_reader.immutable_image(image)) as db):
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

    def enroll(self, row, draining=False):
        job = row["id"]
        if row["snapshot"] != self.session.snapshot["snapshot"]:
            raise ValueError("changed maintenance inputs")
        identity = review_identity(self.session.configuration, self.session.publisher.epoch, row["operation"])
        prior = self.db.execute("SELECT input FROM review_jobs WHERE id=?", (job,)).fetchone()
        if prior and prior[0] != identity:
            raise ValueError("review belongs to an older policy epoch")
        if not prior:
            self.db.execute("INSERT INTO review_jobs VALUES(?,?,'running')", (job, identity))
        if row["requested"] != "running":
            return
        scan = self.db.execute("""SELECT generation,digest,through,cursor,previous,next_number
                                FROM review_scans WHERE id=?""", (job,)).fetchone()
        pin = None
        if not scan or job not in self.bound:
            pin = self.inbox.execute("SELECT generation,digest,through FROM request_scope WHERE id=?",
                                     (job,)).fetchone()
            if pin and (not scan or row["scope"] == "once"):
                generation, digest, through = pin
                if ((scan and scan[:3] != tuple(pin)) or not _scope_available(
                        self.session, identity, generation, digest, json.loads(through))):
                    self.db.execute("UPDATE review_jobs SET state='unavailable' WHERE id=?", (job,))
                    self.db.execute("""INSERT INTO review_scans(id,generation,digest,through,waiting)
                        VALUES(?,?,?,?,'generation') ON CONFLICT(id) DO UPDATE SET waiting='generation'""",
                        (job, generation, digest, through))
                    self.db.execute("DELETE FROM review_runnable WHERE id=?", (job,))
                    return
            self.bound.add(job)
        if scan:
            generation, digest, through, cursor, previous, number = scan
            through, previous = tuple(json.loads(through)), tuple(json.loads(previous))
            if cursor:
                cursor = json.loads(cursor)
            else:
                if row["scope"] == "once" or (draining and job in self.drained and job != REPAIRS):
                    return
                previous, through = through, watermark(self.db)
                if previous == through:
                    return
        else:
            previous, cursor = EMPTY, None
            number = self.db.execute("SELECT coalesce(max(number)+1,0) FROM review_items WHERE id=?",
                                     (job,)).fetchone()[0]
            if pin:
                generation, digest, through = pin
                through = tuple(json.loads(through))
            else:
                generation, through = self.session.generation, watermark(self.db)
                digest = address(encode([generation, identity, through]))
        if job != REPAIRS and through[0] and not exists(self.db, "audit_order"):
            # A pre-index scan saved a rowid, not a ranked position.
            # Revisit its historical range, skipping already durable receipts.
            index_history(self.db)
            self.db.execute("""UPDATE review_scans SET cursor=json_set(cursor,'$[0]',0)
                WHERE cursor IS NOT NULL AND json_extract(cursor,'$[0]')<json_extract(through,'$[0]')""")
            if cursor and cursor[0] < through[0]:
                cursor[0] = 0
        page, cursor = _page(self.db, row["operation"], previous, through, cursor, repairs=job == REPAIRS)
        for source, entry, state in page:
            receipt = address(encode([identity, source]))
            if self.db.execute("SELECT 1 FROM review_history WHERE receipt=?", (receipt,)).fetchone():
                continue
            if self.db.execute("SELECT 1 FROM review_items WHERE id=? AND receipt=?", (job, receipt)).fetchone():
                continue
            ready = "unavailable" if state in ("quarantined", "unavailable") else "queued"
            self.db.execute("INSERT INTO review_items VALUES(?,?,?,?,?,?,NULL,0)",
                            (job, number, source, entry, receipt, ready))
            number += 1
        self.db.execute("""INSERT INTO review_scans(id,generation,digest,through,cursor,previous,next_number)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET through=excluded.through,
            cursor=excluded.cursor,previous=excluded.previous,next_number=excluded.next_number""",
            (job, generation, digest, json.dumps(through), json.dumps(cursor) if cursor else None,
             json.dumps(previous), number))
        if cursor:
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

    def committed(self, generation):
        # Status also reads the sealed image directly, so a crash between
        # publishing the commit marker and updating this mailbox is harmless.
        for job, in self.db.execute("SELECT id FROM review_jobs"):
            report = self.report(job)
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
        if source.startswith("current/"):
            if source.count("/") != 2:
                # A pre-upgrade verdict-only lease cannot identify its
                # selected original. Enrollment now emits individual links.
                return None
            _, verdict, proposal = source.split("/")
            saved = self.db.execute("""SELECT e.binding,p.data,s.history FROM current_support c
                JOIN recipient_verdicts v ON v.id=c.verdict
                JOIN fitted_evaluations e ON e.id=v.evaluation
                JOIN fitted_proposals p ON p.evaluation=v.evaluation
                LEFT JOIN selection_history s ON s.proposal=p.id
                WHERE c.verdict=? AND p.id=?
                AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)""",
                (verdict, proposal)).fetchone()
            if not saved:
                return None
            attempt = json.loads(saved[1])
            history = json.loads(saved[2]) if saved[2] else attempt["rewrite"]
            return dict(binding=json.loads(saved[0]), history=history, attempt=attempt, verdict=verdict)
        saved = self.db.execute("""SELECT data,verdict,reason FROM historical_audits
                                   WHERE id=?""", (source,)).fetchone()
        if not saved or saved[2] == "revoked_proof":
            return None
        from .migration import audit_data

        data = audit_data(self.db, saved[0])
        if data.get("revoked") or rewrite_failures.blocked(self.db, data.get("history")):
            return None
        if saved[1]:
            if not self.db.execute("SELECT 1 FROM current_support WHERE verdict=?", (saved[1],)).fetchone():
                return None
            data["verdict"] = saved[1]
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
        batch = matching.FittedBatch(self.session.index, self.session.snapshot,
                    policy=self.session.configuration["policy"], rules=() if revoked or op == "qualify" else self.session.rules)
        origin, version, attempted = provenance(data, self.session.index, entry)
        # A canceled comparison remains replayable. Only its surviving
        # subscribers may continue this exact proposal and its proof.
        dependency = address(encode(data))
        proposal = batch.register(run=f"review/{row['id']}/{receipt}/{dependency}", cursor=number, entry=attempted,
                      origin=origin, model_version=version, solver="review", policy=op, rng_ref=receipt,
                      structure=original["structure"], assignment=original["assignment"], executable=original["executable"])
        group, = batch.start(prepare=False)
        if op == "simplify" and group.binding == original:
            self.finish(row["id"], number, dict(staged=group.binding), "done")
            return True
        target = dict(job=row["id"], number=number, entry=entry, generation=self.session.publisher.generation,
                      receipt=receipt, source=source, dependency=dependency, stage_only=op == "simplify",
                      checkpoint=data.get("checkpoint") if group.binding == selected else None,
                      universal=revoked or group.binding != selected)
        payload = pack(dict(group_payload(group, group.proposals), review=target,
                            compare=op in ("simplify", "both") and not revoked,
                            epoch=self.session.publisher.epoch))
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

    def finish(self, job, number, evidence, status):
        job, number, work, receipt, source = self._owner(job, number)
        row = self.inbox.execute("SELECT operation,requested FROM requests WHERE id=?", (job,)).fetchone()
        if status == "stale":
            if row["requested"] == "canceled":
                status = "canceled"
            elif self._input(source) is not None:
                # The input was replaced but still needs checking. Re-read it
                # on a later tick, preserving independent completed evidence.
                status = "queued"
                self.db.execute("DELETE FROM review_settled WHERE receipt=?", (receipt,))
        if status in ("done", "stale"):
            self.db.execute("INSERT OR IGNORE INTO review_history VALUES(?,?,?,?)",
                            (receipt, source, row["operation"], pack(evidence)))
            subscribers = self.db.execute("""SELECT id,number FROM review_items
                                           WHERE receipt=? AND state='queued'""", (receipt,)).fetchall()
            for subscriber, index in subscribers:
                intent, = self.inbox.execute("SELECT requested FROM requests WHERE id=?", (subscriber,)).fetchone()
                self.db.execute("UPDATE review_items SET state=? WHERE id=? AND number=?",
                                ("canceled" if intent == "canceled" else status, subscriber, index))
            if source.startswith("revoked/") and status == "done":
                self.db.execute("UPDATE original_rechecks SET completed=1 WHERE proposal=?", (source.split("/")[1],))
            self.db.execute("DELETE FROM review_settled WHERE receipt=?", (receipt,))
        self.db.execute("DELETE FROM review_runnable WHERE work=?", (work,))
        self.db.execute("UPDATE review_items SET state=?,reserved=0,work=NULL WHERE id=? AND number=?",
                        (status, job, number))

    def valid(self, target):
        job, number, work, receipt, source = self._owner(target["job"], target["number"])
        if not work or target.get("receipt", receipt) != receipt:
            return False
        row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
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
        job = row["id"]
        self.db.execute("DELETE FROM review_runnable WHERE id=?", (job,))
        count, used = self.db.execute("""SELECT count(*),coalesce(sum(i.reserved),0)
            FROM review_items i JOIN work_items w ON w.id=i.work
            WHERE i.id=? AND i.state='sent' AND w.state='leased'""", (job,)).fetchone()
        slots = row["workers"] - count
        space = row["budget"] - used
        waiting = "space" if space < 0 else None
        if row["requested"] == "running":
            # The review budget covers payloads. The global ledger must
            # also reserve the manifest and pins when work resumes.
            seats, remaining = self.session.ledger.available()
            rows = self.db.execute("""SELECT i.work,i.reserved,w.state,l.bytes+l.extra FROM review_items i
                JOIN work_items w ON w.id=i.work JOIN work_load l ON l.id=i.work
                WHERE i.id=? AND i.state='sent' AND w.state!='leased'
                ORDER BY i.entry=(SELECT entry FROM review_turn WHERE id=i.id),w.waiting,i.number""", (job,))
            for work, cost, state, charge in rows:
                if state == "parked":
                    waiting = waiting or "blocked"
                elif cost > space:
                    waiting = "space"
                elif slots <= 0:
                    waiting = waiting or "workers"
                    break
                elif seats <= 0 or charge > remaining:
                    waiting = waiting or "queue"
                else:
                    remaining -= charge
                    seats -= 1
                    self.db.execute("INSERT INTO review_runnable VALUES(?,?)", (job, work))
                    space -= cost
                    slots -= 1
        return slots, space, waiting

    def before_claim(self, only=None):
        """Re-price against in-flight work and live operator limits before every lease."""
        jobs = [job for job, in self.db.execute(
            """SELECT DISTINCT i.id FROM review_items i JOIN review_jobs j ON i.id=j.id
               WHERE i.state='sent' AND j.state='running'""") if not only or only == job]
        for job in jobs:
            row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
            with publication_transaction(self.db):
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
        outstanding = self.db.execute("""SELECT work,number,receipt,reserved FROM review_items
            WHERE id=? AND state='sent'""", (job,)).fetchall()
        for work, number, receipt, cost in outstanding:
            candidates = self.db.execute("""SELECT id,number FROM review_items
                WHERE receipt=? AND state='queued' ORDER BY rowid""", (receipt,))
            for other, index in candidates:
                if self.inbox.execute("SELECT requested FROM requests WHERE id=?", (other,)).fetchone()[0] != "running":
                    continue
                self.db.execute("""UPDATE review_items SET work=NULL,reserved=0,state=?
                    WHERE id=? AND number=?""", ("canceled" if canceled else "queued", job, number))
                self.db.execute("""UPDATE review_items SET work=?,reserved=?,state='sent'
                    WHERE id=? AND number=?""", (work, cost, other, index))
                break
            else:
                if canceled and self.session.ledger.discard_ready(work):
                    self.finish(job, number, {}, "canceled")
        if canceled:
            self.db.execute("UPDATE review_items SET state='canceled' WHERE id=? AND state='queued'", (job,))

    def _schedule(self, row):
        job = row["id"]
        # A yielded cursor occupies storage, not a worker. Fill unstarted
        # seats within the remaining budget before pricing the next slice.
        # WorkLedger.waiting persists the age of each alternative.
        self.db.execute("UPDATE review_turn SET due=0 WHERE id=?", (job,))
        busy, admitted, used = self.db.execute("""SELECT count(*) FILTER(WHERE w.state='leased' OR w.attempt=0),
                count(*),coalesce(sum(i.reserved),0)
            FROM review_items i JOIN work_items w ON w.id=i.work
            WHERE i.id=? AND i.state='sent' AND w.state!='parked'
            AND (w.state='leased' OR i.reserved<=?)""", (job, row["budget"])).fetchone()
        # At most one competing cursor per worker. Keep the rest as
        # compact queued identities, reserving ledger headroom for training.
        slots = min(row["workers"] - busy, 2 * row["workers"] - admitted)
        space = row["budget"] - used
        waiting = "space" if space < 0 else None
        start, = self.db.execute("SELECT rotate FROM review_scans WHERE id=?", (job,)).fetchone()
        started = 0
        # Rotate past oversized requests. Bound preparation work independently
        # of how many rows are completed without using a worker.
        if slots > 0 and space > 0:
            queue = """SELECT number,source,entry,receipt FROM review_items
                       WHERE id=? AND state='queued' AND number>? ORDER BY number LIMIT ?"""
            items = self.db.execute(queue, (job, start, ENROLL_PAGE)).fetchall()
            if not items and start >= 0:
                items = self.db.execute(queue, (job, -1, ENROLL_PAGE)).fetchall()
            last = self.db.execute("SELECT entry FROM review_turn WHERE id=?", (job,)).fetchone()
            if last and items and items[0][2] == last[0]:
                # A current verdict can have an entire page of alternatives.
                # Seek a different entry without scanning that page's tail.
                for direction in (">", "<"):
                    other = self.db.execute(f"""SELECT number,source,entry,receipt FROM review_items
                        WHERE id=? AND state='queued' AND entry{direction}?
                        ORDER BY entry,number LIMIT 1""", (job, last[0])).fetchone()
                    if other:
                        items = [other, *(i for i in items if i != other)][:ENROLL_PAGE]
                        break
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
                    and self.db.execute(queue, (job, items[-1][0], 1)).fetchone()):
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
