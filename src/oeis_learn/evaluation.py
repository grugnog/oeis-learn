"""Single-writer evaluation queue. Worker replies are tentative until publication."""

import base64
from collections import Counter
from contextlib import ExitStack, contextmanager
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
from .discovery_windows import SERVICE_CLASSES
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


MEMBERS_PER_PAGE = 64


class _ComparisonMembers:
    """Random access to the immutable window addressed by a saved pair."""

    def __init__(self, reader, work, owner, window, counters):
        self.reader, self.work, self.owner = reader, work, owner
        self.first, self.count, _ = window
        self.counters = counters
        self.page = None

    def __len__(self):
        return self.count

    def __getitem__(self, index):
        if not 0 <= index < self.count:
            raise IndexError(index)
        page, offset = divmod(index, MEMBERS_PER_PAGE)
        if page != self.page:
            self.rows = _members(self.reader, self.work, self.owner, self.first + page, self.counters)
            self.page = page
        return self.rows[offset]


def _members(reader, work, owner, page, counters):
    data, = reader.execute("SELECT data FROM work_pages WHERE work=? AND page=?", (work, page)).fetchone()
    entries, seal = unpack(data)
    owner.open_membership(entries, seal)
    counters.update(recipient_pages=1, recipient_page_bytes=len(data))
    return entries


class EvaluationWorker:
    """An isolated reader. A different reader can resume any committed slice."""

    def __init__(self, catalog, manifest, path, digest, cache, execution_bytes=128 << 20, page_size=64, slice_limit=256):
        self.index = _native.CatalogIndex(path, digest)
        self.snapshot = manifest
        self.store = TestedStore(cache)
        self.executions = _native.ExecutionPages(str(Path(cache).with_name("executions.sqlite")), execution_bytes)
        self.page_size, self.slice_limit = page_size, slice_limit
        self.publication = Path(cache).with_name("current.sqlite")
        self.reader = None
        self.verifier = qualification.OriginalVerifier(catalog, manifest, self.store)

    def close(self):
        self.store.close()
        self.executions = None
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
        # A rejected frame must not donate its counters to another lease.
        self.executions.take_counters()
        try:
            return self._advance(lease, staging=staging)
        except BufferError as exc:
            if str(exc) != "execution page storage pressure":
                raise
            return native_workers.frame_advance(lease, pack(dict(pressure=True)), staging=staging)

    def _advance(self, lease, *, staging=None):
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
        pages, gaps, resolved = [], [], []
        work_id = lease.work_id
        checks = {}
        checkpoint = None
        positions = pairs = reused = 0
        extensions = {}
        observed = Counter()
        unresolved = state.get("blocked", {})
        # Each explicit retry visits each old gap at most once. Newly blocked
        # siblings cannot spin in the same pass, even after a process restart.
        resumed = state.pop("parked", False)
        if resumed:
            state.update(repair=state.get("remaining", 0), after="")
            if "visible" in unresolved:
                del unresolved["visible"]
                state.pop("visible", None)
                delta = None
        published = None
        pending = {}
        # Once matching finishes, late verifier responses cannot change
        # the correction candidates or the visible match classification.
        comparisons = []
        comparison_positions = visible_positions = 0
        fallback = visible_veto = False
        if "probes" in state:
            delta = state["comparing"]
        elif "comparing" in state:
            delta = state["comparing"]
            hits = _ComparisonMembers(self._reader(), work_id, group.work, delta["window"], observed)
            scope = dict(delta, survivors=hits)
            info = rewrite.advance_comparison(self.verifier.reader, group, scope, state.get("pair"),
                                              lease.limit, cache=self.store)
            comparison_positions = info["positions"]
            comparisons = info["comparisons"]
            # The early gate is a subset of the full audit. Keep witnesses
            # separately only when the audit did not recover those effects
            # (for instance, if its source became unavailable).
            if state.get("early"):
                for row in comparisons:
                    effects = row["evidence"].get("effects", {}).keys()
                    state["early"] = [gate for gate in state["early"] if gate["proposal"] != row["proposal"]
                                      or not gate["evidence"]["effects"].keys() <= effects]
                if info["complete"]:
                    comparisons.extend(state.pop("early"))
            state["pair"] = info["checkpoint"]
            if info["complete"]:
                state["full"] = True
                visible_veto = state.pop("probe_failed", False)
                fallback = visible_veto or not info["accepted"]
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
            stalled = not delta["complete"] and (not delta["new_calls"] or delta.get("worker_failure"))
            if delta["complete"] or stalled:
                fresh = delta["survivors"]
                if state.get("pages"):
                    # This union is necessary only once per repaired visible layout.
                    prior_hits = {e for data, in self._reader().execute(
                        "SELECT data FROM work_pages WHERE work=?", (work_id,)) for e in unpack(data)[0]}
                    fresh = sorted(set(fresh) - prior_hits)
                if not review and not payload.get("fallback"):
                    prior = set(state.get("delivered", payload.get("skip_origins", ())))
                    skip = set(payload.get("skip_hits", ()))
                    correction = dict(delta, origins={e: s for e, s in settled.items() if e not in prior},
                                      survivors=[e for e in fresh if e not in skip])
                changed = any(map(rewrite.changed, group.proposals))
                # Every changed candidate reaching qualification gets a full
                # paired check. Pure training misses need no b-file scan.
                full = bool(payload.get("compare") or delta["survivors"])
                if changed:
                    seen = set(state.get("guarded", ()))
                    answers = [a for a in answers if a["index"] not in seen]
                    probes = rewrite.visible_probes(group, delta, answers, full, gate=correction is not None)
                    if probes:
                        state["guarded"] = sorted(seen | set(probes["indices"]))
                delta["survivors"] = fresh
                if changed and (probes or full):
                    delta["origins_compared"] = bool(state.get("full"))
                    state["comparing"] = delta
                    if probes:
                        state["probes"] = probes
                        state["correction"], correction = correction, None
                else:
                    state["visible"] = published = delta
            if stalled:
                unresolved["visible"] = dict(positions=delta["missing_origin_positions"],
                    layouts=delta["unresolved"], reasons=sorted({r["outcome"] for r in answers
                    if r["outcome"] not in ("value", "invalid_operation")}))
        if "probes" in state:
            group.recipients = tuple(delta["survivors"])
            probes = state["probes"]
            result, visible_positions = rewrite.advance_probes(group, probes, probe_budget)
            if result is not None:
                del state["probes"]
                comparisons = result
                early = probes["witnesses"]
                if early:
                    state["early"] = early
                failed = any(row["evidence"]["disposition"] not in ("agreement", "improvement")
                             for row in (*result, *early))
                delayed = state.pop("correction", None)
                if not failed:
                    correction = delayed
                if probes["full"]:
                    state["probe_failed"] = failed
                else:
                    fallback = visible_veto = failed
                    state["visible"] = published = state.pop("comparing")
        if correction is not None:
            prior = set(state.get("delivered", payload.get("skip_origins", ())))
            state["delivered"] = sorted(prior | correction["origins"].keys())

        # Write the membership exactly once, before any long b-file walk.
        # Both the comparison and the verifier subsequently seek by page.
        if ("comparing" in state and "probes" not in state or published is not None) and "window" not in delta:
            hits = delta.pop("survivors")
            number = state.get("pages", 0)
            delta["window"] = [number, len(hits), address(encode(hits))]
            for i in range(0, len(hits), MEMBERS_PER_PAGE):
                members = hits[i:i + MEMBERS_PER_PAGE]
                pages.append((number, members, group.work.membership(members)))
                if review and not review.get("universal") and review["entry"] in members:
                    delta["recipient_page"] = number
                number += 1
            state["pages"] = number
        # Preserve this work ID and its membership pages for the audit. An
        # original successor owns its own qualification, never this cursor.
        detach = False
        if (not review and "comparing" in state and "probes" not in state and not state.get("audit")
                and (state.get("probe_failed") or not state.get("pair", {}).get("accepted", True))):
            detach = state["audit"] = True
            visible_veto = state.get("probe_failed", False)
            # The originals re-evaluate unresolved layouts and verifier gaps.
            # Only the differential cursor and its membership stay here.
            state.pop("remaining", None)
            unresolved = {}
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
            matched = published["window"][1]
            if review and not review.get("universal"):
                matched = int("recipient_page" in published)
                state["next"] = [published.get("recipient_page", state["pages"]), 0]
            for proposal in group.proposals:
                if rewrite.changed(proposal):
                    final.setdefault(proposal["id"], dict(scopes={}, disposition="unchecked"))
        def work_counts():
            stats = json.loads(group.work.stats())
            calls, fuel = stats.get("comparison_calls", 0), stats.get("comparison_fuel", 0)
            return dict(slices=1, maintenance_slices=int(bool(review)),
                        guest_calls=stats["calls"] + calls, fuel=stats["fuel_used"] + fuel, retries=stats["retries"],
                        comparison_positions=comparison_positions, visible_comparison_positions=visible_positions,
                        comparison_guest_calls=calls, comparison_fuel=fuel, **self.executions.take_counters())

        if state.get("audit") and published is not None:
            return native_workers.frame_advance(lease, pack(dict(
                audit_done=True, comparisons=comparisons, decisions=final,
                counts=dict(audits_finished=1, **work_counts()))), staging=staging)
        veto = dict(delivered=state.get("delivered", ()), first=delta["window"][0]) if visible_veto else None
        if fallback or (review and review.get("stage_only") and published is not None):
            # Hidden comparison can veto publication, never an origin correction.
            return native_workers.frame_advance(lease, pack(dict(
                fallback=fallback, comparisons=comparisons, decisions=final,
                veto=veto, correction=correction, counts=work_counts())), staging=staging)
        stage = "rare" if state.get("audit") else "group"
        if "visible" in state:
            if published is not None:
                state["visible"] = dict(unresolved=published["unresolved"])
                state["remaining"] = state.get("remaining", 0) + matched
                if not published["unresolved"]:
                    state.pop("guarded", None)
                    state.pop("delivered", None)
            else:
                number, offset = state.get("next", (0, 0))
                active = state.pop("active", None)
                resume = state.get("checkpoint")
                if active:
                    number = state["page"]
                elif state.get("repair"):
                    entry, number, saved = self._reader().execute(
                        "SELECT entry,page,cursor FROM work_gaps WHERE work=? AND entry>? ORDER BY entry LIMIT 1",
                        (work_id, state["after"])).fetchone()
                    active = [entry]
                    resume = unpack(saved) if saved else None
                    state["after"] = entry
                    state["repair"] -= 1
                members = _members(self._reader(), work_id, group.work, number, observed)
                if not active and review and not review.get("universal"):
                    active = [review["entry"]]
                    state["next"] = [state["pages"], 0]
                if not active:
                    # A pressure retry reduces reader count as well as positions.
                    width = min(self.page_size, max(1, 64 * lease.limit // self.slice_limit))
                    active = members[offset:offset + width]
                    end = offset + len(active)
                    state["next"] = [number + 1, 0] if end == len(members) else [number, end]
                observed.update(recipient_opens=len(active))
                group.recipients = tuple(active)
                if not resume and not state.get("started"):
                    resume = (review or {}).get("checkpoint")
                state["started"] = True
                probes = [(e, n) for e, n in payload.get("probes", ()) if e in active] if not resume else []
                committed = self.committed(payload["identity"], active, allowance) if not resume and not probes else None
                checking = self.verifier.start(group, checkpoint=resume, escalating=True, exclusive=True,
                                               allowance=allowance, probes=probes, committed=committed)
                result = checking.advance(lease.limit)
                checks = result["checks"]
                stamps = result["stamps"]
                extensions = qualification.observe_extensions(self.store, group, checks)
                positions, pairs = result["positions"], result.get("pairs", 0)
                reused = len(result["reused"])
                observed.update(result["observations"])
                pending = result["pending"]
                if set(checks) | set(pending) != set(active) or set(checks) & set(pending):
                    raise ValueError("missing recipient in continuation")
                if pending:
                    checkpoint = checking.previous
                    state.update(active=sorted(pending), page=number)
                for entry, check in checks.items():
                    if check["first_unresolved"] is not None:
                        gaps.append((entry, number, check["stop_reason"], result["suspended"].get(entry)))
                    else:
                        resolved.append(entry)
                state["remaining"] -= len(resolved)
            more = state.get("repair") or pending or state.get("next", (0,))[0] < state["pages"]
            stage = "check" if more else "finished"
        status = "ready"
        if stage == "finished":
            status = "parked" if unresolved or state.get("remaining") else "finished"
        if status != "finished":
            if not checking_only:
                paged = "visible" in state or "window" in state.get("comparing", {})
                state["owner"] = base64.b64encode(group.work.snapshot(paged=paged)).decode()
            state.update(parked=status == "parked", checkpoint=checkpoint, blocked=unresolved)
        batch = prepare(group, checks, epoch=payload["epoch"]) if checks or published else None
        observations = Counter(extensions, resumed=int(resumed))
        if published is not None:
            observations.update(visible_recipients=matched,
                                exclusions=published["excluded"], unresolved=published["unresolved"])
        for check in checks.values():
            observations["stop_" + check["stop_reason"]] += 1
        observations.update(observed)
        observations["programs"] = int(status == "finished")
        payload = pack(dict(publication=batch, stamps=stamps, comparisons=comparisons, decisions=final,
                            correction=correction, status=status, stage=stage, pages=pages, detach=detach, veto=veto,
                            gaps=gaps, resolved=resolved if "after" in state else [],
                            progress=state if status != "finished" else None,
                            counts=dict(positions=positions, pairs=pairs, reused=reused, checked=len(checks),
                                        **work_counts(), **observations)))
        return native_workers.frame_advance(lease, payload, staging=staging)


class FittedReplay:
    """Own proposal admission, visible delivery and publication at one boundary."""

    def __init__(self, catalog, root, *, restore=False, rules=None, epoch=None, compare_rewrites=False,
                 detailed=False, timing=None, execution_bytes=128 << 20, **limits):
        from .obligations import WorkLedger
        from .publication import Publisher
        from .state import RecoveryPoints, ensure_durable_directory

        self.profile = {}
        self.sql_profile = None
        if detailed or timing is not None and timing.enabled:
            self.sql_profile = Counter({f"sql_{kind}_{key}": 0
                                        for kind in ("intake", "claim", "reply")
                                        for key in ("batches", "items", "ns", "commit_ns")})
        self.detailed = detailed
        index_start = time.monotonic_ns() if detailed else None
        self.root = Path(root)
        self.catalog = Path(catalog)
        ensure_durable_directory(self.root)
        self.rules = tuple(_native.DISCOVERY_REWRITE_RULES if rules is None else rules)
        self.compare_rewrites = compare_rewrites
        self.execution_target = execution_bytes
        self.saved = None
        self.generation = 0
        self.rejected = []
        self.points = RecoveryPoints(self.root, timing=timing)
        with ExitStack() as stack:
            guard = stack.enter_context((self.root / "publisher.lock").open("a+b"))
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if restore is None:
                # Training can recover only an acknowledged pair of work and learner.
                # Decide under the publisher lock, including on the very first start.
                restore = bool(self.points._records())
                if not restore:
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
            ranges = matching.cached_ranges(directory, self.snapshot)
            mapping = stack.enter_context(matching.open_ranges(directory, ranges))
            page_size = min(64, max(1, limits.get("max_bytes", 256 << 20) // 1024))
            self.worker_args = (str(catalog), self.snapshot, mapping, ranges["digest"],
                                str(self.root / "cache.sqlite"), execution_bytes, page_size,
                                limits.get("slice_limit", 256))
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
                record, self.saved, self.rejected = self.points.restore(
                    db, self.configuration, projection=(self.index, self.snapshot))
                self.generation = record["generation"]
            # Only this staging image is reconstructible. Recovery installs
            # the sealed work + learner pair and discards any newer WAL tail.
            # Leave checkpoint, operator inbox and manifest syncs unchanged.
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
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
            if "slot" not in {row[1] for row in db.execute("PRAGMA table_info(visible_order)")}:
                db.execute("ALTER TABLE visible_order ADD COLUMN slot INTEGER")
                db.execute("ALTER TABLE visible_order ADD COLUMN born INTEGER DEFAULT 0")
            db.executescript("""
                CREATE INDEX IF NOT EXISTS delivery_fifo ON visible_order(coalesce(slot,seq),seq);
                CREATE INDEX IF NOT EXISTS delivery_age ON visible_order(born);
                CREATE TABLE IF NOT EXISTS visible_load(id INTEGER PRIMARY KEY CHECK(id=1), n INTEGER, bytes INTEGER);
                INSERT OR REPLACE INTO visible_load SELECT 1,count(*),
                    coalesce(sum(length(request)+coalesce(length(delta),0)),0) FROM visible_order;
                CREATE TRIGGER IF NOT EXISTS reserve_delivery AFTER INSERT ON visible_order BEGIN
                  UPDATE visible_load SET n=n+1,bytes=bytes+length(new.request)+coalesce(length(new.delta),0);
                END;
                CREATE TRIGGER IF NOT EXISTS update_delivery AFTER UPDATE OF delta ON visible_order BEGIN
                  UPDATE visible_load SET bytes=bytes+length(new.delta)-coalesce(length(old.delta),0);
                END;
                CREATE TRIGGER IF NOT EXISTS release_delivery AFTER DELETE ON visible_order BEGIN
                  UPDATE visible_load SET n=n-1,bytes=bytes-length(old.request)-coalesce(length(old.delta),0);
                END;
            """)
            db.execute("INSERT OR IGNORE INTO replay_inputs VALUES(1,?)", (encode(self.configuration),))
            if db.execute("SELECT config FROM replay_inputs").fetchone()[0] != encode(self.configuration):
                raise ValueError("incompatible evaluation configuration")
            existing = db.execute("SELECT 1 FROM sqlite_schema WHERE name='discovery_epoch'").fetchone()
            prior = db.execute("SELECT epoch FROM discovery_epoch").fetchone() if existing else None
            if epoch is None:
                epoch = prior[0] if prior else 1
            self.publisher = Publisher(db, self.snapshot, epoch=epoch)
            if self.sql_profile is not None:
                self._last_verdict, = db.execute("SELECT coalesce(max(rowid),0) FROM recipient_verdicts").fetchone()
                self.sql_profile.update(new_verdicts=0, new_eligible=0)
                self.sql_profile.update(dict.fromkeys(("service_" + q for q in SERVICE_CLASSES), 0))
            # Upgrade only the verified working copy. A previously consumed
            # verdict has no recoverable first step, even if drawn again.
            if "first_step" not in {r[1] for r in db.execute("PRAGMA table_info(learning_use)")}:
                db.execute("ALTER TABLE learning_use ADD COLUMN first_step INTEGER")
            rewrite_failures.restore_revocations(self)
            self.ledger = WorkLedger(db, **limits)
            # RecoveryPoints verified this exact image before installing it.
            self.ledger.recover()
            self.storage_blocked = self._volume_full()
            self.spool = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=self.root)))
            self._resources = stack.pop_all()

    def __enter__(self):
        return self

    def close(self):
        self._resources.close()

    def __exit__(self, *args):
        self.close()

    def _volume_full(self):
        return bool(self.db.execute(
            """SELECT 1 FROM work_items WHERE state='parked' AND reason='execution_full'
               AND NOT EXISTS(SELECT 1 FROM work_repair WHERE waiting>visited AND waiting<=through)
               LIMIT 1""").fetchone())

    @contextmanager
    def _batch(self, kind, items):
        """Measure outer SQLite releases separately from the work inside them."""
        profile = self.sql_profile if not self.db.in_transaction else None
        start = time.monotonic_ns() if profile is not None else None
        with publication_transaction(self.db):
            yield
            if profile is not None:
                release = time.monotonic_ns()
        if profile is not None and items:
            end = time.monotonic_ns()
            profile[f"sql_{kind}_batches"] += 1
            profile[f"sql_{kind}_items"] += items if isinstance(items, int) else len(items)
            profile[f"sql_{kind}_ns"] += end - start
            profile[f"sql_{kind}_commit_ns"] += end - release

    def enqueue(self, proposals, *, probes=()):
        """Idempotent by the producing run and cursor. A retry cannot change a fit."""
        start = time.monotonic_ns() if self.detailed else None
        batch = matching.FittedBatch(self.index, self.snapshot, rules=self.rules,
                                    policy=self.configuration["policy"])
        offers = 0
        for offers, proposal in enumerate(proposals, 1):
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
        with self._batch("intake", offers):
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
                    self._reserve_visible(key, request)
                    count += 1
                    admitted += len(new)
            if count:
                self.ledger.record_intake(count)
            self.count(arrivals=admitted, failed_fits=failures, groups=count)
        if self.detailed:
            record_sample(self.profile, "fresh", enqueue_ns=time.monotonic_ns() - start)
        return count

    def count(self, **values):
        self.db.executemany("""INSERT INTO evaluation_counts VALUES(?,?)
            ON CONFLICT(key) DO UPDATE SET n=n+excluded.n""", ((k, n) for k, n in values.items() if n))

    def _restore_originals(self, lease, veto=None, *, retain_audit=False):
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
        # Only a visible veto transfers the slot. A hidden veto must
        # leave previously approved feedback alone, even behind a slow head.
        seat = None
        skip = {}
        if veto is not None:
            row = self.db.execute("""DELETE FROM visible_order WHERE work=?
                                  RETURNING coalesce(slot,seq),born,delta""", (lease.work_id,)).fetchone()
            seat = row[:2] if row else None
            # A later layout can fail after earlier corrections were already
            # consumed. Recompute pending corrections, never repeat consumed ones.
            if veto["delivered"] or veto["first"]:
                pending = unpack(row[2]) if row and row[2] else {}
                hits = {e for data, in self.db.execute("SELECT data FROM work_pages WHERE work=? AND page<?",
                        (lease.work_id, veto["first"])) for e in unpack(data)[0]}
                skip = dict(skip_origins=sorted(set(veto["delivered"]) - set(pending.get("origins", ()))),
                            skip_hits=sorted(hits - set(pending.get("survivors", ()))))
        if not retain_audit:
            self.ledger.finish(lease)
        self.count(replaced_groups=1, audits_deferred=int(retain_audit))
        for group in batch.start(prepare=False):
            restored = dict(group_payload(group, group.proposals), epoch=self.publisher.epoch,
                            fallback=veto is None, probes=payload.get("probes", ()), **skip)
            target = payload.get("review")
            if target:
                restored["review"] = dict(target, checkpoint=None, universal=True,
                                          generation=self.publisher.generation)
            self._next_original(lease, restored, group.identity, seat)

    def _next_original(self, lease, restored, identity, seat=None):
        # Split *within* the admitted reservation. Each original now has
        # its own lease, allowance and retry cursor, including parked ones.
        data = pack(restored)
        key = address(data)
        target = restored.get("review")
        self.ledger.submit(key, key.encode(), lease.spans, queue="maintenance" if target else "fresh",
                           results=(data,), execution_key=identity, successor=True,
                           allowance=lease.allowance)
        self.count(original_successors=1)
        if seat:
            self._reserve_visible(key, data, seat)
        if target:
            self.service.replace_work(lease.work_id, key, len(data))

    def retry(self, extra_tiers=0):
        """One explicit repair pass. Revalidate the same pinned inputs first."""
        self.worker.verifier.validate()
        scheduled = self.ledger.request_repair(extra_tiers)
        self.storage_blocked = self._volume_full()
        return scheduled

    def defer_intake(self, waiting, seats, *, backlog=False, fitting=0):
        if self.storage_blocked or self.ledger.draining():
            return True
        # During spill or a long verification backlog, refill the fresh
        # lane one page at a time. Its reserved turns can make progress
        # even when every ordinary check seat has a long continuation.
        if backlog or waiting >= seats and self.worker.executions.bytes() > self.execution_target:
            return (bool(fitting) or self.ledger.fresh_pending()
                    or backlog and waiting >= seats and self.ledger.awaiting_service())
        return False

    def claim(self, owner="local", *, only_review=None):
        if self.storage_blocked:
            return None
        if not only_review:
            self.ledger.refill_repair()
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

    def _visible_usage(self):
        return self.db.execute("""SELECT n,bytes,
            coalesce((SELECT tick FROM work_clock)-(SELECT min(born) FROM visible_order),0)
            FROM visible_load""").fetchone()

    def _reserve_visible(self, key, request, seat=None, *, repair=False):
        n, used, _ = self._visible_usage()
        # Preserve a reply reserve and a second admission window for
        # already accepted owners returning from the parked ledger.
        cap = self.ledger.max_bytes
        if (not seat and (n >= (1 + repair) * self.ledger.max_pending or not repair and used >= cap // 2)
                or used + len(request) > cap):
            raise WorkPressure("consume pending visible results before intake")
        slot, born = seat or (None, self.ledger._clock()[0])
        self.db.execute("INSERT INTO visible_order(work,request,slot,born) VALUES(?,?,?,?)",
                        (key, request, slot, born))

    def _correction(self, lease, delta):
        if delta is None:
            return
        inserted = self.db.executemany("INSERT OR IGNORE INTO visible_behaviors VALUES(?)",
                                       ((bytes.fromhex(d),) for d in delta.pop("behaviors", ())))
        self.count(behaviors=inserted.rowcount)
        row = self.db.execute("SELECT seq,delta FROM visible_order WHERE work=?", (lease.work_id,)).fetchone()
        if row is None:
            self._reserve_visible(lease.work_id, lease.results[0], repair=True)
        elif row[1] is not None:
            pending = unpack(row[1])
            for entry, score in pending["origins"].items():
                if delta["origins"].setdefault(entry, score) != score:
                    raise ValueError("conflicting pending visible correction")
            delta["survivors"] = sorted(set(pending["survivors"]) | set(delta["survivors"]))
        packed = pack(delta)
        self.db.execute("UPDATE visible_order SET delta=? WHERE work=?", (packed, lease.work_id))
        # One bounded head reply can always open the FIFO. No later reply
        # can use this reserve, even after the original work has retired.
        if self._visible_usage()[1] > self.ledger.max_bytes:
            head = self.db.execute("""SELECT work FROM visible_order
                                    ORDER BY coalesce(slot,seq),seq LIMIT 1""").fetchone()
            if head != (lease.work_id,) or len(packed) > self.ledger.max_bytes:
                raise WorkPressure("visible delivery budget exhausted")

    def _load(self, lease, reply):
        progress = reply["progress"]
        delta = {} if progress.get("audit") else progress.get("visible", progress.get("comparing", {}))
        gaps = Counter(progress.get("blocked", {}).get("visible", {}).get("reasons", ()))
        key = lease.work_id
        # Pages and exceptional cursors belong to the work, not the
        # disposable tested-result store. Charge them until its last reader.
        for number, members, seal in reply["pages"]:
            self.db.execute("INSERT INTO work_pages VALUES(?,?,?)", (key, number, pack([members, seal])))
        if reply["resolved"]:
            self.db.executemany("DELETE FROM work_gaps WHERE work=? AND entry=?",
                                ((key, entry) for entry in reply["resolved"]))
        for entry, number, reason, cursor in reply["gaps"]:
            self.db.execute("INSERT OR REPLACE INTO work_gaps VALUES(?,?,?,?,?)",
                            (key, entry, number, reason, pack(cursor) if cursor else None))
        matched = delta["window"][1] if "window" in delta else len(delta.get("survivors", ()))
        self.db.execute("UPDATE work_load SET recipients=?,unresolved=?,gaps=? WHERE id=?",
                        (progress.get("remaining", 0) + matched, delta.get("unresolved", 0), json.dumps(gaps), key))
        if reply["pages"] or reply["gaps"] or reply["resolved"]:
            self.ledger.check_storage()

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
            if reply.get("pressure"):
                # Reducing positions cannot free the execution volume.
                with publication_transaction(self.db):
                    self._failed(lease, "execution_full")
                    self.count(pressure_events=1, execution_full=1)
                self.storage_blocked = True
                self._profile_solver(lease)
                return checksum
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
                    if verdict == "accepted" and (reply.get("fallback") or reply.get("audit_done")):
                        verdict = "group_fallback"
                    self.db.execute("INSERT OR REPLACE INTO rewrite_decisions VALUES(?,?,?)",
                                    (identity, verdict, json.dumps(decision["scopes"])))
                    self.count(**{f"rewrite.{channel}.selection_{verdict}": 1})
                inserted = []
                for row in reply["comparisons"]:
                    row["channel"] = channel
                    if target:
                        row["job"] = target["job"]
                    if not self.db.execute("INSERT OR IGNORE INTO comparison_log VALUES(?,?)",
                                           (row["key"], pack(row))).rowcount:
                        old = unpack(self.db.execute("SELECT data FROM comparison_log WHERE key=?",
                                                     (row["key"],)).fetchone()[0])
                        if dict(old, status=row["status"]) != row:
                            raise ValueError("conflicting comparison receipt")
                        continue
                    inserted.append(row)
                    rewrite_failures.revoke_on_difference(self, row)
                rewrite_metrics.record(self.db, channel, inserted)
                if reply.get("audit_done"):
                    self.ledger.finish(lease)
                    self.count(spill_bytes=spilled, **reply["counts"])
                    return checksum
                if reply.get("detach"):
                    # Yield and fallback share the outer publication transaction.
                    # A retry can never observe just one side of the split.
                    self._restore_originals(lease, reply["veto"], retain_audit=True)
                    self.db.execute("DELETE FROM work_gaps WHERE work=?", (lease.work_id,))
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
                    self._restore_originals(lease, reply.get("veto"))
                    self._profile_solver(lease, dict(reply, status="ready"))
                    return checksum
                if reply["status"] == "finished":
                    self.ledger.finish(lease)
                    # Finish an already admitted chain from an earlier save.
                    for original, identity in unpack(lease.results[0]).get("remaining", ()):
                        self._next_original(lease, original, base64.b64decode(identity))
                else:
                    parked = reply["status"] == "parked"
                    self.ledger.yield_work(lease, cursor=lease.cursor + 1,
                        results=(lease.results[0], pack(reply["progress"])),
                        queue="maintenance" if target else "rare" if parked else reply["stage"],
                        reason="paused" if parked else "yielded")
                batch = reply["publication"]
                receipts = {}
                if reply.get("progress"):
                    self._load(lease, reply)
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
                                 ("guest_calls", "pairs", "fuel", "positions", "retries",
                                  "recipient_pages", "recipient_page_bytes", "recipient_opens")})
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

    def _training_room(self, pool, seats, *, refill=False):
        # Only claim the next native batch for an idle seat. Maintenance
        # admission goes through the normal operator and budget checks.
        idle = seats - sum(s.lane == "check" and bool(s.active) for s in pool.slots)
        if idle <= 0 or self.storage_blocked:
            return 0
        review = self.db.execute("""SELECT 1 FROM work_items WHERE queue='maintenance'
                                 AND state!='parked' LIMIT 1""").fetchone()
        if review and refill:
            return 0
        width = 1 if review else 8
        return max(0, idle * width - pool.scheduler.depth("evaluation"))

    def dispatch_training(self, pool, seats):
        room = self._training_room(pool, seats)
        if room:
            self.dispatch(pool, pool.depth("evaluation") + room)
        else:
            pool.dispatch_checks()

    def _claim_into(self, leases, room):
        for _ in range(room):
            lease = self.claim("check")
            if lease is None:
                break
            leases.append(lease)

    def dispatch(self, pool, capacity):
        free = capacity - pool.depth("evaluation")
        leases = []
        if free > 0 and not self.storage_blocked:
            with self._batch("claim", leases):
                self._claim_into(leases, free)
        self._send_leases(pool, leases)

    def _send_leases(self, pool, leases):
        # Only send after the outer release. A worker can query its pins
        # immediately, and an unsent lease must remain recoverable.
        for number, lease in enumerate(leases):
            try:
                pool.submit("evaluation", self.job(lease))
            except BaseException:
                self._discard_staging(lease)
                with publication_transaction(self.db):
                    for unissued in leases[number:]:
                        self.ledger.interrupt(unissued)
                raise
        pool.dispatch_checks()

    def _discard_staging(self, lease):
        path = self.spool / f"{lease.work_id}-{lease.epoch}"
        path.unlink(missing_ok=True)
        path.with_suffix(".request").unlink(missing_ok=True)

    def _observe_reply(self, job, result, committed):
        """Only successful outer commits count as service, including direct replies."""
        queue = job["lease"].queue
        self.sql_profile["service_" + queue] += 1
        if job.get("sent_ns") is not None:
            _, queue_ns, worker_ns = result
            finished = job["sent_ns"] + queue_ns + worker_ns
            if finished <= committed:
                record_sample(self.profile, queue, completion_to_commit_ns=committed - finished)

    def complete_batch(self, replies, *, refill=None):
        """Commit a contiguous run of replies and optionally the next leases."""
        leases = []
        observe = self.sql_profile is not None and not self.db.in_transaction
        try:
            with self._batch("reply", replies):
                for job, result in replies:
                    self.complete(job, result, None)
                if observe:
                    completed = time.monotonic_ns()
                if refill:
                    self._claim_into(leases, self._training_room(*refill, refill=True))
                if observe:
                    release = time.monotonic_ns()
        except BaseException:
            # All savepoints inside this batch have rolled back. Invalidate
            # only the issued epochs, including unread spill files.
            self.storage_blocked = self._volume_full()
            with publication_transaction(self.db):
                for job, _ in replies:
                    issued = job["lease"]
                    lease = self.ledger.get(issued.work_id)
                    if lease and lease.state == "leased" and lease.epoch == issued.epoch:
                        self.ledger.interrupt(lease)
                    self._discard_staging(issued)
            raise
        if observe and replies:
            committed = time.monotonic_ns()
            if self.detailed:
                # One outer release per group. Attribute it to the leading queue.
                record_sample(self.profile, replies[0][0]["lease"].queue, release_ns=committed - release,
                              refill_ns=release - completed if refill else None)
            for job, result in replies:
                self._observe_reply(job, result, committed)
        if leases:
            if self.sql_profile is not None:
                self.sql_profile["sql_refill_items"] += len(leases)
            self._send_leases(refill[0], leases)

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
                payload, queue_ns, worker_ns = result
                record_sample(self.profile, lease.queue, queue_ns=queue_ns, worker_ns=worker_ns)
            else:
                payload = result
            spilled = (sum(map(len, lease.results)) if job.get("packed") else 0)
            if payload is None:
                spilled += path.stat().st_size
            self.receive(lease, native_workers.read_frames(path) if payload is None else payload, spilled=spilled)
            if self.sql_profile is not None and not self.db.in_transaction:
                self._observe_reply(job, result, time.monotonic_ns())
        except BaseException:
            self.ledger.interrupt(lease)
            raise
        finally:
            self._discard_staging(issued)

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
        if self.sql_profile is not None:
            if not self.db.in_transaction:
                # Verdicts are append-only. Scan only new committed rows at
                # profile observations, never on the ordinary publication path.
                last, added, eligible = self.db.execute("""
                    SELECT max(rowid),count(*),sum(json_extract(result,'$.eligible'))
                    FROM recipient_verdicts WHERE rowid>?""", (self._last_verdict,)).fetchone()
                if added:
                    self._last_verdict = last
                    self.sql_profile.update(new_verdicts=added, new_eligible=eligible)
            data.update(self.sql_profile)
            data.setdefault("sql_refill_items", 0)
        for key in ("sparse", "pairs", "positions", "checked", "reused", "extension_calls",
                    "extension_reused", "extension_failures", "guest_calls", "retries", "fuel",
                    "recipient_pages", "recipient_page_bytes", "recipient_opens", "resident_hits",
                    "reclaimed_bytes", "reclaim_passes", "live_spills", "owner_probes", "page_write_bytes",
                    "page_decodes", "comparison_guest_calls", "comparison_fuel", "execution_full",
                    "replaced_groups", "original_successors", "pressure_events", "slices", "programs"):
            data.setdefault(key, 0)
        data.setdefault("audits_deferred", 0)
        data.setdefault("audits_finished", 0)
        data["pending_audits"] = data["audits_deferred"] - data["audits_finished"]
        data["pending_visible"], data["visible_bytes"], data["visible_age"] = self._visible_usage()
        data["execution_bytes"], data["execution_owners"], data["idle_executions"] = self.worker.executions.occupancy()
        data["execution_target_bytes"] = self.execution_target
        data["execution_overage_bytes"] = max(0, data["execution_bytes"] - data["execution_target_bytes"])
        data["offered"], data["sampled"], data["used"], data["learning_step"] = self.db.execute(
            "SELECT offered,sampled,used,step FROM learning_state").fetchone()
        data["offered_entries"], data["sampled_entries"], data["used_entries"] = self.db.execute(
            "SELECT offers,samples,uses FROM discovery_totals").fetchone()
        data["pending_checks"], data["pending_layouts"] = self.db.execute(
            "SELECT coalesce(sum(recipients),0),coalesce(sum(unresolved),0) FROM work_load").fetchone()
        for key, n in self.db.execute("""SELECT j.key,sum(j.value) FROM work_load, json_each(gaps) j
                                       WHERE gaps!='{}' GROUP BY j.key"""):
            data["pending_" + key] = n
        for reason, n in self.db.execute("SELECT reason,count(*) FROM work_gaps GROUP BY reason"):
            data["pending_" + reason] += n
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
        data.setdefault("pending_execution_full", 0)
        data["pending_storage_pressure"] += data["pending_execution_full"]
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

    def save(self, bundle, *, summary=None, reuse_learner=False):
        manifest = dict(configuration=self.configuration, roots=self.publisher.roots())
        return self.points.save(self.db, manifest, bundle, summary=summary, reuse_learner=reuse_learner)

    def feedback_ready(self):
        if self.db.execute("SELECT 1 FROM visible_delivery LIMIT 1").fetchone():
            return True
        row = self.db.execute("""SELECT delta IS NOT NULL FROM visible_order
                               ORDER BY coalesce(slot,seq),seq LIMIT 1""").fetchone()
        return bool(row and row[0])

    def deliveries(self, limit=64):
        # Consume old queued replies before opening the current admission FIFO.
        # Delete after the consumer returns so a failed delivery is recoverable.
        for table, order in (("visible_delivery", "seq"), ("visible_order", "coalesce(slot,seq),seq")):
            while limit:
                head = self.db.execute(f"SELECT seq,request,delta FROM {table} ORDER BY {order} LIMIT 1").fetchone()
                if not head:
                    break
                seq, request, delta = head
                if delta is None:
                    return
                yield unpack(request)["proposals"], unpack(delta)
                self.db.execute(f"DELETE FROM {table} WHERE seq=?", (seq,))
                limit -= 1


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

    def __init__(self, catalog, root, *, epoch=None, detailed=False, timing=None):
        super().__init__(catalog, root, restore=None, slice_limit=256, epoch=epoch, detailed=detailed, timing=timing)
        try:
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
        record, self.saved, self.rejected = self.points.restore(
            self.db, self.configuration, before=self.generation, projection=(self.index, self.snapshot),
            rejected=self.rejected)
        self.generation = record["generation"]
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.storage_blocked = self._volume_full()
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

    def publish(self, bundle, progress, elapsed, *, reuse_learner=False):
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
        self.generation = self.save(dict(bundle=bundle), summary=summary, reuse_learner=reuse_learner)["generation"]
        if hasattr(self, "service"):
            self.service.committed(self.generation)
