"""Track repeat opportunities without changing ordinary independent draws."""

import heapq
import json
import re
from uuid import uuid4
from collections import Counter
from hashlib import blake2b, sha256

from . import _native
from .tested import encode

POLICY_VERSION = "random-novelty/v3"
ESTIMATOR = "hll-v1"
# Frozen pre-fit normalization for v3 keys. Changes to discovery or its
# revocations must never change how a saved draw is recognized.
LOOP_RULES = ("compact", "commute")
STRAIGHT_LINE_RULES = (*LOOP_RULES, "add-zero")
SIZE_BUDGET = {"min": 4, "max": 128, "exponential_mean": 16}
MAX_ENTRIES = 8192
MAX_BYTES = 8 << 20
TEMPLATE_KEY = re.compile("[0-9a-f]{64}")


def estimate_metadata(period):
    return dict(method=ESTIMATOR, period=period, estimated=True,
                scope="independent pre-fit templates",
                validation="experimental, no per-run error guarantee")


def check_estimate_size(period, blob):
    # Include both metadata copies and reserve the largest possible u128
    # representation for the bounded value. The context sample is unchanged.
    metadata = dict(template_method=ESTIMATOR, template_period=period,
                    variety=estimate_metadata(period), estimated_canonical_submissions=2**128-1)
    if len(blob) + len(encode(metadata)) > 65536:
        raise ValueError("template estimate and metadata exceed 64 KiB")


def install_index(db):
    """Install on an empty migration target. An activation starts a new save number line."""
    if db.execute("SELECT 1 FROM proposal_templates LIMIT 1").fetchone():
        raise ValueError("expected empty template history")
    db.executescript("""
        DROP TABLE proposal_templates;
        CREATE TABLE template_periods(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE) STRICT;
        CREATE TABLE template_keys(
            period INTEGER NOT NULL REFERENCES template_periods,
            key ANY NOT NULL CHECK(typeof(key)='text' OR (typeof(key)='blob' AND length(key)=32)),
            source_generation INTEGER NOT NULL CHECK(source_generation>0),
            generation INTEGER NOT NULL CHECK(generation>0), PRIMARY KEY(period,key)
        ) WITHOUT ROWID, STRICT;
        CREATE VIEW template_history AS
            SELECT p.name AS period, CASE typeof(m.key) WHEN 'blob' THEN lower(hex(m.key)) ELSE m.key END AS digest,
                   m.source_generation,m.generation FROM template_keys m JOIN template_periods p ON p.id=m.period;
        CREATE VIEW proposal_templates AS SELECT period,digest,generation FROM template_history;
        CREATE TRIGGER promote_template INSTEAD OF INSERT ON proposal_templates BEGIN
            INSERT OR IGNORE INTO template_periods(name) VALUES(NEW.period);
            INSERT OR IGNORE INTO template_keys
              SELECT id, CASE WHEN length(CAST(NEW.digest AS BLOB))=64 AND length(NEW.digest)=64
                              AND NEW.digest NOT GLOB '*[^0-9a-f]*'
                              THEN unhex(NEW.digest) ELSE NEW.digest END, NEW.generation, NEW.generation
                FROM template_periods WHERE name=NEW.period;
        END;
    """)


def import_templates(db, rows):
    # Do not use the live trigger. A duplicate in the authenticated input
    # must be rejected even if the two copies name the same generation.
    fields = []
    for period, key, generation in rows:
        if (not isinstance(period, str) or not isinstance(key, str)
                or type(generation) is not int or generation < 1):
            raise ValueError("invalid historical template")
        fields.append((period, bytes.fromhex(key) if TEMPLATE_KEY.fullmatch(key) else key, generation))
    db.executemany("INSERT OR IGNORE INTO template_periods(name) VALUES(?)", [(p,) for p in dict.fromkeys(r[0] for r in fields)])
    db.executemany("""INSERT INTO template_keys
        VALUES((SELECT id FROM template_periods WHERE name=?),?,?,1)""", fields)


def template_term(period, key):
    # The table has unique keys. An order-independent commitment keeps save
    # work proportional to inserts and survives compaction to generation one.
    return int.from_bytes(sha256(encode([period, key])).digest(), "big")


def commitment(period, count, value):
    return sha256(encode([period, count, value % (1 << 256)])).hexdigest()


def reporting_digest(saved):
    """Authenticate observer policy, ordered repeat sample and membership independently."""
    metadata = dict(saved)
    history = metadata.pop("history", ())
    blob = metadata.pop("template_variety", b"")
    digest = sha256(encode(["proposal-reporting/v1", metadata, len(history), sha256(blob).hexdigest()]))
    for key in history:
        digest.update(len(key).to_bytes(8, "big"))
        digest.update(key)
    return digest.hexdigest()


def _legacy_templates(db, period, generation, estimate):
    """The producer's Python SQLite cursor streams its immutable input directly."""
    seed = _native.TemplateVariety(period) if estimate else None
    # Only lowercase hex keys can take this path. Keep the exact JSON bytes
    # through the opening quote and use the ordinary encoder for other keys.
    prefix = sha256(encode([period, ""])[:-2])
    count = total = 0
    for key, in db.execute("SELECT digest FROM proposal_templates WHERE period=? AND generation<=?",
                           (period, generation)):
        if not isinstance(key, str):
            raise ValueError("invalid historical template key")
        count += 1
        if seed is not None:
            seed.observe(key)
        if TEMPLATE_KEY.fullmatch(key):
            term = prefix.copy()
            term.update(key.encode() + b'"]')
            total += int.from_bytes(term.digest(), "big")
        else:
            total += template_term(period, key)
    return count, total, seed.snapshot() if seed is not None else None


def verify_templates(saved, db, generation, *, seed=None):
    return _verify_templates(saved, db, generation, seed, census=False)[0]


def verify_migration_templates(saved, db, generation, *, seed=None):
    """Collect the capacity census on the authenticated source pass."""
    return _verify_templates(saved, db, generation, seed, census=True)


def _exact_period(saved):
    if "template_method" in saved or "template_variety" in saved:
        raise ValueError("estimated template history requires a compatible staged reader")
    period = saved.get("template_period")
    if (not isinstance(period, str) or not period or type(saved.get("template_count")) is not int
            or saved["template_count"] < 0):
        raise ValueError("invalid proposal template commitment")
    return period


def _check_membership(saved, period, count, total):
    if count != saved["template_count"]:
        raise ValueError("checkpoint distinct template count differs from its archive")
    if saved.get("template_digest") != commitment(period, count, total):
        raise ValueError("checkpoint template membership differs from its archive")


def transition_templates(db, saved, generation):
    """Share one immutable compact scan across the transition and learner checks."""
    if (not saved or "template_method" in saved or "template_variety" in saved
            or not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='template_keys'").fetchone()):
        return _native.transition_digest(db), None
    period = _exact_period(saved)
    cut = template_cut(db)
    digest, ((count, encoded, _), coverage) = _native.transition_templates(db, period, generation)
    total = int.from_bytes(encoded, "big")
    _check_membership(saved, period, count, total)
    membership = {k: v for k, v in saved.items() if k.startswith("template_")}
    if cut != template_cut(db):
        raise ValueError("changed template index during verification")
    return digest, (db, generation, cut, membership, count, total, coverage)


def _verify_templates(saved, db, generation, seed, *, census):
    period = _exact_period(saved)
    coverage = None
    if isinstance(db, _native.Store):
        if census:
            (count, encoded, snapshot), coverage = db.template_census(period, generation, seed is not None)
        else:
            count, encoded, snapshot = db.template_commitment(period, generation, seed is not None)
        total = int.from_bytes(encoded, "big")
    else:
        count, total, snapshot = _legacy_templates(db, period, generation, seed is not None)
    _check_membership(saved, period, count, total)
    if seed is not None:
        seed.merge(bytes(snapshot))
    return (count, total), coverage


def template_cut(db):
    return (db.execute("SELECT total_changes()").fetchone()[0],
            db.execute("PRAGMA data_version").fetchone()[0],
            db.execute("PRAGMA schema_version").fetchone()[0])


def verified_membership(proof, db, generation, membership):
    if proof:
        checked, saved_generation, cut, saved, count, total = proof[:6]
        if (checked is db and generation == saved_generation and saved == membership
                and cut == template_cut(db)):
            return count, total


class Novelty:
    def __init__(self, saved=None, *, fingerprint=None):
        if saved and (saved.get("policy") != "observe" or saved.get("version") != POLICY_VERSION):
            raise ValueError("unsupported proposal history policy")
        self.fingerprint = fingerprint or (lambda key: blake2b(key, digest_size=16).digest())
        self.buckets = {}
        self.order = []
        self.bytes = 0
        saved = saved or {}
        counts = saved.get("counts", {})
        if (not isinstance(counts, dict) or any(type(n) is not int or n < 0 for n in counts.values())
                or counts.get("exact_repeats", 0) > counts.get("raw_draws", 0)):
            raise ValueError("invalid proposal counters")
        self.counts = Counter(counts)
        self.period = saved.get("template_period") or uuid4().hex
        self.archive = None
        self.template_count = 0
        self.template_sum = 0
        self.saved_membership = {k: v for k, v in saved.items() if k.startswith("template_")}
        self.variety = None
        if "template_method" in saved or "template_variety" in saved:
            if (saved.get("template_method") != ESTIMATOR
                    or set(self.saved_membership) != {"template_period", "template_method", "template_variety"}
                    or not isinstance(saved["template_variety"], bytes)
                    or not isinstance(saved["template_period"], str) or not saved["template_period"]):
                raise ValueError("unsupported or mixed template reporting method")
            check_estimate_size(self.period, saved["template_variety"])
            self.variety = _native.TemplateVariety(self.period, saved["template_variety"])
        for key in saved.get("history", ()):
            self.remember(key, self.fingerprint(key))

    @classmethod
    def experimental_estimate(cls, period):
        """Fresh disposable comparisons only. No implicit change of an existing period."""
        observer = cls()
        observer.period = period
        observer.variety = _native.TemplateVariety(period)
        check_estimate_size(period, observer.variety.snapshot())
        return observer

    @classmethod
    def restore(cls, saved, report):
        observer = cls(saved)
        expected = observer.report()
        if observer.variety is not None:
            if encode(expected) != encode(report):
                raise ValueError("estimated proposal summary differs from its checkpoint")
        elif report is not None:
            # The producer may omit reporting entirely. A versioned v3
            # summary commits every field. Check archived totals before
            # independently authenticating their exact keys on attachment.
            expected["distinct_canonical_submissions"] = observer.saved_membership.get("template_count")
            if not isinstance(report, dict) or not report:
                raise ValueError("invalid proposal summary")
            if "version" not in report:
                expected = {k: v for k, v in expected.items() if k in report}
            if encode(expected) != encode(report):
                raise ValueError("exact proposal summary differs from its checkpoint")
        return observer

    def attach(self, archive, *, proof=None):
        self.archive = archive
        # Future and incomplete generations are still on disk during validation.
        if archive.generation and self.variety is None:
            if not {"template_count", "template_digest", "template_period"} <= self.saved_membership.keys():
                raise ValueError("missing proposal template commitment")
            points = getattr(archive, "points", None)
            if proof is None and points is not None:
                proof, points._template_proof = getattr(points, "_template_proof", None), None
            if proof:
                fresh = verified_membership(proof, archive.db, archive.generation, self.saved_membership)
                if fresh is not None:
                    self.template_count, self.template_sum = fresh
                    return
            self.template_count, self.template_sum = verify_templates(
                self.saved_membership, archive.db, archive.generation)

    def record_template(self, digest):
        if self.variety is not None:
            self.variety.observe(digest)
            return
        if _native.record_template(self.archive.db, self.period, digest, self.archive.generation):
            self.template_count += 1
            self.template_sum += template_term(self.period, digest)

    def remember(self, key, fingerprint):
        if len(key) > MAX_BYTES:
            self.counts["outside_sample"] += 1
            return
        priority = -int.from_bytes(blake2b(key, digest_size=16).digest(), "big")
        while len(self.order) >= MAX_ENTRIES or self.bytes + len(key) > MAX_BYTES:
            if priority <= self.order[0][0]:
                self.counts["outside_sample"] += 1
                return
            _, old_fp, old = heapq.heappop(self.order)
            bucket = self.buckets[old_fp]
            bucket.remove(old)
            if not bucket:
                del self.buckets[old_fp]
            self.bytes -= len(old)
        heapq.heappush(self.order, (priority, fingerprint, key))
        self.buckets.setdefault(fingerprint, set()).add(key)
        self.bytes += len(key)

    def observe(self, context, raw):
        self.counts["raw_draws"] += 1
        # No fitted values enter the typed normalizer. Its result is used only
        # as a collision-checked key, while fitting receives the original tree.
        try:
            rules = LOOP_RULES if "(loop " in raw else STRAIGHT_LINE_RULES
            result = json.loads(_native.normalize(raw, rules))
            canonical = result["structure"]
        except ValueError:
            # Let the normal proposal path diagnose an invalid draw.
            return False, raw
        key = encode([context, canonical, result["raw_fast_path"]])
        fp = self.fingerprint(key)
        repeated = key in self.buckets.get(fp, ())
        if repeated:
            self.counts["exact_repeats"] += 1
        else:
            self.remember(key, fp)
        return repeated, canonical

    def record(self, prompt, budget, original, fit_policy, *, allocation):
        subset = list(range(len(prompt["terms"])))
        # v3 includes a frozen context tag. Keep its bytes so a resumed
        # checkpoint still recognizes a draw made before policy selection.
        context = [POLICY_VERSION, "observe", prompt, subset, budget, ("trial", *fit_policy), allocation.identity]
        _, canonical = self.observe(context, original)
        self.record_template(sha256(canonical.encode()).hexdigest())

    def snapshot(self):
        saved = dict(
            policy="observe",
            version=POLICY_VERSION,
            counts=dict(self.counts),
            template_period=self.period,
        )
        if self.variety is None:
            saved.update(template_count=self.template_count,
                         template_digest=commitment(self.period, self.template_count, self.template_sum))
        else:
            saved.update(template_method=ESTIMATOR, template_variety=self.variety.snapshot())
        saved["history"] = [key for _, _, key in self.order]
        return saved

    def report(self):
        report = dict(
            policy="observe",
            version=POLICY_VERSION,
            size_budget=SIZE_BUDGET,
            retained_contexts=len(self.order),
            draws_outside_sample=self.counts["outside_sample"],
            **{
                key: self.counts[key]
                for key in ("raw_draws", "exact_repeats")
            },
        )
        if self.variety is None:
            report["distinct_canonical_submissions"] = self.template_count
        else:
            report.update(estimated_canonical_submissions=self.variety.estimate(),
                          variety=estimate_metadata(self.period))
        return report
