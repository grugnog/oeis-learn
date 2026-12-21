"""Adapt the optional typed admission to the existing receipt and evidence policy."""

import hashlib
import json
from collections import OrderedDict

from oeis_learn import _native, rewrite
from oeis_learn.tested import encode
from oeis_learn.workers import audit_job as reference
from oeis_learn.workers import finish_audit

from .client import Prepared

_GUEST = _native.guest_bytes()
_GUEST_ID = hashlib.sha256(_GUEST).hexdigest()


class IdentityPool:
    def __init__(self, capacity=256, fingerprint=hash):
        self.capacity = capacity
        self.fingerprint = fingerprint
        self.items = OrderedDict()

    def prepare(self, stage, identity):
        key = encode(["tested/v2", stage, identity])
        signature = (self.fingerprint(key), key)
        entry = self.items.pop(signature, None)
        if entry is None:
            entry = Prepared(stage, key)
        self.items[signature] = entry
        if len(self.items) > self.capacity:
            self.items.popitem(last=False)
        return entry

    def __len__(self):
        return len(self.items)


class _Receipts:
    def __init__(self, reader, job, report, selected, cache, detail):
        self.reader, self.job, self.prompt = reader, job, job["prompt"]
        self.report, self.selected = report, selected
        self.cache, self.detail = cache, detail
        fit = job["fit"]
        self.original = {
            "structure": fit["structure"],
            "assignment": fit["assignment"],
            "executable": job["executable"],
        }

    def prepared(self):
        if self.detail:
            self.detail.finish("prepare")

    def fallback(self):
        return reference(
            self.reader, self.job, self.report, self.selected, self.cache, self.detail
        )

    def comparison(self, metadata, package, changed, pair):
        norm = json.loads(metadata)
        proposed = json.loads(package) if package else self.original["executable"]
        self.candidate = {
            "structure": norm["structure"],
            "assignment": norm["assignment"],
            "executable": proposed,
        }
        self.lineage = {
            k: norm[k]
            for k in ("version", "rules", "trace", "slot_map", "declined")
            if k in norm
        }
        self.lineage.update(
            original=self.original,
            proposed=self.candidate,
            policy=rewrite.COMPARISON_POLICY,
        )
        if self.detail:
            self.detail.finish("simplification")
        verdict, self.comparing, self.source = rewrite.compare_selection(
            self.reader,
            self.prompt["entry"],
            self.prompt["revision"],
            self.original,
            proposed,
            self.lineage,
            _GUEST,
            _GUEST_ID,
            self.selected,
            None,
            self.cache,
            None,
            self.detail,
            evaluate=pair.compare,
        )
        return verdict

    def qualification(self, pair, proposed, verdict):
        self.chosen = self.candidate if proposed else self.original
        self.result = rewrite.qualify_selection(
            self.reader,
            self.prompt,
            self.chosen,
            self.original,
            self.lineage,
            verdict,
            self.comparing,
            self.source,
            _GUEST,
            _GUEST_ID,
            self.selected,
            self.report,
            self.cache,
            self.detail,
            evaluate=lambda: pair.qualify(
                self.reader,
                proposed,
                self.prompt["entry"],
                self.prompt["revision"],
                self.report,
            ),
        )

    def publish(self, tokens, thresholds):
        evidence = rewrite.publish(
            self.reader,
            self.prompt,
            self.chosen,
            self.lineage,
            self.source,
            *self.result,
            json.loads(thresholds),
            tokens,
            _GUEST,
            self.selected,
            self.cache,
        )
        return finish_audit(evidence, self.prompt, self.cache, self.detail)


def audit(
    reader,
    job,
    report=None,
    selected=None,
    cache=None,
    detail=None,
    *,
    use_visible=False,
):
    if job.get("rewrite_fallback") is not None:
        return reference(reader, job, report, selected, cache, detail)
    if reader.revision != job["prompt"]["revision"]:
        raise ValueError("incompatible catalog revision")
    hooks = _Receipts(reader, job, report, selected, cache, detail)
    fit = job["fit"]
    result = _native.admit(
        hooks,
        fit["structure"],
        fit["assignment"],
        json.dumps(job["executable"]),
        job["prompt"]["terms"],
        fit.get("ground"),
        use_visible=use_visible,
    )
    return result if result is not None else (None, {"invalid_source": 1})
