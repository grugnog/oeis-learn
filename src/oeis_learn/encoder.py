"""Batched indexed integers, mathematical features and learned sequence memory."""

import math

import torch
from torch import nn

from . import _native


def features(prompts, device):
    return pack(_native.features([p["terms"] for p in prompts]), device)


def pack(rows, device):
    (b, t), buckets, padding, scalars = _native.pack_features(rows)

    def tensor(data, dtype, shape):
        return torch.frombuffer(bytearray(data), dtype=dtype).view(shape).to(device)

    groups = [
        (tensor(indices, torch.int64, (-1,)), tensor(data, torch.uint8, (-1, width, 8)),
         tensor(lengths, torch.uint8, (-1, width)))
        for width, indices, data, lengths in buckets
    ]
    return groups, tensor(padding, torch.bool, (b, t)), tensor(scalars, torch.float32, (b, t, 42))


def positions(length, width, device, offset=0):
    angle = torch.arange(offset, offset + length, device=device)[:, None] * torch.exp(
        torch.arange(0, width, 2, device=device) * (-math.log(10000.0) / width)
    )
    return torch.stack((angle.sin(), angle.cos()), -1).flatten(1)


class ChunkEncoder(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.bytes = nn.Embedding(256, 4)
        self.project = nn.Linear(33, width)
        self.layer = nn.TransformerEncoderLayer(
            width, 4, width * 2, dropout=0.0, batch_first=True, norm_first=True
        )

    def encode_group(self, raw, lengths):
        byte_mask = torch.arange(8, device=raw.device) < lengths[..., None]
        emb = self.bytes(raw.long()) * byte_mask[..., None]
        x = self.project(
            torch.cat((emb.flatten(-2), lengths[..., None].float() / 8), -1)
        )
        padding = lengths == 0
        x = self.layer(
            x + positions(x.size(1), x.size(2), x.device), src_key_padding_mask=padding
        )
        pooled = x.masked_fill(padding[..., None], 0).sum(1) / (~padding).sum(
            1, keepdim=True
        ).clamp_min(1)
        return pooled

    def pool(self, groups, shape):
        indices = torch.cat([i for i, _, _ in groups])
        values = torch.cat([self.encode_group(data, lengths) for _, data, lengths in groups])
        out = values.new_zeros((shape[0] * shape[1] * 3, values.size(-1)))
        return out.index_copy(0, indices, values).view(*shape, 3, -1)


class Encoder(nn.Module):
    def __init__(self, width=64):
        super().__init__()
        self.chunks = ChunkEncoder(width)
        self.magnitude = nn.Sequential(
            nn.Linear(1, 4 * width),
            nn.GELU(),
            nn.Linear(4 * width, width),
            nn.LayerNorm(width),
        )
        primes = torch.tensor(_native.primes(), dtype=torch.float32)
        self.register_buffer("phase_scale", 2 * math.pi / primes, persistent=False)
        self.register_buffer(
            "valuation_offsets", 33 * torch.arange(len(primes)), persistent=False
        )
        self.modulo = nn.Sequential(
            nn.Linear(2 * len(primes), width), nn.LayerNorm(width), nn.GELU()
        )
        # A disjoint 33-row embedding table per prime, gathered in one device operation.
        self.valuations = nn.Embedding(33 * len(primes), 16)
        self.difference = nn.Sequential(
            nn.Linear(2 + 16 * len(primes), width), nn.LayerNorm(width), nn.GELU()
        )
        self.film_modulo = nn.Linear(width, 2 * width)
        self.film_difference = nn.Linear(width, 2 * width)
        self.fusion_norm = nn.LayerNorm(width)
        self.chunk_projection = nn.Linear(3 * width + 6, width)
        self.chunk_gate = nn.Parameter(torch.full((width,), -2.0))
        self.sequence = nn.TransformerEncoderLayer(
            width, 4, 4 * width, dropout=0.0, batch_first=True, norm_first=True
        )
        self.final_norm = nn.LayerNorm(width)

    def forward(self, batch):
        groups, padding, s = batch
        magnitude = self.magnitude(s[:, :, 5:6])
        angles = s[:, :, 10:26] * self.phase_scale
        phases = torch.stack((angles.sin(), angles.cos()), -1).flatten(-2)
        modulo = self.modulo(phases)
        buckets = self.valuations(s[:, :, 26:].long() + self.valuation_offsets).flatten(
            -2
        )
        difference = self.difference(torch.cat((s[:, :, 8:10], buckets), -1))
        gamma, beta = self.film_modulo(modulo).chunk(2, -1)
        fused = (1 + gamma) * magnitude + beta
        gamma, beta = self.film_difference(difference).chunk(2, -1)
        fused = self.fusion_norm((1 + gamma) * fused + beta)
        # Supply exact chunks, signs and sizes for the original index, value and delta.
        chunks = self.chunks.pool(groups, s.shape[:2]).flatten(-2)
        signs_sizes = s[:, :, :9].unflatten(-1, (3, 3))[..., :2].flatten(-2)
        x = fused + self.chunk_gate.sigmoid() * self.chunk_projection(
            torch.cat((chunks, signs_sizes), -1)
        )
        x = self.sequence(
            x + positions(x.size(1), x.size(2), x.device), src_key_padding_mask=padding
        )
        return self.final_norm(x).masked_fill(padding[..., None], 0), padding
