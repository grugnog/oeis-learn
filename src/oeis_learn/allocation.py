"""Saved visible-only proposal choices, independent of learner sampling."""

import hashlib
import random
from collections import Counter

from . import ALLOCATION_VERSION
from .tested import encode


class PolicyChange(ValueError):
    """A requested policy change cannot be repaired by loading an older save."""


_STREAMS = ("transfer", "stateful")
_TRANSFER_SHARE = 0.125
_STATEFUL_SHARE = 0.125
_SMOOTHING = 1 / 512

# Even inactive v1 fields contribute to proposal and novelty identities.
_RECEIPT = dict(bootstrap=512, independent_floor=1.0, adaptive=False, smoothing=_SMOOTHING,
                stateful_share=_STATEFUL_SHARE, transfer_share=_TRANSFER_SHARE, coordinated_share=0.0,
                depth=2, chain_kind="mixed", release_to="unused")


def _identity(policy):
    return ALLOCATION_VERSION + "/" + hashlib.sha256(encode(policy)).hexdigest()


def _restore_streams(streams, saved):
    # Earlier v1 checkpoints contained four additional, unused streams.
    active = streams.keys()
    if saved.keys() not in (active, active | {"independent", "chain", "seeds", "release"}):
        raise ValueError("incompatible proposal allocation checkpoint streams")
    for name, stream in streams.items():
        stream.setstate(saved[name])


class Allocation:
    identity = _identity(_RECEIPT)

    def __init__(self, seed):
        self.streams = {k: random.Random(f"{ALLOCATION_VERSION}/{seed}/{k}") for k in _STREAMS}
        self.counts = Counter()
        self.availability = 0.0

    def model(self, has_parent):
        self.counts["model_opportunities"] += 1
        self.counts["independent"] += 1
        self.counts["visible_parents"] += int(has_parent)
        alpha = 1.0 if self.counts["model_opportunities"] == 1 else _SMOOTHING
        self.availability += alpha * (int(has_parent) - self.availability)

    def transfer(self, *, enabled, available):
        if not enabled or not available:
            self.counts["donor_unavailable" if enabled else "transfer_disabled"] += 1
            return False
        self.counts["transfer_opportunities"] += 1
        selected = self.streams["transfer"].random() < _TRANSFER_SHARE
        self.counts["transfer_selected"] += int(selected)
        return selected

    def stateful(self):
        self.counts["edit_opportunities"] += 1
        selected = self.streams["stateful"].random() < _STATEFUL_SHARE
        self.counts["stateful_selected"] += int(selected)
        return selected

    def report(self):
        return dict(identity=self.identity, policy=_RECEIPT.copy(), availability=self.availability,
                    rate=_RECEIPT["independent_floor"], counts=dict(self.counts))

    def snapshot(self):
        return dict(self.report(), rng={key: stream.getstate() for key, stream in self.streams.items()})

    @classmethod
    def restore(cls, snapshot):
        if _identity(snapshot["policy"]) != snapshot["identity"]:
            raise ValueError("damaged allocation policy identity")
        if snapshot["identity"] != cls.identity:
            raise PolicyChange("unsupported allocation policy. Reopen with the producing revision before migration")
        obj = cls(0)
        obj.availability = snapshot["availability"]
        obj.counts.update(snapshot["counts"])
        counts = obj.counts
        if (not 0 <= obj.availability <= 1 or snapshot["rate"] != _RECEIPT["independent_floor"]
                or any(type(n) is not int or n < 0 for n in counts.values())
                or counts["model_opportunities"] != counts["independent"]
                or counts["visible_parents"] > counts["model_opportunities"] or counts["released"]
                or counts["stateful_selected"] > counts["edit_opportunities"]
                or counts["transfer_selected"] > counts["transfer_opportunities"]):
            raise ValueError("incompatible proposal allocation checkpoint")
        _restore_streams(obj.streams, snapshot["rng"])
        return obj
