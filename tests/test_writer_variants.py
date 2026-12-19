"""Opt-in kernel experiments. CPU installs need neither Triton nor a GPU."""

import os

import pytest
import torch

from assessment.replay_sampler import check_grammar
from oeis_learn import device_grammar as dg
from oeis_learn.writer import Writer


def factory(name):
    if name.startswith("triton"):
        if os.environ.get("TRITON_INTERPRET") != "1":
            pytest.skip("set TRITON_INTERPRET=1 to run optional interpreted kernels")
        pytest.importorskip("triton")
    return dg.grammar_factory(name)


@pytest.mark.parametrize("name", ["compiled", "triton-fused-graph"])
def test_optimized_transitions_and_rejections(name):
    implementation = factory(name)

    class Checked(implementation):
        def __init__(self, budgets, device):
            super().__init__(budgets, device)
            self.control = dg.DeviceGrammar(budgets, device)

        def advance(self, rows, options, tokens, step):
            match = self.control.options(rows)
            assert torch.equal(options.mask, match.mask)
            safe = super().advance(rows, options, tokens, step)
            assert torch.equal(self.control.advance(rows, match, tokens, step), safe)
            for field in ("state", "history", "stack", "fault"):
                assert torch.equal(getattr(self, field), getattr(self.control, field))
            assert torch.equal(self.boundary(rows), self.control.status(rows))
            return safe

    with torch.no_grad():
        result = check_grammar("cpu", factory=Checked)
        assert result["prefixes"] == 6237 and result["probabilities_checked"] == 230769
        assert len(result["rejections"]) == 8
        for width in range(1, 65):
            g = Checked([128] * 64, "cpu")
            rng = torch.Generator().manual_seed(91000 + width)
            rows = torch.randperm(64, generator=rng)[:width].sort().values
            tokens = torch.tensor(([3, 4, 5, 6, -1, 37, 0, 1, 2, 2**34, -(2**34)] * 6)[:width])
            g.advance(rows, g.options(rows), tokens, 0)
            options = g.options(rows)
            g.advance(rows, options, options.mask.long().argmax(-1), 1)


def test_amd_kernels_compile_offline():
    if os.environ.get("TRITON_INTERPRET") == "1":
        pytest.skip("offline compilation requires the JIT")
    triton = pytest.importorskip("triton")
    from triton.compiler import ASTSource
    from triton.backends.compiler import GPUTarget
    from oeis_learn.triton_grammar import legal_scores, advance

    for fn, warps in ((legal_scores, 2), (advance, 1)):
        sig = {
            n: (
                "i32"
                if n in ("STEP", "N")
                else "*u8"
                if n in ("MASK", "FAULT")
                else "*fp32"
                if n in ("SCORES", "MASKED")
                else "*i64"
            )
            for n in fn.arg_names
        }
        obj = triton.compile(
            ASTSource(fn, signature=sig), target=GPUTarget("hip", "gfx1151", 32), options={"num_warps": warps}
        )
        assert obj.asm["hsaco"].startswith(b"\x7fELF") and "gfx1151" in obj.asm["amdgcn"]


def test_compaction_reuses_storage_and_preserves_order():
    from oeis_learn.writer_variants import CompactionIndices

    scratch = CompactionIndices("cpu", 64)
    first = scratch.upload([0, 4, 31, 61])
    assert first.tolist() == [0, 4, 31, 61]
    later = scratch.upload([1, 3])
    assert later.data_ptr() == first.data_ptr() and later.tolist() == [1, 3]


def test_selection_surface(tmp_path):
    from oeis_learn import cli
    from oeis_learn.run import Run
    from oeis_learn.writer_variants import VARIANTS

    assert set(VARIANTS) == {"compiled", "rust-expanded-graph", "triton-fused-graph"}
    with pytest.raises(ValueError, match="require the device backend"):
        Run(tmp_path, tmp_path / "state", "cpu", writer_variant="compiled")
    for retired in ("eager", "reuse", "compiled-graph", "rust-graph", "rust-bias", "rust-bias-graph",
                    "triton", "triton-graph", "triton-expanded-graph"):
        with pytest.raises(SystemExit) as exc:
            cli.main(["run", "--catalog", ".", "--state", ".", "--device", "cpu",
                      "--writer-backend", "device", "--writer-variant", retired])
        assert exc.value.code == 2
        with pytest.raises(ValueError, match="variant"):
            Run(tmp_path, tmp_path / "state", "cpu", writer_backend="device", writer_variant=retired)


@pytest.mark.hip
def test_pinned_compaction_after_boundary():
    from oeis_learn.writer_variants import CompactionIndices

    if not torch.version.hip or not torch.cuda.is_available():
        pytest.skip("needs ROCm")
    scratch = CompactionIndices("cuda", 64)
    assert scratch.pinned.is_pinned()
    rows = torch.arange(64, device="cuda")
    for keep in ([1, 4, 8, 15, 20, 61], [1, 3, 5], [1]):
        previous = rows.tolist()
        rows = rows.index_select(0, scratch.upload(keep))
        assert rows.tolist() == [previous[i] for i in keep]


def test_graph_cache_ownership_and_exact_width(monkeypatch):
    from oeis_learn.writer_variants import FeedForwardGraphs

    writer = Writer()
    layer = writer.layers[-1]
    graphs = FeedForwardGraphs()
    observed = []

    def capture(fn, x):
        observed.append(tuple(x.shape))
        return fn

    monkeypatch.setattr(graphs, "capture", capture)
    with torch.no_grad():
        graphs.bind([layer], writer.output)
        for width in (64, 64, 3, 1, 3):
            x = torch.randn(width, 1, 64)
            assert torch.equal(graphs.apply(layer, x)[0], layer.finish(x))
        # In-place optimizer updates retain the captured parameter addresses.
        layer.ff[0].weight.add_(1)
        graphs.bind([layer], writer.output)
        assert torch.equal(graphs.apply(layer, x)[0], layer.finish(x))
        assert len(observed) == 3
        layer.ff[0].weight = torch.nn.Parameter(layer.ff[0].weight.clone())
        graphs.bind([layer], writer.output)
        assert torch.equal(graphs.apply(layer, x)[0], layer.finish(x))
        assert len(observed) == 4


def test_fused_triton_uses_exact_scores_and_reuses_live_scratch():
    grammar = factory("triton-fused-graph")([128] * 64, "cpu")
    oracle = dg.DeviceGrammar([128] * 64, "cpu")
    ptrs = set()
    for step, size in enumerate((64, 45, 17, 2, 1)):
        rows = torch.arange(64 - size, 64)
        scores = torch.randn(size, 37)
        before = scores.clone()
        expected = oracle.options(rows)
        options, masked = grammar.masked_options(rows, scores)
        assert torch.equal(scores, before) and torch.equal(options.mask, expected.mask)
        assert torch.equal(masked, scores.masked_fill(~expected.mask, -torch.inf))
        tokens = expected.mask.long().argmax(-1)
        safe = grammar.advance(rows, options, tokens, step)
        assert torch.equal(safe, oracle.advance(rows, expected, tokens, step))
        ptrs.add((options.mask.data_ptr(), masked.data_ptr(), safe.data_ptr()))
    assert len(ptrs) == 1
    with pytest.raises(ValueError, match="score"):
        grammar.masked_options(rows, torch.empty(1, 36))
    with pytest.raises(ValueError, match="score"):
        grammar.masked_options(rows, torch.empty(1, 37, dtype=torch.float64))
