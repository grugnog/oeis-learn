"""Ordered learning projections and compressed visible-parent checkpoints."""

import base64
from dataclasses import dataclass
import math
import json
import zlib
from random import Random

from . import _native

PARENT_FORMAT = "visible-parents/v1"
BLOCK_SIZE = 512
# A producer block can legitimately contain hundreds of parents. Bound
# the inflated bytes independently of row count and compressed length.
BLOCK_BYTES = 8 * _native.EVIDENCE_BYTES


def compress(data):
    return base64.b64encode(zlib.compress(data, 1)).decode("ascii")


def unpack(blocks):
    # zlib compressBound plus base64 framing, before either decoder allocates.
    bound = BLOCK_BYTES + (BLOCK_BYTES >> 12) + (BLOCK_BYTES >> 14) + (BLOCK_BYTES >> 25) + 13
    for number, block in enumerate(blocks, 1):
        if not isinstance(block, (str, bytes)) or len(block) > 4*((bound+2)//3):
            raise ValueError(f"checkpoint block {number} exceeds encoded budget")
        try:
            raw = _native.expand_reply(base64.b64decode(block, validate=True), BLOCK_BYTES)
            rows = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"invalid checkpoint block {number} or decode budget exceeded") from exc
        if not isinstance(rows, list) or len(rows) > BLOCK_SIZE:
            raise ValueError(f"invalid checkpoint block {number} row count")
        del raw
        yield from rows
        del rows


class CurrentTraining:
    """Stable entry and structure order for a current membership generation."""

    def __init__(self, db, snapshot, epoch, generation, keys=None, *, index=None, prior=None):
        self._db, self._snapshot, self._epoch = db, snapshot, epoch
        self.exposure = None
        self.generation = generation
        self.revision = None
        self.examples = {}
        self.support, self.origins = {}, {}
        self._index = _native.TrainingIndex(db, snapshot, epoch, generation) if index is None else index
        rows = self._index.refresh(db, generation, keys)
        previous = terms = None
        for entry, structure, verdict, origin, revision, prompt, target, weight in rows:
            if self.revision is not None and self.revision != revision:
                raise ValueError("mixed revisions in current training generation")
            self.revision = revision
            # Rows are entry-ordered. The native projection emits the
            # shared recipient prompt once per changed entry.
            if previous != entry:
                terms = tuple(map(tuple, json.loads(prompt)))
                if prior is not None and entry in prior:
                    old = next(iter(prior[entry].values()))[0]
                    if old == terms:
                        terms = old
                previous = entry
            row = terms, tuple(json.loads(target)), weight
            self.examples.setdefault(entry, {})[structure] = row
            self.support[entry, structure] = verdict
            self.origins[entry, structure] = origin
        self.entry_ids = list(self.examples)

    def refresh_donors(self, donors, entries=None):
        self._index.refresh_donors(donors, entries)

    def donor(self, entry, structure):
        binding, proposal = self._index.donor(self._db, entry, structure)
        return json.loads(binding), json.loads(proposal)

    def lineage_changes(self):
        return self._index.lineage_changes(self._db)

    def refresh(self, keys, generation):
        # Read a complete delta before changing references held by the learner.
        from bisect import bisect_left, insort

        changed = CurrentTraining(self._db, self._snapshot, self._epoch, generation, keys,
                                  index=self._index, prior=self.examples)
        added, removed = [], []
        for key in keys:
            if key in changed.support or key not in self.support:
                continue
            entry, structure = key
            del self.support[key], self.origins[key], self.examples[entry][structure]
            if not self.examples[entry] and entry not in changed.examples:
                del self.examples[entry]
                removed.append(entry)
        for entry, rows in changed.examples.items():
            choices = self.examples.get(entry)
            if choices is None:
                added.append(entry)
                self.examples[entry] = rows
            else:
                # A replacement keeps its position. Only a new structure
                # inserted before the tail can disturb iteration order.
                tail = next(reversed(choices), None)
                reorder = tail is not None and any(k < tail and k not in choices for k in rows)
                choices.update(rows)
                if reorder:
                    self.examples[entry] = dict(sorted(choices.items()))
        self.support.update(changed.support)
        self.origins.update(changed.origins)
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
            # Prompt and target are immutable tuples from the verified projection.
            # Reuse those objects after the owner rechecks the complete support.
            for entry, structure, verdict, origin, revision, weight in selected:
                row = self.examples[entry][structure]
                if (revision != self.revision or self.support[entry, structure] != verdict
                        or self.origins[entry, structure] != origin or row[2] != weight):
                    raise ValueError("changed training projection")
                rows.append((entry, row))
            if self.exposure is not None:
                self._sampled = [entry for entry, _ in rows]
                self.exposure.sample(self._sampled, self.active_time())
            return ticket, rows
        except BaseException:
            _native.uncertain_update(self._db)
            raise

    def apply(self, sampled, version, optimizer_step):
        """The native permit excludes writes and saves until completion."""
        if not _native.authorize_update(self._db, sampled, version):
            return False
        try:
            optimizer_step()
            _native.finish_update(self._db, sampled, True)
            if self.exposure is not None:
                self.exposure.applied(self._sampled, self.active_time())
        except BaseException:
            _native.uncertain_update(self._db)
            raise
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


class LearningRotation:
    """One productive rotation under admission pressure can incur one draw."""

    def __init__(self, due=None, progress=None):
        if (due is None) != (progress is None) or due is not None and any(
                type(value) is not int or value < 0 for value in (due, progress)):
            raise ValueError("invalid learning rotation")
        self.due, self.progress = due, progress

    def observe(self, turn, owners, progress, *, blocked=True):
        if not blocked or not owners:
            self.due = self.progress = None
            return False
        issue = self.due is not None and turn >= self.due and progress > self.progress
        if self.due is None or issue:
            self.due, self.progress = turn + owners, progress
        return issue

    def snapshot(self):
        return [self.due, self.progress]


@dataclass(slots=True)
class _Use:
    opened: float | None
    step: int
    active: float | None
    seconds: float = 0
    first_sample: float | None = None
    first_use: float | None = None
    first_step: int | None = None
    last: float | None = None
    updates: int = 0
    replaced: bool = False
    interrupted: bool = False
    restored: bool = False


def _percentiles(values):
    if values:
        values.sort()
        return {f"p{q}": values[math.ceil(q * len(values) / 100) - 1] for q in (50, 95, 99, 100)}


class Exposure:
    """Detailed profile only. Unknown opening offer dates stay unknown."""

    def __init__(self, opening, now=0.):
        self.rows = {e: _Use(None, 0, now) for e in opening}
        self.steps = 0

    def offer(self, entries, now, *, withdrawn=()):
        for entry in withdrawn:
            row = self.rows.get(entry)
            if row is not None and row.active is not None:
                row.seconds += now - row.active
                row.active = None
                row.interrupted = True
        for entry in entries:
            row = self.rows.get(entry)
            if row is None:
                self.rows[entry] = _Use(now, self.steps, now)
            elif row.active is None:
                row.active = now
                row.restored = True
            else:
                row.replaced = True

    def sample(self, entries, now):
        for entry in set(entries):
            row = self.rows[entry]
            if row.first_sample is None:
                row.first_sample = now

    def applied(self, entries, now):
        self.steps += 1
        for entry in set(entries):
            row = self.rows[entry]
            if row.first_use is None:
                row.first_use = now
                row.first_step = self.steps
            row.last = now
            row.updates += 1

    def report(self, now):
        result = {}
        for name in ("opening", "new"):
            rows = [r for r in self.rows.values() if (r.opened is None) == (name == "opening")]
            timed = [r for r in rows if r.opened is not None and r.first_use is not None]
            result[name] = dict(
                offered=len(rows), sampled=sum(r.first_sample is not None for r in rows),
                used=sum(r.updates > 0 for r in rows), recurrent=sum(r.updates > 1 for r in rows),
                unknown=sum(r.last is None for r in rows), continuous=sum(not r.interrupted for r in rows),
                replaced=sum(r.replaced for r in rows), withdrawn=sum(r.active is None for r in rows),
                restored=sum(r.restored for r in rows),
                eligible_seconds=sum(r.seconds + (now-r.active if r.active is not None else 0) for r in rows),
                first_use_s=_percentiles([r.first_use - r.opened for r in timed]),
                first_use_steps=_percentiles([r.first_step - r.step for r in timed]),
                oldest_use_s=max((now-r.last for r in rows if r.last is not None), default=None))
        return result
