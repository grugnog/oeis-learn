"""Trial backing for live visible parents, using the existing v1 checkpoint rows."""

import json
from itertools import batched

from . import _native, training_snapshot
from .run import Parents

_encode = json.JSONEncoder(separators=(",", ":"), allow_nan=False).encode


def perfect_encoder():
    """One probe fixes structure, binding and origin. Only the visible length
    can differ across its perfect scores. Even a reserved recipient that was
    split out for scheduling can share this encoding. Never retain it across
    probes or place it in a worker message or checkpoint.
    """
    records = {}

    def encode(p):
        length = p["score"]["exact"]
        if length not in records:
            records[length] = _encode(p)
        return records[length]

    return encode


class NativeParents(_native.ParentPool):
    """Rust owns the graph. Python only materializes a requested entry."""

    __slots__ = ("_view",)

    @classmethod
    def from_pool(cls, pool):
        # Checkpoint validation ran on the original values and alias graph.
        _, candidates, positions, ties = training_snapshot.parent_row(
            "", pool.winner, pool.by_position, pool.tied
        )
        native = cls()
        native.restore(candidates, positions, ties, pool.perfect, _encode)
        return native

    def add(self, candidate, previous_best=0, encoder=None):
        self._view = None
        return self.update(candidate, previous_best, encoder or _encode)

    def snapshot(self):
        p = Parents()
        if self.visible:
            _, p.winner, p.by_position, ties = training_snapshot.decode_parent(json.loads(self.row("")))
            p.tied.extend(ties)
            p.perfect = self.perfect
        return p

    def choose(self, rng):
        # Consume the same draw on the same ordered candidates, decoding
        # only the selected record. Avoid retaining a Python edit graph.
        return json.loads(rng.choice(self.choice_records()))

    def choices(self):
        return self.snapshot().choices()

    def __getattr__(self, name):
        if name not in ("winner", "by_position", "tied"):
            raise AttributeError(name)
        if getattr(self, "_view", None) is None:
            self._view = self.snapshot()
        return getattr(self._view, name)


def capture(pools, timing):
    if len(pools) < training_snapshot.BLOCK_SIZE:
        return training_snapshot.capture_parents({k: p.snapshot() for k, p in pools.items()})
    with timing.span("pack_parents"):
        rows = (p.row(entry) for entry, p in pools.items())
        blocks = [training_snapshot.compress(("[" + ",".join(batch) + "]").encode())
                  for batch in batched(rows, training_snapshot.BLOCK_SIZE)]
    return {"parent_format": training_snapshot.PARENT_FORMAT, "parent_blocks": blocks}


def batches(search, timing):
    if "parent_format" not in search:
        yield search
        return
    blocks = training_snapshot.parent_blocks(search)
    for block in blocks:
        with timing.span("unpack_parents"):
            batch = training_snapshot.decode_parents([block])
        yield batch
