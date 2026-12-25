"""Publish one fitted evaluation in the same transaction as its work lease."""

import hashlib
import json
import re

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
        bound = _binding(group.binding, _native.guest_bytes())
    else:
        bound = group.work.identity
    if group.identity != bytes(_native.evaluation_identity(bound, group.snapshot, group.policy)):
        raise ValueError("incompatible frozen evaluation")
    settled = {entry: check for entry, check in checks.items() if check["first_unresolved"] is None}
    batch = dict(epoch=epoch, snapshot=group.snapshot, policy=group.policy,
                 qualification=evidence.ORIGINAL_POLICY,
                 evaluation=evidence.identity_digest(group.identity), binding=group.binding,
                 proposals=group.proposals, checks=settled,
                 prompts={entry: group.index.prompt(entry) for entry in settled})
    raw = encode(batch)
    return dict(json.loads(raw), seal=evidence.receipt_key("publication/v1", raw))


def _binding(binding, guest):
    return bytes(evidence.binding_identity(binding["structure"], binding["assignment"],
                                           binding["executable"], guest))


def _validate(batch, snapshot, epoch, live):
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
    key = _binding(binding, guest)
    evaluation = bytes(evidence.evaluation_identity(key, snapshot, batch["policy"]))
    if evidence.identity_digest(evaluation) != batch["evaluation"]:
        raise ValueError("incompatible selected binding")
    version = rewrite.rule_version(rules)
    guest_id = evidence.identity_digest(guest)
    revision = batch["proposals"][0]["prompt"]["revision"]
    originals = {}
    for proposal in batch["proposals"]:
        attribution.validate(proposal["origin"])
        identity = evidence.receipt_key("proposal/v1", proposal["run"].encode(), str(proposal["cursor"]).encode())
        history = proposal["rewrite"]
        original = history["original"]
        frozen = encode(original)
        if frozen not in originals:
            originals[frozen] = evidence.identity_digest(_binding(original, guest))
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
        if live:
            observed = check.get("extension_observation")
            qualification.extension_projection(batch["evaluation"], entry, result, observed)
            inputs.append((entry, encode(prompt).decode(), encode(result).decode(),
                           qualification.encode(observed) if observed is not None else None))
        else:
            evidence.verdict_receipt(batch["evaluation"], selected, entry, prompt, result,
                                     policy=batch["policy"], revision=revision, fuel=fuel)
    page = _native.verify_page(batch["evaluation"], encode(selected), batch["policy"], revision,
                               fuel, inputs) if live and inputs else None
    return revision, selected, page


def _insert(db, table, row):
    """On an address hit compare every immutable field, including the bytes."""
    keys = tuple(row)
    fields = ",".join(keys)
    args = tuple(row.values())
    values = ",".join("?" * len(keys))
    added = db.execute(f"INSERT INTO {table}({fields}) VALUES({values}) ON CONFLICT DO NOTHING", args)
    if added.rowcount:
        return True
    if db.execute(f"SELECT {fields} FROM {table} WHERE {keys[0]}=?", args[:1]).fetchone() != args:
        raise ValueError(f"conflicting {table} identity")
    return False


def _compatible_checks(previous, current):
    """A changed ceiling or extra probe can accompany an identical ordered result."""
    def ordered(check):
        return encode({k: v for k, v in check.items() if k not in ("coverage_seal", "sparse", "allowance")})

    probes = {s["ordinal"]: s for s in previous.get("sparse", ())}
    return (ordered(previous) == ordered(current)
            and all(probes.get(s["ordinal"], s) == s for s in current.get("sparse", ())))


def _supplements(db, verdict):
    if db.execute("""SELECT 1 FROM sqlite_schema WHERE type='table'
                     AND name='verdict_supplements'""").fetchone():
        yield from db.execute("""SELECT digest,result FROM verdict_supplements
            WHERE verdict=? ORDER BY digest""", (verdict,))


def linked_proposal(db, verdict="v.id"):
    """SQL for proposal p. Only fresh fits apply to an entire evaluation."""
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='attested_links'").fetchone():
        link = f"SELECT 1 FROM attested_links l WHERE l.verdict={verdict} AND l.proposal=p.id"
    elif db.execute("SELECT 1 FROM sqlite_schema WHERE name='historical_audits'").fetchone():
        # Earlier epochs recorded one attestation per individual audit.
        link = f"""SELECT 1 FROM historical_audits h WHERE h.verdict={verdict}
                   AND h.id=json_extract(p.data,'$.rng_ref')"""
    else:
        return "1"
    return f"""((SELECT solver FROM origin_summary WHERE proposal=p.id)!='reattest' OR EXISTS({link}))"""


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

    def _link(self, batch, generation):
        revision, rules, page = _validate(batch, self.snapshot, self.epoch, isinstance(self.db, _native.Store))
        if self.revision is not None and self.revision != revision:
            raise ValueError("incompatible catalog revision")
        evaluation, binding = batch["evaluation"], batch["binding"]
        if _insert(self.db, "fitted_evaluations", dict(
                id=evaluation, revision=revision, policy=batch["policy"], rules=encode(rules),
                binding=encode(binding).decode(), target=_native.tokens(binding["structure"]))):
            if self.db.execute("INSERT OR IGNORE INTO fitted_shapes VALUES(?)",
                               (hashlib.sha256(binding["structure"].encode()).digest(),)).rowcount:
                self.db.execute("UPDATE discovery_totals SET shapes=shapes+1")
            self.db.execute("INSERT INTO evaluation_sizes VALUES(?,0,0)", (evaluation,))
        proposals = sorted(batch["proposals"], key=lambda p: (p["run"], p["cursor"], p["id"]))
        for p in proposals:
            if _insert(self.db, "fitted_proposals", dict(id=p["id"], evaluation=evaluation,
                                                         data=encode(p).decode())):
                # The relationship is the evaluation key. Never materialize
                # every proposal × recipient edge in the work database.
                self.db.execute("INSERT INTO origin_summary VALUES(?,?,?,?,?)",
                                (p["id"], p["solver"], p["prompt"]["entry"], encode(p["origin"]).decode(), generation))
                if p["solver"] == "reattest":
                    continue
                n, = self.db.execute("""UPDATE evaluation_sizes SET proposals=proposals+1
                                       WHERE evaluation=? RETURNING verdicts""", (evaluation,)).fetchone()
                if n:
                    self.db.execute("UPDATE discovery_totals SET repeats=repeats+?", (n,))
        if proposals[0]["solver"] == "reattest":
            return rules, proposals[0]["id"], page
        first, = self.db.execute("""SELECT p.id FROM fitted_proposals p JOIN origin_summary a ON a.proposal=p.id
            WHERE p.evaluation=? AND a.solver!='reattest' ORDER BY p.rowid LIMIT 1""", (evaluation,)).fetchone()
        return rules, first, page

    def _record(self, batch, entry, rules, proposal, generation):
        db = self.db
        evaluation = batch["evaluation"]
        prompt = batch["prompts"][entry]
        result = qualification.validation_only(batch["checks"][entry])
        verdict, digest = evidence.verdict_receipt(
            evaluation, rules, entry, prompt, result, policy=batch["policy"],
            revision=batch["proposals"][0]["prompt"]["revision"],
            fuel=batch["binding"]["executable"]["rules"]["fuel"])
        _insert(db, "recipient_sources", dict(entry=entry, prompt=encode(prompt).decode(),
                                              source=result["source_id"]))
        data = encode(result).decode()
        prior = db.execute("SELECT evaluation,entry,result,digest FROM recipient_verdicts WHERE id=?",
                           (verdict,)).fetchone()
        if not prior:
            db.execute("INSERT INTO recipient_verdicts VALUES(?,?,?,?,?,?)",
                       (verdict, evaluation, entry, proposal, data, digest))
            n, = db.execute("""UPDATE evaluation_sizes SET verdicts=verdicts+1
                                WHERE evaluation=? RETURNING proposals""", (evaluation,)).fetchone()
            if n > 1:
                db.execute("UPDATE discovery_totals SET repeats=repeats+?", (n - 1,))
            if result["eligible"]:
                compact.activate(db, entry, batch["binding"]["structure"], verdict, proposal, generation)
            return verdict, result["eligible"]
        if prior[:2] != (evaluation, entry):
            raise ValueError("conflicting verdict identity")
        if prior[2:] != (data, digest):
            if prior[3] == digest:
                raise ValueError("conflicting evidence digest")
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
                return verdict, False
            db.execute("INSERT OR IGNORE INTO verdict_conflicts VALUES(?,?,?)", (verdict, digest, data))
            if db.execute("SELECT result FROM verdict_conflicts WHERE verdict=? AND digest=?",
                          (verdict, digest)).fetchone() != (data,):
                raise ValueError("conflicting quarantine digest")
            return verdict, compact.withdraw(db, verdict, generation)
        return verdict, False

    def publish(self, batch=None, *, withdraw=()):
        """Return stable semantic receipts. Redelivery cannot undo withdrawal."""
        with publication_transaction(self.db):
            withdrawals = sorted(set(withdraw))
            entries = set(batch["checks"]) if batch is not None else set()
            if withdrawals:
                entries.update(entry for entry, in self.db.execute("""SELECT entry FROM recipient_verdicts
                    WHERE id IN (SELECT value FROM json_each(?))""", (json.dumps(withdrawals),)))
            with qualification.track_bands(self.db, entries):
                generation, changed = self.generation + 1, False
                receipts = {}
                for verdict in withdrawals:
                    changed |= compact.withdraw(self.db, verdict, generation)
                if batch is not None:
                    rules, proposal, page = self._link(batch, generation - 1)
                    if page is not None:
                        ids, existing, added, eligible = page.publish(self.db, proposal, generation)
                        receipts.update(ids)
                        changed |= bool(eligible)
                        if self.count and added:
                            self.count(new_verdicts=added, new_eligible=eligible)
                    else:
                        existing = sorted(batch["checks"])
                    # Supplements and disputes compare with all prior proofs.
                    for entry in existing:
                        receipts[entry], change = self._record(batch, entry, rules, proposal, generation)
                        qualification.publish_extension(self.db, receipts[entry], batch["checks"][entry])
                        changed |= change
                if changed:
                    self.db.execute("UPDATE discovery_epoch SET generation=?", (generation,))
            return receipts

    def verified_receipt(self, identity):
        """Check one recipient's evidence without expanding its proposal links."""
        row = self.db.execute("""SELECT v.entry,v.evaluation,v.result,v.digest,e.binding,e.policy,
            e.rules,s.prompt,s.source,e.revision,v.proposal FROM recipient_verdicts v
            JOIN fitted_evaluations e ON e.id=v.evaluation JOIN recipient_sources s ON s.entry=v.entry
            WHERE v.id=?""", (identity,)).fetchone()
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
        for seal, raw in _supplements(self.db, identity):
            extra = json.loads(raw)
            actual = evidence.verdict_receipt(evaluation, rules, entry, prompt, extra, policy=policy,
                                              revision=revision, fuel=binding["executable"]["rules"]["fuel"])
            if (actual != (identity, seal) or not extra.get("sparse") or not _compatible_checks(result, extra)
                    or any(not _compatible_checks(other, extra) for other in supplements)):
                raise ValueError("damaged supplementary coverage")
            supplements.append(extra)
        conflicts = [json.loads(c) for c, in self.db.execute(
            "SELECT result FROM verdict_conflicts WHERE verdict=? ORDER BY digest", (identity,))]
        return dict(id=identity, entry=entry, evaluation=evaluation, binding=binding,
                    revision=revision, prompt=prompt, source=source, snapshot=self.snapshot,
                    policy=policy, rules=rules, split=matching.SPLIT, qualification=evidence.ORIGINAL_POLICY,
                    coverage=result.get("coverage"), ordinals=[0, result["executed"]], digest=digest, check=result,
                    conflicts=conflicts, supplements=supplements), supporter

    def verdict(self, identity, *, supporting_only=False, surviving_only=False):
        record, supporter = self.verified_receipt(identity)
        evaluation, entry = record["evaluation"], record["entry"]
        # Historical receipts keep all the original paths. Current provenance
        # and replay must never depend on a revoked path to the same execution.
        linked = linked_proposal(self.db, ":verdict")
        query = f"FROM fitted_proposals p WHERE p.evaluation=:evaluation AND {linked}"
        params = dict(evaluation=evaluation, verdict=identity)
        survivors = ""
        if self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='revoked_proposals'").fetchone():
            survivors = " AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)"
        # Older snapshots sometimes recorded an attestation of another
        # recipient as the first supporter. Treat a missing link just like a
        # revoked one while preserving the original event in the old image.
        if not self.db.execute("SELECT 1 " + query + survivors + " AND p.id=:supporter",
                               dict(params, supporter=supporter)).fetchone():
            if not self.db.execute("SELECT 1 FROM fitted_proposals WHERE id=? AND evaluation=?",
                                   (supporter, evaluation)).fetchone():
                raise ValueError("missing supporting proposal")
            active = self.db.execute("SELECT p.id " + query + survivors + " ORDER BY p.rowid LIMIT 1",
                                     params).fetchone()
            if active:
                supporter, = active
            elif supporting_only or surviving_only:
                raise ValueError("no surviving supporting proposal")
        if supporting_only:
            query += " AND p.id=:supporter"
            params.update(supporter=supporter)
        elif surviving_only:
            query += survivors
        records = self.db.execute("SELECT p.data " + query, params)
        proposals = sorted((json.loads(p) for p, in records), key=lambda p: (p["run"], p["cursor"], p["id"]))
        supported = next((p for p in proposals if p["id"] == supporter), None)
        if supported is None:
            raise ValueError("missing supporting proposal")
        supported = dict(supported, origin=dict(supported["origin"], route=attribution.recipient_route(supported, entry)))
        return dict(record, proposals=proposals, supporting_proposal=supported)

    def comparisons(self, identity):
        """Load the paired decisions, including a decision that caused fallback."""
        from .evaluation import unpack

        if not self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='comparison_links'").fetchone():
            return []
        decisions = []
        for key, proposal, entry, seal, data in self.db.execute("""
                SELECT i.key,i.proposal,i.entry,i.digest,l.data FROM recipient_verdicts v
                JOIN fitted_proposals p ON p.evaluation=v.evaluation
                JOIN comparison_links i ON i.proposal=p.id LEFT JOIN comparison_log l ON l.key=i.key
                WHERE v.id=? ORDER BY i.proposal,i.entry,i.key""", (identity,)):
            row = unpack(data) if data else None
            if (not row or (row["key"], row["proposal"], row["entry"]) != (key, proposal, entry)
                    or evidence.identity_digest(encode(row)) != seal):
                raise ValueError("damaged comparison receipt")
            decisions.append(row)
        return decisions

    def events(self):
        for generation, entry, verdict, kind, proposal in self.db.execute("""
            SELECT m.generation,v.entry,m.verdict,m.kind,m.proposal FROM membership_events m
            JOIN recipient_verdicts v ON v.id=m.verdict
            UNION ALL SELECT max(a.generation,coalesce((SELECT min(generation) FROM membership_events
                WHERE verdict=v.id),0)),v.entry,v.id,'repeat',p.id
                FROM fitted_proposals p JOIN origin_summary a ON a.proposal=p.id
                JOIN recipient_verdicts v ON p.evaluation=v.evaluation AND p.id!=v.proposal
                WHERE a.solver!='reattest'
            ORDER BY 1,2,4,3,5"""):
            yield dict(generation=generation, entry=entry, verdict=verdict, kind=kind, proposal=proposal)

    def training(self):
        with publication_transaction(self.db):
            return training_snapshot.CurrentTraining(self.db, self.snapshot, self.epoch, self.generation)

    def changed_entries(self, since):
        if type(since) is not int or not 0 <= since <= self.generation:
            raise ValueError("invalid membership generation")
        return [entry for entry, in self.db.execute("""SELECT DISTINCT v.entry
            FROM membership_events m JOIN recipient_verdicts v ON v.id=m.verdict
            WHERE m.generation>? AND m.kind!='repeat' ORDER BY v.entry""", (since,))]

    def refresh_training(self, view):
        """Refresh a consumed view between optimizer batches."""
        with publication_transaction(self.db):
            if (view._db is not self.db or view._epoch != self.epoch or view._snapshot != self.snapshot):
                raise ValueError("stale training snapshot")
            entries = sorted(set(self.changed_entries(view.generation)).union(view.lineage_changes()))
            if entries:
                view.refresh(entries, self.generation)
            return view

    def learning(self):
        with publication_transaction(self.db):
            return training_snapshot.learning_summary(self.db)

    def roots(self):
        with publication_transaction(self.db):
            return dict(generation=self.generation, **{
                key: _native.training_seal(self.db, "{}", scope=key)
                for key in ("evidence", "membership", "learning")})

    def verify(self):
        with publication_transaction(self.db):
            roots = self.roots()
            if self.db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("broken publication reference")
            if roots["membership"] != _native.training_seal(self.db, "{}", scope="rebuild"):
                raise ValueError("current membership differs from rebuilt evidence")
            return roots
