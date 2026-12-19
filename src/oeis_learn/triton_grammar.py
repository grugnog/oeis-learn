"""Optional HIP grammar. One mask launch and one transition launch per step."""

from typing import NamedTuple

import torch
import triton
import triton.language as tl
from . import device_grammar as dg

# The kernels index these exact tables and tensor layouts.
STATE_FIELDS = (
    dg.DEPTH,
    dg.MINIMUM,
    dg.REMAINING,
    dg.BIG_LOCALS,
    dg.CONTROL_LOCALS,
    dg.BOOL_LOCALS,
    dg.LOOPS,
    dg.SLOTS,
    dg.ORDINAL,
)
GUARDS = (dg.NEVER, dg.ALWAYS, dg.BIG, dg.CONTROL, dg.BOOL, dg.WRITABLE_CONTROL, dg.SLOT, dg.NEXT)
LAYOUT = (dg.MAX_ROWS, dg.MAX_TOKENS, dg.REPLACEMENTS, len(dg.VOCAB), dg.TOKEN["next"])
if STATE_FIELDS != tuple(range(9)) or GUARDS != tuple(range(8)) or LAYOUT != (64, 128, 4, 37, 25):
    raise ValueError("Triton kernel layout differs from the device grammar")

@triton.jit
def legal_scores(ROWS, STATE, STACK, GUARD, POOL, EXTRA, MASK, SCORES, MASKED):
    # Each program produces the complete 37-entry mask of one active row.
    i = tl.program_id(0)
    t = tl.arange(0, 64)
    r = tl.load(ROWS + i)
    state = STATE + r * 9
    pos = tl.maximum(0, tl.load(state) - 1)
    top = tl.load(STACK + r * 131 + pos)
    minimum = tl.load(state + 1)
    remaining = tl.load(state + 2)
    big = tl.load(state + 3)
    control = tl.load(state + 4)
    boolean = tl.load(state + 5)
    writable = control - tl.load(state + 6)
    slots = tl.load(state + 7)
    ordinal = tl.load(state + 8)
    pool = tl.load(POOL + top)
    count = tl.where(
        pool == 2,
        big,
        tl.where(
            pool == 3,
            control,
            tl.where(pool == 4, boolean, tl.where(pool == 5, writable, tl.where(pool == 6, slots, 0))),
        ),
    )
    at = top * 37 + t
    guard = tl.load(GUARD + at, t < 37, other=0)
    extra = tl.load(EXTRA + at, t < 37, other=0)
    admitted = (
        (guard == 1)
        | ((guard == 2) & (big > 0))
        | ((guard == 3) & (control > 0))
        | ((guard == 4) & (boolean > 0))
        | ((guard == 5) & (writable > 0))
        | ((guard == 6) & (slots > 0))
        | ((guard == 7) & (count > ordinal + 1))
    )
    at = i * 37 + t
    live = t < 37
    allowed = admitted & (minimum + extra <= remaining)
    score = tl.load(SCORES + at, live, other=0.0)
    tl.store(MASK + at, allowed.to(tl.uint8), live)
    tl.store(MASKED + at, tl.where(allowed, score, -float("inf")), live)


@triton.jit(do_not_specialize=["N", "STEP"])
def advance(ROWS, STATE, STACK, TRANSITION, MASK, TOKENS, FAULT, HISTORY, SAFE, PACKET, N, STEP):
    # Unique live rows own disjoint output locations. No atomics, changes to RNG or compaction.
    i = tl.program_id(0) * 32 + tl.arange(0, 32)
    live = i < N
    r = tl.load(ROWS + i, live, other=0)
    state = STATE + r * 9
    pos = tl.maximum(0, tl.load(state, live, other=0) - 1)
    top = tl.load(STACK + r * 131 + pos, live, other=0)
    token = tl.load(TOKENS + i, live, other=0)
    safe = tl.minimum(tl.maximum(token, 0), 36)
    valid = live & (token == safe) & (tl.load(MASK + i * 37 + safe, live, other=0) != 0)
    tr = TRANSITION + (top * 37 + safe) * 13
    # Read the old minimum before committing any change.
    before = tl.load(state + 1, live, other=0)
    after = before + tl.load(tr + 5, valid, other=0)
    for j in tl.static_range(9):
        x = tl.load(state + j, valid, other=0) + tl.load(tr + 4 + j, valid, other=0)
        if j == 8:
            x = tl.where(safe == 25, x, 0)
        tl.store(state + j, x, valid)
    for j in tl.static_range(4):
        tl.store(STACK + r * 131 + pos + j, tl.load(tr + j, valid, other=0), valid)
    tl.store(HISTORY + r * 128 + STEP, safe, valid)
    fault = (tl.load(FAULT + r, live, other=0) != 0) | (~valid)
    tl.store(FAULT + r, fault.to(tl.uint8), live)
    tl.store(SAFE + i, safe, live)
    tl.store(PACKET + i * 2, after, live)
    tl.store(PACKET + i * 2 + 1, fault.to(tl.int64), live)


class KernelOptions(NamedTuple):
    rows: torch.Tensor
    mask: torch.Tensor


class FusedTritonGrammar(dg.GrammarState):
    """Batch-local scratch. Consume each result before the next draw."""

    def __init__(self, budgets, device):
        super().__init__(budgets, device)
        self.packet = torch.empty((len(budgets), 2), device=device, dtype=torch.long)
        self.masks = torch.empty((len(budgets), 37), dtype=torch.uint8, device=device)
        self.masked = torch.empty((len(budgets), 37), dtype=torch.float32, device=device)
        self.safe_buffer = torch.empty(len(budgets), dtype=torch.long, device=device)

    def _width(self, rows):
        n = rows.numel()
        if not (
            rows.is_contiguous()
            and rows.dtype == torch.long
            and rows.device == self.state.device
            and rows.ndim == 1
            and 0 < n <= self.state.size(0)
        ):
            raise ValueError("invalid active row layout")
        return n

    def options(self, rows):
        # Prefix and rejection probes have no model scores.
        scores = torch.zeros((rows.numel(), 37), dtype=torch.float32, device=rows.device)
        return self.masked_options(rows, scores)[0]

    def masked_options(self, rows, scores):
        n = self._width(rows)
        if (
            scores.shape != (n, 37)
            or scores.dtype != torch.float32
            or scores.device != rows.device
            or not scores.is_contiguous()
        ):
            raise ValueError("invalid fused grammar score layout")
        mask, masked = self.masks[:n], self.masked[:n]
        legal_scores[(n,)](
            rows,
            self.state,
            self.stack,
            self.tables.guard,
            self.tables.next_pool,
            self.tables.extra,
            mask,
            scores,
            masked,
            num_warps=2,
        )
        return KernelOptions(rows, mask.view(torch.bool)), masked

    def advance(self, rows, options, tokens, step):
        n = rows.numel()
        if not (
            rows is options.rows
            and tokens.dtype == torch.long
            and tokens.is_contiguous()
            and tokens.shape == rows.shape
            and tokens.device == rows.device
            and 0 <= step < 128
        ):
            raise ValueError("invalid transition inputs")
        safe = self.safe_buffer[:n]
        advance[(triton.cdiv(n, 32),)](
            rows,
            self.state,
            self.stack,
            self.tables.transition,
            options.mask.view(torch.uint8),
            tokens,
            self.fault.view(torch.uint8),
            self.history,
            safe,
            self.packet,
            n,
            step,
            num_warps=1,
        )
        self.last_rows = rows
        return safe
