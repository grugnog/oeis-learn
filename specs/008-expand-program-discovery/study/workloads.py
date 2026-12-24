"""Frozen arrival slices for replay.run. Use the same state and events for every arm.

A warm arm first primes its own empty cache with the slice outside the measured
interval. No cache or private state is shared across arms. The times below are
offsets from the start of intake. Continue service after the final arrival.
"""
from dataclasses import dataclass
from itertools import pairwise

from panels import SEEDS
from replay import Unit

IDENTITY = "(program (return $index))"
LOOP = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
        "(set $b (add (get $b) (int 1)))) (return (get $b)))")
# Origin miss with later hits, exact repeat, same binding via another origin,
# expensive distant input, sparse source and an easy match.
BINDINGS = (("A000001", IDENTITY), ("A000001", IDENTITY), ("A000004", IDENTITY),
            ("A000002", LOOP), ("A000003", IDENTITY), ("A000001", "(program (return (int 0)))"))


def controls(fanout=1_000):
    """Fixture rows compatible with the signed catalog builder."""
    shared = tuple((i, i) for i in range(24))
    return {
        "A000001": tuple((i, 0 if i == 1 else i) for i in range(24)),
        "A000002": tuple((i, i) for i in range(2_000_000_000, 2_000_000_024)),
        "A000003": tuple((i, i) for i in (*range(-7, 16), 666_262_452_970_848_504)),
        **{f"A{i:06}": shared for i in range(4, 4 + fanout)},
    }


@dataclass(frozen=True)
class Arrival:
    ns: int
    origin: str
    program: str
    assignment: tuple[str, ...] = ()


@dataclass(frozen=True)
class Slice:
    name: str
    cache: str
    source: str
    arrivals: tuple[Arrival, ...]


def slices(observed=None, *, count=591, bindings=BINDINGS):
    """Prefer real offsets. Gen 29 provides only a rate, never an observed trace."""
    if observed is not None:
        events = tuple(observed)
        if any(a.ns < 0 for a in events) or any(a.ns > b.ns for a, b in pairwise(events)):
            raise ValueError("invalid observed arrival order")
        for cache in ("cold", "warm"):
            yield Slice("trace", cache, "observed", events)
        return

    # Keep the event count and order fixed. Lighter/heavier use half/double
    # the rate. Burst releases each group of 32 at the first event's offset.
    for name, scale, batch in (("591/s", 2, 1), ("lighter", 4, 1),
                               ("heavier", 1, 1), ("burst", 2, 32)):
        events = tuple(Arrival(i // batch * batch * scale * 10**9 // (2 * 591),
                               *bindings[i % len(bindings)]) for i in range(count))
        for cache in ("cold", "warm"):
            yield Slice(name, cache, "synthetic, 591 grounded events/s estimate", events)


def paired(names, arms, *, seeds=SEEDS):
    """Alternate arm order within each workload, pinning both arms to one seed."""
    order = tuple(arms)
    for name in names:
        for i, seed in enumerate(seeds):
            yield Unit(name, seed, order[::-1] if i % 2 else order)
