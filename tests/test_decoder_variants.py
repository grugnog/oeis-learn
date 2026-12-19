"""Decoder controls use the same reference inputs, even on the CPU rehearsal."""

import os

import pytest
import torch

from assessment.replay_sampler import check_draws, check_faults, check_resume, check_run_faults, warm_pair
from assessment.sampler_validation import decoder_execution, fixed_layout
from oeis_learn.device_grammar import supported
from oeis_learn.writer import Writer
from oeis_learn.writer_variants import DECODER_VARIANTS, FeedForwardGraphs


@pytest.fixture
def emulate(monkeypatch):
    def capture(fn, x):
        # Repeated replays overwrite the same tensors, including the projection.
        result = fn(x)
        outputs = result if isinstance(result, tuple) else (result,)

        def replay(value):
            new = fn(value)
            for out, fresh in zip(outputs, new if isinstance(new, tuple) else (new,), strict=True):
                out.copy_(fresh)
            return result

        return replay

    monkeypatch.setattr(FeedForwardGraphs, "capture", staticmethod(capture))


def optional_triton(name):
    if name.startswith("triton"):
        if os.environ.get("TRITON_INTERPRET") != "1":
            pytest.skip("set TRITON_INTERPRET=1 for CPU kernel replay")
        pytest.importorskip("triton")


@pytest.mark.parametrize("name", DECODER_VARIANTS)
def test_decoder_comparison(name, emulate, monkeypatch):
    optional_triton(name)
    torch.manual_seed(101)
    writer = Writer().eval()
    writer.variant = name
    monkeypatch.setattr(
        writer, "unsupported_device_batch", lambda _m, _p, b: None if supported(b) else "unsupported shape"
    )
    if name.startswith("rust"):
        monkeypatch.setattr("oeis_learn.writer.grammar_factory", lambda _: pytest.fail("expected Rust"))
    cases = []
    for i, (kind, start, budgets) in enumerate(fixed_layout()):
        n = len(budgets)
        cases.append(
            dict(
                kind=kind,
                seed=95000 + i,
                budgets=budgets,
                memory=torch.randn(n, 7, 64),
                padding=torch.arange(7)[None, :] >= torch.arange(n)[:, None] % 7 + 1,
                prompts=[dict(entry=f"A{start + j + 1:06d}") for j in range(n)],
            )
        )
    first = check_draws(writer, cases, {})
    counts = writer.variant_stats()
    assert counts["grammar_backend"] == ("rust" if name.startswith("rust") else "triton")
    assert counts["bias_builds"] == (0 if name == "rust-graph" else len(cases))
    assert bool(counts["graph_replays"]) == name.endswith("-graph")
    assert bool(counts["expanded_replays"]) == ("expanded" in name or "fused" in name)
    assert bool(counts["index_uploads"]) == (name not in ("rust-graph", "rust-bias"))
    assert bool(counts["fused_choices"]) == ("fused" in name)
    assert check_draws(writer, cases, {}) == first
    assert writer.variant_stats()["captures"] == counts["captures"]
    before = writer.variant_stats()
    timed = warm_pair(writer, cases, repetitions=1)
    assert timed["timed_builds"] == timed["timed_captures"] == 0
    runtime = writer.variant_stats()
    for field in ("bias_builds", "fused_choices", "graph_replays", "expanded_replays"):
        runtime[field] -= before[field]
    decoder_execution("fixed", dict(timed, runtime=runtime), name)
    assert "illegal" in check_faults(writer, cases[0])["recoverable"]
    assert writer.last_sample_backend == "reference" and writer.last_sample_fallback
    assert not any("graph" in key or "bias_cache" in key for key in writer.state_dict())


@pytest.mark.parametrize("name", DECODER_VARIANTS)
def test_decoder_switch_after_update(catalog, tmp_path, name, emulate):
    optional_triton(name)
    root = catalog({f"A{i:06d}": [(n, n) for n in range(24)] for i in range(1, 130)})
    kwargs = dict(entry="A000001", program="(program (return $index))", variant=name)
    receipts = check_resume(root, tmp_path / "restart", "cpu", **kwargs)
    assert receipts["reference-to-device"]["fresh_releases"] == 64
    if name.endswith("-graph"):
        assert receipts["device-uninterrupted"]["end"] == receipts["uninterrupted"]["end"]
    assert check_run_faults(root, tmp_path / "faults", "cpu", **kwargs)["unsafe"]["submissions"] == 0


@torch.no_grad()
def test_expanded_graph_binds_every_projection(emulate):
    writer = Writer().eval()
    graphs = FeedForwardGraphs(expanded=True)
    graphs.bind(writer.layers, writer.output)
    x = torch.randn(5, 1, 64)
    for layer in writer.layers:
        graphs.apply(layer, x)
    assert graphs.captures == 2
    for module in (writer.layers[1].self_qkv, writer.layers[1].norms[0], *writer.output):
        module.weight = torch.nn.Parameter(module.weight.clone())
        graphs.bind(writer.layers, writer.output)
        assert not graphs.cache
        for layer in writer.layers:
            graphs.apply(layer, x)
    writer.output[1].bias.add_(1)
    graphs.bind(writer.layers, writer.output)
    assert len(graphs.cache) == 2
    hidden, logits = graphs.apply(writer.layers[-1], x)
    assert torch.equal(logits, writer.output(hidden))


def test_cpu_keeps_reference_for_every_trial():
    for name in DECODER_VARIANTS:
        writer = Writer().eval()
        writer.backend, writer.variant = "device", name
        assert writer.sample(torch.zeros(1, 2, 64), torch.zeros(1, 2, dtype=torch.bool), [4])
        assert writer.last_sample_backend == "reference" and writer.last_sample_fallback
        assert writer.graphs is None and writer.variant_stats()["bias_builds"] == 0


def test_unsupported_score_dtype_uses_reference_before_any_draw(monkeypatch):
    writer = Writer().double().eval()
    writer.backend, writer.variant = "device", "triton-fused-graph"
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    monkeypatch.setattr(writer, "_sample_device", lambda *_: pytest.fail("unsupported fused dtype"))
    writer.sample(torch.zeros(1, 1, 64, dtype=torch.float64), torch.zeros(1, 1, dtype=torch.bool), [4])
    assert writer.last_sample_backend == "reference" and "float32" in writer.last_sample_fallback
