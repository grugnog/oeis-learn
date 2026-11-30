"""Batched indexed integers, mathematical features and learned sequence memory."""

import math

import torch
from torch import nn

from . import _native


def features(prompts, device):
    shape, raw, lengths, scalars = _native.features([p["terms"] for p in prompts])
    b, t, c = shape

    def tensor(buffer, dtype, shape):
        return torch.frombuffer(bytearray(buffer), dtype=dtype).view(shape).to(device)

    return (
        tensor(raw, torch.uint8, (b, t, 3, c, 8)),
        tensor(lengths, torch.uint8, (b, t, 3, c)),
        tensor(scalars, torch.float32, (b, t, 42)),
    )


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

    def pool(self, raw, lengths):
        shape = raw.shape
        raw = raw.reshape(-1, shape[-2], 8)
        lengths = lengths.reshape(-1, shape[-2])
        byte_mask = torch.arange(8, device=raw.device) < lengths[..., None]
        emb = self.bytes(raw.long()) * byte_mask[..., None]
        x = self.project(
            torch.cat((emb.flatten(-2), lengths[..., None].float() / 8), -1)
        )
        padding = lengths == 0
        safe = padding.clone()
        safe[:, 0] = False
        x = self.layer(
            x + positions(x.size(1), x.size(2), x.device), src_key_padding_mask=safe
        )
        pooled = x.masked_fill(padding[..., None], 0).sum(1) / (~padding).sum(
            1, keepdim=True
        ).clamp_min(1)
        return pooled.reshape(*shape[:-2], -1)


class Encoder(nn.Module):
    def __init__(self, width=64):
        super().__init__()
        self.chunks = ChunkEncoder(width)
        self.magnitude = nn.Linear(2 * width + 6, width)
        self.modulo = nn.Linear(16, 2 * width)
        self.difference = nn.Linear(width + 20, 2 * width)
        self.norm = nn.LayerNorm(width)
        self.sequence = nn.TransformerEncoderLayer(
            width, 4, 3 * width, dropout=0.0, batch_first=True, norm_first=True
        )

    def forward(self, batch):
        raw, length, s = batch
        chunks = self.chunks.pool(raw, length)
        magnitude = self.magnitude(
            torch.cat((chunks[:, :, :2].flatten(-2), s[:, :, :6]), -1)
        )
        gamma, beta = self.modulo(s[:, :, 10:26] / 59).chunk(2, -1)
        x = (1 + gamma) * magnitude + beta
        diff = torch.cat((chunks[:, :, 2], s[:, :, 6:10], s[:, :, 26:] / 32), -1)
        gamma, beta = self.difference(diff).chunk(2, -1)
        padding = length[:, :, 0, 0] == 0
        x = self.norm((1 + gamma) * x + beta)
        x = self.sequence(
            x + positions(x.size(1), x.size(2), x.device), src_key_padding_mask=padding
        )
        return x.masked_fill(padding[..., None], 0), padding
