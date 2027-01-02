"""Ordered evidence v6. The SQL index owns the keys and routing fields.

The block owns unprojected source data, the exact extra envelope and the
selection factors. Object references name immutable bytes. The supplier and
verdict are reconstructed from the checked proposal and evaluation route.
"""
from typing import NamedTuple


DOMAIN = "ordered-evidence/v6"
COLUMNS = ("origin", "selection", "publication", "proposal")
REFS = ("wasm", "guest", "binding", "layout", "qualification", "prompt", "proof")
MAX_ROWS = 1024
MAX_GROUPS = 8


class Occurrence(NamedTuple):
    ordinal: int
    identity: bytes
    generation: int
    entry: str
    representative: int
    status: str
    reason: str
    prefix: int
    matched: int
    block: int
    slot: int
    binding: int
    proof: int
    proposal: bytes | None
    evaluation: bytes | None
    selection: int | None

    @classmethod
    def projected(cls, ordinal, block, slot, fields):
        return cls(ordinal, *fields[:8], block, slot, *fields[8:])

    @property
    def key(self):
        return self.ordinal, self.identity, self.generation, self.entry, self.representative

    @property
    def decision(self):
        return self.status, self.reason, self.prefix, self.matched, self.block, self.slot

    @property
    def references(self):
        return self.binding, self.proof, self.proposal, self.evaluation, self.selection


def verify_grants(result, fuel, mode):
    """Current ranges and any imported staircase use one checked grant schedule."""
    from . import _native
    from .tested import encode

    if not result.get("grants"):
        raise ValueError("missing verification grants")
    try:
        policy = mode or result["grants"][-1]["grants"][-1]["policy"]
    except (TypeError, KeyError, IndexError) as exc:
        raise ValueError("invalid verification grants") from exc
    _native.verify_grants(encode(result).decode(), fuel, policy)
