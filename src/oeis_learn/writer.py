from dataclasses import dataclass

import torch
from torch import nn
from torch.nn import functional as F

from . import _native
from .encoder import positions

VOCAB = _native.vocabulary()
PAD, BOS, EOS = (VOCAB.index(k) for k in ("pad", "bos", "eos"))


class DecoderLayer(nn.Module):
    def __init__(self, width, heads=4):
        super().__init__()
        self.heads = heads
        self.self_qkv = nn.Linear(width, width * 3)
        self.cross_q = nn.Linear(width, width)
        self.cross_kv = nn.Linear(width, width * 2)
        self.out = nn.Linear(width, width)
        self.cross_out = nn.Linear(width, width)
        self.norms = nn.ModuleList(nn.LayerNorm(width) for _ in range(3))
        self.ff = nn.Sequential(
            nn.Linear(width, 3 * width), nn.GELU(), nn.Linear(3 * width, width)
        )

    def heads_of(self, x):
        return x.unflatten(-1, (self.heads, -1)).transpose(1, 2)

    def attend(self, q, k, v, *, mask=None, causal=False):
        out = F.scaled_dot_product_attention(q, k, v, attn_mask=mask, is_causal=causal)
        return out.transpose(1, 2).flatten(2)

    def cross(self, memory):
        return tuple(self.heads_of(t) for t in self.cross_kv(memory).chunk(2, -1))

    def forward(self, x, cross, allowed, previous=None, position=0, capacity=None):
        q, k, v = (
            self.heads_of(t) for t in self.self_qkv(self.norms[0](x)).chunk(3, -1)
        )
        end = position + x.size(1)
        if capacity is None:
            # Teacher forcing and gradient-enabled incremental calls keep autograd history.
            if previous is not None:
                k, v = (torch.cat((old, new), dim=2) for old, new in zip(previous, (k, v)))
            stored = (k, v)
        elif previous is None and end >= capacity:
            stored = (k, v)
        else:
            stored = previous
            if stored is None or stored[0].size(2) < end:
                width = max(capacity, end, 2 * position)
                shape = (*k.shape[:2], width, k.size(-1))
                stored = (k.new_empty(shape), v.new_empty(shape))
                if previous is not None:
                    for buf, old in zip(stored, previous):
                        buf[:, :, :position].copy_(old[:, :, :position])
            for buf, new in zip(stored, (k, v)):
                buf[:, :, position:end].copy_(new)
            k, v = (buf[:, :, :end] for buf in stored)
        mask = None
        if position and x.size(1) > 1:
            mask = torch.ones((x.size(1), end), dtype=torch.bool, device=x.device).tril(position)
        x = x + self.out(self.attend(q, k, v, mask=mask, causal=position == 0))
        q = self.heads_of(self.cross_q(self.norms[1](x)))
        x = x + self.cross_out(self.attend(q, *cross, mask=allowed))
        return x + self.ff(self.norms[2](x)), stored


@dataclass
class DecoderCache:
    version: int
    next_position: int
    cross: list
    previous: list
    allowed: torch.Tensor
    capacity: int | None

    def keep_rows(self, rows):
        if isinstance(rows, slice):
            self.allowed = self.allowed[rows]
            self.cross = [tuple(t[rows] for t in pair) for pair in self.cross]
            self.previous = [tuple(t[rows] for t in pair) for pair in self.previous]
            return
        self.allowed = self.allowed.index_select(0, rows)
        self.cross = [tuple(t.index_select(0, rows) for t in pair) for pair in self.cross]
        # Copy only the populated positions. Keep room to append subsequent tokens.
        def keep(t):
            out = t.new_empty((rows.numel(), *t.shape[1:]))
            torch.index_select(t[:, :, :self.next_position], 0, rows, out=out[:, :, :self.next_position])
            return out
        self.previous = [tuple(keep(t) for t in pair) for pair in self.previous]


class Writer(nn.Module):
    def __init__(self, width=64):
        super().__init__()
        self.embedding = nn.Embedding(len(VOCAB), width, padding_idx=PAD)
        self.layers = nn.ModuleList(DecoderLayer(width) for _ in range(2))
        self.output = nn.Sequential(nn.LayerNorm(width), nn.Linear(width, len(VOCAB)))
        self.version = 0
        self.decoded_tokens = 0
        self.decoder_steps = 0

    def decode(self, ids, cache):
        if cache.version != self.version:
            raise ValueError("decoder cache belongs to an earlier joint model version")
        x = self.embedding(ids)
        x = x + positions(x.size(1), x.size(2), x.device, cache.next_position)
        for i, layer in enumerate(self.layers):
            x, cache.previous[i] = layer(
                x, cache.cross[i], cache.allowed, cache.previous[i], cache.next_position, cache.capacity
            )
        cache.next_position += ids.size(1)
        return self.output(x)

    def prefill(self, ids, memory, padding, *, capacity=None):
        cache = DecoderCache(
            self.version,
            0,
            [layer.cross(memory) for layer in self.layers],
            [None] * len(self.layers),
            (~padding)[:, None, None, :],
            max(ids.size(1), capacity or 0) if not torch.is_grad_enabled() else None,
        )
        return self.decode(ids, cache), cache

    def decode_step(self, token, cache):
        return self.decode(token.reshape(-1, 1), cache)[:, 0]

    def forward(self, ids, memory, padding):
        return self.prefill(ids, memory, padding)[0]

    @torch.no_grad()
    def sample(self, memory, padding, budgets, *, choices=None):
        batch = _native.GrammarBatch(budgets)
        token = torch.full(
            (len(budgets), 1), BOS, device=memory.device, dtype=torch.long
        )
        logits, cache = self.prefill(token, memory, padding, capacity=max(4, max(budgets)))
        logits = logits[:, -1]
        prefixes = [[] for _ in budgets] if choices is not None else None
        if choices is None:
            width = len(VOCAB)
            storage = memoryview(bytearray(len(budgets) * width))
            host_mask = torch.frombuffer(storage, dtype=torch.bool).view(-1, width)
            device_mask = (host_mask if memory.device.type == "cpu"
                           else torch.empty_like(host_mask, device=memory.device))
        active = list(range(len(budgets)))
        decisions = 0
        while True:
            decisions += len(active)
            if choices is None:
                live = len(active)
                batch.fill_live_masks(storage[:live * width])
                mask = device_mask[:live]
                if device_mask is not host_mask:
                    mask.copy_(host_mask[:live])
                token = torch.multinomial(logits.masked_fill(~mask, -torch.inf).softmax(-1), 1).flatten()
                selected = [PAD] * len(budgets)
                for i, value in zip(active, token.tolist(), strict=True):
                    selected[i] = value
            else:
                selected = choices(prefixes, torch.tensor(batch.masks(), device=memory.device))
                for row, value in zip(prefixes, selected, strict=True):
                    row.append(value)
                token = torch.tensor([selected[i] for i in active], device=memory.device)
            if batch.step(selected):
                programs = batch.finish()
                self.decoded_tokens += decisions
                self.decoder_steps += cache.next_position
                return programs
            keep = [j for j, i in enumerate(active) if selected[i] != EOS]
            if len(keep) != len(active):
                if keep[-1] - keep[0] + 1 == len(keep):
                    rows = slice(keep[0], keep[-1] + 1)
                else:
                    rows = torch.tensor(keep, device=memory.device)
                cache.keep_rows(rows)
                active = [active[j] for j in keep]
                token = token[rows]
            logits = self.decode_step(token, cache)
