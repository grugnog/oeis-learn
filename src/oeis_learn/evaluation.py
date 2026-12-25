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
from .obligations import WorkPressure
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
        self.executions = str(Path(cache).with_name("executions.sqlite"))
        self.publication = Path(cache).with_name("current.sqlite")
        self.reader = None
        self.verifier = qualification.OriginalVerifier(catalog, manifest, self.store)

    def close(self):
        self.store.close()
        if self.reader is not None:
            self.reader.close()

    def _reader(self):
        if self.reader is None and self.publication.is_file():
            self.reader = sqlite3.connect(self.publication.resolve().as_uri() + "?mode=ro", uri=True)
        return self.reader

    def live(self, candidates):
        """The native execution cache asks only when under byte pressure."""
        if self._reader() is None:
            return []
        query = "SELECT id FROM work_items WHERE id IN (SELECT value FROM json_each(?))"
        return [work for work, in self.reader.execute(query, (json.dumps(candidates),))]

    def committed(self, evaluation, entries, allowance):
        if self._reader() is None:
            return {}
        query = """SELECT s.entry,s.stamp,v.result FROM verified_source s
                   JOIN recipient_verdicts v ON v.evaluation=s.evaluation AND v.entry=s.entry
                   WHERE s.evaluation=? AND s.entry IN (SELECT value FROM json_each(?))
                   AND NOT EXISTS(SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')"""
        return {e: (stamp, check) for e, stamp, data in self.reader.execute(query, (evaluation, json.dumps(entries)))
                if (check := json.loads(data)).get("allowance", 0) == allowance}

    def advance(self, lease, *, staging=None):
        from .publication import prepare

        request, *progress = lease.results
        payload = unpack(request)
        if address(request).encode() != lease.versions:
            raise ValueError("wrong frozen inputs")
        group = matching.reopen_group(self.index, self.snapshot, payload)
        group.work.share(self.executions, lease.work_id, self.live)
        allowance = lease.allowance.bit_length() - 1
        review = payload.get("review")
        state = unpack(progress[0]) if progress else {}
        if state:
            group.work.restore(base64.b64decode(state["owner"], validate=True))
        group.work.allowance(allowance)
        delta = state.get("visible")
        correction = None
        stamps = {}
        probe_budget = lease.limit
        checking_only = "visible" in state and not state.get("parked")
        done = state.get("verified", [])
        checks = {}
        checkpoint = None
        positions = pairs = reused = 0
        extensions = {}
        unresolved = state.get("blocked", {})
        # Each explicit retry visits each old gap at most once. Newly blocked
        # siblings cannot spin in the same pass, even after a process restart.
        resumed = state.pop("parked", False)
        if resumed:
            state["retry"] = sorted(unresolved)
        retry = state.get("retry", [])
        if "visible" in retry:
            retry.remove("visible")
            del unresolved["visible"]
            state.pop("visible", None)
            delta = None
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
            probe_budget -= delta["new_calls"]
            # A distant layout gap cannot suppress a settled prompt.
            by_index = {r["index"]: (r["outcome"], r.get("value")) for r in answers
                        if r["outcome"] in ("value", "invalid_operation")}
            if not review and not payload.get("fallback"):
                settled = {e: score for e, score in delta["origins"].items()
                           if all(i in by_index for i, _ in self.index.prompt(e))}
                delta["behaviors"] = sorted({address(encode([(i, by_index[i]) for i, _ in self.index.prompt(e)]))
                                              for e in settled})
            if review and not review.get("universal"):
                delta["survivors"] = [e for e in delta["survivors"] if e == review["entry"]]
            stalled = not delta["complete"] and (not delta["new_calls"] or delta.get("worker_failure"))
            if delta["complete"] or stalled:
                if not review and not payload.get("fallback"):
                    prior = state.get("delivered", {})
                    correction = dict(delta, origins={e: s for e, s in settled.items() if e not in prior},
                                      survivors=sorted(set(delta["survivors"]) - set(state.get("hits", ()))))
                    state.update(delivered=sorted(set(prior) | settled.keys()), hits=delta["survivors"])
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
                unresolved["visible"] = dict(positions=delta["missing_origin_positions"],
                    layouts=delta["unresolved"], reasons=sorted({r["outcome"] for r in answers
                    if r["outcome"] not in ("value", "invalid_operation")}))
        else:
            group.recipients = tuple(delta["survivors"])
        if "probes" in state:
            group.recipients = tuple(delta["survivors"])
            probes = state["probes"]
            result, visible_positions = rewrite.advance_probes(group, probes, probe_budget)
            if result is not None:
                del state["probes"]
                comparisons = result
                failed = any(row["evidence"]["disposition"] not in ("agreement", "improvement") for row in result)
                if probes["full"]:
                    state["probe_failed"] = failed
                else:
                    fallback = failed
                    state["visible"] = published = state.pop("comparing")
        decisions = state.setdefault("decisions", {})
        for row in comparisons:
            evidence = row["evidence"]
            decision = decisions.setdefault(row["proposal"], dict(scopes={}, disposition="accepted"))
            if evidence["disposition"] == "rejected" or evidence.get("first_difference"):
                decision["disposition"] = "rejected"
            elif decision["disposition"] != "rejected" and (
                    not evidence["complete"] or evidence["disposition"] == "inconclusive"):
                decision["disposition"] = "inconclusive"
            key = row["scope"] + "_" + row["status"]
            decision["scopes"][key] = decision["scopes"].get(key, 0) + 1
        final = state.pop("decisions") if published is not None else {}
        if published is not None:
            for proposal in group.proposals:
                if rewrite.changed(proposal):
                    final.setdefault(proposal["id"], dict(scopes={}, disposition="unchecked"))
        if fallback or (review and review.get("stage_only") and published is not None):
            # Hidden comparison can veto publication, never an origin correction.
            stats = json.loads(group.work.stats())
            counts = dict(slices=1, maintenance_slices=int(bool(review)),
                          guest_calls=stats["calls"] + stats.get("comparison_calls", 0),
                          fuel=stats["fuel_used"] + stats.get("comparison_fuel", 0), retries=stats["retries"],
                          comparison_positions=comparison_positions, visible_comparison_positions=visible_positions)
            return native_workers.frame_advance(lease, pack(dict(
                fallback=fallback, comparisons=comparisons, decisions=final,
                correction=correction, counts=counts)), staging=staging)
        stage = "group"
        if "visible" in state:
            stage = "check"
            if published is None or not delta["survivors"]:
                resume = state.get("checkpoint")
                remaining = set(delta["survivors"]) - set(done) - unresolved.keys()
                if retry and not resume:
                    entry = retry.pop(0)
                    blocked = unresolved.pop(entry)
                    state["active"] = [entry]
                    resume = blocked.get("cursor")
                    remaining.add(entry)
                if remaining:
                    # Limit reader setup, stamp reads and receipt payload independently
                    # of the position budget. A native cursor belongs to this exact set.
                    active = state.pop("active", None) or sorted(remaining)[:64]
                    group.recipients = tuple(active)
                    if not resume and not state.get("started"):
                        resume = (review or {}).get("checkpoint")
                    state["started"] = True
                    probes = [(e, n) for e, n in payload.get("probes", ()) if e in active] if not resume else []
                    committed = self.committed(payload["identity"], active, allowance) if not resume and not probes else None
                    checking = self.verifier.start(group, checkpoint=resume, escalating=True,
                                                   exclusive=True, allowance=allowance, probes=probes, committed=committed)
                    result = checking.advance(lease.limit)
                    checks = result["checks"]
                    stamps = result["stamps"]
                    extensions = qualification.observe_extensions(self.store, group, checks)
                    positions = result["positions"]
                    pairs = result.get("pairs", 0)
                    reused = len(result["reused"])
                    pending = result["pending"]
                    if pending:
                        checkpoint = checking.pending.checkpoint()
                        state["active"] = sorted(pending)
                    for entry, check in checks.items():
                        if check["first_unresolved"] is not None:
                            unresolved[entry] = dict(check=check, cursor=result.get("suspended", {}).get(entry))
                    if set(checks) | set(pending) != set(active) or set(checks) & set(pending):
                        raise ValueError("missing recipient in continuation")
                stage = "check" if retry or remaining - checks.keys() else "finished"
        stats = json.loads(group.work.stats())
        status = "ready"
        if stage == "finished":
            status = "parked" if unresolved else "finished"
        if status != "finished":
            if not checking_only:
                state["owner"] = base64.b64encode(group.work.snapshot()).decode()
            state.update(parked=status == "parked",
                         verified=sorted(set(done) | {e for e in checks if e not in unresolved}),
                         checkpoint=checkpoint, blocked=unresolved)
        batch = prepare(group, checks, epoch=payload["epoch"]) if checks or published else None
        observations = Counter(extensions, resumed=int(resumed))
        if published is not None:
            observations.update(visible_recipients=len(published["survivors"]),
                                exclusions=published["excluded"], unresolved=published["unresolved"])
        for check in checks.values():
            observations["stop_" + check["stop_reason"]] += 1
            observations["sparse"] += len(check.get("sparse", ()))
            for retry in check.get("retries", []):
                for limit, _ in retry["attempts"]:
                    observations[f"tier_{limit}"] += retry["end"] - retry["start"]
        observations.update(maintenance_slices=int(bool(review)), comparison_positions=comparison_positions,
                            visible_comparison_positions=visible_positions)
        observations["programs"] = int(status == "finished")
        payload = pack(dict(publication=batch, stamps=stamps, comparisons=comparisons, decisions=final,
                            correction=correction, status=status, stage=stage,
                            progress=state if status != "finished" else None,
                            counts=dict(guest_calls=stats["calls"] + stats.get("comparison_calls", 0),
                                        fuel=stats["fuel_used"] + stats.get("comparison_fuel", 0),
                                        retries=stats["retries"], positions=positions, pairs=pairs,
                                        reused=reused, checked=len(checks), slices=1, **observations)))
        return native_workers.frame_advance(lease, payload, staging=staging)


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
                CREATE TABLE IF NOT EXISTS visible_order(seq INTEGER PRIMARY KEY, work TEXT UNIQUE, request BLOB, delta BLOB);
                CREATE TABLE IF NOT EXISTS rewrite_decisions(proposal TEXT PRIMARY KEY, disposition TEXT, scopes TEXT);
                CREATE TABLE IF NOT EXISTS verified_source(evaluation TEXT, entry TEXT, stamp TEXT,
                                                          PRIMARY KEY(evaluation,entry));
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
            # RecoveryPoints verified this exact image before installing it.
            self.ledger.recover()
            self.spool = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=self.root)))
            self._resources = stack.pop_all()

    def __enter__(self):
        return self

    def close(self):
        self._resources.close()

    def __exit__(self, *args):
        self.close()

    def enqueue(self, proposals, *, probes=()):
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
            for group in batch.start(prepare=False):
                new = [p for p in group.proposals if unseen(p)]
                if new:
                    request = pack(dict(group_payload(group, new), epoch=self.publisher.epoch,
                                        probes=list(probes), compare=self.compare_rewrites))
                    key = address(request)
                    self.ledger.submit(key, key.encode(), [(0, self.snapshot["coverage"]["available"])],
                                       results=(request,), execution_key=group.identity)
                    self.db.execute("INSERT INTO visible_order(work,request) VALUES(?,?)", (key, request))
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
                           assignment=proposal["assignment"], executable=proposal["rewrite"]["original"]["executable"],
                           fit_inputs=proposal.get("fit_inputs"))
        self.ledger.finish(lease)
        # Stage split fallbacks as a chain occupying the same ledger slot.
        chain = []
        for group in batch.start(prepare=False):
            restored = dict(group_payload(group, group.proposals), epoch=self.publisher.epoch, fallback=True,
                            probes=payload.get("probes", ()))
            target = payload.get("review")
            if target:
                # The old selected executable and its survivor set no longer
                # apply. Bind the replacement work to the post-withdrawal view.
                restored["review"] = dict(target, checkpoint=None, universal=True,
                                          generation=self.publisher.generation)
            chain.append((restored, base64.b64encode(group.identity).decode()))
        self._next_original(lease, chain)

    def _next_original(self, lease, chain):
        restored, identity = chain[0]
        if len(chain) > 1:
            restored["remaining"] = chain[1:]
        data = pack(restored)
        key = address(data)
        target = restored.get("review")
        self.ledger.submit(key, key.encode(), lease.spans, queue="maintenance" if target else "fresh",
                           results=(data,), execution_key=base64.b64decode(identity), successor=True)
        if target:
            self.service.replace_work(lease.work_id, key, len(data))

    def retry(self, extra_tiers=0):
        """One explicit repair pass. Revalidate the same pinned inputs first."""
        self.worker.verifier.validate()
        with publication_transaction(self.db):
            ids = self.db.execute("SELECT id FROM work_items WHERE state='parked' ORDER BY born").fetchall()
            return sum(self.ledger.activate(key, extra_tiers=extra_tiers) for key, in ids)

    def claim(self, owner="local", *, only_review=None):
        if hasattr(self, "service"):
            self.service.before_claim(only_review)
        return self.ledger.claim(owner, review=hasattr(self, "service"), only_review=only_review)

    def execute(self, lease):
        return self.worker.advance(lease)

    def _failed(self, lease, reason):
        with publication_transaction(self.db):
            self.ledger.failed(lease, reason)
            if self.ledger.get(lease.work_id).state == "parked":
                # A failed reader cannot pin later settled visible deliveries.
                self.db.execute("DELETE FROM visible_order WHERE work=? AND delta IS NULL", (lease.work_id,))
                self._flush_visible()

    def _correction(self, lease, delta):
        # Reserve the delivery position at admission, before either reader sees
        # verifier-only data. A replayed fallback has no second correction.
        if delta is None:
            return
        inserted = self.db.executemany("INSERT OR IGNORE INTO visible_behaviors VALUES(?)",
                                       ((bytes.fromhex(d),) for d in delta.pop("behaviors", ())))
        self.count(behaviors=inserted.rowcount)
        if not self.db.execute("UPDATE visible_order SET delta=? WHERE work=?",
                               (pack(delta), lease.work_id)).rowcount:
            self.db.execute("INSERT INTO visible_order(work,request,delta) VALUES(?,?,?)",
                            (lease.work_id, lease.results[0], pack(delta)))
        self._flush_visible()

    def _flush_visible(self):
        for seq, request, data in self.db.execute("SELECT seq,request,delta FROM visible_order ORDER BY seq"):
            if data is None:
                break
            self.db.execute("INSERT INTO visible_delivery(request,delta) VALUES(?,?)", (request, data))
            self.db.execute("DELETE FROM visible_order WHERE seq=?", (seq,))

    def _load(self, lease, progress):
        delta = progress.get("visible", progress.get("comparing", {}))
        gaps = Counter()
        for entry, gap in progress.get("blocked", {}).items():
            if entry == "visible":
                gaps.update(gap["reasons"])
            else:
                gaps[gap["check"]["stop_reason"]] += 1
        n = len(set(delta.get("survivors", ())) - set(progress.get("verified", ())))
        self.db.execute("UPDATE work_load SET recipients=?,unresolved=?,gaps=? WHERE id=?",
                        (n, delta.get("unresolved", 0), json.dumps(gaps), lease.work_id))

    def _profile_solver(self, lease, reply=None, receipts=None):
        profile = getattr(self, "solver_profile", None)
        if profile is None or lease.queue == "maintenance" or not profile.pending:
            return
        if reply is None:
            # A retry still owns the fit. A parked owner can resume outside
            # this measurement interval and cannot retain a timing cursor.
            if self.ledger.get(lease.work_id).state != "parked":
                return
            reply = dict(status="parked")
        if receipts or reply.get("correction") or reply.get("status") in ("finished", "parked"):
            profile.evaluation(self.db, unpack(lease.results[0])["proposals"], reply, receipts or {})

    def receive(self, lease, frames, *, spilled=0):
        start = time.monotonic_ns() if self.detailed else None
        def commit(payload, checksum):
            reply = unpack(payload)
            self.worker.verifier.validate()
            sql_start = time.monotonic_ns() if self.detailed else None
            with publication_transaction(self.db):
                target = unpack(lease.results[0])["review"] if lease.queue == "maintenance" else None
                if target:
                    self.service.account(target["job"], reply["counts"], target["number"])
                if target and not self.service.valid(target):
                    self.ledger.finish(lease)
                    self.service.finish(target["job"], target["number"], {}, "stale")
                    return checksum
                stale = self.worker.verifier.stale(reply.get("stamps", {}))
                if stale:
                    # The stale frame is tentative. Retry from the prior cursor
                    # with a smaller slice to isolate the source from siblings.
                    self._failed(lease, "stale")
                    self._profile_solver(lease)
                    self.count(stale=len(stale))
                    return checksum
                self._correction(lease, reply.get("correction"))
                channel = "maintenance" if target else "training"
                for identity, decision in reply.get("decisions", {}).items():
                    verdict = decision["disposition"]
                    if verdict == "accepted" and reply.get("fallback"):
                        verdict = "group_fallback"
                    self.db.execute("INSERT OR REPLACE INTO rewrite_decisions VALUES(?,?,?)",
                                    (identity, verdict, json.dumps(decision["scopes"])))
                    self.count(**{f"rewrite.{channel}.selection_{verdict}": 1})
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
                    self._profile_solver(lease, dict(reply, status="ready"))
                    return checksum
                if reply["status"] == "finished":
                    self.ledger.finish(lease)
                    remaining = unpack(lease.results[0]).get("remaining")
                    if remaining:
                        self._next_original(lease, remaining)
                else:
                    parked = reply["status"] == "parked"
                    self.ledger.yield_work(lease, cursor=lease.cursor + 1,
                        results=(lease.results[0], pack(reply["progress"])),
                        queue="maintenance" if target else "rare" if parked else reply["stage"],
                        reason="paused" if parked else "yielded")
                batch = reply["publication"]
                receipts = {}
                if reply.get("progress"):
                    self._load(lease, reply["progress"])
                if batch is not None and (not target or batch["checks"]):
                    receipts = self.publisher.publish(batch)
                    self.db.executemany("INSERT OR REPLACE INTO verified_source VALUES(?,?,?)",
                        ((batch["evaluation"], e, reply["stamps"][e]) for e in receipts if reply["stamps"].get(e)))
                if target:
                    self.service.progress(target, receipts, status=reply["status"])
                self.count(spill_bytes=spilled, **reply["counts"])
            self._profile_solver(lease, reply, receipts)
            if self.detailed:
                record_sample(self.profile, lease.queue, publish_ns=time.monotonic_ns() - start,
                              sqlite_ns=time.monotonic_ns() - sql_start,
                              request_bytes=sum(map(len, lease.results)), reply_bytes=len(payload),
                              continuation_bytes=len(pack(reply["progress"])) if reply["progress"] else 0,
                              **{k: reply["counts"].get(k, 0) for k in
                                 ("guest_calls", "pairs", "fuel", "positions", "retries")})
            return checksum

        try:
            return native_workers.receive_advance(lease, frames, commit)
        except WorkPressure:
            # The savepoint rolled back publication, comparison and lease together.
            self._failed(lease, "storage_pressure")
            self._profile_solver(lease)
            self.count(pressure_events=1)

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
        while pool.depth("evaluation") < capacity:
            lease = self.claim("check")
            if lease is None:
                break
            try:
                job = self.job(lease)
                pool.submit("evaluation", job)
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
                self._failed(lease, "interrupted")
                self._profile_solver(lease)
                self.count(interrupted=1)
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
        data.setdefault("sparse", 0)
        data["offered"], data["sampled"], data["used"] = self.db.execute(
            "SELECT offered,sampled,used FROM learning_state").fetchone()
        data["offered_entries"], data["sampled_entries"], data["used_entries"] = self.db.execute(
            "SELECT offers,samples,uses FROM discovery_totals").fetchone()
        data["pending_checks"], data["pending_layouts"] = self.db.execute(
            "SELECT coalesce(sum(recipients),0),coalesce(sum(unresolved),0) FROM work_load").fetchone()
        for key, n in self.db.execute("""SELECT j.key,sum(j.value) FROM work_load, json_each(gaps) j
                                       WHERE gaps!='{}' GROUP BY j.key"""):
            data["pending_" + key] = n
        for key in ("missing_source", "stale", "memory_exhausted", "fuel_exhausted", "worker_failure"):
            data[key] += data["stop_" + key]
        data["missing_source"] += data["stop_source_unavailable"]
        data["stale"] += data["stop_source_conflict"]
        data["exhausted"] = data["fuel_exhausted"]
        data["pending_unavailable"] = data["pending_source_unavailable"] + data["pending_missing_source"]
        data["pending_stale"] += data["pending_source_conflict"]
        for reason, n in self.db.execute("""SELECT reason,count(*) FROM work_items WHERE state='parked'
                                           AND reason!='paused' GROUP BY reason"""):
            data["pending_" + reason] += n
        # Emit a zero when the last suspended recipient clears so a portable
        # interval can distinguish repair from a missing observation.
        for reason in ("fuel_exhausted", "memory_exhausted", "worker_failure", "interrupted", "storage_pressure"):
            data.setdefault("pending_" + reason, 0)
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
    result = worker.advance(lease, staging=path)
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

    def previous(self, reason):
        """Reset from another complete pair under the same writer lock."""
        self.rejected.append((self.generation, reason))
        record, self.saved, rejected = self.points.restore(self.db, self.configuration, before=self.generation)
        self.rejected.extend(rejected)
        self.generation = record["generation"]
        self.db.execute("PRAGMA journal_mode=WAL")
        self.rules = tuple(self.configuration["rules"])
        rewrite_failures.restore_revocations(self)
        self.ledger.recover()
        self.view = None
        self.refresh()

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
        from . import retained

        proof = self.publisher.verdict(self.view.support[entry, structure], supporting_only=True)
        return retained.donor_parent(proof, self.db)

    def publish(self, bundle, progress, elapsed):
        records = self.points._records()
        n = int(records[0].name[:16]) + 1 if records else 1
        with publication_transaction(self.db):
            self.db.execute("INSERT OR IGNORE INTO proposal_templates SELECT period,digest,? FROM templates", (n,))
            self.db.execute("DELETE FROM templates")
        summary = dict(progress, save_generation=n, elapsed_seconds=elapsed(),
                       catalog_reference=str(self.catalog.resolve()))
        with publication_transaction(self.db):
            self.db.execute("DELETE FROM training_status")
            self.db.execute("INSERT INTO training_status VALUES(?)", (encode(summary).decode(),))
        self.generation = self.save(dict(bundle=bundle, summary=summary))["generation"]
        if hasattr(self, "service"):
            self.service.committed(self.generation)

    def deliveries(self):
        for seq, request, delta in self.db.execute("SELECT * FROM visible_delivery ORDER BY seq").fetchall():
            yield unpack(request)["proposals"], unpack(delta)
            self.db.execute("DELETE FROM visible_delivery WHERE seq=?", (seq,))
