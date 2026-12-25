"""Saved visible-only proposal choices, independent of learner sampling."""

import hashlib
import random
from collections import Counter
from dataclasses import asdict, dataclass

from . import ALLOCATION_VERSION, DISCOVERY_ALLOCATIONS
from .tested import encode


class PolicyChange(ValueError):
    """A requested policy change cannot be repaired by loading an older save."""


@dataclass(frozen=True)
class Policy:
    """The shipping control preserves the cold and mature independent rate."""

    bootstrap: int = 512
    independent_floor: float = 1.0
    adaptive: bool = False
    smoothing: float = 1 / 512
    stateful_share: float = DISCOVERY_ALLOCATIONS["stateful_edit_share"]
    transfer_share: float = 0.125
    coordinated_share: float = 0.0
    depth: int = 2
    chain_kind: str = "mixed"
    release_to: str = "unused"

    def __post_init__(self):
        for name in ("independent_floor", "smoothing", "stateful_share", "transfer_share", "coordinated_share"):
            value = getattr(self, name)
            if type(value) not in (float, int) or not 0 <= value <= 1:
                raise ValueError(f"invalid probability for {name}")
        if (not self.independent_floor or not self.smoothing or type(self.adaptive) is not bool
                or type(self.bootstrap) is not int or self.bootstrap < 0
                or type(self.depth) is not int or self.depth not in (2, 3)
                or self.chain_kind not in ("insert", "refine", "mixed")
                or self.release_to not in ("stateful", "related", "both", "unused")):
            raise ValueError("invalid proposal allocation policy")

    @property
    def identity(self):
        return ALLOCATION_VERSION + "/" + hashlib.sha256(encode(asdict(self))).hexdigest()


class Allocation:
    """One stream per decision keeps unaltered factors paired in controlled trials."""

    def __init__(self, seed, policy=None):
        self.policy = policy or Policy()
        self.identity = self.policy.identity
        self.streams = {k: random.Random(f"{ALLOCATION_VERSION}/{seed}/{k}")
                        for k in ("independent", "transfer", "stateful", "chain", "seeds", "release")}
        self.counts = Counter()
        self.availability = 0.0

    @property
    def rate(self):
        if self.counts["model_opportunities"] < self.policy.bootstrap:
            return 1.0
        maturity = self.availability if self.policy.adaptive else 1.0
        floor = self.policy.independent_floor
        return floor + (1 - floor) * (1 - maturity)

    def model(self, has_parent, *, related=False):
        """Observe one model row. No verdict or hidden measurement is an input."""
        prior, rate = self.counts["model_opportunities"], self.rate
        self.counts["model_opportunities"] += 1
        self.counts["visible_parents"] += int(bool(has_parent))
        alpha = self.policy.smoothing if prior else 1.0
        self.availability += alpha * (int(bool(has_parent)) - self.availability)
        if self.streams["independent"].random() < rate:
            self.counts["independent"] += 1
            return "independent"
        self.counts["released"] += 1
        selected = self.policy.release_to
        if selected == "both":
            selected = self.streams["release"].choice(("stateful", "related"))
        if (selected == "stateful" and has_parent) or (selected == "related" and related):
            self.counts["released_" + selected] += 1
            return selected
        self.counts["unused"] += 1
        return "unused"

    def transfer(self, *, enabled, available):
        if not enabled or not available:
            self.counts["donor_unavailable" if enabled else "transfer_disabled"] += 1
            return False
        self.counts["transfer_opportunities"] += 1
        selected = self.streams["transfer"].random() < self.policy.transfer_share
        self.counts["transfer_selected"] += int(selected)
        return selected

    def stateful(self):
        self.counts["edit_opportunities"] += 1
        selected = self.streams["stateful"].random() < self.policy.stateful_share
        self.counts["stateful_selected"] += int(selected)
        return selected

    def chain(self, operation):
        """The denominator excludes constant refits and donor lookups."""
        self.counts["coordinated_opportunities"] += 1
        if self.streams["chain"].random() >= self.policy.coordinated_share:
            return None
        self.counts["coordinated"] += 1
        kind, depth = self.policy.chain_kind, self.policy.depth
        ops = [kind] * depth
        if kind == "mixed":
            ops = [operation, "expression" if operation != "expression" else "insert", "refine"][:depth]
        return [(k, self.streams["seeds"].getrandbits(64)) for k in ops]

    def report(self):
        return dict(identity=self.identity, policy=asdict(self.policy), availability=self.availability,
                    rate=self.rate, counts=dict(self.counts))

    def snapshot(self):
        return dict(self.report(), rng={key: stream.getstate() for key, stream in self.streams.items()})

    @classmethod
    def restore(cls, snapshot, policy=None):
        saved = Policy(**snapshot["policy"])
        if saved.identity != snapshot["identity"]:
            raise ValueError("damaged allocation policy identity")
        if policy is not None and saved != policy:
            raise PolicyChange("allocation policy change requires explicit migration")
        obj = cls(0, saved)
        obj.availability = snapshot["availability"]
        obj.counts.update(snapshot["counts"])
        counts = obj.counts
        if (not 0 <= obj.availability <= 1 or obj.rate != snapshot["rate"]
                or any(type(n) is not int or n < 0 for n in counts.values())
                or counts["model_opportunities"] != counts["independent"] + counts["released"]
                or counts["released"] != counts["released_stateful"] + counts["released_related"] + counts["unused"]
                or obj.streams.keys() != snapshot["rng"].keys()):
            raise ValueError("incompatible proposal allocation checkpoint")
        for name, stream in obj.streams.items():
            stream.setstate(snapshot["rng"][name])
        return obj

    def edit(self, source, steps, tags, length):
        """Prepare just the final child. No prior assignment or proof is inherited."""
        from . import _native

        try:
            path = _native.edit_chain(source, steps)
        except ValueError as exc:
            kind = str(exc).split(" ")[0]
            rejection = kind if kind in ("unchanged", "duplicate") else "invalid"
            self.counts["chain_" + rejection] += 1
            return None
        tags["edits"] = [dict(kind=kind, seed=seed, structure=child)
                         for (kind, seed), child in zip(steps, path, strict=True)]
        self.counts["chain_valid"] += 1
        return path[-1], list(range(length))
