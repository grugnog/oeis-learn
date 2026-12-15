import pytest
import torch

from oeis_learn.writer import Writer


@pytest.mark.parametrize("budgets", [
    [4] * 31 + [128] + [4] * 32,
    [4, 8, 12, 20, 36, 64, 128],
    [128],
    [4] * 7,
])
def test_same_device_real_draws_and_cache_shapes(budgets, monkeypatch):
    torch.manual_seed(21)
    writer = Writer().eval()
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    memory = torch.randn(len(budgets), 7, 64)
    padding = torch.arange(7)[None, :] >= (torch.arange(len(budgets))[:, None] % 7 + 1)

    def replay(backend):
        torch.manual_seed(2001)
        writer.backend = backend
        starts = writer.decoded_tokens, writer.decoder_steps
        steps = []

        def observe(active, position, scores, mask, probabilities, chosen, cache):
            steps.append((tuple(active), position, tuple(scores.stride()), scores.tolist(),
                          mask.tolist(), probabilities.tolist(), chosen.tolist(),
                          tuple(tuple(t.shape) for pair in cache.cross for t in pair), cache.version))

        writer.sample_observer = observe
        programs = writer.sample(memory, padding, budgets)
        end = (writer.decoded_tokens - starts[0], writer.decoder_steps - starts[1])
        return programs, steps, end, torch.get_rng_state().tolist(), torch.rand(9).tolist()

    reference = replay("reference")
    assert replay("reference") == reference
    assert replay("device") == reference
    assert writer.last_sample_backend == "device"
    assert writer.last_sample_fallback is None


def test_device_retry_restores_draws_and_only_counts_reference_work(monkeypatch):
    writer = Writer().eval()
    memory = torch.zeros(2, 3, 64)
    padding = torch.zeros(2, 3, dtype=torch.bool)
    budgets = [4, 10]
    torch.manual_seed(58)
    expected = writer.sample(memory, padding, budgets)
    reference = writer.decoded_tokens, writer.decoder_steps, torch.get_rng_state().tolist()

    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    real_draw = torch.multinomial
    calls = 0

    def illegal_once(*args, **kwargs):
        nonlocal calls
        picked = real_draw(*args, **kwargs)
        calls += 1
        if calls == 1:
            picked[0, 0] = 0  # PAD after the real initial draw.
        return picked

    monkeypatch.setattr(torch, "multinomial", illegal_once)
    writer.backend = "device"
    torch.manual_seed(58)
    assert writer.sample(memory, padding, budgets) == expected
    assert writer.last_sample_backend == "reference"
    assert "illegal" in writer.last_sample_fallback
    assert (writer.decoded_tokens, writer.decoder_steps) == (2 * reference[0], 2 * reference[1])
    assert torch.get_rng_state().tolist() == reference[2]


def test_pinned_fixed_work_replays_before_whole_sampler_timing(catalog, tmp_path, monkeypatch):
    from assessment.replay_sampler import check_draws, prepare, warm_pair
    from oeis_learn.device_grammar import supported
    from oeis_learn.run import Run

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 257)})
    path = tmp_path / "state"
    with Run(root, path, "cpu", seed=953) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    learner, cases, identity = prepare(path, root, torch.device("cpu"))
    monkeypatch.setattr(learner.writer, "unsupported_device_batch",
                        lambda _m, _p, budgets: None if supported(budgets) else "unsupported shape")
    assert identity["publication"]["model_version"] > 0
    receipts = check_draws(learner.writer, cases, identity)
    assert len(receipts) == 8
    assert {"ordinary", "partial", "singleton", "simultaneous", "tail"} == {row["kind"] for row in receipts}
    assert receipts[-1]["steps"] > 4
    pair, = warm_pair(learner.writer, cases, repetitions=1)["pairs"]
    assert pair["reference"]["ordinary"]["tokens"] == pair["device"]["ordinary"]["tokens"]
    assert pair["device"]["ordinary"]["waits"] < pair["reference"]["ordinary"]["waits"]
