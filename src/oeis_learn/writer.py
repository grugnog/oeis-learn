from dataclasses import dataclass
from collections import Counter
from contextlib import nullcontext
import time

import torch
from torch import nn
from torch.nn import functional as F

from . import _native
from .device_grammar import DeviceGrammar, grammar_factory, supported
from .writer_variants import DECODER_VARIANTS, EXPANDED_GRAPHS, CompactionIndices, FeedForwardGraphs
from .encoder import positions

VOCAB = _native.vocabulary()
PAD, BOS, EOS = (VOCAB.index(k) for k in ("pad", "bos", "eos"))


class DeviceGrammarError(RuntimeError):
    """Rejected device output after a successful host read on a usable stream."""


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

    def forward(self, x, cross, allowed, previous=None, position=0, capacity=None, graphs=None,
                projected=None):
        if projected is None:
            projected = self.self_qkv(self.norms[0](x))
        q, k, v = (self.heads_of(t) for t in projected.chunk(3, -1))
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
        return (self.finish(x) if graphs is None else graphs.apply(self, x)), stored

    def finish(self, x):
        return x + self.ff(self.norms[2](x))


@dataclass
class DecoderCache:
    version: int
    next_position: int
    cross: list
    previous: list
    allowed: torch.Tensor
    capacity: int | None
    graphs: FeedForwardGraphs | None = None

    def cache_bias(self, dtype):
        # Match SDPA's boolean-to-additive conversion. Leave any backend-specific
        # alignment padding to SDPA so the logical memory extent never changes.
        self.allowed = torch.zeros_like(self.allowed, dtype=dtype).masked_fill_(~self.allowed, -torch.inf)

    def keep_rows(self, rows):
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
        self.timing = None
        self.backend = "reference"
        self.variant = "eager"
        self.index_uploads = 0
        self.bias_builds = 0
        self.fused_choices = 0
        self.grammar_backend = None
        self.graphs = None
        self.last_sample_backend = None
        self.last_sample_fallback = None
        self.sample_backends = Counter()
        self.sample_fallbacks = 0
        self.sample_fallback_causes = Counter()
        self.sample_observer = None
        self.before_sample_draw = None
        self.last_sample_waits = 0
        self.last_sample_max_group = 0

    def decode(self, ids, cache):
        if cache.version != self.version:
            raise ValueError("decoder cache belongs to an earlier joint model version")
        x = self.embedding(ids)
        x = x + positions(x.size(1), x.size(2), x.device, cache.next_position)
        projected = None
        expanded = cache.graphs is not None and cache.graphs.expanded
        for i, layer in enumerate(self.layers):
            result, cache.previous[i] = layer(
                x, cache.cross[i], cache.allowed, cache.previous[i], cache.next_position, cache.capacity,
                graphs=cache.graphs, projected=projected,
            )
            if expanded:
                x, projected = result
            else:
                x = result
        cache.next_position += ids.size(1)
        return projected if expanded else self.output(x)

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
    def sample(self, memory, padding, budgets):
        meter = self.sample_meter(memory, padding)
        self.last_sample_fallback = None
        if self.backend == "device":
            reason = self.unsupported_device_batch(memory, padding, budgets)
            if reason is None and self.variant == "triton-fused-graph" and memory.dtype != torch.float32:
                reason = "fused logits masking requires float32"
            if reason is None:
                cpu_rng = torch.get_rng_state()
                gpu_rng = torch.cuda.get_rng_state(memory.device) if memory.is_cuda else None
                try:
                    if self.variant.startswith("rust-"):
                        programs = self._sample_reference(memory, padding, budgets, meter, trial=True)
                    else:
                        programs = self._sample_device(memory, padding, budgets, meter)
                except DeviceGrammarError as error:
                    reason = str(error)
                else:
                    self.last_sample_backend = "device"
                    self.sample_backends["device"] += 1
                    return programs
                # The candidate reported rejection after the stream completed a read.
                # Reuse the already encoded inputs and budgets, with no second catalog read.
                torch.set_rng_state(cpu_rng)
                if gpu_rng is not None:
                    torch.cuda.set_rng_state(gpu_rng, memory.device)
            self.last_sample_fallback = reason
            self.sample_fallbacks += 1
            self.sample_fallback_causes[reason] += 1
        programs = self._sample_reference(memory, padding, budgets, meter)
        self.last_sample_backend = "reference"
        self.sample_backends["reference"] += 1
        return programs

    def prepare_decoder_trial(self, cache, dtype):
        if self.variant in DECODER_VARIANTS and self.variant != "rust-graph":
            cache.cache_bias(dtype)
            self.bias_builds += 1
        if self.variant.endswith("-graph"):
            expanded = self.variant in EXPANDED_GRAPHS
            if self.graphs is None or self.graphs.expanded != expanded:
                self.graphs = FeedForwardGraphs(expanded=expanded)
            self.graphs.bind(self.layers, self.output)
            cache.graphs = self.graphs

    def variant_stats(self):
        return dict(variant=self.variant, index_uploads=self.index_uploads,
                    grammar_backend=self.grammar_backend, bias_builds=self.bias_builds,
                    fused_choices=self.fused_choices,
                    expanded_replays=self.graphs.replays if self.graphs and self.graphs.expanded else 0,
                    captures=self.graphs.captures if self.graphs else 0,
                    capture_ns=self.graphs.capture_ns if self.graphs else 0,
                    graph_replays=self.graphs.replays if self.graphs else 0)

    def sample_meter(self, memory, padding):
        if self.timing is not None and self.timing.enabled:
            self.timing.counters["sample_batches"] += 1
            if self.timing.counters["sample_batches"] % 32 == 1:
                meter = self.timing
                meter.counters["measured_sample_batches"] += 1
                meter.shape("inference_memory", memory)
                meter.shape("inference_padding", padding)
                return meter
        return None

    @staticmethod
    def unsupported_device_batch(memory, padding, budgets):
        if not memory.is_cuda or not torch.version.hip:
            return "the device writer requires HIP"
        if (not supported(budgets) or memory.ndim != 3 or memory.shape[0] != len(budgets)
                or padding.shape != memory.shape[:2] or padding.device != memory.device):
            return "the encoded batch or budgets are outside the device writer envelope"
        return None

    def keep_cache_rows(self, cache, rows, live, meter):
        with meter.span("cache_compaction") if meter else nullcontext():
            if meter:
                # Logical output bytes, excluding reserved, unpopulated KV positions.
                tensors = [cache.allowed, *(t for pair in cache.cross for t in pair)]
                per_row = sum(t.numel() // live * t.element_size() for t in tensors)
                per_row += sum(t.size(1) * cache.next_position * t.size(3) * t.element_size()
                               for pair in cache.previous for t in pair)
                size = rows.numel() * per_row
                meter.counters["decode_compacted_bytes"] += size
                meter.counters[f"decode_rows_{rows.numel()}_compacted_bytes"] += size
            cache.keep_rows(rows)

    def draw_token(self, probabilities, trace):
        if self.before_sample_draw is not None:
            self.before_sample_draw()
        token = torch.multinomial(probabilities, 1).flatten()
        if trace:
            with trace("decode_choice"):
                pass
        return token

    def _sample_reference(self, memory, padding, budgets, meter, *, trial=False):
        batch = _native.GrammarBatch(budgets)
        with meter.span("prefill") if meter else nullcontext():
            token = torch.full((len(budgets), 1), BOS, device=memory.device, dtype=torch.long)
            logits, cache = self.prefill(token, memory, padding, capacity=max(4, max(budgets)))
            logits = logits[:, -1]
            width = len(VOCAB)
            storage = memoryview(bytearray(len(budgets) * width))
            host_mask = torch.frombuffer(storage, dtype=torch.bool).view(-1, width)
            device_mask = (host_mask if memory.device.type == "cpu"
                           else torch.empty_like(host_mask, device=memory.device))
        indices_buffer = None
        if trial:
            self.grammar_backend = "rust"
            self.prepare_decoder_trial(cache, logits.dtype)
            if self.variant in ("rust-bias-graph", "rust-expanded-graph"):
                indices_buffer = CompactionIndices(memory.device, len(budgets))
        active = list(range(len(budgets)))
        decisions = 0
        trace = meter.trace if meter else None
        step_start = time.monotonic_ns() if meter else None
        if trace:
            with trace(f"decode_live.{len(active)}"):
                pass
        while True:
            decisions += len(active)
            live = len(active)
            if meter:
                with meter.span("grammar_mask"):
                    batch.fill_live_masks(storage[:live * width])
            else:
                batch.fill_live_masks(storage[:live * width])
            mask = device_mask[:live]
            if device_mask is not host_mask:
                if trace:
                    with trace("decode_mask_upload"):
                        mask.copy_(host_mask[:live])
                else:
                    mask.copy_(host_mask[:live])
            probabilities = logits.masked_fill(~mask, -torch.inf).softmax(-1)
            token = self.draw_token(probabilities, trace)
            if self.sample_observer is not None:
                self.sample_observer(active, cache.next_position, logits, mask, probabilities, token, cache)
            selected = [PAD] * len(budgets)
            if trace:
                with trace("decode_choice_readback"):
                    values = token.tolist()
            else:
                values = token.tolist()
            for i, value in zip(active, values, strict=True):
                selected[i] = value
            try:
                if meter:
                    with meter.span("grammar_step"):
                        done = batch.step(selected)
                else:
                    done = batch.step(selected)
            except (ValueError, OverflowError) as error:
                if not trial:
                    raise
                # The read completed. Discard even a partially advanced native
                # batch and retry the unchanged reference from the saved RNG.
                raise DeviceGrammarError(f"illegal Rust trial draw: {error}") from error
            if meter:
                end = time.monotonic_ns()
                live = len(active)
                key = f"decode_rows_{live}"
                meter.counters[key + "_steps"] += 1
                meter.counters[key + "_host_ns"] += end - step_start
                meter.counters["decode_finished_rows"] += sum(selected[i] == EOS for i in active)
                if memory.device.type != "cpu":
                    meter.counters["decode_round_trips"] += 1
                    meter.counters["decode_group_1"] += 1
                    meter.counters["decode_mask_uploads"] += 1
                    meter.counters["decode_mask_bytes"] += live * width
                    meter.counters["decode_choice_readbacks"] += 1
                    meter.counters["decode_choice_bytes"] += token.numel() * token.element_size()
                meter.shape("decode_logits", logits)
            if done:
                programs = batch.finish()
                self.decoded_tokens += decisions
                self.decoder_steps += cache.next_position
                self.last_sample_waits = cache.next_position
                self.last_sample_max_group = 1
                return programs
            keep = [j for j, i in enumerate(active) if selected[i] != EOS]
            if len(keep) != len(active):
                compact_start = time.monotonic_ns() if meter else None
                with trace("decode_compaction_indices") if trace else nullcontext():
                    if indices_buffer is None:
                        rows = torch.tensor(keep, device=memory.device)
                    else:
                        rows = indices_buffer.upload(keep)
                        self.index_uploads += 1
                self.keep_cache_rows(cache, rows, len(active), meter)
                active = [active[j] for j in keep]
                token = token.index_select(0, rows)
                if meter:
                    meter.counters[f"decode_rows_{len(active)}_compaction_ns"] += time.monotonic_ns() - compact_start
                if trace:
                    with trace(f"decode_live.{len(active)}"):
                        pass
            step_start = time.monotonic_ns() if meter else None
            if meter:
                with meter.span("decode_step"):
                    logits = self.decode_step(token, cache)
            else:
                logits = self.decode_step(token, cache)

    @torch.no_grad()
    def _sample_device(self, memory, padding, budgets, meter=None):
        device = memory.device
        original = list(range(len(budgets)))
        lengths = [0] * len(budgets)
        trace = meter.trace if meter else None
        with meter.span("prefill") if meter else nullcontext():
            factory = DeviceGrammar if self.variant == "eager" else grammar_factory(self.variant)
            grammar = factory(budgets, device)
            self.grammar_backend = "triton" if self.variant.startswith("triton") else "tensor"
            fused = self.variant == "triton-fused-graph"
            indices_buffer = None if self.variant == "eager" else CompactionIndices(device, len(budgets))
            if meter:
                storage = [grammar.stack, grammar.state, grammar.history, grammar.fault]
                if fused:
                    storage.extend((grammar.masks, grammar.masked, grammar.safe_buffer))
                meter.counters["decode_grammar_storage_bytes"] += sum(
                    tensor.numel() * tensor.element_size() for tensor in storage
                )
            rows = torch.arange(len(budgets), device=device)
            bos = torch.full((len(budgets), 1), BOS, device=device, dtype=torch.long)
            scores, cache = self.prefill(bos, memory, padding, capacity=max(budgets))
        self.prepare_decoder_trial(cache, scores.dtype)
        logits = scores[:, -1]
        decisions = waits = longest = 0
        group = 4
        group_start = time.monotonic_ns() if meter else None
        if trace:
            with trace(f"decode_live.{len(original)}"):
                pass
        while original:
            live = len(original)
            decisions += live * group
            # Rust's minimum completion cost can drop by at most one per
            # token. EOS is therefore possible only on the last draw here.
            for offset in range(group):
                with meter.span("grammar_mask") if meter else nullcontext():
                    if fused:
                        options, masked = grammar.masked_options(rows, logits)
                        self.fused_choices += 1
                    else:
                        options = grammar.options(rows)
                probabilities = (masked.softmax(-1) if fused else
                                 logits.masked_fill(~options.mask, -torch.inf).softmax(-1))
                token = self.draw_token(probabilities, trace)
                if self.sample_observer is not None:
                    self.sample_observer(original, cache.next_position, logits, options.mask, probabilities, token, cache)
                with meter.span("grammar_step") if meter else nullcontext():
                    # An out-of-range draw is already faulted. Keep it out of
                    # the embedding until the boundary can discard the batch.
                    token = grammar.advance(rows, options, token, cache.next_position - 1)
                if offset + 1 < group:
                    with meter.span("decode_step") if meter else nullcontext():
                        logits = self.decode_step(token, cache)
            with meter.span("decode_boundary") if meter else nullcontext():
                packet = grammar.boundary(rows).tolist()
            if any(fault or minimum < 0 for minimum, fault in packet):
                raise DeviceGrammarError(f"illegal device grammar transition at step {cache.next_position}")
            waits += 1
            longest = max(longest, group)
            keep = []
            next_group = max(budgets)
            for index, (minimum, _) in enumerate(packet):
                if minimum:
                    next_group = min(next_group, minimum)
                    keep.append(index)
                else:
                    lengths[original[index]] = cache.next_position
            if meter:
                meter.counters["decode_round_trips"] += 1
                meter.counters[f"decode_group_{group}"] += 1
                meter.counters[f"decode_rows_{live}_steps"] += group
                meter.counters[f"decode_rows_{live}_host_ns"] += time.monotonic_ns() - group_start
                meter.counters["decode_finished_rows"] += live - len(keep)
                meter.counters["decode_boundary_bytes"] += live * 2 * grammar.history.element_size()
                meter.shape("decode_logits", logits)
            if not keep:
                break
            if len(keep) != live:
                compact_start = time.monotonic_ns() if meter else None
                with trace("decode_compaction_indices") if trace else nullcontext():
                    if indices_buffer is None:
                        indices = torch.tensor(keep, device=device)
                    else:
                        indices = indices_buffer.upload(keep)
                        self.index_uploads += 1
                self.keep_cache_rows(cache, indices, live, meter)
                rows = rows.index_select(0, indices)
                token = token.index_select(0, indices)
                original = [original[index] for index in keep]
                if meter:
                    meter.counters[f"decode_rows_{len(original)}_compaction_ns"] += time.monotonic_ns() - compact_start
                if trace:
                    with trace(f"decode_live.{len(original)}"):
                        pass
            group = next_group
            group_start = time.monotonic_ns() if meter else None
            with meter.span("decode_step") if meter else nullcontext():
                logits = self.decode_step(token, cache)

        with meter.span("decode_final_history") if meter else nullcontext():
            history = grammar.history[:, :cache.next_position].tolist()
            if meter:
                meter.counters["decode_final_history_transfers"] += 1
                meter.counters["decode_final_history_bytes"] += len(budgets) * cache.next_position * grammar.history.element_size()
            try:
                programs = _native.render_batch(budgets, [row[:length] for row, length in zip(history, lengths, strict=True)])
            except ValueError as error:
                raise DeviceGrammarError(f"device writer history rejected: {error}") from error
        self.decoded_tokens += decisions
        self.decoder_steps += cache.next_position
        self.last_sample_waits = waits
        self.last_sample_max_group = longest
        return programs
