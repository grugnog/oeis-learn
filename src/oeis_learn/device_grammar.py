"""Batched tensor form of the native Prefix grammar."""

from enum import IntEnum, auto
from functools import lru_cache
from typing import NamedTuple

import torch

from . import _native


MAX_ROWS = 64
MAX_TOKENS = 128
VOCAB = tuple("""
pad bos eos body big_local ctrl_local bool_local return end set_big set_ctrl
set_bool if loop index zero one ctrl0 ctrl1 true false new_slot slot get use
next add sub mul eq lt le control.lt to_control to_bigint increment select
""".split())
TOKEN = {name: i for i, name in enumerate(VOCAB)}

DEPTH, MINIMUM, REMAINING, BIG_LOCALS, CONTROL_LOCALS, BOOL_LOCALS, LOOPS, SLOTS, ORDINAL = range(9)
NEVER, ALWAYS, BIG, CONTROL, BOOL, WRITABLE_CONTROL, SLOT, NEXT = range(8)
REPLACEMENTS = 4  # An if expression, its two branches, and its enclosing body.


class Action(IntEnum):
    EMPTY = 0
    EOS = auto()
    DECLARATIONS = auto()
    ROOT = auto()
    BLOCK = auto()
    LOOP_BODY = auto()
    BIG = auto()
    CONTROL = auto()
    BOOL = auto()
    GET_BIG = auto()
    GET_CONTROL = auto()
    GET_BOOL = auto()
    SET_BIG = auto()
    SET_CONTROL = auto()
    SET_BOOL = auto()
    LOOP = auto()
    SLOT = auto()


class Options(NamedTuple):
    state: torch.Tensor
    top: torch.Tensor
    mask: torch.Tensor


class Tables(NamedTuple):
    guard: torch.Tensor
    next_pool: torch.Tensor
    extra: torch.Tensor
    transition: torch.Tensor
    lanes: torch.Tensor


@lru_cache(maxsize=4)
def tables(device):
    if tuple(_native.vocabulary()) != VOCAB:
        raise ValueError("device grammar vocabulary differs from Rust")

    guard = [[NEVER] * len(VOCAB) for _ in Action]
    next_pool = [NEVER] * len(Action)
    extra = [[0] * len(VOCAB) for _ in Action]
    transition = [[[0] * (REPLACEMENTS + 9) for _ in VOCAB] for _ in Action]
    cost = {Action.DECLARATIONS: 3, Action.ROOT: 2, Action.LOOP: 3,
            Action.SET_BIG: 2, Action.SET_CONTROL: 2, Action.SET_BOOL: 2}

    def rule(frame, name, *replacement, needs=ALWAYS, change=None):
        token = TOKEN[name]
        guard[frame][token] = needs
        delta = sum(cost.get(item, 1) for item in replacement) - cost.get(frame, 1)
        extra[frame][token] = 1 + delta
        effects = [0] * 9
        effects[DEPTH] = len(replacement) - 1
        effects[MINIMUM] = delta
        effects[REMAINING] = -1
        if change is not None:
            column, amount = change
            effects[column] = amount
        # The last occupied entry is the next action.
        push = list(reversed(replacement)) + [Action.EMPTY] * (REPLACEMENTS - len(replacement))
        transition[frame][token] = push + effects

    rule(Action.EOS, "eos")
    rule(Action.DECLARATIONS, "body", Action.ROOT)
    for name, column in (("big_local", BIG_LOCALS), ("ctrl_local", CONTROL_LOCALS), ("bool_local", BOOL_LOCALS)):
        rule(Action.DECLARATIONS, name, Action.DECLARATIONS, change=(column, 1))

    for body in (Action.ROOT, Action.BLOCK, Action.LOOP_BODY):
        rule(body, "if", Action.BOOL, Action.BLOCK, Action.BLOCK, body)
        rule(body, "set_big", Action.SET_BIG, body, needs=BIG)
        rule(body, "set_ctrl", Action.SET_CONTROL, body, needs=WRITABLE_CONTROL)
        rule(body, "set_bool", Action.SET_BOOL, body, needs=BOOL)
        rule(body, "loop", Action.LOOP, body, needs=WRITABLE_CONTROL)
    rule(Action.ROOT, "return", Action.BIG)
    rule(Action.BLOCK, "end")
    rule(Action.LOOP_BODY, "end", change=(LOOPS, -1))

    for frame, pool in (
        (Action.GET_BIG, BIG), (Action.GET_CONTROL, CONTROL), (Action.GET_BOOL, BOOL),
        (Action.SET_BIG, BIG), (Action.SET_CONTROL, WRITABLE_CONTROL), (Action.SET_BOOL, BOOL),
        (Action.LOOP, WRITABLE_CONTROL), (Action.SLOT, SLOT),
    ):
        rule(frame, "next", frame, needs=NEXT, change=(ORDINAL, 1))
        next_pool[frame] = pool
    for frame in (Action.GET_BIG, Action.GET_CONTROL, Action.GET_BOOL, Action.SLOT):
        rule(frame, "use")
    for frame, value in ((Action.SET_BIG, Action.BIG), (Action.SET_CONTROL, Action.CONTROL),
                         (Action.SET_BOOL, Action.BOOL)):
        rule(frame, "use", value)
    rule(Action.LOOP, "use", Action.CONTROL, Action.LOOP_BODY, change=(LOOPS, 1))

    for value, reference, pool in ((Action.BIG, Action.GET_BIG, BIG),
                                    (Action.CONTROL, Action.GET_CONTROL, CONTROL),
                                    (Action.BOOL, Action.GET_BOOL, BOOL)):
        rule(value, "get", reference, needs=pool)
        rule(value, "select", Action.BOOL, value, value)
    for name in ("index", "zero", "one"):
        rule(Action.BIG, name)
    rule(Action.BIG, "new_slot", change=(SLOTS, 1))
    rule(Action.BIG, "slot", Action.SLOT, needs=SLOT)
    for name in ("add", "sub", "mul"):
        rule(Action.BIG, name, Action.BIG, Action.BIG)
    rule(Action.BIG, "to_bigint", Action.CONTROL)
    for name in ("ctrl0", "ctrl1"):
        rule(Action.CONTROL, name)
    rule(Action.CONTROL, "increment", Action.CONTROL)
    rule(Action.CONTROL, "to_control", Action.BIG)
    for name in ("true", "false"):
        rule(Action.BOOL, name)
    for name in ("eq", "lt", "le"):
        rule(Action.BOOL, name, Action.BIG, Action.BIG)
    rule(Action.BOOL, "control.lt", Action.CONTROL, Action.CONTROL)

    return Tables(*(torch.tensor(values, device=device, dtype=torch.long) for values in (
        guard, next_pool, extra, transition, range(REPLACEMENTS),
    )))


def supported(budgets):
    return (1 <= len(budgets) <= MAX_ROWS
            and all(type(budget) is int and 4 <= budget <= MAX_TOKENS for budget in budgets))


class DeviceGrammar:
    def __init__(self, budgets, device):
        if not supported(budgets):
            raise ValueError("device grammar supports 1–64 rows with budgets from 4 through 128")
        self.tables = tables(torch.device(device))
        # Fixed trailing space lets every update address four distinct slots.
        # Only the first depth entries are part of the logical stack.
        self.stack = torch.zeros((len(budgets), MAX_TOKENS + REPLACEMENTS - 1),
                                 device=device, dtype=torch.long)
        self.stack[:, 0] = Action.EOS
        self.stack[:, 1] = Action.DECLARATIONS
        self.state = torch.tensor([[2, 4, budget, 0, 0, 0, 0, 0, 0] for budget in budgets],
                                  device=device, dtype=torch.long)
        self.history = torch.zeros((len(budgets), MAX_TOKENS), device=device, dtype=torch.long)
        self.fault = torch.zeros(len(budgets), device=device, dtype=torch.bool)

    def options(self, rows):
        state = self.state.index_select(0, rows)
        top = self.stack[rows, (state[:, DEPTH] - 1).clamp_min(0)]
        big, control, boolean, loops, slots, ordinal = state[:, BIG_LOCALS:].unbind(1)
        counts = torch.stack((torch.zeros_like(big), torch.ones_like(big), big, control, boolean,
                              control - loops, slots), dim=1)
        next_count = counts.gather(1, self.tables.next_pool[top, None]) - ordinal[:, None] - 1
        available = torch.cat((counts, next_count), dim=1).gather(1, self.tables.guard[top])
        # A completed row maps to EMPTY and has no choices.
        mask = (available > 0) & (state[:, MINIMUM, None] + self.tables.extra[top] <= state[:, REMAINING, None])
        return Options(state, top, mask)

    def advance(self, rows, options, tokens, step):
        state, top, mask = options
        safe = tokens.clamp(0, len(VOCAB) - 1)
        valid = (tokens == safe) & mask.gather(1, safe[:, None]).flatten()
        transition = self.tables.transition[top, safe]
        update = state + transition[:, REPLACEMENTS:]
        update[:, ORDINAL] = torch.where(safe == TOKEN["next"], update[:, ORDINAL], 0)
        self.state[rows] = torch.where(valid[:, None], update, state)

        slots = (state[:, DEPTH, None] - 1).clamp_min(0) + self.tables.lanes
        at = (rows[:, None], slots)
        self.stack[at] = torch.where(valid[:, None], transition[:, :REPLACEMENTS], self.stack[at])
        self.history[rows, step] = torch.where(valid, safe, self.history[rows, step])
        self.fault[rows] |= ~valid
        return safe

    def status(self, rows):
        return torch.stack((self.state[rows, MINIMUM], self.fault[rows]), dim=1)

    def boundary(self, rows):
        return self.status(rows)


def direct_mask(rows, state_table, stack, guard, next_pool, extra):
    """Pointwise guards avoid constructing and gathering a dynamic counts matrix."""
    state = state_table.index_select(0, rows)
    top = stack[rows, (state[:, DEPTH] - 1).clamp_min(0)]
    big, control, boolean, loops, slots, ordinal = state[:, BIG_LOCALS:].unbind(1)
    writable = control - loops
    pool = next_pool[top]
    allowed = guard[top]
    can_next = torch.zeros_like(pool, dtype=torch.bool)
    available = allowed == ALWAYS
    for kind, count in ((BIG, big), (CONTROL, control), (BOOL, boolean),
                        (WRITABLE_CONTROL, writable), (SLOT, slots)):
        can_next = can_next | ((pool == kind) & (count > ordinal + 1))
        available = available | ((allowed == kind) & (count[:, None] > 0))
    available = available | ((allowed == NEXT) & can_next[:, None])
    fits = state[:, MINIMUM, None] + extra[top] <= state[:, REMAINING, None]
    return Options(state, top, available & fits)


def advance_column(rows, options, tokens, states, stack, faults, column, transitions, lanes):
    """The strided history view keeps the changing Python step out of Dynamo."""
    state, top, mask = options
    safe = tokens.clamp(0, len(VOCAB) - 1)
    valid = (tokens == safe) & mask.gather(1, safe[:, None]).flatten()
    transition = transitions[top, safe]
    update = state + transition[:, REPLACEMENTS:]
    update[:, ORDINAL] = torch.where(safe == TOKEN["next"], update[:, ORDINAL], 0)
    committed = torch.where(valid[:, None], update, state)
    states[rows] = committed
    slots = (state[:, DEPTH, None] - 1).clamp_min(0) + lanes
    at = (rows[:, None], slots)
    stack[at] = torch.where(valid[:, None], transition[:, :REPLACEMENTS], stack[at])
    column[rows] = torch.where(valid, safe, column[rows])
    fault = faults[rows] | ~valid
    faults[rows] = fault
    return safe, torch.stack((committed[:, MINIMUM], fault), dim=1)


# Diagnostics contain only graph-build times, never inputs, model data or RNG.
compile_events = []


@lru_cache(maxsize=1)
def compiled_functions():
    import time
    from torch._dynamo.backends.registry import lookup_backend

    inductor = lookup_backend("inductor")

    def compile_one(fn):
        def build(graph, inputs):
            start = time.monotonic_ns()
            result = inductor(graph, inputs)
            compile_events.append(dict(operation=fn.__name__, elapsed_ns=time.monotonic_ns() - start))
            return result
        return torch.compile(fn, dynamic=True, fullgraph=True, backend=build)

    return compile_one(direct_mask), compile_one(advance_column)


class CompiledGrammar(DeviceGrammar):
    def __init__(self, budgets, device):
        super().__init__(budgets, device)
        self.mask_graph, self.step_graph = compiled_functions()

    def options(self, rows):
        t = self.tables
        return self.mask_graph(rows, self.state, self.stack, t.guard, t.next_pool, t.extra)

    def advance(self, rows, options, tokens, step):
        self.last_rows = rows
        safe, self.packet = self.step_graph(rows, options, tokens, self.state, self.stack, self.fault,
                                            self.history[:, step], self.tables.transition, self.tables.lanes)
        return safe

    def boundary(self, rows):
        # Only the just-finished group can consume this packet. The general
        # status method continues to support arbitrary row order during replay.
        if rows is not self.last_rows:
            raise ValueError("completion packet belongs to different active rows")
        return self.packet


def grammar_factory(variant):
    family = variant.removesuffix("-graph")
    if family == "triton-fused":
        from .triton_grammar import FusedTritonGrammar
        return FusedTritonGrammar
    if family in ("triton", "triton-expanded"):
        from .triton_grammar import TritonGrammar
        return TritonGrammar
    if family == "compiled":
        return CompiledGrammar
    if family in ("reuse", "eager"):
        return DeviceGrammar
    raise ValueError(f"unknown device grammar {variant}")
