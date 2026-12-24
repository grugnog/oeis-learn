"""Maintenance is explicit. Only the training publisher may advance a review cursor."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from . import attribution, matching
from .compact import publication_transaction
from .evaluation import CurrentArchive, address, group_payload, pack, unpack
from .obligations import WorkPressure
from .state import RecoveryPoints
from .tested import encode

OPERATIONS = ("qualify", "simplify", "both")


def controls(root):
    db = sqlite3.connect(Path(root) / "requests.sqlite", isolation_level=None)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS requests(
            id TEXT PRIMARY KEY, catalog TEXT, snapshot TEXT, operation TEXT, scope TEXT, requested TEXT,
            workers INTEGER, budget INTEGER, created REAL, report TEXT);
    """)
    db.row_factory = sqlite3.Row
    return db


def exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone() is not None


def sources(db, operation, after=(0, 0, 0)):
    """Put first alternatives for distinct entries ahead of second alternatives."""
    historical, verdicts, revocations = after
    if operation == "both" and exists(db, "revoked_proposals"):
        # Contrary evidence queues the archived original, including bindings
        # whose selected version has already been withdrawn from membership.
        yield from db.execute("""SELECT 'revoked/'||r.proposal,
            json_extract(p.data,'$.prompt.entry'),'revoked' FROM revoked_proposals r
            JOIN fitted_proposals p ON p.id=r.proposal WHERE r.rowid>? ORDER BY 2,1""", (revocations,))
    if exists(db, "historical_audits"):
        status = "status!='reusable'" if operation == "qualify" else "1"
        yield from db.execute(f"""WITH eligible AS (
            SELECT id,entry,status,representative,
                CASE WHEN reason LIKE '%cap%' AND json_extract(data,'$.coverage.count')>matched THEN 2
                     WHEN reason LIKE '%cap%' OR reason='extension' THEN 1 ELSE 0 END AS priority
            FROM historical_audits WHERE rowid>? AND {status}),
            inputs AS (
            SELECT *,row_number() OVER(
                PARTITION BY entry ORDER BY priority DESC,representative DESC,id) AS ordinal FROM eligible)
            SELECT id,entry,status FROM inputs ORDER BY ordinal,priority DESC,entry,id""", (historical,))
    if operation != "qualify":
        # A present-day binding is already independently checked. Only revisit
        # it when it was selected under another rule inventory.
        yield from db.execute("""SELECT 'current/'||v.id,v.entry,'current'
            FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation
            WHERE v.rowid>? AND json_extract(e.rules,'$[1]') != json('[]')
                AND json_extract(e.rules,'$[1]') != json_extract(
                (SELECT config FROM replay_inputs WHERE id=1),'$.rules')
            ORDER BY v.entry,v.id""", (verdicts,))


def review_identity(config, epoch, operation):
    return address(encode([config["snapshot"], epoch, config, operation]))


def preview(state, catalog, operation):
    from . import _native

    if operation not in OPERATIONS:
        raise ValueError("unknown review operation")
    points = RecoveryPoints(state)
    saved, _ = points.record()
    snapshot = matching.read_projection(Path(state) / "prompts")
    root = Path(catalog)
    if (snapshot["revision"] != _native.CatalogReader(str(root)).revision
            or snapshot["inventory"] != matching._digest(root / "inventory.sqlite")
            or snapshot["snapshot"] != saved["inputs"]["configuration"]["snapshot"]):
        raise ValueError("activate this catalog before reviewing it")
    uri = (points.root / saved["work"]).resolve().as_uri() + "?immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        available = unavailable = 0
        epoch, = db.execute("SELECT epoch FROM discovery_epoch").fetchone()
        identity = review_identity(saved["inputs"]["configuration"], epoch, operation)
        history = exists(db, "review_history")
        for source, _, status in sources(db, operation):
            if history and db.execute("SELECT 1 FROM review_history WHERE receipt=?",
                                      (address(encode([identity, source])),)).fetchone():
                continue
            if status in ("unavailable", "quarantined"):
                unavailable += 1
            else:
                available += 1
        return dict(operation=operation, snapshot=snapshot["snapshot"], generation=saved["generation"],
                    cursor=None, stale=available, unavailable=unavailable,
                    eligible=db.execute("SELECT count(DISTINCT entry) FROM current_examples").fetchone()[0],
                    digest=address(encode([saved["work"], operation, snapshot["snapshot"]])))


def request(db, identity, root, snapshot, operation, scope, workers, budget):
    if operation not in OPERATIONS or scope not in ("once", "follow"):
        raise ValueError("invalid maintenance operation or scope")
    if min(workers, budget) <= 0:
        raise ValueError("review limits must be positive")
    db.execute("INSERT INTO requests VALUES(?,?,?,?,?,'running',?,?,?,NULL)",
               (identity, str(Path(root).resolve()), snapshot, operation, scope, workers, budget, time.time()))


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
                    1 if workers is None else workers, 64 << 20 if budget is None else budget)
        elif action in ("pause", "resume", "cancel"):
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
            return status(row)
    try:
        session = CurrentArchive(row["catalog"], state)
    except BlockingIOError:
        return status(row)
    with session:
        service = Service(session)
        # Offline reviews service only their own maintenance jobs. No training,
        # unrelated pending fits or model updates can run here.
        while True:
            started = service.tick(only=identity)
            lease = session.claim("offline", only_review=identity)
            if lease is None:
                if started:
                    continue
                break
            session.receive(lease, session.execute(lease))
        session.refresh()
        saved = session.saved
        summary = dict(saved["summary"], solved_full=session.full, solved_short=session.short,
                       sequences_solved=len(session.entry_ids), verified_structures=session.verified_structures,
                       reserved_terms_verified=session.reserved)
        from .qualification import current_progress
        summary.update(current_progress(session.db, session.stats()))
        summary.update(session.rewrite_settings(), rewrite_checks=session.rewrite_report())
        summary["current_discovery"] = attribution.CurrentDiscovery(session.db).report()
        session.publish(saved["bundle"], summary, lambda: summary.get("elapsed_seconds", 0))
        return service.report(identity)


class Service:
    """Advance a review cursor atomically with its proof or refusal."""

    def __init__(self, session):
        self.session, self.db = session, session.db
        self.inbox = controls(session.root)
        session._resources.callback(self.inbox.close)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS review_jobs(id TEXT PRIMARY KEY, input TEXT, state TEXT);
            CREATE TABLE IF NOT EXISTS review_watermarks(
                id TEXT PRIMARY KEY, historical INTEGER, verdicts INTEGER, revoked INTEGER, next_number INTEGER);
            CREATE TABLE IF NOT EXISTS review_runnable(id TEXT,work TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS review_totals(
                id TEXT,key TEXT,n INTEGER NOT NULL,PRIMARY KEY(id,key));
            CREATE TABLE IF NOT EXISTS review_usage(
                id TEXT,key TEXT,n INTEGER NOT NULL,PRIMARY KEY(id,key));
            CREATE TABLE IF NOT EXISTS review_items(
                id TEXT, number INTEGER, source TEXT, entry TEXT, receipt TEXT, state TEXT, work TEXT UNIQUE,
                reserved INTEGER DEFAULT 0, PRIMARY KEY(id,number));
            CREATE INDEX IF NOT EXISTS review_ready ON review_items(id,state,number);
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
        """)
        session.service = self
        self.waiting = {}

    def enroll(self, row):
        job = row["id"]
        if row["snapshot"] != self.session.snapshot["snapshot"]:
            raise ValueError("changed maintenance inputs")
        identity = review_identity(self.session.configuration, self.session.publisher.epoch, row["operation"])
        prior = self.db.execute("SELECT input FROM review_jobs WHERE id=?", (job,)).fetchone()
        if prior:
            if prior[0] != identity:
                raise ValueError("review belongs to an older policy epoch")
            if row["scope"] != "follow" or row["requested"] != "running":
                return
        else:
            self.db.execute("INSERT INTO review_jobs VALUES(?,?,'running')", (job, identity))
        old = self.db.execute("SELECT historical,verdicts,revoked,next_number FROM review_watermarks WHERE id=?",
                              (job,)).fetchone() or (0,0,0,0)
        marks = tuple(self.db.execute(f"SELECT coalesce(max(rowid),0) FROM {name}").fetchone()[0]
                      if exists(self.db, name) else 0
                      for name in ("historical_audits", "recipient_verdicts", "revoked_proposals"))
        if marks == old[:3]:
            return
        number = old[-1]
        for source, entry, state in sources(self.db, row["operation"], old[:3]):
            receipt = address(encode([identity, source]))
            if not self.db.execute("SELECT 1 FROM review_history WHERE receipt=?", (receipt,)).fetchone():
                ready = "unavailable" if state in ("quarantined", "unavailable") else "queued"
                self.db.execute("INSERT INTO review_items VALUES(?,?,?,?,?,?,NULL,0)",
                                (job, number, source, entry, receipt, ready))
                number += 1
        self.db.execute("INSERT OR REPLACE INTO review_watermarks VALUES(?,?,?,?,?)", (job, *marks, number))

    def account(self, job, counts):
        self.db.executemany("""INSERT INTO review_usage VALUES(?,?,?)
            ON CONFLICT(id,key) DO UPDATE SET n=n+excluded.n""",
            ((job, k, counts.get(k, 0)) for k in ("slices", "guest_calls", "pairs", "fuel", "reused",
                                                 "comparison_positions", "visible_comparison_positions")))

    def report(self, job):
        row = self.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
        info = self.db.execute("SELECT state FROM review_jobs WHERE id=?", (job,)).fetchone()
        if info is None:
            return status(row)
        counts = dict(self.db.execute("SELECT key,n FROM review_totals WHERE id=?", (job,)))
        cost = dict(self.db.execute("SELECT key,n FROM review_usage WHERE id=?", (job,)))
        latest = self.db.execute("""SELECT number,receipt FROM review_items WHERE id=? AND state='done'
                                    ORDER BY number DESC LIMIT 1""", (job,)).fetchone()
        space, = self.db.execute("SELECT sum(reserved) FROM review_items WHERE id=? AND state='sent'",
                                 (job,)).fetchone()
        report = dict(state=info[0], cursor=latest[0] if latest else None, completed=counts.get("done", 0),
                      last_commit=latest[1] if latest else None, active=counts.get("sent", 0), cost=cost,
                      stage=row["operation"] if info[0]=="running" else info[0],
                      remaining=counts.get("queued", 0) + counts.get("sent", 0),
                      unavailable=counts.get("unavailable", 0), stale=counts.get("stale", 0),
                      reserved=space or 0, waiting=self.waiting.get(job))
        text = json.dumps(report)
        if text != row["report"]:
            self.inbox.execute("UPDATE requests SET report=? WHERE id=?", (text, job))
        return dict(status(row), **report)

    def activate(self, row, item, space):
        number, source, entry, receipt = item
        op = row["operation"]
        revoked = source.startswith("revoked/")
        if revoked:
            saved = self.db.execute("""SELECT p.data FROM revoked_proposals r
                JOIN fitted_proposals p ON p.id=r.proposal WHERE r.proposal=?""",
                (source.split("/")[1],)).fetchone()
            if op != "both" or saved is None:
                raise ValueError("missing revoked binding")
            history = json.loads(saved[0])["rewrite"]
            data = dict(binding=history["original"], history=history)
        elif source.startswith("current/"):
            proof = self.session.publisher.verdict(source.split("/")[1])
            data = dict(binding=proof["binding"], history=proof["proposals"][0]["rewrite"])
        else:
            data = json.loads(self.db.execute("SELECT data FROM historical_audits WHERE id=?", (source,)).fetchone()[0])
        history = data.get("history") or {}
        selected = data["binding"]
        original = selected if op == "qualify" else history.get("original", selected)
        batch = matching.FittedBatch(self.session.index, self.session.snapshot,
                    policy=self.session.configuration["policy"], rules=() if revoked or op == "qualify" else self.session.rules)
        # Canceling a job can leave completed comparisons but no final review
        # receipt. Give a later job its own proposal and comparison links.
        batch.register(run=f"review/{row['id']}/{receipt}", cursor=number, entry=entry,
                       origin=attribution.origin("unknown"),
                       model_version=0, solver="review", policy=op, rng_ref=receipt,
                       structure=original["structure"], assignment=original["assignment"], executable=original["executable"])
        group, = batch.start()
        if op == "simplify" and group.binding == original:
            self.finish(row["id"], number, dict(staged=group.binding), "done")
            return True
        target = dict(job=row["id"], number=number, entry=entry, generation=self.session.publisher.generation,
                      stage_only=op == "simplify",
                      checkpoint=data.get("checkpoint") if op == "qualify" else None,
                      universal=revoked or group.binding != selected)
        request = pack(dict(group_payload(group, group.proposals), review=target,
                            compare=op in ("simplify", "both") and not revoked,
                            epoch=self.session.publisher.epoch))
        size = len(request)
        if size > space:
            self.waiting[row["id"]] = "space"
            return False
        work = address(request)
        self.session.ledger.submit(work, work.encode(), [(0, 1)], queue="maintenance",
                                   results=(request,), execution_key=group.identity)
        self.db.execute("UPDATE review_items SET state='sent',work=?,reserved=? WHERE id=? AND number=?",
                        (work, size, row["id"], number))
        return True

    def finish(self, job, number, evidence, status):
        if status == "done":
            self.db.execute("""INSERT OR IGNORE INTO review_history
                SELECT receipt, source, ?, ? FROM review_items WHERE id=? AND number=?""",
                (self.inbox.execute("SELECT operation FROM requests WHERE id=?", (job,)).fetchone()[0],
                 pack(evidence), job, number))
        self.db.execute("DELETE FROM review_runnable WHERE work=(SELECT work FROM review_items WHERE id=? AND number=?)",
                        (job, number))
        self.db.execute("UPDATE review_items SET state=?,reserved=0,work=NULL WHERE id=? AND number=?",
                        (status, job, number))

    def valid(self, target):
        job = target["job"]
        state = self.db.execute("SELECT state FROM review_jobs WHERE id=?", (job,)).fetchone()[0]
        if state == "canceled":
            return False
        if target.get("universal"):
            return self.session.publisher.generation == target["generation"]
        row = self.db.execute("""SELECT 1 FROM membership_events m JOIN recipient_verdicts v ON v.id=m.verdict
                              WHERE m.generation>? AND v.entry=? LIMIT 1""",
                              (target["generation"], target["entry"])).fetchone()
        return row is None

    def tick(self, only=None):
        started = 0
        for row in self.inbox.execute("SELECT * FROM requests ORDER BY created"):
            job = row["id"]
            if only and only != job:
                continue
            self.waiting.pop(job, None)
            with publication_transaction(self.db):
                self.enroll(row)
                self.db.execute("UPDATE review_jobs SET state=? WHERE id=? AND state!='complete'",
                                (row["requested"], job))
                if row["requested"] == "canceled":
                    for work, number in self.db.execute(
                            "SELECT work,number FROM review_items WHERE id=? AND state='sent'", (job,)).fetchall():
                        if self.session.ledger.discard_ready(work):
                            self.finish(job, number, {}, "canceled")
                    self.db.execute("UPDATE review_items SET state='canceled' WHERE id=? AND state='queued'", (job,))
                elif row["requested"] == "running":
                    # Unchanged simplifications and missing inputs do not occupy a worker.
                    # Bound them too so live reviews yield back to training.
                    for _ in range(row["workers"]):
                        count, used = self.db.execute("""SELECT count(*),coalesce(sum(reserved),0)
                            FROM review_items WHERE id=? AND state='sent'""", (job,)).fetchone()
                        if count >= row["workers"]:
                            break
                        item = self.db.execute("""SELECT number,source,entry,receipt FROM review_items
                            WHERE id=? AND state='queued' ORDER BY number LIMIT 1""", (job,)).fetchone()
                        if not item:
                            if not count:
                                state = "complete" if row["scope"] == "once" else "following"
                                self.db.execute("UPDATE review_jobs SET state=? WHERE id=?", (state, job))
                            break
                        try:
                            if not self.activate(row, item, row["budget"] - used):
                                break
                        except WorkPressure:
                            self.waiting[job] = "queue"
                            break
                        except (ValueError, KeyError, TypeError):
                            self.finish(job, item[0], {}, "unavailable")
                        started += 1
                self.db.execute("DELETE FROM review_runnable WHERE id=?", (job,))
                if row["requested"] == "running":
                    room = row["budget"]
                    for work, cost in self.db.execute("""SELECT work,reserved FROM review_items
                            WHERE id=? AND state='sent' ORDER BY number LIMIT ?""", (job, row["workers"])):
                        if cost > room:
                            self.waiting[job] = "space"
                            continue
                        self.db.execute("INSERT INTO review_runnable VALUES(?,?)", (job,work))
                        room -= cost
            self.report(job)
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
    mode = mode if mode is not None else prior.get("mode", "off")
    workers = prior.get("workers", 1) if workers is None else workers
    budget = prior.get("budget", 64 << 20) if budget is None else budget
    if mode not in ("off", "follow") or min(workers, budget) < 1:
        raise ValueError("invalid maintenance controls")
    inbox = service.inbox
    identity = "follow-" + session.snapshot["snapshot"]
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
