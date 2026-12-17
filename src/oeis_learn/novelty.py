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
SIZE_BUDGET = {"min": 4, "max": 128, "exponential_mean": 16}
MAX_ENTRIES = 8192
MAX_BYTES = 8 << 20
TEMPLATE_KEY = re.compile("[0-9a-f]{64}")


def template_term(period, key):
    # The table has unique keys. An order-independent commitment keeps save
    # work proportional to inserts and survives compaction to generation one.
    return int.from_bytes(sha256(encode([period, key])).digest(), "big")


def commitment(period, count, value):
    return sha256(encode([period, count, value % (1 << 256)])).hexdigest()


def verify_templates(saved, db, generation):
    period = saved["template_period"]
    # Only lowercase hex keys can take this path. Keep the exact JSON bytes
    # through the opening quote and use the ordinary encoder for other keys.
    prefix = sha256(encode([period, ""])[:-2])
    count = total = 0
    for key, in db.execute("SELECT digest FROM proposal_templates WHERE period=? AND generation<=?",
                           (period, generation)):
        count += 1
        if isinstance(key, str) and TEMPLATE_KEY.fullmatch(key):
            term = prefix.copy()
            term.update(key.encode() + b'"]')
            total += int.from_bytes(term.digest(), "big")
        else:
            total += template_term(period, key)
    if count != saved["template_count"]:
        raise ValueError("checkpoint distinct template count differs from its archive")
    if "template_digest" in saved and saved["template_digest"] != commitment(period, count, total):
        raise ValueError("checkpoint template membership differs from its archive")
    return count, total


class Novelty:
    def __init__(self, saved=None, *, fingerprint=None):
        if saved and (saved.get("policy") != "observe" or saved.get("version") != POLICY_VERSION):
            saved = None
        self.fingerprint = fingerprint or (lambda key: blake2b(key, digest_size=16).digest())
        self.buckets = {}
        self.order = []
        self.bytes = 0
        saved = saved or {}
        self.counts = Counter(saved.get("counts", {}))
        self.templates = set(saved.get("templates", ()))
        self.period = saved.get("template_period") or uuid4().hex
        self.archive = None
        self.template_count = 0
        self.template_sum = 0
        self.saved_membership = {k: v for k, v in saved.items() if k.startswith("template_")}
        self.saved_template_count = saved.get("template_count")
        for key in saved.get("history", ()):
            self.remember(key, self.fingerprint(key))

    def attach(self, archive):
        self.archive = archive
        # Future and incomplete generations are still on disk during validation.
        has_table = archive.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='proposal_templates'").fetchone()
        if has_table and self.saved_template_count is not None and not self.templates:
            self.template_count, self.template_sum = verify_templates(
                self.saved_membership, archive.db, archive.generation)
        elif self.saved_membership.get("template_digest") and self.saved_template_count:
            raise ValueError("missing proposal templates")
        for digest in self.templates:
            self.record_template(digest, check_saved=bool(has_table))
        self.templates.clear()
        if self.saved_template_count is not None and self.template_count != self.saved_template_count:
            raise ValueError("checkpoint distinct template count differs from its archive")

    def record_template(self, digest, *, check_saved=True):
        if self.archive is None:
            self.templates.add(digest)
            return
        key = self.period, digest
        if not check_saved or self.archive.db.execute(
            "SELECT 1 FROM proposal_templates WHERE period=? AND digest=? AND generation<=?",
            (*key, self.archive.generation)
        ).fetchone() is None:
            inserted = self.archive.staging.execute(
                "INSERT OR IGNORE INTO templates VALUES(?,?)", key)
            self.template_count += inserted.rowcount
            if inserted.rowcount:
                self.template_sum += template_term(*key)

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
            rules = ["compact", "commute"]
            if "(loop " not in raw:
                rules.append("add-zero")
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

    def record(self, prompt, budget, original, fit_policy):
        subset = list(range(len(prompt["terms"])))
        context = [POLICY_VERSION, "observe", prompt, subset, budget, fit_policy]
        _, canonical = self.observe(context, original)
        self.record_template(sha256(canonical.encode()).hexdigest())

    def snapshot(self):
        return dict(
            policy="observe",
            version=POLICY_VERSION,
            counts=dict(self.counts),
            template_period=self.period,
            template_count=self.template_count if self.archive else len(self.templates),
            **(dict(template_digest=commitment(self.period, self.template_count, self.template_sum))
               if self.archive else {}),
            templates=sorted(self.templates),
            history=[key for _, _, key in self.order],
        )

    def report(self):
        return dict(
            policy="observe",
            version=POLICY_VERSION,
            size_budget=SIZE_BUDGET,
            retained_contexts=len(self.order),
            draws_outside_sample=self.counts["outside_sample"],
            distinct_canonical_submissions=self.template_count if self.archive else len(self.templates),
            **{
                key: self.counts[key]
                for key in ("raw_draws", "exact_repeats")
            },
        )
