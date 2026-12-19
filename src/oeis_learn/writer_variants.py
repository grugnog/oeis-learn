"""Transient optimization state for the experimental device writer."""

from array import array
import time


VARIANTS = ("eager", "reuse", "compiled", "triton", "compiled-graph", "triton-graph")

DECODER_VARIANTS = (
    "rust-graph",
    "rust-bias",
    "rust-bias-graph",
    "rust-expanded-graph",
    "triton-expanded-graph",
    "triton-fused-graph",
)
ALL_VARIANTS = VARIANTS + DECODER_VARIANTS
EXPANDED_GRAPHS = ("rust-expanded-graph", "triton-expanded-graph", "triton-fused-graph")


class CompactionIndices:
    """Upload survivors on the decode stream after the blocking boundary read.

    A second compaction always follows another read on that stream. By then
    both the pinned staging area and the device indices are safe to reuse.
    """

    def __init__(self, device, capacity):
        import torch

        self.buffer = array("q", [0]) * capacity
        self.host = torch.frombuffer(self.buffer, dtype=torch.long)
        self.device = torch.empty(capacity, dtype=torch.long, device=device)
        self.pinned = torch.empty_like(self.host, pin_memory=True) if self.device.is_cuda else None

    def upload(self, keep):
        for i, index in enumerate(keep):
            self.buffer[i] = index
        active = self.host[: len(keep)]
        if self.pinned is not None:
            active = self.pinned[: len(keep)].copy_(active)
        return self.device[: len(keep)].copy_(active, non_blocking=self.pinned is not None)


class FeedForwardGraphs:
    """Capture the final residual, optionally through the following projection.

    Each replay copies fresh activations. No KV cache, position, random draws or
    previous activation values are inputs to the next invocation. Parameters
    are read at replay time, including after an in-place optimizer update.
    """

    def __init__(self, *, expanded=False):
        self.expanded = expanded
        self.projections = {}
        self.cache = {}
        self.storage = None
        self.captures = 0
        self.capture_ns = 0
        self.replays = 0

    def bind(self, layers, output=None):
        if self.expanded:
            # The next layer needs both the residual and its projected QKV.
            # The final layer projects to logits instead. Neither uses a KV cache.
            self.projections = {
                layer: (layers[i + 1].norms[0], layers[i + 1].self_qkv)
                if i + 1 < len(layers)
                else tuple(output)
                for i, layer in enumerate(layers)
            }
        storage = tuple(
            (p.data_ptr(), p.device, p.dtype, p.shape, p.stride())
            for layer in layers
            for module in (layer.norms[2], layer.ff, *self.projections.get(layer, ()))
            for p in module.parameters()
        )
        if storage != self.storage:
            self.cache.clear()
            self.storage = storage

    @staticmethod
    def capture(fn, x):
        import torch

        if not x.is_cuda or torch.is_grad_enabled():
            raise RuntimeError("decoder capture requires HIP inference")
        stream = torch.cuda.Stream(device=x.device)
        current = torch.cuda.current_stream(x.device)
        stream.wait_stream(current)
        graph = torch.cuda.CUDAGraph()
        with torch.cuda.stream(stream):
            static = torch.empty_strided(x.size(), x.stride(), dtype=x.dtype, device=x.device)
            static.copy_(x)
            # Complete library setup on the side stream before capture.
            for _ in range(3):
                fn(static)
            stream.synchronize()
            graph.capture_begin(capture_error_mode="thread_local")
            try:
                output = fn(static)
            finally:
                graph.capture_end()
        current.wait_stream(stream)

        def replay(value):
            static.copy_(value)
            graph.replay()
            # The following layer or output projection consumes this on the
            # same stream before another replay can overwrite its contents.
            return output

        return replay

    def apply(self, layer, x):
        key = layer, x.device, x.dtype, x.shape, x.stride()
        if key not in self.cache:
            started = time.monotonic_ns()
            if self.expanded:
                norm, projection = self.projections[layer]

                def finish(value):
                    residual = layer.finish(value)
                    return residual, projection(norm(residual))
            else:
                finish = layer.finish
            self.cache[key] = self.capture(finish, x)
            self.capture_ns += time.monotonic_ns() - started
            self.captures += 1
        self.replays += 1
        return self.cache[key](x)
