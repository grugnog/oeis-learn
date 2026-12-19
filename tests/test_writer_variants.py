"""Opt-in kernel experiments. CPU installs need neither Triton nor a GPU."""

import os

import pytest
import torch

from assessment.replay_sampler import check_grammar, check_faults, check_draws, warm_pair
from assessment.sampler_validation import fixed_layout
from oeis_learn import device_grammar as dg
from oeis_learn.writer import Writer


def factory(name):
    if name.startswith("triton"):
        if os.environ.get("TRITON_INTERPRET") != "1":
            pytest.skip("set TRITON_INTERPRET=1 to run optional interpreted kernels")
        pytest.importorskip("triton")
    return dg.grammar_factory(name)


@pytest.mark.parametrize("name", ["compiled", "triton", "triton-fused-graph"])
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
    from oeis_learn.triton_grammar import legal, legal_scores, advance

    for fn, warps in ((legal, 2), (legal_scores, 2), (advance, 1)):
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


def test_experimental_variant_preserves_cpu_fallback(tmp_path, monkeypatch):
    from oeis_learn.run import Run

    with pytest.raises(ValueError, match="require the device backend"):
        Run(tmp_path, tmp_path / "state", "cpu", writer_variant="triton")
    writer = Writer().eval()
    writer.backend, writer.variant = "device", "triton"
    monkeypatch.setattr("oeis_learn.writer.grammar_factory", lambda name: pytest.fail(name))
    assert len(writer.sample(torch.zeros(1, 2, 64), torch.zeros(1, 2, dtype=torch.bool), [4])) == 1
    assert writer.last_sample_backend == "reference" and "HIP" in writer.last_sample_fallback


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

    layer = Writer().layers[0]
    graphs = FeedForwardGraphs()
    observed = []

    def capture(fn, x):
        observed.append(tuple(x.shape))
        return fn

    monkeypatch.setattr(graphs, "capture", capture)
    with torch.no_grad():
        graphs.bind([layer])
        for width in (64, 64, 3, 1, 3):
            x = torch.randn(width, 1, 64)
            assert torch.equal(graphs.apply(layer, x), layer.finish(x))
        # In-place optimizer updates retain the captured parameter addresses.
        layer.ff[0].weight.add_(1)
        graphs.bind([layer])
        assert torch.equal(graphs.apply(layer, x), layer.finish(x))
        assert len(observed) == 3
        layer.ff[0].weight = torch.nn.Parameter(layer.ff[0].weight.clone())
        graphs.bind([layer])
        assert torch.equal(graphs.apply(layer, x), layer.finish(x))
        assert len(observed) == 4


@pytest.mark.parametrize("name", ["reuse", "compiled", "compiled-graph", "triton", "triton-graph"])
def test_optimized_draws_faults_and_warm_reuse(name, monkeypatch):
    from oeis_learn.writer_variants import FeedForwardGraphs

    def emulate_capture(fn, x):
        # A graph returns the same storage each time. Expose stale aliases
        # during CPU replay without requiring a HIP stream.
        output = torch.empty_like(x)
        return lambda value: output.copy_(fn(value))

    monkeypatch.setattr(FeedForwardGraphs, "capture", staticmethod(emulate_capture))
    factory(name)
    torch.manual_seed(21)
    writer = Writer().eval()
    writer.variant = name
    monkeypatch.setattr(
        writer, "unsupported_device_batch", lambda _m, _p, b: None if dg.supported(b) else "unsupported shape"
    )
    cases = []
    for i, (kind, start, budgets) in enumerate(fixed_layout()):
        n = len(budgets)
        cases.append(
            dict(
                kind=kind,
                prompts=[dict(entry=f"A{start + j + 1:06d}") for j in range(n)],
                budgets=budgets,
                seed=95000 + i,
                memory=torch.randn(n, 7, 64),
                padding=torch.arange(7)[None, :] >= torch.arange(n)[:, None] % 7 + 1,
            )
        )
    first = check_draws(writer, cases, {})
    builds = len(dg.compile_events)
    captures = writer.variant_stats()["captures"]
    assert check_draws(writer, cases, {}) == first
    assert len(dg.compile_events) == builds
    assert writer.variant_stats()["captures"] == captures
    assert bool(captures) == name.endswith("-graph")
    assert writer.variant_stats()["index_uploads"] > 0
    assert writer.variant_stats()["variant"] == name
    if name == "compiled-graph":
        fixed = warm_pair(writer, cases, repetitions=1)
        assert fixed["variant"] == name and fixed["warmup_ns"] > 0
        assert fixed["timed_builds"] == fixed["timed_captures"] == 0
    check_faults(writer, cases[0])


@pytest.mark.parametrize("name", ["compiled", "compiled-graph", "triton"])
def test_switch_optimized_writer_after_update(catalog, tmp_path, name, monkeypatch):
    from assessment.replay_sampler import check_resume, check_run_faults
    from oeis_learn.writer_variants import FeedForwardGraphs

    factory(name)
    monkeypatch.setattr(FeedForwardGraphs, "capture", staticmethod(lambda fn, x: fn))
    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 130)})
    kwargs = dict(entry="A000001", program="(program (return $index))", variant=name)
    rows = check_resume(root, tmp_path / "restart", "cpu", **kwargs)
    assert rows["device-to-reference"]["buffered_releases"] == 56
    assert rows["reference-to-device"]["fresh_releases"] == 64
    if name.endswith("-graph"):
        assert rows["device-uninterrupted"]["end"] == rows["uninterrupted"]["end"]
    receipt = check_run_faults(root, tmp_path / "stop", "cpu", **kwargs)
    assert receipt["unsafe"]["submissions"] == 0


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
