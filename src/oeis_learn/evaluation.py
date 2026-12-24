"""Single-writer evaluation queue. Worker replies are tentative until publication."""

import base64
from collections import Counter
from contextlib import ExitStack
import fcntl
import tempfile
import time
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import zlib

from . import _native, matching, native_workers, qualification, rewrite, rewrite_failures, rewrite_metrics
from .compact import publication_transaction
from .tested import encode, TestedStore
from .timing import record_sample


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
        extensions = {}
        unresolved = state.get("blocked", {})
        # Only explicit reactivation can lease a parked owner. Reopen one
        # suspended stream at its authenticated gap, keeping sibling evidence.
        resumed = False
        if lease.queue == "rare" and not state.get("checkpoint"):
            for entry, blocked in list(unresolved.items()):
                if isinstance(blocked, dict) and blocked.get("cursor"):
                    state["checkpoint"] = blocked["cursor"]
                    del unresolved[entry]
                    resumed = True
                    break
        published = None
        pending = {}
        # Once matching finishes, late verifier responses cannot change
        # the correction candidates or the visible match classification.
        comparisons = []
        comparison_positions = visible_positions = 0
        fallback = False
        if "probes" in state:
            delta = state["comparing"]
        elif "comparing" in state:
            delta = state["comparing"]
            group.recipients = tuple(delta["survivors"])
            info = rewrite.advance_comparison(self.verifier.reader, group, delta, state.get("pair"),
                                              lease.limit, cache=self.store)
            comparison_positions = info["positions"]
            comparisons = info["comparisons"]
            state["pair"] = info["checkpoint"]
            if info["complete"]:
                fallback = not info["accepted"] or state.pop("probe_failed", False)
                state["visible"] = published = state.pop("comparing")
                state.pop("pair")
        elif delta is None:
            delta = group.advance(lease.limit)
            answers = delta.pop("answers")
            if not review and delta["complete"]:
                # The diversity signature includes only actual origin positions.
                by_index = {row["index"]: (row["outcome"], row.get("value")) for row in answers}
                delta["behaviors"] = sorted({address(encode([(i, by_index[i]) for i, _ in self.index.prompt(entry)]))
                                              for entry in delta["origins"]})
            if review and not review.get("universal"):
                delta["survivors"] = [e for e in delta["survivors"] if e == review["entry"]]
            stalled = not delta["complete"] and delta["new_calls"] == 0
            if delta["complete"] or stalled:
                changed = any(map(rewrite.changed, group.proposals))
                # Every changed candidate reaching qualification gets a full
                # paired check. Pure training misses need no b-file scan.
                full = bool(payload.get("compare") or delta["survivors"])
                probes = rewrite.visible_probes(group, delta, answers, full) if changed else None
                if changed and (probes or full):
                    state["comparing"] = delta
                    if probes:
                        state["probes"] = probes
                else:
                    state["visible"] = published = delta
            if stalled:
                unresolved["visible"] = "execution"
        else:
            group.recipients = tuple(delta["survivors"])
        if "probes" in state:
            group.recipients = tuple(delta["survivors"])
            probes = state["probes"]
            result, visible_positions = rewrite.advance_probes(group, probes, lease.limit)
            if result is not None:
                del state["probes"]
                comparisons = result
                failed = any(row["evidence"]["disposition"] != "improvement" for row in result)
                if probes["full"]:
                    state["probe_failed"] = failed
                else:
                    fallback = failed
                    state["visible"] = published = state.pop("comparing")
        if fallback or (review and review.get("stage_only") and published is not None):
            # A failed selection must never leak its visible deltas. Stage-only
            # maintenance records a choice but cannot publish a recipient.
            stats = json.loads(group.work.stats())
            counts = dict(slices=1, maintenance_slices=int(bool(review)),
                          guest_calls=stats["calls"], fuel=stats["fuel_used"], retries=stats["retries"],
                          comparison_positions=comparison_positions, visible_comparison_positions=visible_positions)
            return native_workers.frame_advance(lease, pack(dict(
                fallback=fallback, comparisons=comparisons, counts=counts)))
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
                    extensions = qualification.observe_extensions(self.store, group, checks)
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
        if review and review.get("universal"):
            # The review cursor and all recipients are one publication. Save
            # earlier settlements in the lease instead of losing the short
            # sources while a later recipient continues over several slices.
            settled = state.setdefault("review_settled", {})
            if set(settled) != set(done) or settled.keys() & checks.keys():
                raise ValueError("inconsistent staged review evidence")
            settled.update((entry, check) for entry, check in checks.items() if entry not in unresolved)
            batch = None
            if status == "finished":
                group.recipients = tuple(delta["survivors"])
                if set(settled) != set(group.recipients):
                    raise ValueError("missing universal review recipient")
                batch = prepare(group, settled, epoch=payload["epoch"])
        else:
            batch = prepare(group, checks, epoch=payload["epoch"]) if checks or published else None
        observations = Counter(extensions, resumed=int(resumed))
        if published is not None:
            observations.update(visible_recipients=len(published["survivors"]),
                                exclusions=published["excluded"], unresolved=published["unresolved"])
        for check in checks.values():
            observations["stop_" + check["stop_reason"]] += 1
            for retry in check.get("retries", []):
                for limit, _ in retry["attempts"]:
                    observations[f"tier_{limit}"] += retry["end"] - retry["start"]
        observations.update(maintenance_slices=int(bool(review)), comparison_positions=comparison_positions,
                            visible_comparison_positions=visible_positions)
        observations["programs"] = int(status == "finished")
        payload = pack(dict(publication=batch, comparisons=comparisons, visible=published, status=status, stage=stage,
                            progress=state if status != "finished" else None,
                            counts=dict(guest_calls=stats["calls"], fuel=stats["fuel_used"],
                                        retries=stats["retries"], positions=positions, pairs=pairs,
                                        reused=reused, checked=len(checks), slices=1, **observations)))
        return native_workers.frame_advance(lease, payload)


class FittedReplay:
    """Own proposal admission, visible delivery and publication at one boundary."""

    def __init__(self, catalog, root, *, restore=False, rules=None, epoch=None, compare_rewrites=False, detailed=False, **limits):
        from .obligations import WorkLedger
        from .publication import Publisher
        from .state import RecoveryPoints

        self.profile = {}
        self.detailed = detailed
        index_start = time.monotonic_ns() if detailed else None
        self.root = Path(root)
        self.catalog = Path(catalog)
        self.root.mkdir(parents=True, exist_ok=True)
        self.rules = tuple(_native.DISCOVERY_REWRITE_RULES if rules is None else rules)
        self.compare_rewrites = compare_rewrites
        self.saved = None
        self.generation = 0
        self.rejected = []
        self.points = RecoveryPoints(self.root)
        with ExitStack() as stack:
            guard = stack.enter_context((self.root / "publisher.lock").open("a+b"))
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if restore is None:
                # Training can recover only an acknowledged pair of work and learner.
                # Decide under the publisher lock, including on the very first start.
                restore = bool(self.points._records())
                if not restore:
                    if (self.root / "archive.sqlite").exists():
                        raise ValueError("migrate the stopped archive before continuing")
                    tails = [self.root / ("current.sqlite" + suffix) for suffix in ("", "-wal", "-shm", "-journal")]
                    if any(p.exists() for p in tails):
                        quarantine = Path(tempfile.mkdtemp(prefix="uncommitted-", dir=self.root))
                        for tail in tails:
                            if tail.exists():
                                tail.rename(quarantine / tail.name)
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
            if detailed:
                record_sample(self.profile, "catalog", index_ns=time.monotonic_ns() - index_start)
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
                CREATE TABLE IF NOT EXISTS rewrite_counts(
                    channel TEXT,rule TEXT,metric TEXT,n INTEGER NOT NULL,PRIMARY KEY(channel,rule,metric)
                ) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS visible_behaviors(id BLOB PRIMARY KEY) WITHOUT ROWID;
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
        start = time.monotonic_ns() if self.detailed else None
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

        count = failures = admitted = 0
        with publication_transaction(self.db):
            for failure in batch.failed:
                failures += unseen(failure, True)
            for group in batch.start():
                new = [p for p in group.proposals if unseen(p)]
                if new:
                    request = pack(dict(group_payload(group, new), epoch=self.publisher.epoch, compare=self.compare_rewrites))
                    key = address(request)
                    self.ledger.submit(key, key.encode(), [(0, self.snapshot["coverage"]["available"])],
                                       results=(request,), execution_key=group.identity)
                    count += 1
                    admitted += len(new)
            self.count(arrivals=admitted, failed_fits=failures, groups=count)
        if self.detailed:
            record_sample(self.profile, "fresh", enqueue_ns=time.monotonic_ns() - start)
        return count

    def count(self, **values):
        self.db.executemany("""INSERT INTO evaluation_counts VALUES(?,?)
            ON CONFLICT(key) DO UPDATE SET n=n+excluded.n""", ((k, n) for k, n in values.items() if n))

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
                # The old selected executable and its survivor set no longer
                # apply. Bind the replacement work to the post-withdrawal view.
                restored["review"] = dict(target, checkpoint=None, universal=True,
                                          generation=self.publisher.generation)
            data = pack(restored)
            key = address(data)
            self.ledger.submit(key, key.encode(), lease.spans, queue="maintenance" if target else "fresh",
                               results=(data,), execution_key=group.identity)
            if target:
                self.db.execute("UPDATE review_items SET work=? WHERE work=?", (key, lease.work_id))
                self.db.execute("UPDATE review_runnable SET work=? WHERE work=?", (key, lease.work_id))

    def claim(self, owner="local", *, only_review=None):
        return self.ledger.claim(owner, review=hasattr(self, "service"), only_review=only_review)

    def execute(self, lease):
        return self.worker.advance(lease)

    def receive(self, lease, frames, *, spilled=0):
        start = time.monotonic_ns() if self.detailed else None
        def commit(payload, checksum):
            reply = unpack(payload)
            self.worker.verifier.validate()
            sql_start = time.monotonic_ns() if self.detailed else None
            with publication_transaction(self.db):
                target = unpack(lease.results[0])["review"] if lease.queue == "maintenance" else None
                if target:
                    self.service.account(target["job"], reply["counts"])
                if target and not self.service.valid(target):
                    self.ledger.finish(lease)
                    self.service.finish(target["job"], target["number"], {}, "stale")
                    return checksum
                channel = "maintenance" if target else "training"
                for row in reply["comparisons"]:
                    row["channel"] = channel
                    if target:
                        row["job"] = target["job"]
                    self.db.execute("INSERT INTO comparison_log VALUES(?,?)", (row["key"], pack(row)))
                    rewrite_failures.revoke_on_difference(self, row)
                rewrite_metrics.record(self.db, channel, reply["comparisons"])
                if target and target.get("stage_only") and "fallback" in reply:
                    proposals = unpack(lease.results[0])["proposals"]
                    original = reply["fallback"] or rewrite_failures.affected_selection(self.db, proposals)
                    staged = proposals[0]["rewrite"]["original" if original else "selected"]
                    self.ledger.finish(lease)
                    self.service.finish(target["job"], target["number"], dict(staged=staged), "done")
                    self.count(spill_bytes=spilled, **reply["counts"])
                    return checksum
                batch = reply.get("publication")
                if reply.get("fallback") or batch and rewrite_failures.affected_selection(self.db, batch["proposals"]):
                    self.count(spill_bytes=spilled, **reply["counts"])
                    self._restore_originals(lease)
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
                    self.db.executemany("INSERT OR IGNORE INTO visible_behaviors VALUES(?)",
                                        ((bytes.fromhex(d),) for d in reply["visible"].pop("behaviors", ())))
                    self.db.execute("INSERT INTO visible_delivery(request,delta) VALUES(?,?)",
                                    (lease.results[0], pack(reply["visible"])))
                self.count(spill_bytes=spilled, **reply["counts"])
            if self.detailed:
                record_sample(self.profile, lease.queue, publish_ns=time.monotonic_ns() - start,
                              sqlite_ns=time.monotonic_ns() - sql_start,
                              request_bytes=sum(map(len, lease.results)), reply_bytes=len(payload),
                              continuation_bytes=len(pack(reply["progress"])) if reply["progress"] else 0,
                              **{k: reply["counts"].get(k, 0) for k in
                                 ("guest_calls", "pairs", "fuel", "positions", "retries")})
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
                    staging=path, packed=packed, sent_ns=time.monotonic_ns() if self.detailed else None)

    def complete(self, job, result, error):
        issued = job["lease"]
        lease = self.ledger.get(issued.work_id)
        if lease is None or replace(lease, results=issued.results) != issued:
            raise ValueError("stale worker reply")
        path = job["staging"]
        try:
            if error == "worker_failure" or isinstance(error, dict) and error.get("cause") == "transport_timeout":
                # Transport expiry loses the owner, not the evidence accumulated before dispatch.
                self.ledger.interrupt(lease)
                return
            if error:
                raise RuntimeError(f"{native_workers.advance_context(lease)}: {error}")
            if job.get("sent_ns") is not None:
                result, queue_ns, worker_ns = result
                record_sample(self.profile, lease.queue, queue_ns=queue_ns, worker_ns=worker_ns)
            spilled = (sum(map(len, lease.results)) if job.get("packed") else 0)
            if result is None:
                spilled += path.stat().st_size
            self.receive(lease, native_workers.read_frames(path) if result is None else result, spilled=spilled)
        except BaseException:
            self.ledger.interrupt(lease)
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

    def rewrite_settings(self):
        return dict(rewrite_rules=list(self.rules), rewrite_guard="validation",
                    comparison_rate=100 if self.compare_rewrites else 0)

    def rewrite_report(self):
        return rewrite_metrics.report(self.db)

    def stats(self):
        data = Counter(dict(self.db.execute("SELECT key,n FROM evaluation_counts")), **self.ledger.stats())
        data["offered"], data["sampled"], data["used"] = self.db.execute(
            "SELECT offered,sampled,used FROM learning_state").fetchone()
        data["pending_checks"] = data["visible_recipients"] + data["resumed"] - data["checked"]
        data["exhausted"] = data["stop_fuel_exhausted"]
        data["source_limited"] = data["stop_source_limited"]
        # Expose bounded counter names to the portable profiler. Keep the
        # individual traces and per-rule breakdown in the local archive.
        for channel, metric, n in self.db.execute(
                "SELECT channel,metric,n FROM rewrite_counts WHERE rule=''"):
            data[f"rewrite.{channel}.{metric}"] = n
        return data

    def save(self, bundle):
        return self.points.save(self.db, dict(configuration=self.configuration,
                                               roots=self.publisher.roots()), bundle)

def worker_slice(worker, job):
    lease = job["lease"]
    path = job["staging"]
    start = time.monotonic_ns() if job.get("sent_ns") is not None else None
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
    result = native_workers.stage_frames(path, worker.advance(lease))
    if start is not None:
        return result, start - job["sent_ns"], time.monotonic_ns() - start
    return result


class CurrentArchive(FittedReplay):
    """One committed work image alongside each learner and its search position."""

    def __init__(self, catalog, root, *, epoch=None, detailed=False):
        super().__init__(catalog, root, restore=None, slice_limit=256, epoch=epoch, detailed=detailed)
        try:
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
            self.bands = dict.fromkeys(qualification.CURRENT_BANDS, 0)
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
            if matched:
                self.bands[qualification.current_band(matched)] -= 1
            self.full -= matched >= 100
            self.reserved -= held
        for entry, matched, held in self.db.execute("""
                SELECT c.entry,max(json_extract(v.result,'$.matched')),max(json_extract(v.result,'$.held_out'))
                FROM current_support c JOIN recipient_verdicts v ON v.id=c.verdict
                WHERE c.entry IN (SELECT value FROM json_each(?)) GROUP BY c.entry""",(json.dumps(changed),)):
            self.lengths[entry] = matched, held
            self.bands[qualification.current_band(matched)] += 1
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
