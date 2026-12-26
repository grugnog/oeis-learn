import json
import shutil

import pytest
import torch

from fixtures.drivers import drain_run, next_page
from fixtures.decoder import (
    ReplayDifference, check_device_shape, check_draws, compare_draws, observed_case, prepare, read_model,
    replay_difference, sample_case,
)
from oeis_learn.run import Run
from oeis_learn.writer import Writer


def test_read_model_rejects_a_valid_earlier_companion(catalog, tmp_path):
    from oeis_learn.state import RecoveryPoints

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    with Run(root, tmp_path, "cpu", seed=953) as run:
        run.save()
        earlier = run.archive.generation
        run.submit(next_page(run)[0], "(program (return $index))")
        drain_run(run)
    points = RecoveryPoints(tmp_path)
    old = points.scoring_path(points.record(earlier)[0])
    head = points.scoring_path(points.record(earlier + 1)[0])
    assert read_model(tmp_path)["publication"]["generation"] == earlier + 1
    shutil.copyfile(old, head)
    with pytest.raises(ValueError, match="corrupt learner segment"):
        read_model(tmp_path)


@pytest.mark.serial
def test_real_draw_difference_round_trips_pre_draw_state(monkeypatch):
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
        compare_draws(reference, observed_case(writer, case, "device"), case)
    receipt = json.loads(json.dumps(result.value.receipt))
    expected, actual = receipt["expected_draw"], receipt["actual_draw"]
    assert receipt["phase"] == "draw" and receipt["prefix"] == [] and receipt["remaining"] == 18
    assert expected["tokens"] != actual["tokens"]
    assert expected["pre_rng"] == actual["pre_rng"] and expected["pre_rng"] != expected["post_rng"]
    assert replay_difference(receipt, "cpu") == receipt


@pytest.mark.parametrize("budgets", [
    [4] * 31 + [128] + [4] * 32,
    [4, 8, 12, 20, 36, 64, 128],
    [128],
    [4] * 7,
])
@pytest.mark.serial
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
@pytest.mark.serial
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


@pytest.fixture
def two_row_case(monkeypatch):
    writer = Writer().eval()
    monkeypatch.setattr(writer, "unsupported_device_batch", lambda *_: None)
    case = dict(kind="partial", memory=torch.zeros(2, 3, 64), padding=torch.zeros(2, 3, dtype=torch.bool),
                seed=1337, budgets=[4, 4], prompts=[{"entry": "A000001"}, {"entry": "A000002"}])
    return writer, case


@pytest.mark.parametrize("fault", ["reversed", "missing-row", "abort"])
@pytest.mark.serial
def test_unpaired_draw_replays_the_first_difference(two_row_case, monkeypatch, fault):
    writer, case = two_row_case
    sample = writer._sample_device

    def broken(*args):
        if fault == "abort":
            raise ValueError("aborted before first draw")
        observe = writer.sample_observer

        def change_rows(rows, *data):
            observe(rows[::-1] if fault == "reversed" else rows[:1], *data)

        writer.sample_observer = change_rows
        try:
            return sample(*args)
        finally:
            writer.sample_observer = observe

    monkeypatch.setattr(writer, "_sample_device", broken)
    with pytest.raises(ReplayDifference) as result:
        compare_draws(observed_case(writer, case, "reference"), observed_case(writer, case, "device"), case)
    receipt = json.loads(json.dumps(result.value.receipt))
    assert receipt["choice"] == 0 and receipt["prefix"] == [] and receipt["remaining"] == 4
    assert receipt["expected_draw"]["position"] == 1
    assert receipt["expected_pre_rng"] == receipt["actual_pre_rng"]
    if fault == "reversed":
        assert receipt["phase"] == "live order" and receipt["row"] == 0
        assert receipt["actual_draw"]["rows"] == [1, 0]
    elif fault == "missing-row":
        assert receipt["row"] == 1 and receipt["actual_draw"]["rows"] == [0]
    else:
        assert receipt["actual_draw"] is None and "aborted" in receipt["outcomes"]["device"]["error"]
    assert replay_difference(receipt, "cpu", writer=writer, cases=[case]) == receipt


@pytest.mark.serial
def test_padded_self_attention_is_visible_even_with_the_same_logits(two_row_case, monkeypatch):
    writer, case = two_row_case
    case["padding"] = torch.tensor([[False, True, True], [False, False, True]])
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
        compare_draws(reference, actual, case)
    assert result.value.receipt["choice"] == 0


@pytest.mark.serial
def test_pinned_model_replays_same_draws_without_recompilation(catalog, tmp_path, monkeypatch):
    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 257)})
    path = tmp_path / "state"
    with Run(root, path, "cpu", seed=953) as run:
        run.submit(next_page(run)[0], "(program (return $index))")
        drain_run(run)
    learner, cases = prepare(path, root, torch.device("cpu"))
    monkeypatch.setattr(learner.writer, "unsupported_device_batch", check_device_shape)
    assert learner.writer.version > 0
    receipts = check_draws(learner.writer, cases)
    assert len(receipts) == 8
    assert {"ordinary", "partial", "singleton", "simultaneous", "tail"} == {row["kind"] for row in receipts}
    assert receipts[-1]["steps"] > 4
    ordinary = cases[0]
    with torch.compiler.set_stance("fail_on_recompile"):
        baseline = sample_case(learner.writer, ordinary, "reference")
        device = sample_case(learner.writer, ordinary, "device")
    assert device["programs"] == baseline["programs"]
    assert device["tokens"] == baseline["tokens"]
    assert device["waits"] < baseline["waits"]


def test_native_pending_draws_preserve_first_update_and_group_boundaries():
    from oeis_learn.training_snapshot import pending_draws

    assert pending_draws([], 4, True, True, 32) == ([4], [[4]])
    assert pending_draws([1, 3], 8, True, False, 32) == ([1, 3, 8], [])
    assert pending_draws([1, 3, 8], 4, True, False, 32) == ([1, 3, 4, 4], [[1, 3, 4, 4]])
    assert pending_draws([1, 3, 8], 4, False, False, 16) == ([1, 3, 4], [[1, 3]])
    assert pending_draws([1, 3, 8], 0, True, False, 8) == ([], [])


@pytest.mark.serial
def test_buffered_page_and_grouped_singleton_replay(catalog, tmp_path, monkeypatch):
    from contextlib import closing
    from random import Random

    from fixtures.learner import same_checkpoint_value
    from oeis_learn import training_snapshot

    root = catalog({f"A{i:06}": [(n, n + i - 1) for n in range(40)] for i in range(1, 10)})
    state = tmp_path / "buffered"
    with closing(Run(root, state, "cpu", training_batch_size=16, seed=457)) as run:
        run.submit(json.loads(run.reader.prompt("A000001")), "(program (return $index))")
        drain_run(run)
        probabilities = []
        run.writer.sample_observer = lambda a, i, s, m, p, c, cache: probabilities.append(
            (tuple(a), i, p.tolist(), c.tolist(), cache.version))
        run.decode_pages()
        assert probabilities and all(p[-1] == run.writer.version for p in probabilities)
        monkeypatch.setattr(run, "propose", lambda *args, **kwargs: None)
        run.release_page()
        assert len(run.decoded_pages) == 1 and run.archive.entry_ids == ["A000001"]
        run.save()

        def release(run):
            before = run.writer.version
            rng = Random(0)
            rng.setstate(run.learning_rng.getstate())
            for _ in range(2):
                for i in rng.sample(run.archive.entry_ids, 1):
                    rng.choice(list(run.archive.examples[i].values()))
            run.update_learner(1, 1)
            assert run.learning_rng.getstate() == rng.getstate()
            assert run.writer.version == before + 1
            step = training_snapshot.learning_step(run.archive.db, run.writer.version)
            assert step["draws"] == [1, 1] and step["supports"][0] == step["supports"][1]
            released = []
            monkeypatch.setattr(run, "propose", lambda p, s, **kw: released.append(
                (p["entry"], s, kw["source"], run.proposal_version)))
            run.release_page()
            assert [r[2] for r in released[:2]] == ["model", "independent"]
            assert all(r[3] == before for r in released)
            return step, released, run.learner.capture(), run.rng.getstate(), run.learning_rng.getstate()

        expected = release(run)
    with closing(Run(root, state, "cpu", training_batch_size=16)) as resumed:
        assert same_checkpoint_value(expected, release(resumed))
