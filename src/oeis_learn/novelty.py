"""Track repeat opportunities without changing ordinary independent draws."""

import heapq
import json
import random
from uuid import uuid4
from collections import Counter
from hashlib import blake2b, sha256

from . import _native
from .tested import encode

POLICY_VERSION = "random-novelty/v3"
SIZE_BUDGET = {"min": 4, "max": 128, "exponential_mean": 16}
MAX_REDRAWS = 3
MAX_ENTRIES = 8192
MAX_BYTES = 8 << 20


class Novelty:
    def __init__(self, policy, saved=None, *, fingerprint=None):
        if policy not in ("observe", "redraw"):
            raise ValueError("unknown random proposal policy")
        self.policy = policy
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
        self.saved_template_count = saved.get("template_count")
        if saved.get("policy") == policy and saved.get("version") == POLICY_VERSION:
            for key in saved.get("history", ()):
                self.remember(key, self.fingerprint(key))

    def attach(self, archive):
        self.archive = archive
        self.template_count, = archive.db.execute(
            "SELECT count(*) FROM proposal_templates WHERE period=?", (self.period,)).fetchone()
        for digest in self.templates:
            self.record_template(digest)
        self.templates.clear()
        if self.saved_template_count is not None and self.template_count != self.saved_template_count:
            raise ValueError("checkpoint distinct template count differs from its archive")

    def record_template(self, digest):
        if self.archive is None:
            self.templates.add(digest)
            return
        key = self.period, digest
        if self.archive.db.execute(
            "SELECT 1 FROM proposal_templates WHERE period=? AND digest=?", key
        ).fetchone() is None:
            inserted = self.archive.staging.execute(
                "INSERT OR IGNORE INTO templates VALUES(?,?)", key)
            self.template_count += inserted.rowcount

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

    def choose(self, prompt, subset, budget, seed, original, fit_policy=None):
        context = [POLICY_VERSION, self.policy, prompt, subset, budget, fit_policy]
        repeated, canonical = self.observe(context, original)
        selected = original
        if repeated and self.policy == "redraw":
            # The already drawn slot seed supplies a reproducible private stream.
            # Edit, model and future slot RNG consumption is identical in both arms.
            retry_rng = random.Random(f"{POLICY_VERSION}/{seed}")
            for _ in range(MAX_REDRAWS):
                self.counts["redraws"] += 1
                (draw,) = _native.draws([(budget, retry_rng.getrandbits(64))])
                repeat, template = self.observe(context, draw)
                if not repeat:
                    selected, canonical = draw, template
                    self.counts["redraw_selected"] += 1
                    break
            else:
                self.counts["cap_fallbacks"] += 1
        self.record_template(sha256(canonical.encode()).hexdigest())
        return selected

    def snapshot(self):
        return dict(
            policy=self.policy,
            version=POLICY_VERSION,
            counts=dict(self.counts),
            template_period=self.period,
            template_count=self.template_count if self.archive else len(self.templates),
            templates=sorted(self.templates),
            history=[key for _, _, key in self.order],
        )

    def report(self):
        return dict(
            policy=self.policy,
            version=POLICY_VERSION,
            size_budget=SIZE_BUDGET,
            max_redraws=MAX_REDRAWS,
            retained_contexts=len(self.order),
            draws_outside_sample=self.counts["outside_sample"],
            distinct_canonical_submissions=self.template_count if self.archive else len(self.templates),
            **{
                key: self.counts[key]
                for key in ("raw_draws", "exact_repeats", "redraws", "redraw_selected", "cap_fallbacks")
            },
        )
