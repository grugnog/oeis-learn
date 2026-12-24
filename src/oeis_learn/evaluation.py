"""Single-writer evaluation queue. Worker replies are tentative until publication."""

import base64
from collections import Counter
from contextlib import ExitStack
import fcntl
import tempfile
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import zlib

from . import _native, matching, native_workers, qualification, rewrite_failures
from .compact import publication_transaction
from .tested import encode, TestedStore


def pack(value):
    return zlib.compress(encode(value), level=1)


def unpack(data):
    return json.loads(zlib.decompress(data))


def address(data):
    return hashlib.sha256(data).hexdigest()


def group_payload(group, proposals):
    return dict(identity=_native.identity_digest(group.identity), proposals=proposals, policy=group.policy)


class EvaluationWorker:
    """An isolated reader. A different reader can resume any committed slice."""

    def __init__(self, catalog, manifest, path, digest, cache):
        self.index = _native.CatalogIndex(path, digest)
        self.snapshot = manifest
        self.store = TestedStore(cache)
        self.verifier = qualification.OriginalVerifier(catalog, manifest, self.store)

    def close(self):
        self.store.close()

    def advance(self, lease):
        from .publication import prepare

        request, *progress = lease.results
        payload = unpack(request)
        if address(request).encode() != lease.versions:
            raise ValueError("wrong frozen inputs")
        group = matching.reopen_group(self.index, self.snapshot, payload)
        review = payload.get("review")
        state = unpack(progress[0]) if progress else {}
        if state:
            group.work.restore(base64.b64decode(state["owner"], validate=True))
        delta = state.get("visible")
        done = state.get("verified", [])
        checks = {}
        checkpoint = None
        positions = pairs = reused = 0
        unresolved = state.get("blocked", {})
        published = None
        pending = {}
        # Once matching finishes, late verifier responses cannot change
        # the correction candidates or the visible match classification.
        comparisons = []
        if "comparing" in state:
            from .rewrite import advance_comparison
            delta = state["comparing"]
            group.recipients = tuple(delta["survivors"])
            info = advance_comparison(self.verifier.reader, group, delta, state.get("pair"),
                                      lease.limit, cache=self.store)
            comparisons = info["comparisons"]
            state["pair"] = info["checkpoint"]
            if info["complete"]:
                if not info["accepted"]:
                    return native_workers.frame_advance(lease, pack(
                        dict(fallback=True, comparisons=comparisons, counts=dict(slices=1))))
                state["visible"] = published = state.pop("comparing")
                state.pop("pair")
        elif delta is None:
            delta = group.advance(lease.limit)
            delta.pop("answers")
            if review and not review.get("universal"):
                delta["survivors"] = [e for e in delta["survivors"] if e == review["entry"]]
            stalled = not delta["complete"] and delta["new_calls"] == 0
            if payload.get("compare") and (delta["complete"] or stalled):
                state["comparing"] = delta
            elif delta["complete"] or stalled:
                published = delta
                state["visible"] = delta
            if stalled:
                unresolved["visible"] = "execution"
        else:
            group.recipients = tuple(delta["survivors"])
        stage = "group"
        if "visible" in state:
            stage = "check"
            if published is None or not delta["survivors"]:
                remaining = set(delta["survivors"]) - set(done) - unresolved.keys()
                if remaining:
                    group.recipients = tuple(sorted(remaining))
                    resume = state.get("checkpoint") or (review or {}).get("checkpoint")
                    checking = self.verifier.start(group, checkpoint=resume, escalating=True,
                                                   exclusive=delta["complete"] and not review)
                    result = checking.advance(lease.limit)
                    checks = result["checks"]
                    positions = result["positions"]
                    pairs = result.get("pairs", 0)
                    reused = len(result["reused"])
                    pending = result["pending"]
                    if pending:
                        checkpoint = checking.pending.checkpoint()
                    for entry, check in checks.items():
                        if check["first_unresolved"] is not None:
                            unresolved[entry] = dict(check=check, cursor=result.get("suspended", {}).get(entry))
                    if set(checks) | set(pending) != remaining or set(checks) & set(pending):
                        raise ValueError("missing recipient in continuation")
                stage = "check" if pending else "finished"
        stats = json.loads(group.work.stats())
        status = "ready"
        if stage == "finished":
            status = "parked" if unresolved else "finished"
        if status != "finished":
            state.update(owner=base64.b64encode(group.work.snapshot()).decode(),
                         verified=sorted(set(done) | {e for e in checks if e not in unresolved}),
                         checkpoint=checkpoint, blocked=unresolved)
        batch = prepare(group, checks, epoch=payload["epoch"]) if checks or published else None
        payload = pack(dict(publication=batch, comparisons=comparisons, visible=published, status=status, stage=stage,
                            progress=state if status != "finished" else None,
                            counts=dict(guest_calls=stats["calls"], fuel=stats["fuel_used"],
                                        retries=stats["retries"], positions=positions, pairs=pairs,
                                        reused=reused, checked=len(checks), slices=1)))
        return native_workers.frame_advance(lease, payload)


class FittedReplay:
    """Own proposal admission, visible delivery and publication at one boundary."""

    def __init__(self, catalog, root, *, restore=False, rules=None, epoch=None, compare_rewrites=False, **limits):
        from .obligations import WorkLedger
        from .publication import Publisher
        from .state import RecoveryPoints

        self.root = Path(root)
        self.catalog = Path(catalog)
        self.root.mkdir(parents=True, exist_ok=True)
        self.rules = tuple(_native.REWRITE_RULES if rules is None else rules)
        self.compare_rewrites = compare_rewrites
        self.saved = None
        self.generation = 0
        self.rejected = []
        self.points = RecoveryPoints(self.root)
        with ExitStack() as stack:
            guard = stack.enter_context((self.root / "publisher.lock").open("a+b"))
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            directory = self.root / "prompts"
            if not (directory / "projection.json").exists():
                matching.project_catalog(catalog, directory)
            self.snapshot = matching.read_projection(directory)
            path = directory / "ranges.json"
            if not path.exists():
                from .state import fsync_directory
                temp = directory / "pending"
                temp.write_bytes(encode(matching.build_ranges(directory, self.snapshot)))
                temp.replace(path)
                fsync_directory(directory)
            ranges = json.loads(path.read_bytes())
            mapping = stack.enter_context(matching.open_ranges(directory, ranges))
            self.worker_args = (str(catalog), self.snapshot, mapping, ranges["digest"], str(self.root / "cache.sqlite"))
            self.worker = EvaluationWorker(*self.worker_args)
            stack.callback(self.worker.close)
            self.index = self.worker.index
            self.configuration = dict(snapshot=self.snapshot["snapshot"], rules=list(self.rules),
                                      visible=ranges, policy="prefix-fuel/v1",
                                      guest=address(_native.guest_bytes()))
            self.db = db = sqlite3.connect(self.root / "current.sqlite", isolation_level=None)
            stack.callback(db.close)
            if restore:
                record, self.saved, self.rejected = self.points.restore(db, self.configuration)
                self.generation = record["generation"]
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS replay_inputs(id INTEGER PRIMARY KEY CHECK(id=1), config BLOB);
                CREATE TABLE IF NOT EXISTS proposals_seen(id TEXT PRIMARY KEY, digest TEXT, failed BLOB);
                CREATE TABLE IF NOT EXISTS evaluation_counts(key TEXT PRIMARY KEY, n INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS comparison_log(key TEXT PRIMARY KEY,data BLOB);
                CREATE TABLE IF NOT EXISTS visible_delivery(seq INTEGER PRIMARY KEY, request BLOB, delta BLOB);
            """)
            db.execute("INSERT OR IGNORE INTO replay_inputs VALUES(1,?)", (encode(self.configuration),))
            if db.execute("SELECT config FROM replay_inputs").fetchone()[0] != encode(self.configuration):
                raise ValueError("incompatible evaluation configuration")
            existing = db.execute("SELECT 1 FROM sqlite_schema WHERE name='discovery_epoch'").fetchone()
            prior = db.execute("SELECT epoch FROM discovery_epoch").fetchone() if existing else None
            if epoch is None:
                epoch = prior[0] if prior else 1
            self.publisher = Publisher(db, self.snapshot, epoch=epoch)
            rewrite_failures.restore_revocations(self)
            self.ledger = WorkLedger(db, **limits)
            if restore and self.publisher.verify() != record["inputs"]["roots"]:
                raise ValueError("changed membership at recovery")
            self.ledger.recover()
            self.spool = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=self.root)))
            self._resources = stack.pop_all()

    def __enter__(self):
        return self

    def close(self):
        self._resources.close()

    def __exit__(self, *args):
        self.close()

    def enqueue(self, proposals):
        """Idempotent by the producing run and cursor. A retry cannot change a fit."""
        batch = matching.FittedBatch(self.index, self.snapshot, rules=self.rules,
                                    policy=self.configuration["policy"])
        for proposal in proposals:
            batch.register(**proposal)
        def unseen(p, failed=False):
            raw = pack(p)
            row = self.db.execute("SELECT digest FROM proposals_seen WHERE id=?", (p["id"],)).fetchone()
            if row:
                if row[0] != address(raw):
                    raise ValueError("conflicting proposal delivery")
                return False
            self.db.execute("INSERT INTO proposals_seen VALUES(?,?,?)",
                            (p["id"], address(raw), raw if failed else None))
            return True

        count = 0
        with publication_transaction(self.db):
            for failure in batch.failed:
                unseen(failure, True)
            for group in batch.start():
                new = [p for p in group.proposals if unseen(p)]
                if new:
                    request = pack(dict(group_payload(group, new), epoch=self.publisher.epoch, compare=self.compare_rewrites))
                    key = address(request)
                    self.ledger.submit(key, key.encode(), [(0, self.snapshot["coverage"]["available"])],
                                       results=(request,), execution_key=group.identity)
                    count += 1
        return count

    def _restore_originals(self, lease):
        batch = matching.FittedBatch(self.index, self.snapshot, rules=(), policy=self.configuration["policy"])
        payload = unpack(lease.results[0])
        for proposal in payload["proposals"]:
            linked = self.db.execute("SELECT 1 FROM fitted_proposals WHERE id=?", (proposal["id"],)).fetchone()
            run = "fallback/" + proposal["id"] if linked else proposal["run"]
            batch.register(run=run, cursor=proposal["cursor"], entry=proposal["prompt"]["entry"],
                           origin=proposal["origin"], model_version=proposal["model_version"], solver=proposal["solver"],
                           policy=proposal["policy"], rng_ref=proposal["rng_ref"], structure=proposal["structure"],
                           assignment=proposal["assignment"], executable=proposal["rewrite"]["original"]["executable"])
        self.ledger.finish(lease)
        for group in batch.start():
            restored = dict(group_payload(group, group.proposals), epoch=self.publisher.epoch)
            target = payload.get("review")
            if target:
                restored["review"] = dict(target, checkpoint=None)
            data = pack(restored)
            key = address(data)
            self.ledger.submit(key, key.encode(), lease.spans, queue="maintenance" if target else "fresh",
                               results=(data,), execution_key=group.identity)
            if target:
                self.db.execute("UPDATE review_items SET work=? WHERE work=?", (key, lease.work_id))

    def claim(self, owner="local", *, only_review=None):
        return self.ledger.claim(owner, review=hasattr(self, "service"), only_review=only_review)

    def execute(self, lease):
        return self.worker.advance(lease)

    def receive(self, lease, frames):
        def commit(payload, checksum):
            reply = unpack(payload)
            self.worker.verifier.validate()
            with publication_transaction(self.db):
                for row in reply["comparisons"]:
                    self.db.execute("INSERT INTO comparison_log VALUES(?,?)", (row["key"], pack(row)))
                    rewrite_failures.revoke_on_difference(self, row)
                batch = reply.get("publication")
                if reply.get("fallback") or batch and rewrite_failures.affected_selection(self.db, batch["proposals"]):
                    self._restore_originals(lease)
                    return checksum
                target = unpack(lease.results[0])["review"] if lease.queue == "maintenance" else None
                if target and not self.service.valid(target):
                    self.ledger.finish(lease)
                    self.service.finish(target["job"], target["number"], {}, "stale")
                    return checksum
                if reply["status"] == "finished":
                    self.ledger.finish(lease)
                else:
                    parked = reply["status"] == "parked"
                    self.ledger.yield_work(lease, cursor=lease.cursor + 1,
                        results=(lease.results[0], pack(reply["progress"])),
                        queue="maintenance" if target else "rare" if parked else reply["stage"],
                        reason="paused" if parked else "yielded")
                batch = reply["publication"]
                receipts = {}
                if batch is not None and (not target or reply["status"] == "finished"):
                    receipts = self.publisher.publish(batch)
                if target:
                    if reply["status"] == "finished":
                        self.service.finish(target["job"], target["number"], receipts, "done")
                    elif reply["status"] == "parked":
                        self.service.finish(target["job"], target["number"], {}, "unavailable")
                    else:
                        self.db.execute("UPDATE review_items SET reserved=? WHERE work=?",
                            (len(lease.results[0]) + len(pack(reply["progress"])), lease.work_id))
                elif reply["visible"] is not None:
                    self.db.execute("INSERT INTO visible_delivery(request,delta) VALUES(?,?)",
                                    (lease.results[0], pack(reply["visible"])))
                self.db.executemany("""INSERT INTO evaluation_counts VALUES(?,?)
                    ON CONFLICT(key) DO UPDATE SET n=n+excluded.n""", reply["counts"].items())
            return checksum

        return native_workers.receive_advance(lease, frames, commit)

    def step(self):
        lease = self.claim()
        if lease is None:
            return False
        try:
            self.receive(lease, self.execute(lease))
        except BaseException:
            self.ledger.interrupt(lease)
            raise
        return True

    def dispatch(self, pool, capacity):
        while pool.depth("visible") < capacity:
            lease = self.claim("check")
            if lease is None:
                break
            try:
                job = self.job(lease)
                pool.submit("visible", job)
            except BaseException:
                self.ledger.interrupt(lease)
                raise
        pool.dispatch_checks()

    def job(self, lease):
        path = self.spool / f"{lease.work_id}-{lease.epoch}"
        packed = None
        if sum(map(len, lease.results)) > native_workers.MAX // 4:
            with path.with_suffix(".request").open("xb") as f:
                for data in lease.results:
                    f.write(data)
            packed = [(len(v), address(v)) for v in lease.results]
            lease = replace(lease, results=())
        return dict(evaluation=self.worker_args, cursor=lease.cursor, lease=lease,
                    staging=path, packed=packed)

    def complete(self, job, result, error):
        issued = job["lease"]
        lease = self.ledger.get(issued.work_id)
        if lease is None or replace(lease, results=issued.results) != issued:
            raise ValueError("stale worker reply")
        path = job["staging"]
        try:
            if error:
                raise RuntimeError(f"{native_workers.advance_context(lease)}: {error}")
            self.receive(lease, native_workers.read_frames(path) if result is None else result)
        except BaseException:
            self.ledger.interrupt(lease)
            if error == "worker_failure":
                return
            raise
        finally:
            path.unlink(missing_ok=True)
            path.with_suffix(".request").unlink(missing_ok=True)

    def drain(self, *, workers=0):
        if not workers:
            while self.step():
                pass
            return
        from .workers import Workers
        pool = Workers(str(self.catalog), fast_workers=1, solver_workers=1, check_workers=workers)
        try:
            while True:
                self.dispatch(pool, workers)
                if not pool.depth():
                    break
                for _, job, result, error in pool.poll(0.1):
                    self.complete(job, result, error)
        finally:
            pool.close()
            self.ledger.recover()

    def stats(self):
        return Counter(dict(self.db.execute("SELECT key,n FROM evaluation_counts")), **self.ledger.stats())

    def save(self, bundle):
        return self.points.save(self.db, dict(configuration=self.configuration,
                                               roots=self.publisher.roots()), bundle)

def worker_slice(worker, job):
    lease = job["lease"]
    path = job["staging"]
    if job["packed"]:
        with path.with_suffix(".request").open("rb") as f:
            results = []
            for size, digest in job["packed"]:
                block = f.read(size)
                if len(block) != size or address(block) != digest:
                    raise ValueError("broken input segment")
                results.append(block)
            if f.read(1):
                raise ValueError("trailing input data")
            lease = replace(lease, results=tuple(results))
    return native_workers.stage_frames(path, worker.advance(lease))


class CurrentArchive(FittedReplay):
    """One committed work image alongside each learner and its search position."""

    def __init__(self, catalog, root, *, epoch=None):
        from .state import RecoveryPoints

        records = RecoveryPoints(root)._records()
        if not records and (Path(root) / "archive.sqlite").exists():
            raise ValueError("migrate the stopped archive before continuing")
        super().__init__(catalog, root, restore=bool(records), slice_limit=256, epoch=epoch)
        try:
            if not records and self.db.execute("SELECT 1 FROM proposals_seen LIMIT 1").fetchone():
                raise ValueError("uncommitted training state without a recovery point")
            self.staging = self.db
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS proposal_templates(period TEXT,digest TEXT,generation INTEGER,
                                                             PRIMARY KEY(period,digest));
                CREATE TABLE IF NOT EXISTS templates(period TEXT,digest TEXT,PRIMARY KEY(period,digest));
                CREATE TABLE IF NOT EXISTS training_status(summary TEXT);
            """)
            self.view = None
            self.refresh()
        except BaseException:
            self.close()
            raise

    def refresh(self):
        """Update affected entries only, strictly between learner draws."""
        if self.view is None:
            self.view = self.publisher.training()
            changed = self.view.entry_ids
            self.lengths = {}
            self.full = self.reserved = 0
            prior = set()
        else:
            if self.view.generation == self.publisher.generation:
                return (), ()
            changed = self.publisher.changed_entries(self.view.generation)
            prior = {e for e in changed if e in self.view.examples}
            self.publisher.refresh_training(self.view)
        self.examples = self.view.examples
        self.training_rows = self.view.training_rows
        self.entry_ids = self.view.entry_ids
        self.verified_structures = len(self.view.support)
        for entry in changed:
            matched, held = self.lengths.pop(entry, (0, 0))
            self.full -= matched >= 100
            self.reserved -= held
        for entry, matched, held in self.db.execute("""
                SELECT c.entry,max(json_extract(v.result,'$.matched')),max(json_extract(v.result,'$.held_out'))
                FROM current_support c JOIN recipient_verdicts v ON v.id=c.verdict
                WHERE c.entry IN (SELECT value FROM json_each(?)) GROUP BY c.entry""",(json.dumps(changed),)):
            self.lengths[entry] = matched, held
            self.full += matched >= 100
            self.reserved += held
        self.short = len(self.entry_ids) - self.full
        return changed, prior

    def donor_parent(self, entry, structure):
        from .attribution import reference

        row = self.publisher.verdict(self.view.support[entry, structure])
        return dict(origin=row["proposals"][0]["origin"],
                    reference=reference(entry, structure, row["binding"]["assignment"]))

    def publish(self, bundle, progress, elapsed):
        records = self.points._records()
        n = int(records[0].name[:16]) + 1 if records else 1
        with publication_transaction(self.db):
            self.db.execute("INSERT OR IGNORE INTO proposal_templates SELECT period,digest,? FROM templates", (n,))
            self.db.execute("DELETE FROM templates")
        summary = dict(progress, save_generation=n, elapsed_seconds=elapsed())
        with publication_transaction(self.db):
            self.db.execute("DELETE FROM training_status")
            self.db.execute("INSERT INTO training_status VALUES(?)", (encode(summary).decode(),))
        self.generation = self.save(dict(bundle=bundle, summary=summary))["generation"]

    def deliveries(self):
        for seq, request, delta in self.db.execute("SELECT * FROM visible_delivery ORDER BY seq").fetchall():
            yield unpack(request)["proposals"], unpack(delta)
            self.db.execute("DELETE FROM visible_delivery WHERE seq=?", (seq,))
