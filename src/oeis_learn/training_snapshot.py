"""Ordered learning projections and compressed visible-parent checkpoints."""

import base64
import json
import zlib
from collections import Counter
from random import Random

from . import _native

PARENT_FORMAT = "visible-parents/v1"
BLOCK_SIZE = 512


def compress(data):
    return base64.b64encode(zlib.compress(data, 1)).decode("ascii")


def unpack(blocks):
    for block in blocks:
        try:
            yield from json.loads(zlib.decompress(base64.b64decode(block, validate=True)))
        except zlib.error as exc:
            raise ValueError("invalid compressed checkpoint block") from exc


class CurrentTraining:
    """Stable entry and structure order for a current membership generation."""

    def __init__(self, db, snapshot, epoch, generation, entries=None, *, index=None):
        self._db, self._snapshot, self._epoch = db, snapshot, epoch
        self.generation = generation
        self.revision = None
        self.examples, self.training_rows = {}, {}
        self.support, self.origins, self._receipts = {}, {}, {}
        self._index = index
        if isinstance(db, _native.Store):
            if index is None:
                self._index = _native.TrainingIndex(db, snapshot, epoch, generation)
            rows = self._index.refresh(db, generation, entries)
        else:
            rows = self._closed_rows(db, entries)
        for entry, structure, verdict, origin, revision, prompt, target, weight in rows:
            if self.revision is not None and self.revision != revision:
                raise ValueError("mixed revisions in current training generation")
            self.revision = revision
            row = tuple(map(tuple, json.loads(prompt))), tuple(json.loads(target)), weight
            self.examples.setdefault(entry, {})[structure] = row
            self.training_rows.setdefault(entry, []).append(row)
            self.support[entry, structure] = verdict
            self.origins[entry, structure] = origin
            self._receipts[entry, id(row)] = verdict
        self.entry_ids = list(self.examples)

    @staticmethod
    def _closed_rows(db, entries):
        # Isolated SQLite fixtures and historical images have no live owner.
        where, args = ("", ()) if entries is None else (
            " WHERE a.entry IN (SELECT value FROM json_each(?))", (json.dumps(entries),))
        return db.execute("""
                SELECT a.entry,a.structure,a.verdict,v.proposal,e.revision,s.prompt,e.target,json_extract(v.result,'$.weight')
                FROM current_examples a JOIN recipient_verdicts v ON v.id=a.verdict AND v.entry=a.entry
                JOIN fitted_evaluations e ON e.id=v.evaluation AND e.structure=a.structure
                JOIN recipient_sources s ON s.entry=a.entry""" + where + " ORDER BY a.entry,a.structure", args)

    def refresh_donors(self, donors, entries=None):
        self._index.refresh_donors(donors, entries)

    def donor(self, entry, structure):
        binding, proposal = self._index.donor(self._db, entry, structure)
        return json.loads(binding), json.loads(proposal)

    def lineage_changes(self):
        return self._index.lineage_changes(self._db) if self._index is not None else []

    def refresh(self, entries, generation):
        # Read a complete delta before changing references held by the learner.
        from bisect import bisect_left, insort

        changed = CurrentTraining(self._db, self._snapshot, self._epoch, generation, entries, index=self._index)
        removed = {entry for entry in entries if entry in self.examples and entry not in changed.examples}
        added = [entry for entry in changed.entry_ids if entry not in self.examples]
        for entry in entries:
            for structure, row in self.examples.pop(entry, {}).items():
                del self.support[entry, structure], self.origins[entry, structure], self._receipts[entry, id(row)]
            self.training_rows.pop(entry, None)
        self.examples.update(changed.examples)
        self.training_rows.update(changed.training_rows)
        self.support.update(changed.support)
        self.origins.update(changed.origins)
        self._receipts.update(changed._receipts)
        # Most updates only change the supported binding for a known entry.
        # Preserve the sampler's list reference and avoid sorting every entry.
        if len(added) + len(removed) > BLOCK_SIZE:
            self.entry_ids[:] = sorted(self.examples)
        else:
            for entry in removed:
                self.entry_ids.pop(bisect_left(self.entry_ids, entry))
            for entry in added:
                insort(self.entry_ids, entry)
        self.revision = changed.revision or self.revision
        self.generation = generation

    def receipt(self, entry, row):
        return self._receipts[entry, id(row)]

    def sample_batch(self, rng, sizes, version):
        """Publish RNG state only after the entire ordered sample commits."""
        speculative = Random(0)
        speculative.setstate(rng.getstate())
        try:
            ticket, selected = self._index.sample(self._db, speculative, sizes, version)
        except ValueError:
            # The owner rejected the request before committing the sample.
            raise
        except BaseException:
            _native.uncertain_update(self._db)
            raise
        try:
            rng.setstate(speculative.getstate())
            rows = []
            for entry, structure, verdict, origin, rev, prompt, target, weight in selected:
                row = self.examples[entry][structure]
                if (rev != self.revision or self.receipt(entry, row) != verdict
                        or self.origins[entry, structure] != origin
                        or row != (tuple(map(tuple, json.loads(prompt))), tuple(json.loads(target)), weight)):
                    raise ValueError("changed training projection")
                rows.append((entry, row))
            return ticket, rows
        except BaseException:
            _native.uncertain_update(self._db)
            raise

    def sample_examples(self, rng, limit):
        from .compact import publication_transaction

        if not self.entry_ids or not limit:
            return iter(())
        if self._index is not None:
            return iter(self.sample_batch(rng, (limit,), None)[1])
        entries = rng.sample(self.entry_ids, min(limit, len(self.entry_ids)))
        draws = [(entry, rng.choice(self.training_rows[entry])) for entry in entries]
        with publication_transaction(self._db):
            self._db.executemany("""UPDATE learning_use SET sampled=sampled+1,sampled_generation=?
                                    WHERE verdict=?""",
                                 ((self.generation, self.receipt(*draw)) for draw in draws))
            self._db.execute("UPDATE learning_state SET sampled=sampled+?", (len(draws),))
            self._record_entries((self.receipt(*draw) for draw in draws), "sampled", "samples")
        return iter(draws)

    def _record_entries(self, proofs, flag, counter):
        added = self._db.execute(f"""UPDATE learning_entries SET {flag}=1 WHERE {flag}=0 AND entry IN
            (SELECT entry FROM recipient_verdicts WHERE id IN (SELECT value FROM json_each(?)))""",
            (json.dumps(list(proofs)),)).rowcount
        if added:
            self._db.execute(f"UPDATE discovery_totals SET {counter}={counter}+?", (added,))

    def apply(self, sampled, version, optimizer_step):
        """The native permit excludes writes and saves until completion."""
        if self._index is not None:
            if not _native.authorize_update(self._db, sampled, version):
                return False
            try:
                optimizer_step()
                _native.finish_update(self._db, sampled, True)
            except BaseException:
                _native.uncertain_update(self._db)
                raise
            return True

        # Legacy isolated SQLite fixture. Live work always has a native owner.
        from .compact import publication_transaction

        db = self._db
        with publication_transaction(db):
            # Take the write lock before checking epoch or active support.
            step, previous = db.execute(
                "UPDATE learning_state SET step=step RETURNING step,version").fetchone()
            if previous is not None and previous != version:
                raise ValueError("stale optimizer model version")
            current = db.execute("SELECT snapshot,epoch,generation FROM discovery_epoch").fetchone()
            counts = Counter(sampled)
            if (current != (self._snapshot, self._epoch, self.generation)
                    or any(not db.execute("""SELECT 1 FROM current_examples
                        JOIN current_support USING(entry,structure,verdict)
                        JOIN learning_use USING(verdict) WHERE verdict=?""", (v,)).fetchone()
                           for v in counts)):
                return False
            optimizer_step()
            self._record_entries(counts, "used", "uses")
            db.execute("UPDATE learning_state SET step=?,version=?,used=used+?",
                       (step + 1, version + 1, sum(counts.values())))
            db.executemany("""UPDATE learning_use SET used=used+?,applied_generation=?,
                              first_step=CASE WHEN used=0 THEN ? ELSE first_step END,
                              step=?,model_version=? WHERE verdict=?""",
                           ((n, self.generation, step + 1, step + 1, version + 1, v) for v, n in counts.items()))
            return True


def pending_draws(draws, available, due, first, batch_size):
    """Return reconciled FIFO intent and all complete batches for this opportunity."""
    return _native.pending_draws(draws, available, due, first, batch_size)


def step_coverage(db):
    """Rebuild the digest and reconcile usage on the paused writer."""
    verified = _native.check_history(db, None)
    return json.loads(verified)["marker"] if verified is not None else None


def verify_steps(db, record, parent=None):
    """A pre-extension save has aggregate history only, never inferred steps."""
    prior = (parent or {}).get("step_history")
    raw = _native.check_history(db, prior["last"] if prior is not None else None)
    verified = json.loads(raw) if raw is not None else {}
    if (verified.get("marker") != record.get("step_history") or verified.get("parent") != prior
            or "step_history" in record and raw is None):
        raise ValueError("inconsistent learning step history marker")
    summary = record.get("summary", {})
    if raw is not None:
        marker = verified["marker"]
        version = marker["baseline_version"] + marker["last"] - marker["baseline"]
        if summary.get("model_version", version) != version:
            raise ValueError("learning step history differs from model version")
        if parent and not prior:
            previous = parent.get("summary", {})
            if (previous.get("model_version", marker["baseline_version"]) != marker["baseline_version"]
                    or previous.get("verification", {}).get("learning_step", marker["baseline"]) != marker["baseline"]):
                raise ValueError("learning step history differs from aggregate baseline")


def learning_step(db, number):
    """Resolve one ordered batch from a verified work image, or None when unknown."""
    if type(number) is not int or not 1 <= number < 2 ** 63:
        raise ValueError("invalid step number")
    raw = _native.learning_step(db, number)
    return json.loads(raw) if raw is not None else None


def learning_summary(db):
    """One aggregate per supporting verdict, including its last successful use."""
    from .attribution import recipient_route

    step, version = db.execute("SELECT step,version FROM learning_state").fetchone()
    records, offered, sampled, used = {}, set(), set(), set()
    for row in db.execute("""SELECT v.entry,p.data,json_extract(v.result,'$.weight'),u.*
            FROM learning_use u JOIN recipient_verdicts v ON v.id=u.verdict
            JOIN fitted_proposals p ON p.id=v.proposal ORDER BY v.entry,v.id"""):
        entry, proposal, weight, verdict, first, draws, last_draw, count, applied, last, model, *start = row
        p = json.loads(proposal)
        records[verdict] = dict(entry=entry, weight=weight, source=p["origin"]["operation"],
                                route=recipient_route(p, entry), offered_generation=first,
                                sampled=draws, sampled_generation=last_draw, used=count,
                                applied_generation=applied, step=last, model_version=model,
                                first_step=start[0] if start else None)
        offered.add(entry)
        if draws:
            sampled.add(entry)
        if count:
            used.add(entry)
    return dict(step=step, model_version=version, by_verdict=records,
                offered=sorted(offered), sampled=sorted(sampled), used=sorted(used))


def offer_usage(db, window):
    """Join a measured interval to its sealed verdicts once, after capture.

    Offer generations and optimizer steps advance independently. Both
    intervals exclude the opening boundary and include the closing one.
    A later draw, withdrawal or exit update cannot move a first use.
    """
    start, end = window["generations"]
    before, after = window["gauges"]["learning_step"]
    snapshot, epoch, generation, step = db.execute(
        "SELECT snapshot,epoch,generation,step FROM discovery_epoch CROSS JOIN learning_state").fetchone()
    if ((snapshot, epoch) != (window["snapshot"], window["epoch"])
            or not 0 <= start <= end <= generation or not 0 <= before <= after <= step):
        raise ValueError("incompatible learning observation")
    first, recent, alternatives, applied = db.execute("""
        WITH evidence AS (
            SELECT offered_generation > :start AND offered_generation <= :end AS fresh,
                   first_step > :before AND first_step <= :after AS consumed,
                   EXISTS (SELECT 1 FROM membership_events m
                           WHERE m.verdict=u.verdict AND m.kind='alternative') AS alternative
            FROM learning_use u
            WHERE (offered_generation > :start AND offered_generation <= :end)
               OR (first_step > :before AND first_step <= :after))
        SELECT count(*) FILTER (WHERE consumed), count(*) FILTER (WHERE consumed AND fresh),
               count(*) FILTER (WHERE fresh AND alternative),
               count(*) FILTER (WHERE consumed AND fresh AND alternative) FROM evidence""",
        dict(start=start, end=end, before=before, after=after)).fetchone()
    return dict(offers_first_used=first, new_offers_used=recent,
                new_alternatives_offered=alternatives, new_alternatives_used=applied)
