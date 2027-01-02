"""Saved visible-only proposal choices, independent of learner sampling."""

import hashlib
import json
import random
from collections import Counter

from . import ALLOCATION_VERSION, _native
from .tested import encode


class PolicyChange(ValueError):
    """A requested policy change cannot be repaired by loading an older save."""


_STREAMS = ("transfer", "stateful")
_STUDY_STREAMS = ("independent", "chain", "seeds")
_STUDY_VERSION = "visible-allocation/v2"
_TRANSFER_SHARE = 0.125
_STATEFUL_SHARE = 0.125
_SMOOTHING = 1 / 512

# Even inactive v1 fields contribute to proposal and novelty identities.
_RECEIPT = dict(bootstrap=512, independent_floor=1.0, adaptive=False, smoothing=_SMOOTHING,
                stateful_share=_STATEFUL_SHARE, transfer_share=_TRANSFER_SHARE, coordinated_share=0.0,
                depth=2, chain_kind="mixed", release_to="unused")


def _identity(policy):
    version = _STUDY_VERSION if "study" in policy else ALLOCATION_VERSION
    return version + "/" + hashlib.sha256(encode(policy)).hexdigest()


def _restore_streams(streams, saved):
    # Earlier v1 checkpoints contained four additional, unused streams.
    active = streams.keys()
    legacy = {*_STREAMS, *_STUDY_STREAMS, "release"}
    if saved.keys() != active and not (active == set(_STREAMS) and saved.keys() == legacy):
        raise ValueError("incompatible proposal allocation checkpoint streams")
    for name, stream in streams.items():
        stream.setstate(saved[name])


class Allocation:
    identity = _identity(_RECEIPT)

    def __init__(self, seed, *, study=None):
        if study not in (None, "maturity", "stateful", "double"):
            raise PolicyChange("unsupported allocation study")
        self.study = study
        self.policy = _RECEIPT.copy()
        self.streams = {k: random.Random(f"{ALLOCATION_VERSION}/{seed}/{k}") for k in _STREAMS}
        if study:
            # Separate, opt-in contrasts. Do not reseed incumbent choices.
            self.policy.update(study=study, chain_kind="expression")
            if study == "maturity":
                self.policy.update(adaptive=True, independent_floor=0.25)
            elif study == "stateful":
                self.policy.update(stateful_share=0.25)
            else:
                self.policy.update(coordinated_share=0.05)
            self.identity = _identity(self.policy)
            self.streams.update({k: random.Random(f"{_STUDY_VERSION}/{seed}/{k}") for k in _STUDY_STREAMS})
        self.counts = Counter()
        self.availability = 0.0

    @property
    def rate(self):
        if not self.policy["adaptive"] or self.counts["model_opportunities"] < self.policy["bootstrap"]:
            return 1.0
        return max(self.policy["independent_floor"], 1 - self.availability)

    def model(self, has_parent):
        # Use only the previous visible history for this opportunity.
        rate = self.rate
        draw = rate == 1.0 or self.streams["independent"].random() < rate
        self.counts["model_opportunities"] += 1
        self.counts["independent" if draw else "released"] += 1
        self.counts["visible_parents"] += int(has_parent)
        alpha = 1.0 if self.counts["model_opportunities"] == 1 else _SMOOTHING
        self.availability += alpha * (int(has_parent) - self.availability)
        return draw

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
        selected = self.streams["stateful"].random() < self.policy["stateful_share"]
        self.counts["stateful_selected"] += int(selected)
        return selected

    def second_edit(self, change, tags, length):
        """A failed attempt leaves the first edit and its full fit subset intact."""
        self.counts["chain_eligible"] += 1
        if self.streams["chain"].random() >= self.policy["coordinated_share"]:
            return change
        self.counts["coordinated"] += 1
        first, _ = change
        operator = tags["operator"]
        seed = self.streams["seeds"].getrandbits(64)
        second, = _native.edits([(first, length, seed, False)])
        valid = second is not None and second[1] == list(range(length))
        if valid:
            try:
                tokens = _native.tokens(second[0])
                valid = (len(json.loads(tokens)) <= 128 and tokens != _native.tokens(first)
                         and tokens != _native.tokens(operator["structure"]))
            except ValueError:
                valid = False
        tags["second_attempt"] = dict(seed=seed, fallback=not valid)
        if not valid:
            self.counts["chain_fallback"] += 1
            return change
        self.counts["chain_valid"] += 1
        tags["edits"] = [dict(operator, structure=first),
                         dict(kind="expression", structure=second[0], seed=seed)]
        return second

    def report(self):
        return dict(identity=self.identity, policy=self.policy.copy(), availability=self.availability,
                    rate=self.rate, counts=dict(self.counts))

    def snapshot(self):
        return dict(self.report(), rng={key: stream.getstate() for key, stream in self.streams.items()})

    @classmethod
    def restore(cls, snapshot, *, study=None):
        if _identity(snapshot["policy"]) != snapshot["identity"]:
            raise ValueError("damaged allocation policy identity")
        obj = cls(0, study=snapshot["policy"].get("study"))
        if study is not None and study != obj.study:
            raise PolicyChange("requested allocation study conflicts with saved policy")
        if snapshot["identity"] != obj.identity:
            raise PolicyChange("unsupported allocation policy. Reopen with the producing revision before migration")
        obj.availability = snapshot["availability"]
        obj.counts.update(snapshot["counts"])
        counts = obj.counts
        if (not 0 <= obj.availability <= 1 or snapshot["rate"] != obj.rate
                or any(type(n) is not int or n < 0 for n in counts.values())
                or counts["model_opportunities"] != counts["independent"] + counts["released"]
                or counts["released"] > max(0, counts["model_opportunities"] - obj.policy["bootstrap"])
                or counts["released"] and not obj.policy["adaptive"]
                or counts["visible_parents"] > counts["model_opportunities"]
                or counts["chain_eligible"] and obj.study != "double"
                or counts["chain_valid"] + counts["chain_fallback"] != counts["coordinated"]
                or counts["coordinated"] > counts["chain_eligible"]
                or counts["stateful_selected"] > counts["edit_opportunities"]
                or counts["transfer_selected"] > counts["transfer_opportunities"]):
            raise ValueError("incompatible proposal allocation checkpoint")
        _restore_streams(obj.streams, snapshot["rng"])
        return obj
