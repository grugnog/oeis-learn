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

    def forward(self, x, cross, allowed, previous=None):
        q, k, v = (
            self.heads_of(t) for t in self.self_qkv(self.norms[0](x)).chunk(3, -1)
        )
        if previous is not None:
            k, v = (torch.cat((old, new), dim=2) for old, new in zip(previous, (k, v)))
        x = x + self.out(self.attend(q, k, v, causal=previous is None))
        q = self.heads_of(self.cross_q(self.norms[1](x)))
        x = x + self.cross_out(self.attend(q, *cross, mask=allowed))
        return x + self.ff(self.norms[2](x)), (k, v)


@dataclass
class DecoderCache:
    version: int
    next_position: int
    cross: list
    previous: list
    allowed: torch.Tensor


class Writer(nn.Module):
    def __init__(self, width=64):
        super().__init__()
        self.embedding = nn.Embedding(len(VOCAB), width, padding_idx=PAD)
        self.layers = nn.ModuleList(DecoderLayer(width) for _ in range(2))
        self.output = nn.Sequential(nn.LayerNorm(width), nn.Linear(width, len(VOCAB)))
        self.version = 0

    def decode(self, ids, cache):
        if cache.version != self.version:
            raise ValueError("decoder cache belongs to an earlier joint model version")
        x = self.embedding(ids)
        x = x + positions(x.size(1), x.size(2), x.device, cache.next_position)
        for i, layer in enumerate(self.layers):
            x, cache.previous[i] = layer(
                x, cache.cross[i], cache.allowed, cache.previous[i]
            )
        cache.next_position += ids.size(1)
        return self.output(x)

    def prefill(self, ids, memory, padding):
        cache = DecoderCache(
            self.version,
            0,
            [layer.cross(memory) for layer in self.layers],
            [None] * len(self.layers),
            (~padding)[:, None, None, :],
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
        logits, cache = self.prefill(token, memory, padding)
        logits = logits[:, -1]
        prefixes = [[] for _ in budgets] if choices is not None else None
        while True:
            mask = torch.tensor(batch.masks(), device=memory.device)
            if choices is None:
                token = torch.multinomial(
                    logits.masked_fill(~mask, -torch.inf).softmax(-1), 1
                )
                selected = token.flatten().tolist()
            else:
                selected = choices(prefixes, mask)
                for row, value in zip(prefixes, selected):
                    row.append(value)
                token = torch.tensor(selected, device=memory.device)
            if batch.step(selected):
                return batch.finish()
            logits = self.decode_step(token, cache)
