"""Compare each decoder against the same reference inputs on CPU."""

import pytest
import torch

from fixtures.decoder import (
    check_device_shape, check_draws, check_faults, check_resume, check_run_faults, fixed_layout,
    require_variant, variant_cases,
)
from oeis_learn.writer import Writer
from oeis_learn.writer_variants import VARIANTS, FeedForwardGraphs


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


@pytest.fixture(params=variant_cases(VARIANTS))
def variant(request):
    require_variant(request.param)
    return request.param


def test_decoder_comparison(variant, emulate, monkeypatch):
    torch.manual_seed(101)
    writer = Writer().eval()
    writer.variant = variant
    monkeypatch.setattr(writer, "unsupported_device_batch", check_device_shape)
    if variant == "rust-expanded-graph":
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
    first = check_draws(writer, cases)
    counts = writer.variant_stats()
    graph = variant != "compiled"
    expected = {"rust-expanded-graph": "rust", "compiled": "tensor", "triton-fused-graph": "triton"}
    assert counts["grammar_backend"] == expected[variant]
    assert counts["bias_builds"] == (len(cases) if graph else 0)
    assert bool(counts["graph_replays"]) == graph
    assert counts["index_uploads"] > 0
    assert bool(counts["fused_choices"]) == (variant == "triton-fused-graph")
    assert check_draws(writer, cases) == first
    assert writer.variant_stats()["captures"] == counts["captures"]
    assert "illegal" in check_faults(writer, cases[0])["recoverable"]
    assert writer.last_sample_backend == "reference" and writer.last_sample_fallback
    assert not any("graph" in key or "bias_cache" in key for key in writer.state_dict())


@pytest.fixture
def restart_catalog(catalog):
    return catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 130)})


def test_decoder_switch_after_update(restart_catalog, tmp_path, variant, emulate):
    receipts = check_resume(restart_catalog, tmp_path, "cpu", entry="A000001",
                            program="(program (return $index))", variant=variant)
    expected = {"uninterrupted", "reference-to-reference", "reference-to-device", "device-to-reference"}
    if variant.endswith("-graph"):
        expected.add("device-uninterrupted")
        assert receipts["device-uninterrupted"]["end"] == receipts["uninterrupted"]["end"]
    assert set(receipts) == expected
    for row in receipts.values():
        assert row["buffered_releases"] == 56 and row["fresh_releases"] == 64
        assert row["fresh_version"] == row["buffered_version"] + 1


def test_device_failures_keep_checkpoint_and_resume_verification(restart_catalog, tmp_path, variant, emulate):
    receipt = check_run_faults(restart_catalog, tmp_path, "cpu", entry="A000001",
                               program="(program (return $index))", variant=variant)
    assert receipt["unsafe"]["submissions"] == 0
    assert receipt["unsafe"]["draws_injected"] == 1
    assert receipt["retry"]["fallback"].startswith("illegal")
    assert receipt["reference_restart"] == receipt["reference"]
    assert receipt["cpu_reopen"]["checkpoint_digest"] == receipt["publication"]["digest"]


@pytest.mark.serial
@pytest.mark.parametrize("fault", ["initial-fallback", "dropped-page", "regrouped-pages"])
def test_switch_check_detects_pre_save_divergence(restart_catalog, tmp_path, monkeypatch, fault):
    from oeis_learn.run import Run
    from oeis_learn.writer import DeviceGrammarError, Writer

    if fault == "initial-fallback":
        def fallback(*_):
            raise DeviceGrammarError("forced fallback")

        monkeypatch.setattr(Writer, "_sample_device", fallback)
        failure = "fell back during decode"
    elif fault == "dropped-page":
        save = Run.save

        def drop(run):
            if run.writer_backend == "device":
                run.decoded_pages.pop()
            return save(run)

        monkeypatch.setattr(Run, "save", drop)
        # Publication must reject the orphaned proposal before a decoder switch.
        failure = "visible history outside buffered proposals"
    else:
        release = Run.release_page

        def regroup(run):
            if len(run.decoded_pages) > 1:
                run.decoded_pages[0].extend(run.decoded_pages[1][:1])
                del run.decoded_pages[1][:1]
            return release(run)

        monkeypatch.setattr(Run, "release_page", regroup)
        failure = "released model pages"
    with pytest.raises(ValueError, match=failure):
        check_resume(restart_catalog, tmp_path, "cpu", entry="A000001", program="(program (return $index))")


@torch.no_grad()
def test_expanded_graph_binds_every_projection(emulate):
    writer = Writer().eval()
    graphs = FeedForwardGraphs()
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


def test_cpu_keeps_reference_for_every_variant():
    for name in VARIANTS:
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


def test_current_writer_restored_cpu_draws_ignore_requested_device_variant(monkeypatch):
    import json
    from random import Random
    from oeis_learn import _native
    from oeis_learn.learning import Learner

    terms = [[str(i), str(i)] for i in range(20)]
    prompt = dict(entry="A000001", revision="fixture", terms=terms)

    class Archive:
        revision, examples = prompt["revision"], 1

        def sample_batch(self, rng, sizes, version):
            assert sizes == (1,)
            row = terms, json.loads(_native.tokens("(program (return $index))")), 0.2
            return [prompt["entry"]], [(prompt["entry"], row)]

        def apply(self, sampled, version, step):
            assert sampled == [prompt["entry"]]
            step()
            return True

    monkeypatch.setattr("oeis_learn.writer.grammar_factory", lambda _: pytest.fail("device grammar on CPU"))
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(17)
        base = Learner("cpu")
        assert base.update(Archive(), Random(8), (1,)) == 1
        saved = base.capture()
        torch.manual_seed(31)
        draw = base.writer.sample(*base.encode([prompt]), [8])
        final_rng = torch.get_rng_state()
        assert set(VARIANTS) == {"compiled", "rust-expanded-graph", "triton-fused-graph"}
        for variant in VARIANTS:
            restored = Learner("cpu")
            restored.writer.backend, restored.writer.variant = "device", variant
            restored.restore(saved, trained=True)
            torch.manual_seed(31)
            assert restored.writer.sample(*restored.encode([prompt]), [8]) == draw
            assert torch.equal(torch.get_rng_state(), final_rng)
            assert restored.writer.last_sample_backend == "reference"
            assert "HIP" in restored.writer.last_sample_fallback
            assert restored.writer.version == saved["version"] > 0
            assert restored.writer.graphs is None
