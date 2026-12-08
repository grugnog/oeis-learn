"""Track repeat opportunities without changing ordinary independent draws."""

import json
import random
from collections import Counter, deque
from hashlib import blake2b, sha256

from . import _native
from .tested import encode

POLICY_VERSION = "random-novelty/v1"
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
        self.order = deque()
        self.bytes = 0
        saved = saved or {}
        self.counts = Counter(saved.get("counts", {}))
        self.templates = set(saved.get("templates", ()))
        if saved.get("policy") == policy and saved.get("version") == POLICY_VERSION:
            for key in saved.get("history", ()):
                self.remember(key, self.fingerprint(key))

    def remember(self, key, fingerprint):
        if len(key) > MAX_BYTES:
            return
        while len(self.order) >= MAX_ENTRIES or self.bytes + len(key) > MAX_BYTES:
            old_fp, old = self.order.popleft()
            bucket = self.buckets[old_fp]
            bucket.remove(old)
            if not bucket:
                del self.buckets[old_fp]
            self.bytes -= len(old)
        self.order.append((fingerprint, key))
        self.buckets.setdefault(fingerprint, set()).add(key)
        self.bytes += len(key)

    def observe(self, context, raw):
        self.counts["raw_draws"] += 1
        # No fitted values enter the typed normalizer. Its result is used only
        # as a collision-checked key, while fitting receives the original tree.
        try:
            canonical = json.loads(_native.normalize(raw))["structure"]
        except ValueError:
            # Let the normal proposal path diagnose an invalid draw.
            return False, raw
        key = encode([context, canonical])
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
        self.templates.add(sha256(canonical.encode()).hexdigest())
        return selected

    def snapshot(self):
        return dict(
            policy=self.policy,
            version=POLICY_VERSION,
            counts=dict(self.counts),
            templates=sorted(self.templates),
            history=[key for _, key in self.order],
        )

    def report(self):
        return dict(
            policy=self.policy,
            version=POLICY_VERSION,
            size_budget=SIZE_BUDGET,
            max_redraws=MAX_REDRAWS,
            distinct_canonical_submissions=len(self.templates),
            **{
                key: self.counts[key]
                for key in ("raw_draws", "exact_repeats", "redraws", "redraw_selected", "cap_fallbacks")
            },
        )
