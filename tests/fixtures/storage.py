"""Logical inputs. Sizes and counts are independent of any archive codec."""

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Occurrence:
    cursor: int
    entry: int
    binding: int | None
    length: int
    outcome: str
    start: int | None = None

    @property
    def name(self):
        return f"A{self.entry+1:06d}"

    def pairs(self):
        """Immutable target, even for a failed fit. Each entry has its own signed domain."""
        start = -self.length // 2 - self.entry if self.start is None else self.start
        for index in range(start, start + self.length):
            yield index, index

    def offered(self):
        from fixtures.admission import proposal
        from fixtures.publication import BRANCH
        if self.binding is None:
            return None
        # Distinct bindings implement identity over every positive fixture.
        # Misses take the other branch even at the first visible position.
        cutoff = -(1 << 20) if self.outcome == "miss" else 1 << 20
        return proposal(self.cursor, BRANCH, [str(cutoff), str(self.binding)], self.name)


def expected(case, count=None):
    """Closed forms for complete blocks. Pending imports are still occurrences."""
    if case not in {"legacy", "mixed", "unique", "repeat", "skewed"}:
        raise ValueError(case)
    block = {"legacy": 40100, "mixed": 16}.get(case, 1)
    if count is None:
        count = 40100 if case == "legacy" else 65536
    if count <= 0 or count % block:
        raise ValueError(f"need whole blocks of {block}")
    pending = count // block * 482 if case == "legacy" else 0
    failed = count // 8 if case == "mixed" else 0
    return dict(attempts=count, fitted=count - failed, failed=failed, pending=pending,
                miss=failed, eligible=count - 2 * failed - pending)


def occurrences(case, count=None, *, length=40, seed=10):
    total = expected(case, count)["attempts"]
    if case == "mixed":
        rng = random.Random(seed)
        for start in range(0, total, 16):
            block = [("eligible", n) for n in range(8)]
            block += [("eligible", start + n) for n in range(8, 12)]
            block += [("miss", start + 12), ("miss", start + 13), ("failed", None), ("failed", None)]
            rng.shuffle(block)
            for i, (outcome, binding) in enumerate(block):
                yield Occurrence(start + i + 1, start // 16 % 64, binding, length, outcome)
        return
    for i in range(total):
        binding = i if case == "unique" else 0
        outcome = "eligible"
        n = length
        if case == "legacy":
            binding, n = i % 64, 5000
            if i % 40100 >= 39618:
                outcome = "pending"
        if case == "skewed" and (i % 257 == 0 or i >= total * 99 // 100):
            binding, n = i, 10001
        entry = i % 64 + (64 if case == "skewed" and n != length else 0)
        yield Occurrence(i + 1, entry, binding, n, outcome)


def sample_seeds(*, skew=False):
    """One consistent signed catalog per case. Only marginal counts and byte totals were observed."""
    # Three short runs per long one. The skewed cut has disjoint starts,
    # bindings and a popular short run. Both keep all 177 distinct layouts.
    short, long = (230, 491) if skew else (275, 545)
    for entry in range(1069):
        block, within = divmod(entry, 4)
        if within == 3:
            group = 88 + block % 89
        elif skew and entry >= 118 and within < 2:
            group = 0
        else:
            group = (entry-block) % 88
        # 596 programs for 1,069 results approximates the archive-wide ratio.
        binding = (10000 if skew else 0) + entry % 596
        yield Occurrence(entry+1, entry, binding, short if group < 88 else long,
                         "eligible", -1-group-(256 if skew else 0))


def layout_sample(*, skew=False):
    seeds = list(sample_seeds(skew=skew))
    for i in range(2048):
        item = seeds[i % len(seeds)]
        yield 1+i*45//2048, item.name, tuple(str(index) for index, _ in item.pairs())
