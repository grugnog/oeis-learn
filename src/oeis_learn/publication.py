"""Publish one fitted evaluation in the same transaction as its work lease."""

import hashlib
import json
import re
from contextlib import nullcontext

from . import _native, attribution, compact, evidence, matching, qualification, rewrite, training_snapshot
from .compact import publication_transaction
from .tested import encode


def prepare(group, checks, *, epoch=1):
    """Detach the verifier delta. Unsettled obligations stay with the worker."""
    if not checks.keys() <= set(group.recipients or ()):
        raise ValueError("publication outside the visible survivors")
    if group.work is None and all(p["solver"] == "reattest" for p in group.proposals):
        # Migration only authenticates retained evidence. It needs the
        # frozen binding identity, never an executing guest per recipient.
        bound = evidence.frozen_binding(group.binding, _native.guest_bytes())
    else:
        bound = group.work.identity
    if group.identity != bytes(evidence.evaluation_identity(bound, group.snapshot, group.policy)):
        raise ValueError("incompatible frozen evaluation")
    settled = {entry: check for entry, check in checks.items() if check["first_unresolved"] is None}
    batch = dict(epoch=epoch, snapshot=group.snapshot, policy=group.policy,
                 qualification=evidence.ORIGINAL_POLICY,
                 evaluation=evidence.identity_digest(group.identity), binding=group.binding,
                 proposals=group.proposals, checks=settled,
                 prompts={entry: group.index.prompt(entry) for entry in settled})
    raw = encode(batch)
    return dict(json.loads(raw), seal=evidence.receipt_key("publication/v1", raw))


def _validation_inputs(batch, snapshot, epoch):
    """Validate the envelope, then pass the same page inputs to either native consumer."""
    contents = batch.copy()
    seal = contents.pop("seal")
    if (batch["snapshot"] != snapshot or batch["epoch"] != epoch
            or batch["qualification"] != evidence.ORIGINAL_POLICY
            or batch["prompts"].keys() != batch["checks"].keys()
            or not batch["proposals"] or seal != evidence.receipt_key("publication/v1", encode(contents))):
        raise ValueError("stale publication epoch or damaged receipt")
    pinned, policy, rules, split = json.loads(batch["policy"])
    if pinned != snapshot or not policy or split != matching.SPLIT:
        raise ValueError("incompatible visible policy")
    guest = _native.guest_bytes()
    binding = batch["binding"]
    key = evidence.frozen_binding(binding, guest)
    evaluation = bytes(evidence.evaluation_identity(key, snapshot, batch["policy"]))
    if evidence.identity_digest(evaluation) != batch["evaluation"]:
        raise ValueError("incompatible selected binding")
    version = rewrite.rule_version(rules)
    guest_id = _native.GUEST_SHA256
    revision = batch["proposals"][0]["prompt"]["revision"]
    # An unchanged rewrite has already passed the full frozen binding
    # check. Match its canonical bytes, including the exact executable.
    originals = {encode(binding): evidence.identity_digest(key)}
    for proposal in batch["proposals"]:
        attribution.validate(proposal["origin"])
        identity = evidence.receipt_key("proposal/v1", proposal["run"].encode(), str(proposal["cursor"]).encode())
        history = proposal["rewrite"]
        original = history["original"]
        frozen = encode(original)
        if frozen not in originals:
            originals[frozen] = evidence.identity_digest(evidence.frozen_binding(original, guest))
        if (identity != proposal["id"] or revision != proposal["prompt"]["revision"]
                or history["selected"] != binding or history["guest_sha256"] != guest_id
                or history["rules"] != rules or history["version"] != version
                or proposal["structure"] != original["structure"]
                or proposal["assignment"] != original["assignment"]
                or history["preconditions"] != dict(original=originals[frozen],
                                                    assignment=original["assignment"],
                                                    rules=original["executable"]["rules"])):
            raise ValueError("inconsistent proposal lineage")
    # Validate every detached recipient before linking any proposals. The
    # transport checksum alone cannot establish a source end or a binding.
    selected = [version, rules]
    fuel = binding["executable"]["rules"]["fuel"]
    inputs = []
    for entry in sorted(batch["checks"]):
        check = batch["checks"][entry]
        prompt = batch["prompts"][entry]
        result = qualification.validation_only(check)
        observed = check.get("extension_observation")
        qualification.extension_projection(batch["evaluation"], entry, result, observed)
        inputs.append((entry, encode(prompt).decode(), encode(result).decode(),
                       qualification.encode(observed) if observed is not None else None))
    return revision, selected, fuel, inputs


def _validate(batch, snapshot, epoch):
    revision, selected, fuel, inputs = _validation_inputs(batch, snapshot, epoch)
    page = _native.verify_page(batch["evaluation"], encode(selected), batch["policy"], revision,
                               fuel, inputs) if inputs else None
    return revision, selected, page


def _insert(db, table, row, *, projected=False):
    """On an address hit compare every immutable field, including the bytes."""
    keys = tuple(row)
    fields = ",".join(keys)
    args = tuple(row.values())
    values = ",".join("?" * len(keys))
    insert = f"INSERT INTO {table}({fields}) VALUES({values})"
    # On the compact writer an offer and its later check often deliver
    # the same parents. Compare the actual projection before attempting a write.
    if projected:
        old = db.execute(f"SELECT {fields} FROM {table} WHERE {keys[0]}=+?", args[:1]).fetchone()
        if old is None:
            db.execute(insert, args)
            return True
    else:
        if db.execute(insert+" ON CONFLICT DO NOTHING", args).rowcount:
            return True
        old = db.execute(f"SELECT {fields} FROM {table} WHERE {keys[0]}=?", args[:1]).fetchone()
    if old != args:
        raise ValueError(f"conflicting {table} identity")
    return False


class ActivationLimit(ValueError):
    """The current occurrence cannot be expanded within one evidence budget."""


def _ordered_check(check):
    """A changed ceiling or extra probe can accompany an identical ordered result."""
    return encode({k: v for k, v in check.items() if k not in ("coverage_seal", "sparse", "allowance")})


def _consistent(probes, current):
    return all(probes.setdefault(s["ordinal"], s) == s for s in current.get("sparse", ()))


def _compatible_checks(previous, current):
    probes = {s["ordinal"]: s for s in previous.get("sparse", ())}
    return _ordered_check(previous) == _ordered_check(current) and _consistent(probes, current)


def _supplements(db, verdict):
    if db.execute("""SELECT 1 FROM sqlite_schema WHERE type='table'
                     AND name='verdict_supplements'""").fetchone():
        yield from db.execute("""SELECT digest,result FROM verdict_supplements
            WHERE verdict=? ORDER BY digest""", (verdict,))


def live_origins(db):
    """Seek live offers without walking any imported prefix for each recipient."""
    compacted, indexed = db.execute("""SELECT
        EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='proposal_keys'),
        EXISTS(SELECT 1 FROM sqlite_schema WHERE type='index' AND name='live_proposals')""").fetchone()
    if compacted:
        # The unique owner index also contains every live offer under NULL.
        # Seeking the partial target index avoids unrelated evaluations.
        seek = "INDEXED BY live_proposals" if indexed else ""
        return f"""(SELECT k.rowid AS rowid,k.id,s.evaluation FROM evaluation_sizes s
            CROSS JOIN proposal_keys k {seek} ON k.target=s.ref AND k.owner IS NULL
            CROSS JOIN proposal_profiles a ON a.id=k.profile WHERE a.solver!='reattest')"""
    return """(SELECT p.rowid AS rowid,p.id,p.evaluation FROM fitted_proposals p
        CROSS JOIN origin_summary a ON a.proposal=p.id WHERE a.solver!='reattest')"""


class CheckpointSeals:
    """One writer's last expanded evidence and independently rebuilt winners.

    Every lookup reads the raw compact rows again on the caller's pinned
    transaction. A hit proves equal inputs, never that a file or a marker is
    valid. The learning root and actual membership are always read afresh.
    """

    def __init__(self, timing):
        self.timing = timing
        self.inputs = self.evidence = self.rebuilt = None
        self.parts = (None, None, None)
        self.receipts = _native.SelectorReceipts()

    def roots(self, db, *, verify, capture=False):
        with self.timing.span("publication_inputs"):
            key = db.publication_inputs()
        if capture and key != self.inputs:
            # Bind the exact compact inputs before releasing the writer. The
            # public evidence digest is derived only from the verified copy.
            # Leave the last complete cache entry intact for partial reuse.
            with self.timing.span("publication_membership"):
                membership = _native.training_seal(db, scope="membership")
            return {"publication_inputs": list(key)}, membership
        if key != self.inputs:
            with self.timing.span("publication_expand"), self.timing.scan("expand"):
                # The first three keys bind the complete expanded joins.
                # Small tables and supplements are always resealed on a miss.
                reuse = [part if self.inputs and self.inputs[i] == key[i] else None
                         for i, part in enumerate(self.parts)]
                evidence, self.parts, (hits, misses) = db.checkpoint_evidence(reuse, self.receipts)
                if self.timing.enabled:
                    self.timing.counters["publication_offer_hits"] += hits
                    self.timing.counters["publication_offer_misses"] += misses
                    self.timing.counters["publication_parts_reused"] += sum(p is not None for p in reuse)
            self.inputs, self.evidence, self.rebuilt = key, evidence, None
            self._count("publication_expansions")
        else:
            self._count("publication_reuses")
        with self.timing.span("publication_membership"):
            if verify and self.rebuilt is None:
                self.rebuilt = db.verified_membership()
                self._count("publication_rebuilds")
                membership = self.rebuilt
            else:
                membership = _native.training_seal(db, scope="membership")
                if verify:
                    if membership != self.rebuilt:
                        raise ValueError("current membership differs from rebuilt evidence")
                    self._count("publication_rebuild_reuses")
        return self.evidence, membership

    def _count(self, name):
        if self.timing.enabled:
            self.timing.counters[name] += 1


class Publisher:
    """One fixed current policy, sharing its owner's SQLite connection."""

    def __init__(self, db, snapshot, epoch=1, *, count=None):
        self.count = count
        self.db, self.epoch = db, epoch
        self.revision = snapshot.get("revision") if isinstance(snapshot, dict) else None
        if isinstance(snapshot, dict):
            if snapshot["snapshot"] != matching._manifest_digest(snapshot):
                raise ValueError("invalid snapshot manifest")
            snapshot = snapshot["snapshot"]
        if not re.fullmatch("[a-f0-9]{64}", snapshot) or type(epoch) is not int or epoch < 1:
            raise ValueError("invalid publication snapshot or epoch")
        self.snapshot = snapshot
        with publication_transaction(db):
            compact.current_schema(db, snapshot, epoch)

    @property
    def generation(self):
        row = self.db.execute("SELECT generation FROM discovery_epoch WHERE snapshot=? AND epoch=?",
                              (self.snapshot, self.epoch)).fetchone()
        if row is None:
            raise ValueError("superseded publication epoch")
        return row[0]

    def _link(self, batch, generation, occurrence=None):
        revision, rules, page = _validate(batch, self.snapshot, self.epoch)
        if self.revision is not None and self.revision != revision:
            raise ValueError("incompatible catalog revision")
        evaluation, binding = batch["evaluation"], batch["binding"]
        projected = self.db.compact_publication()
        raw = encode(binding)
        normalized = projected and self.db.execute(
            "SELECT version FROM active_publication WHERE singleton=1").fetchone() == (2,)
        stored = compact.project_binding(self.db, binding) if projected else raw.decode()
        if _insert(self.db, "fitted_evaluations", dict(
                id=evaluation, revision=revision, policy=batch["policy"], rules=encode(rules),
                binding=stored, target=_native.tokens(binding["structure"])), projected=projected):
            if not normalized and self.db.execute("INSERT OR IGNORE INTO fitted_shapes VALUES(?)",
                               (hashlib.sha256(binding["structure"].encode()).digest(),)).rowcount:
                self.db.execute("UPDATE discovery_totals SET shapes=shapes+1")
            self.db.execute("INSERT INTO evaluation_sizes(evaluation,proposals,verdicts) VALUES(?,0,0)", (evaluation,))
        proposals = sorted(batch["proposals"], key=lambda p: (p["run"], p["cursor"], p["id"]))
        for p in proposals:
            body = compact.project_offer(self.db, p, raw) if projected else encode(p).decode()
            tags = encode(p["origin"]).decode()
            if normalized:
                owner = None
                if occurrence is not None:
                    ordinal, selection, owner_identity = occurrence
                    owner = ordinal, selection
                    if p["rng_ref"] == owner_identity:
                        body = body.replace(f'"rng_ref":"{owner_identity}"', '"rng_ref":null')
                added = _native.record_offer(self.db, p["id"], evaluation, generation,
                                             (body, p["solver"], p["prompt"]["entry"], tags), owner)
            else:
                added = _insert(self.db, "fitted_proposals", dict(id=p["id"], evaluation=evaluation, data=body),
                                projected=projected)
                if added:
                    self.db.execute("INSERT INTO origin_summary VALUES(?,?,?,?,?)",
                                    (p["id"], p["solver"], p["prompt"]["entry"], tags, generation))
            if added:
                if p["solver"] == "reattest":
                    continue
                n, = self.db.execute("""UPDATE evaluation_sizes SET proposals=proposals+1
                                       WHERE evaluation=? RETURNING verdicts""", (evaluation,)).fetchone()
                if n:
                    self.db.execute("UPDATE discovery_totals SET repeats=repeats+?", (n,))
        if proposals[0]["solver"] == "reattest":
            return proposals[0]["id"], page
        first, = self.db.execute(f"""SELECT id FROM {live_origins(self.db)}
            WHERE evaluation=? ORDER BY rowid LIMIT 1""", (evaluation,)).fetchone()
        return first, page

    def _adjudicate(self, verdict, check, digest, generation):
        db = self.db
        result = qualification.validation_only(check)
        data = encode(result).decode()
        # The semantic verdict stays immutable. Supplemental probes do
        # not activate, withdraw or multiply a training example.
        proof = self.verdict(verdict, supporting_only=True)
        saved = [proof["check"], *proof["supplements"]]
        if all(_compatible_checks(check, result) for check in saved):
            if result.get("sparse") and not any(check.get("sparse") == result["sparse"] for check in saved):
                db.execute("""CREATE TABLE IF NOT EXISTS verdict_supplements(
                    verdict TEXT NOT NULL REFERENCES recipient_verdicts,
                    digest TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(verdict,digest))""")
                db.execute("INSERT OR IGNORE INTO verdict_supplements VALUES(?,?,?)", (verdict, digest, data))
                if db.execute("SELECT result FROM verdict_supplements WHERE verdict=? AND digest=?",
                              (verdict, digest)).fetchone() != (data,):
                    raise ValueError("conflicting supplement digest")
            return False
        db.execute("INSERT OR IGNORE INTO verdict_conflicts VALUES(?,?,?)", (verdict, digest, data))
        if db.execute("SELECT result FROM verdict_conflicts WHERE verdict=? AND digest=?",
                      (verdict, digest)).fetchone() != (data,):
            raise ValueError("conflicting quarantine digest")
        return _native.withdraw_verdict(db, verdict, generation)

    def publish(self, batch=None, *, withdraw=()):
        """Return stable semantic receipts. Redelivery cannot undo withdrawal."""
        return self._publish(batch, withdraw)

    def _publish(self, batch, withdraw, *, append=False, proof=None, occurrence=None):
        with publication_transaction(self.db):
            withdrawals = sorted(set(withdraw))
            entries = set(batch["checks"]) if batch is not None else set()
            if withdrawals:
                entries.update(entry for entry, in self.db.execute("""SELECT entry FROM recipient_verdicts
                    WHERE id IN (SELECT value FROM json_each(?))""", (json.dumps(withdrawals),)))
            # Only the additive import path checks the previous length up front.
            with nullcontext() if append else qualification.track_bands(self.db, entries):
                generation, changed = self.generation + 1, False
                receipts = {}
                for verdict in withdrawals:
                    changed |= _native.withdraw_verdict(self.db, verdict, generation)
                if batch is not None:
                    proposal, page = self._link(batch, generation - 1, occurrence)
                    if page is not None:
                        ids, existing, added, eligible = page.publish(
                            self.db, proposal, generation, append=append, proof=proof)
                        receipts.update(ids)
                        changed |= bool(eligible)
                        if self.count and added:
                            self.count(new_verdicts=added, new_eligible=eligible)
                        for entry, digest in existing:
                            verdict, check = receipts[entry], batch["checks"][entry]
                            if digest is not None:
                                changed |= self._adjudicate(verdict, check, digest, generation)
                            qualification.publish_extension(self.db, verdict, check)
                if changed:
                    self.db.execute("UPDATE discovery_epoch SET generation=?", (generation,))
            return receipts

    def verified_receipt(self, identity):
        """Check one recipient's evidence without expanding its proposal links."""
        # On STAT4 builds bare parameters can trigger a fresh plan per
        # receipt. Unary plus on a parameter preserves its type and lets
        # the cached join reuse its primary-key seeks.
        bindings, _, verdicts = self.db.publication_tables()
        row = self.db.execute(f"""SELECT v.entry,v.evaluation,v.result,v.digest,e.binding,e.policy,
            e.rules,s.prompt,s.source,e.revision,v.proposal FROM {verdicts} v
            JOIN {bindings} e ON e.id=v.evaluation JOIN recipient_sources s ON s.entry=v.entry
            WHERE v.id=+?""", (identity,)).fetchone()
        if not row:
            raise ValueError("missing publication receipt")
        entry, evaluation, data, digest, binding, policy, rules, prompt, source, revision, supporter = row
        prompt, rules, result = json.loads(prompt), json.loads(rules), json.loads(data)
        binding = json.loads(binding)
        expected = evidence.verdict_receipt(evaluation, rules, entry, prompt, result,
                                            policy=policy, revision=revision,
                                            fuel=binding["executable"]["rules"]["fuel"])
        if result["source_id"] != source or expected != (identity, digest):
            raise ValueError("damaged publication receipt")
        supplements = []
        ordered = None
        for seal, raw in _supplements(self.db, identity):
            if ordered is None:
                ordered = _ordered_check(result)
                probes = {s["ordinal"]: s for s in result.get("sparse", ())}
            extra = json.loads(raw)
            actual = evidence.verdict_receipt(evaluation, rules, entry, prompt, extra, policy=policy,
                                              revision=revision, fuel=binding["executable"]["rules"]["fuel"])
            if (actual != (identity, seal) or not extra.get("sparse") or _ordered_check(extra) != ordered
                    or not _consistent(probes, extra)):
                raise ValueError("damaged supplementary coverage")
            supplements.append(extra)
        conflicts = [json.loads(c) for c, in self.db.execute(
            "SELECT result FROM verdict_conflicts WHERE verdict=? ORDER BY digest", (identity,))]
        return dict(id=identity, entry=entry, evaluation=evaluation, binding=binding,
                    revision=revision, prompt=prompt, source=source, snapshot=self.snapshot,
                    policy=policy, rules=rules, split=matching.SPLIT, qualification=evidence.ORIGINAL_POLICY,
                    coverage=result.get("coverage"), ordinals=[0, result["executed"]], digest=digest, check=result,
                    conflicts=conflicts, supplements=supplements), supporter

    def activation_receipt(self, identity):
        """Price optional evidence before the native cursor can spool it.

        The stopped source is immutable for this read. SQLite can read
        octet_length directly from record headers, including for TEXT. Keep
        the full verification and the ordinary review interface unchanged.
        """
        remaining = _native.EVIDENCE_BYTES
        for table in ("verdict_conflicts", "verdict_supplements"):
            if table == "verdict_supplements" and not self.db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone():
                continue
            size, = self.db.execute(f"""SELECT coalesce(sum(
                1+octet_length(digest)+octet_length(result)),0) FROM {table} WHERE verdict=?""",
                                    (identity,)).fetchone()
            remaining -= size
            if remaining < 0:
                raise ActivationLimit(table)
        # The immutable base check is the historical qualification. Do not
        # hold review-only evidence while expanding its proposal decisions.
        record, _ = self.verified_receipt(identity)
        del record["conflicts"], record["supplements"]
        return record

    def status_verdict(self, identity):
        """Read one sealed result and the supporting origin, including withdrawn history."""
        db = self.db
        verdicts = db.publication_tables()[2]
        record = db.execute(f"""SELECT v.entry,v.evaluation,v.proposal,v.result,e.structure,e.assignment
            FROM {verdicts} v JOIN fitted_evaluations e ON e.id=v.evaluation
            WHERE v.id=+?""", (identity,)).fetchone()
        if not record:
            raise ValueError("missing publication receipt")
        entry, evaluation, supporter, result, structure, assignment = record
        linked = db.proposal_link(bound=True)
        query = f"""SELECT a.entry,a.tags FROM fitted_proposals p
            JOIN origin_summary a ON a.proposal=p.id WHERE p.evaluation=+:evaluation AND {linked}"""
        params = dict(evaluation=evaluation, verdict=identity)
        surviving = ""
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='revoked_proposals'").fetchone():
            surviving = " AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)"
        point = " AND p.id=+:supporter"
        original = dict(params, supporter=supporter)
        row = db.execute(query + surviving + point, original).fetchone()
        if row is None:
            if not db.execute("SELECT 1 FROM fitted_proposals WHERE id=? AND evaluation=?",
                              (supporter, evaluation)).fetchone():
                raise ValueError("missing supporting proposal")
            row = db.execute(query + surviving + " ORDER BY p.rowid LIMIT 1", params).fetchone()
            if row is None:
                row = db.execute(query + point, original).fetchone()
        if row is None:
            raise ValueError("missing supporting proposal")
        attempted, raw = row
        proposal = dict(prompt=dict(entry=attempted), origin=json.loads(raw))
        proposal["origin"]["route"] = attribution.recipient_route(proposal, entry)
        return dict(binding=dict(structure=structure, assignment=json.loads(assignment)),
                    supporting_proposal=proposal, check=json.loads(result))

    def verdict(self, identity, *, supporting_only=False, surviving_only=False, replay=False):
        record, supporter = self.verified_receipt(identity)
        evaluation, entry = record["evaluation"], record["entry"]
        # Historical receipts keep all the original paths. Current provenance
        # and replay must never depend on a revoked path to the same execution.
        linked = self.db.proposal_link(bound=True)
        where = f"WHERE p.evaluation=+:evaluation AND {linked}"
        selector = "FROM fitted_proposals p " + where
        params = dict(evaluation=evaluation, verdict=identity)
        survivors = ""
        if self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='revoked_proposals'").fetchone():
            survivors = " AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)"
        # The exact binding was already authenticated above. Use it once
        # for every origin in this receipt, including the common point read.
        if self.db.compact_publication():
            offers = """SELECT oeis_offer(p.data,p.id,:binding,o.digest,o.payload)
                FROM fitted_proposals p LEFT JOIN evidence_objects o
                ON o.kind='offer' AND o.id=json_extract(p.data,'$.body') """
            params["binding"] = encode(record["binding"]).decode()
        else:
            offers = "SELECT p.data FROM fitted_proposals p "
        point = " AND p.id=+:supporter"
        first = offers + where if supporting_only else "SELECT 1 " + selector
        found = self.db.execute(first + survivors + point, dict(params, supporter=supporter)).fetchone()
        # Older snapshots sometimes recorded an attestation of another
        # recipient as the first supporter. Treat a missing link just like a
        # revoked one while preserving the original event in the old image.
        if not found:
            if not self.db.execute("SELECT 1 FROM fitted_proposals WHERE id=? AND evaluation=?",
                                   (supporter, evaluation)).fetchone():
                raise ValueError("missing supporting proposal")
            active = self.db.execute("SELECT p.id " + selector + survivors + " ORDER BY p.rowid LIMIT 1",
                                     params).fetchone()
            if active:
                supporter, = active
            elif supporting_only or surviving_only:
                raise ValueError("no surviving supporting proposal")
        if supporting_only:
            where += point
            params.update(supporter=supporter)
        elif surviving_only:
            where += survivors
        records = [found] if supporting_only and found else self.db.execute(offers + where, params)
        def decoded():
            # The native cursor spills after its byte window. Replay verifies
            # every path in one pass, without retaining all decoded programs.
            seen = False
            for raw, in records:
                proposal = json.loads(raw)
                seen |= proposal["id"] == supporter
                yield proposal
            if not seen:
                raise ValueError("missing supporting proposal")

        if replay:
            return dict(record, proposals=decoded())
        proposals = sorted(decoded(), key=lambda p: (p["run"], p["cursor"], p["id"]))
        supported = next((p for p in proposals if p["id"] == supporter), None)
        if supported is None:
            raise ValueError("missing supporting proposal")
        supported = dict(supported, origin=dict(supported["origin"], route=attribution.recipient_route(supported, entry)))
        return dict(record, proposals=proposals, supporting_proposal=supported)

    def comparisons(self, identity):
        """All paired decisions in the public proposal, recipient and key order."""
        if not self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='comparison_links'").fetchone():
            return []
        return list(self._decisions("""FROM recipient_verdicts v
            JOIN fitted_proposals p ON p.evaluation=v.evaluation
            JOIN comparison_links i ON i.proposal=p.id LEFT JOIN comparison_log l ON l.key=i.key
            WHERE v.id=? ORDER BY i.proposal,i.entry,i.key""", identity))

    def owner_comparisons(self, proposal, *, budget=None):
        """Only the indivisible audit for this offer can hold its comparisons."""
        source = """FROM comparison_links i
            LEFT JOIN comparison_log l ON l.key=i.key
            WHERE i.proposal=?"""
        if budget is not None:
            # Store.execute completes the entire SELECT before Python sees
            # its first row. Cap both the ordered cursor and each inflated
            # decision. Even incompressible level-1 streams have wrapper bytes.
            n, labels, packed = self.db.execute("""SELECT count(*),
                sum(coalesce(octet_length(i.key),0)+octet_length(i.entry)+octet_length(i.proposal)+1),
                sum(coalesce(octet_length(l.data),0)+octet_length(i.digest)) """ + source,
                                               (proposal,)).fetchone()
            if not n:
                return
            if labels > budget or packed > 2*budget:
                raise ActivationLimit("comparison owner")
        yield from self._decisions(source+" ORDER BY i.entry,i.key", proposal, budget=budget)

    def _decisions(self, query, key, *, budget=None):
        from .evaluation import unpack

        columns = "SELECT i.key,i.proposal,i.entry,i.digest,l.data "
        for key, proposal, entry, seal, data in self.db.execute(columns + query, (key,)):
            if data and budget is not None:
                try:
                    raw = _native.expand_reply(data, budget)
                except ValueError as error:
                    if "exceeds limit" in str(error):
                        raise ActivationLimit("comparison owner") from error
                    raise
                row = json.loads(raw)
            else:
                row = unpack(data) if data else None
            if not row or (row["key"], row["proposal"], row["entry"]) != (key, proposal, entry):
                raise ValueError("damaged comparison receipt")
            canonical = encode(row)
            if budget is not None:
                budget -= max(len(raw), len(canonical))
                if budget < 0:
                    raise ActivationLimit("comparison owner")
            if evidence.identity_digest(canonical) != seal:
                raise ValueError("damaged comparison receipt")
            yield row

    def training(self):
        with publication_transaction(self.db):
            return training_snapshot.CurrentTraining(self.db, self.snapshot, self.epoch, self.generation)

    def _changed_keys(self, since, generation):
        if type(since) is not int or not 0 <= since <= generation:
            raise ValueError("invalid membership generation")
        return self.db.changed_keys(since)

    def changed_entries(self, since):
        return list(dict.fromkeys(entry for entry, _ in self._changed_keys(since, self.generation)))

    def advance_training(self, view):
        """Refresh once between draws and return the affected entries and prior members."""
        if view._db is not self.db or view._epoch != self.epoch or view._snapshot != self.snapshot:
            raise ValueError("stale training snapshot")
        generation = self.generation
        lineage = view.lineage_changes()
        if generation == view.generation and not lineage:
            return (), ()
        with publication_transaction(self.db):
            # An origin-only change invalidates outstanding decisions but
            # does not create another opportunity to train.
            keys = self._changed_keys(view.generation, generation) if generation != view.generation else []
            changed = list(dict.fromkeys(entry for entry, _ in keys)) if keys else ()
            prior = view.examples.keys() & changed
            keys.extend(lineage)
            view.refresh(keys, generation)
            return changed, prior

    def _roots(self, seals, *, verify, capture=False):
        # Temporary objects can shadow main tables in the logical queries.
        # Only the registered compact schema qualifies for shared work.
        if (seals is not None and self.db.compact_publication()
                and not self.db.execute("""SELECT 1 FROM sqlite_temp_schema t JOIN main.sqlite_schema m
                    ON t.name=m.name COLLATE NOCASE WHERE t.type IN ('table','view') LIMIT 1""").fetchone()):
            evidence, membership = seals.roots(self.db, verify=verify, capture=capture)
        else:
            evidence = _native.training_seal(self.db, scope="evidence")
            membership = self.db.verified_membership() if verify else _native.training_seal(self.db, scope="membership")
        return dict(generation=self.generation, evidence=evidence, membership=membership,
                    learning=_native.training_seal(self.db, scope="learning"))

    def roots(self, *, seals=None, capture=False):
        with publication_transaction(self.db):
            return self._roots(seals, verify=False, capture=capture)

    def verify(self, *, seals=None):
        with publication_transaction(self.db):
            roots = self._roots(seals, verify=True)
            with (seals.timing.span("verify_references") if seals is not None else nullcontext(),
                  seals.timing.scan("references") if seals is not None else nullcontext()):
                if self.db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("broken publication reference")
            if self.db.compact_publication() and self.db.execute(
                    "SELECT version FROM active_publication WHERE singleton=1").fetchone() == (2,):
                if self.db.execute("""SELECT EXISTS(
                        SELECT structure FROM fitted_evaluations
                        EXCEPT SELECT structure FROM fitted_evaluations WHERE first_shape=1)
                    OR (SELECT count(*) FROM fitted_evaluations WHERE first_shape=1)
                       != (SELECT shapes FROM discovery_totals)""").fetchone() != (0,):
                    raise ValueError("invalid fitted structure count")
            return roots
