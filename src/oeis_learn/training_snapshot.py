"""Optional ordered training view inside a verified generation checkpoint.

The publication authenticates both the checkpoint and the logical archive rows.
A reader never supplies a prefix to the verifier. Only the locked writer can
extend a prefix that it just verified or sealed itself.
"""

import base64
import hashlib
import json
import zlib
from collections import Counter
from itertools import batched

from . import _native, qualification
from .workers import WITNESS_POLICY

VERSION = "ordered-training/v1"
PARENT_FORMAT = "visible-parents/v1"
BLOCK_SIZE = 512


def policy():
    # Bump VERSION on a change to winner selection, ordering or pool semantics.
    return [VERSION, qualification.POLICY, WITNESS_POLICY, _native.STRUCTURAL_REWRITE_VERSION,
            list(_native.REWRITE_RULES), _native.DEFAULT_FUEL]


def compress(data):
    return base64.b64encode(zlib.compress(data, 1)).decode("ascii")


def pack(rows):
    # Large object graphs are very expensive for the weights-only unpickler.
    # ASCII keeps the existing safe torch envelope, even without NumPy.
    for batch in batched(rows, BLOCK_SIZE):
        data = json.dumps(batch, separators=(",", ":"), allow_nan=False).encode()
        yield compress(data)


def unpack(blocks):
    for block in blocks:
        try:
            yield from json.loads(zlib.decompress(base64.b64decode(block, validate=True)))
        except zlib.error as exc:
            raise ValueError("invalid compressed checkpoint block") from exc


def winners(archive):
    for (entry, structure), rank in archive.representatives.items():
        prompt, target, held = archive.examples[entry][structure]
        first = archive.training_rows[entry][0]
        # Preserve the original slot on a better binding and share equal prompts.
        if archive.examples[entry][structure] is not first and prompt is first[0]:
            prompt = None
        yield (entry, structure, rank, prompt, target, held, archive.initial_bands[entry],
               archive.origin_records[entry, structure])


def capture(archive, generation):
    return dict(policy=policy(), generation=generation, revision=archive.revision,
                rows=list(pack(winners(archive))), bands=dict(archive.bands),
                stops=dict(archive.stop_reasons), matches=sorted(archive.full_matches),
                extensions=sorted(archive.possible_extensions))


def receipt(archive, digest, *, extending=False):
    # The writer lock spans verification, activation, inserts and publication.
    prefix = archive.sealed_prefix if extending else "{}"
    actual = _native.training_seal(archive.db, prefix)
    binding = hashlib.sha256((VERSION + "/" + digest + "/" + actual).encode()).hexdigest()
    return binding, actual


def restore(archive, generation, saved, digest, recovery):
    if (saved["policy"] != policy() or saved["generation"] != generation
            or saved["revision"] != archive.revision):
        raise ValueError("stale training snapshot policy or generation")
    summary = archive.expected_summary
    with archive.timing.span("verify_training_snapshot"):
        binding, prefix = receipt(archive, digest)
        if binding != summary.get("training_seal"):
            raise ValueError("training snapshot and archive seal differ")
    recovery.check_stop()
    with archive.timing.span("decode_training_snapshot"):
        for i, row in enumerate(unpack(saved["rows"])):
            if i % 512 == 0:
                recovery.check_stop()
            entry, structure, rank, prompt, target, held, band, tags = row
            key = entry, structure
            if (key in archive.representatives or len(rank) != 4 or rank[1] != len(target)
                    or band not in qualification.BANDS):
                raise ValueError("inconsistent training winner")
            if prompt is None:
                prompt = archive.training_rows[entry][0][0]
            if qualification.band_for(held + len(prompt)) != band:
                raise ValueError("inconsistent training band")
            archive.add_example(entry, structure, prompt, target, held, band)
            archive.representatives[key] = tuple(rank)
            archive.origin_records[key] = tags
        archive.bands = Counter(saved["bands"])
        archive.stop_reasons = Counter(saved["stops"])
        archive.full_matches = set(saved["matches"])
        archive.possible_extensions = set(saved["extensions"])
        if any(summary.get(k) != v for k, v in archive.stats().items()):
            raise ValueError("inconsistent training snapshot counters")
    archive.sealed_prefix = prefix


def sample_examples(archive, rng, limit):
    """One normal training draw per distinct sampled entry."""
    for entry in rng.sample(archive.entry_ids, min(limit, len(archive.entry_ids))):
        rows = archive.training_rows[entry]
        if len(rows) > 1:
            pool = archive.loop_pools.get(entry)
            if pool is not None:
                waiting = pool.next_probe
                if (waiting is not None and archive.request_stateful is not None
                        and archive.request_stateful(entry, waiting)):
                    pool.consume()
                if pool and rng.getrandbits(2) == 0:
                    yield entry, rows[rng.choice(pool)]
                    continue
        yield entry, rng.choice(rows)


class CurrentTraining:
    """Stable entry and structure order for a current membership generation."""

    request_stateful = None

    def __init__(self, db, snapshot, epoch, generation, entries=None):
        self._db, self._snapshot, self._epoch = db, snapshot, epoch
        self.generation = generation
        self.revision = None
        self.examples, self.training_rows, self.loop_pools = {}, {}, {}
        self.support, self._receipts = {}, {}
        where, args = ("", ()) if entries is None else (
            " WHERE a.entry IN (SELECT value FROM json_each(?))", (json.dumps(entries),))
        for entry, structure, verdict, revision, prompt, target, weight in db.execute("""
                SELECT a.entry,a.structure,a.verdict,e.revision,s.prompt,e.target,json_extract(v.result,'$.weight')
                FROM current_examples a JOIN recipient_verdicts v ON v.id=a.verdict AND v.entry=a.entry
                JOIN fitted_evaluations e ON e.id=v.evaluation AND e.structure=a.structure
                JOIN recipient_sources s ON s.entry=a.entry""" + where + " ORDER BY a.entry,a.structure", args):
            if self.revision is not None and self.revision != revision:
                raise ValueError("mixed revisions in current training generation")
            self.revision = revision
            row = tuple(map(tuple, json.loads(prompt))), tuple(json.loads(target)), weight
            self.examples.setdefault(entry, {})[structure] = row
            self.training_rows.setdefault(entry, []).append(row)
            self.support[entry, structure] = verdict
            self._receipts[entry, id(row)] = verdict
        self.entry_ids = list(self.examples)

    def refresh(self, entries, generation):
        # Read a complete delta before changing references held by the learner.
        from bisect import bisect_left, insort

        changed = CurrentTraining(self._db, self._snapshot, self._epoch, generation, entries)
        removed = {entry for entry in entries if entry in self.examples and entry not in changed.examples}
        added = [entry for entry in changed.entry_ids if entry not in self.examples]
        for entry in entries:
            for structure, row in self.examples.pop(entry, {}).items():
                del self.support[entry, structure], self._receipts[entry, id(row)]
            self.training_rows.pop(entry, None)
            self.loop_pools.pop(entry, None)
        self.examples.update(changed.examples)
        self.training_rows.update(changed.training_rows)
        self.support.update(changed.support)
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

    def sample_examples(self, rng, limit):
        from .compact import publication_transaction

        draws = list(sample_examples(self, rng, limit))
        with publication_transaction(self._db):
            self._db.executemany("""UPDATE learning_use SET sampled=sampled+1,sampled_generation=?
                                    WHERE verdict=?""",
                                 ((self.generation, self.receipt(*draw)) for draw in draws))
            self._db.execute("UPDATE learning_state SET sampled=sampled+?", (len(draws),))
            self._record_entries((self.receipt(*draw) for draw in draws), "sampled", "samples")
        return iter(draws)

    def _record_entries(self, proofs, flag, counter):
        import json

        added = self._db.execute(f"""UPDATE learning_entries SET {flag}=1 WHERE {flag}=0 AND entry IN
            (SELECT entry FROM recipient_verdicts WHERE id IN (SELECT value FROM json_each(?)))""",
            (json.dumps(list(proofs)),)).rowcount
        if added:
            self._db.execute(f"UPDATE discovery_totals SET {counter}={counter}+?", (added,))

    def apply(self, sampled, version, optimizer_step):
        """Serialize the final membership check, optimizer and usage receipt.

        Draws are already counted. A withdrawn batch cannot update weights,
        and a failed optimizer cannot advance the applied-step counters.
        """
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
