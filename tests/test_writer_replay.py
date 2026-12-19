import json
import shutil

import pytest
import torch

from oeis_learn.writer import Writer


def test_read_model_rejects_a_valid_earlier_companion(catalog, tmp_path):
    from assessment.replay_sampler import read_model
    from oeis_learn.run import Run

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    with Run(root, tmp_path, "cpu", seed=953) as run:
        run.save()
        earlier = run.archive.generation
    old = tmp_path / f"model-{earlier:08d}.pt"
    head = tmp_path / f"model-{earlier + 1:08d}.pt"
    assert read_model(tmp_path)["publication"]["generation"] == earlier + 1
    shutil.copyfile(old, head)
    with pytest.raises(ValueError, match="selected head publication"):
        read_model(tmp_path)


def test_real_draw_difference_round_trips_pre_draw_state(monkeypatch):
    from assessment.replay_sampler import ReplayDifference, compare_draws, observed_case, replay_difference

    torch.manual_seed(21)
    writer = Writer().eval()
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    case = dict(kind="singleton", memory=torch.zeros(1, 3, 64), padding=torch.zeros(1, 3, dtype=torch.bool),
                seed=1337, budgets=[18], prompts=[{"entry": "A000001"}])
    reference = observed_case(writer, case, "reference")
    first = reference[1][0]
    different = next(i for i, flag in enumerate(first["mask"][0]) if flag and i != first["draws"][0])
    prefill = writer.prefill

    def skew(*args, **kwargs):
        logits, cache = prefill(*args, **kwargs)
        logits[:, -1, different] = 1000
        return logits, cache

    monkeypatch.setattr(writer, "prefill", skew)
    with pytest.raises(ReplayDifference) as result:
        compare_draws(reference, observed_case(writer, case, "device"), case, {"id": "frozen"})
    receipt = json.loads(json.dumps(result.value.receipt))
    expected, actual = receipt["expected_draw"], receipt["actual_draw"]
    assert receipt["phase"] == "draw" and receipt["prefix"] == [] and receipt["remaining"] == 18
    assert expected["tokens"] != actual["tokens"]
    assert expected["pre_rng"] == actual["pre_rng"] and expected["pre_rng"] != expected["post_rng"]
    assert replay_difference(receipt, "cpu") == receipt


def test_wrong_live_order_replays_against_the_frozen_writer(monkeypatch):
    from assessment.replay_sampler import ReplayDifference, compare_draws, observed_case, replay_difference

    writer = Writer().eval()
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    case = dict(kind="partial", memory=torch.zeros(2, 3, 64), padding=torch.zeros(2, 3, dtype=torch.bool),
                seed=1337, budgets=[4, 4], prompts=[{"entry": "A000001"}, {"entry": "A000002"}])
    device_sample = writer._sample_device

    def scrambled(*args):
        observe = writer.sample_observer
        try:
            writer.sample_observer = lambda rows, *data: observe(rows[::-1], *data)
            return device_sample(*args)
        finally:
            writer.sample_observer = observe

    monkeypatch.setattr(writer, "_sample_device", scrambled)
    with pytest.raises(ReplayDifference) as result:
        compare_draws(observed_case(writer, case, "reference"), observed_case(writer, case, "device"), case, {})
    receipt = json.loads(json.dumps(result.value.receipt))
    assert receipt["phase"] == "live order" and receipt["row"] == 0
    assert receipt["actual_draw"]["rows"] == [1, 0]
    assert replay_difference(receipt, "cpu", writer=writer, cases=[case]) == receipt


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


@pytest.mark.parametrize("invalid_token", [0, -1, 37])
def test_device_retry_restores_draws_and_only_counts_reference_work(monkeypatch, invalid_token):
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
            picked[0, 0] = invalid_token  # Reject after consuming the real draw.
        return picked

    monkeypatch.setattr(torch, "multinomial", illegal_once)
    writer.backend = "device"
    torch.manual_seed(58)
    assert writer.sample(memory, padding, budgets) == expected
    assert writer.last_sample_backend == "reference"
    assert "illegal" in writer.last_sample_fallback
    assert (writer.decoded_tokens, writer.decoder_steps) == (2 * reference[0], 2 * reference[1])
    assert torch.get_rng_state().tolist() == reference[2]


@pytest.mark.parametrize("fault", ["missing-row", "abort"])
def test_first_unpaired_draw_preserves_the_frozen_prefix(monkeypatch, fault):
    from assessment.replay_sampler import ReplayDifference, compare_draws, observed_case, replay_difference

    writer = Writer().eval()
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    case = dict(kind="partial", memory=torch.zeros(2, 3, 64), padding=torch.zeros(2, 3, dtype=torch.bool),
                seed=1337, budgets=[4, 4], prompts=[{"entry": "A000001"}, {"entry": "A000002"}])
    sample = writer._sample_device

    def broken(*args):
        if fault == "abort":
            raise ValueError("aborted before first draw")
        observe = writer.sample_observer
        writer.sample_observer = lambda rows, *data: observe(rows[:1], *data)
        try:
            return sample(*args)
        finally:
            writer.sample_observer = observe

    monkeypatch.setattr(writer, "_sample_device", broken)
    with pytest.raises(ReplayDifference) as result:
        compare_draws(observed_case(writer, case, "reference"), observed_case(writer, case, "device"), case, {})
    receipt = json.loads(json.dumps(result.value.receipt))
    assert receipt["choice"] == 0 and receipt["prefix"] == [] and receipt["remaining"] == 4
    assert receipt["expected_draw"]["position"] == 1
    assert receipt["expected_pre_rng"] == receipt["actual_pre_rng"]
    if fault == "missing-row":
        assert receipt["row"] == 1 and receipt["actual_draw"]["rows"] == [0]
    else:
        assert receipt["actual_draw"] is None and "aborted" in receipt["outcomes"]["device"]["error"]
    assert replay_difference(receipt, "cpu", writer=writer, cases=[case]) == receipt


def test_padded_self_attention_is_visible_even_with_the_same_logits(monkeypatch):
    from assessment.replay_sampler import ReplayDifference, compare_draws, observed_case

    writer = Writer().eval()
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    padding = torch.tensor([[False, True, True], [False, False, True]])
    case = dict(kind="partial", memory=torch.zeros(2, 3, 64), padding=padding, seed=1337, budgets=[4, 4],
                prompts=[{"entry": "A000001"}, {"entry": "A000002"}])
    reference = observed_case(writer, case, "reference")
    layer = writer.layers[0]
    forward, attend = layer.forward, layer.attend
    extent = None

    def ignore_extra_key(q, k, v, *, mask=None, causal=False):
        if extent is not None and k.size(-2) == extent + 1:
            k, v = k[:, :, :extent], v[:, :, :extent]
        return attend(q, k, v, mask=mask, causal=causal)

    def pad(*args, **kwargs):
        nonlocal extent
        observe = layer.attend
        first = True

        def call(q, k, v, **options):
            nonlocal first, extent
            if not first:
                return observe(q, k, v, **options)
            first = False
            extent = k.size(-2)
            try:
                return observe(q, torch.cat((k, k[:, :, :1]), dim=-2),
                               torch.cat((v, v[:, :, :1]), dim=-2), **options)
            finally:
                extent = None

        layer.attend = call
        try:
            return forward(*args, **kwargs)
        finally:
            layer.attend = observe

    monkeypatch.setattr(layer, "forward", pad)
    monkeypatch.setattr(layer, "attend", ignore_extra_key)
    actual = observed_case(writer, case, "device")
    assert torch.equal(reference[1][0]["scores"], actual[1][0]["scores"])
    with pytest.raises(ReplayDifference, match="attention") as result:
        compare_draws(reference, actual, case, {})
    assert result.value.receipt["choice"] == 0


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
    timing = warm_pair(learner.writer, cases, repetitions=1)
    assert timing["variant"] == "compiled" and timing["timed_captures"] == 0
    pair, = timing["pairs"]
    assert pair["reference"]["ordinary"]["tokens"] == pair["device"]["ordinary"]["tokens"]
    assert pair["device"]["ordinary"]["waits"] < pair["reference"]["ordinary"]["waits"]


def test_reproduce_command_uses_the_sealed_publication(catalog, tmp_path):
    from assessment.replay_sampler import ReplayDifference, check_grammar, main, prepare
    from oeis_learn.run import Run

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 257)})
    state = tmp_path / "state"
    with Run(root, state, "cpu", seed=953) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    _, _, identity = prepare(state, root, torch.device("cpu"), immutable=True)
    with pytest.raises(ReplayDifference) as result:
        check_grammar("cpu", omit_choice=True, model_identity=identity)
    receipt = tmp_path / "difference.json"
    receipt.write_text(json.dumps(result.value.receipt))
    output = tmp_path / "reproduction"
    args = ["reproduce", "--state", str(state), "--catalog", str(root), "--output", str(output),
            "--immutable-source", "--receipt", str(receipt), "--device", "cpu"]
    assert main(args) == 0
    assert json.loads((output / "result.json").read_text())["reproduced"] is True
    wrong = json.loads(receipt.read_text())
    wrong["model"]["weights_sha256"] = "00" * 32
    receipt.write_text(json.dumps(wrong))
    assert main(args) == 1
    assert "recorded model" in json.loads((output / "result.json").read_text())["failure"]
