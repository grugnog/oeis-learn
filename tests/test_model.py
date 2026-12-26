import math

import pytest
import torch

from fixtures.drivers import drain_run, next_page
from fixtures.learner import sample_tokens
from oeis_learn.encoder import Encoder, features, positions
from oeis_learn.writer import BOS, Writer


# A fresh PyTorch interpreter competes with each xdist worker's native pools.
@pytest.mark.serial
def test_compact_model_reproduces_fixed_scores_in_a_clean_directory(catalog, tmp_path):
    import json
    import shutil
    import subprocess
    import sys

    from oeis_learn.learning import targets
    from oeis_learn.run import Run
    from oeis_learn.state import RecoveryPoints

    root = catalog({"A000001": [(i, i) for i in range(-2, 22)]})
    state, clean = tmp_path / "state", tmp_path / "clean"
    with Run(root, state, "cpu", seed=3, solver_workers=1, check_workers=1) as run:
        prompt, = next_page(run)
        run.submit(prompt, "(program (return $index))")
        drain_run(run)
        row = next(iter(run.archive.examples[prompt["entry"]].values()))[1]
        with torch.no_grad():
            memory, padding = run.learner.encode([prompt])
            expected = run.writer(targets([row], "cpu")[0], memory, padding)
        run.save()
        run.update_learner(1)
        run.save()
        run.update_learner(1)
    points = RecoveryPoints(state)
    record, _ = points.record(1, require_learner=False)
    snapshot = points.scoring_path(record)
    assert not (points.root / record["learner"]).exists()
    data = torch.load(snapshot, weights_only=True)
    model, digest, summary = points.scoring_model(record)
    assert model.writer.version == summary["model_version"] == 1
    assert digest == record["compact_weights_sha256"]
    assert set(data) == {"format", "publication", "compatibility", "encoder", "writer"}
    clean.mkdir()
    shutil.copyfile(snapshot, clean / "model.pt")
    (clean / "prompts.json").write_text(json.dumps([prompt, row]))
    script = """import json, torch
from oeis_learn.learning import Learner, targets
learner = Learner('cpu')
learner.load_compact(torch.load('model.pt', weights_only=True))
prompt, row = json.load(open('prompts.json'))
with torch.no_grad():
    memory, padding = learner.encode([prompt])
    print(json.dumps(learner.writer(targets([row], 'cpu')[0], memory, padding).tolist()))
"""
    result = subprocess.run([sys.executable, "-I", "-c", script], cwd=clean, text=True,
                            capture_output=True, check=True, timeout=20)
    torch.testing.assert_close(torch.tensor(json.loads(result.stdout)), expected, atol=3e-5, rtol=3e-5)


@pytest.mark.parametrize("device", ["cpu", pytest.param("cuda", marks=pytest.mark.hip)])
def test_positional_table_reuses_storage_and_matches_uncached_offsets(device):
    if device == "cuda" and not torch.cuda.is_available():
        pytest.skip("requires a GPU")
    width = 24
    previous_dtype = torch.get_default_dtype()
    try:
        for dtype in (torch.float32, torch.float64):
            torch.set_default_dtype(dtype)
            with torch.inference_mode():
                prefix = positions(16, width, device)
            row = positions(1, width, prefix.device, offset=7)
            assert row.data_ptr() == prefix[7].data_ptr()
            assert not torch.is_inference(row)
            for offset, length in [(0, 16), (7, 1), (125, 12), (140, 260), (1_000_000, 1)]:
                actual = positions(length, width, device, offset)
                angle = torch.arange(offset, offset + length, device=device)[:, None] * torch.exp(
                    torch.arange(0, width, 2, device=device) * (-math.log(10000.0) / width)
                )
                expected = torch.stack((angle.sin(), angle.cos()), -1).flatten(1)
                torch.testing.assert_close(actual, expected)
    finally:
        torch.set_default_dtype(previous_dtype)


def test_index_and_padding_reach_writer():
    torch.manual_seed(3)
    encoder, writer = Encoder().eval(), Writer().eval()
    a = {"terms": [("-2", "8"), ("1", "-5")]}
    b = {"terms": [("4", "8"), ("7", "-5")]}
    long = {"terms": [(str(i), str(i)) for i in range(5)]}
    with torch.no_grad():
        memory, pad = encoder(features([a, b], "cpu"))
        assert not torch.allclose(memory[0], memory[1])
        padded, mask = encoder(features([a, long], "cpu"))
        ids = torch.tensor([[BOS, 3, 7], [BOS, 3, 7]])
        full = writer(ids, memory, pad)
        together = writer(ids, padded, mask)
        torch.testing.assert_close(full[0], together[0], atol=3e-5, rtol=3e-5)
        initial, cache = writer.prefill(ids[:, :1], memory, pad)
        steps = [initial[:, 0]] + [writer.decode_step(ids[:, i], cache) for i in (1, 2)]
        torch.testing.assert_close(full, torch.stack(steps, 1), atol=3e-5, rtol=3e-5)


def test_residues_and_prime_valuation_buckets_match_the_donor():
    from oeis_learn import _native

    raw, length, s = features([{"terms": [("-1", "-45"), ("2", "0")]}], "cpu")
    primes = _native.primes()
    assert s[0, 0, 9:25].int().tolist() == [-45 % p for p in primes]
    assert s[0, 0, 25:27].int().tolist() == [2, 1]
    assert s[0, 1, 25:].int().tolist() == [32] * 16
    encoder = Encoder()
    phases = s[0, 0, 9:25] * encoder.phase_scale
    torch.testing.assert_close(
        phases.sin(),
        torch.sin(2 * torch.pi * torch.tensor([-45 % p / p for p in primes])),
    )
    assert "phase_scale" not in dict(encoder.named_parameters())

def test_mixed_width_chunk_work_and_gradients():
    large = "-" + "9" * 4200
    rows = [{"terms": [(str(i), large if b == 7 and i == 19 else "0")
                       for i in range(20)]} for b in range(8)]
    groups, mask, scalar = features(rows, "cpu")
    allocated = sum(lengths.numel() for _, _, lengths in groups)
    occupied = sum(int(lengths.count_nonzero()) for _, _, lengths in groups)
    assert allocated < 2 * occupied < 2500
    assert scalar[-1, -1, 2] == -1 and not mask.any()
    encoder = Encoder()
    memory, _ = encoder((groups, mask, scalar))
    single, _ = encoder(features(rows[-1:], "cpu"))
    torch.testing.assert_close(memory[-1], single[0], atol=3e-5, rtol=3e-5)
    memory[-1, -1, 0].backward()
    assert encoder.chunks.bytes.weight.grad.abs().sum() > 0


def test_sampled_writer_reuses_kv_storage_and_matches_mixed_prefixes(monkeypatch):
    import json
    from oeis_learn import _native

    torch.manual_seed(9)
    writer = Writer().eval()
    sources = ["(program (return $index))"] * 7
    long = "$index"
    for _ in range(40):
        long = f"(add {long} (int 1))"
    sources.insert(2, f"(program (return {long}))")
    labels = [json.loads(_native.tokens(s)) for s in sources]
    memory = torch.randn(8, 5, 64)
    padding = torch.tensor([[False] * (1 + i % 5) + [True] * (4 - i % 5) for i in range(8)])
    pointers, work = {}, []
    original = writer.decode_step
    def observe(ids, cache):
        at = cache.next_position
        active = [i for i, row in enumerate(labels) if len(row) > at]
        assert ids.flatten().tolist() == [labels[i][at-1] for i in active]
        actual = original(ids, cache)
        expected = writer(torch.tensor([[BOS] + labels[i][:at] for i in active]), memory[active], padding[active])[:, -1]
        torch.testing.assert_close(actual, expected, atol=3e-5, rtol=3e-5)
        address = tuple(t.data_ptr() for pair in cache.previous for t in pair)
        assert pointers.setdefault(tuple(active), address) == address
        work.append(ids.numel())
        return actual
    monkeypatch.setattr(writer, "decode_step", observe)
    assert sample_tokens(writer.sample, memory, padding, [128] * 8, labels) == sources
    assert 8 + sum(work) == sum(map(len, labels)) and len(pointers) == 2
    assert writer.decoded_tokens == sum(map(len, labels))
    assert writer.decoder_steps == max(map(len, labels))
    ids = torch.tensor([[BOS, *row[:3]] for row in labels])
    writer(ids, memory.requires_grad_(), padding).sum().backward()
    assert memory.grad.abs().sum() > 0 and writer.layers[0].self_qkv.weight.grad.abs().sum() > 0
    assert writer.decoded_tokens == sum(map(len, labels))
    assert writer.decoder_steps == max(map(len, labels))


def test_live_masks_match_typed_prefixes_and_validate_destination():
    import json
    from oeis_learn import _native
    from oeis_learn.writer import PAD

    short = "(program (return $index))"
    long = ("(program (local $b0 bigint) (set $b0 (param.get p0)) "
            "(return (add (get $b0) (param.get p0))))")
    rows = [json.loads(_native.tokens(s)) for s in (short, long, short)]
    budgets = [4, 128, 4]
    batch = _native.GrammarBatch(budgets)
    width = len(_native.vocabulary())
    storage = memoryview(bytearray([255]) * (3 * width))
    for i in range(max(map(len, rows))):
        live = [j for j, row in enumerate(rows) if i < len(row)]
        view = storage[:len(live) * width]
        batch.fill_live_masks(view)
        for index, j in enumerate(live):
            for token in range(width):
                probe = _native.GrammarBatch([budgets[j]])
                for earlier in rows[j][:i]:
                    probe.step([earlier])
                try:
                    probe.step([token])
                except ValueError:
                    legal = False
                else:
                    legal = True
                assert bool(view[index * width + token]) == legal
        batch.step([row[i] if i < len(row) else PAD for row in rows])
    batch.fill_live_masks(bytearray())
    assert [json.loads(_native.tokens(program)) for program in batch.finish()] == rows

    batch = _native.GrammarBatch([4])
    for bad in (bytearray(width - 1), bytearray(width + 1), memoryview(bytearray(2 * width))[::2]):
        with pytest.raises(ValueError, match="live row"):
            batch.fill_live_masks(bad)
    with pytest.raises(BufferError):
        batch.fill_live_masks(bytes(width))
    with pytest.raises(ValueError):
        batch.step([PAD])


def test_native_render_batch_replays_raw_history_and_rejects_partial_batches():
    from oeis_learn import _native

    vocabulary = _native.vocabulary()
    rows = [[vocabulary.index(word) for word in source.split()] for source in (
        "body return index eos",
        "ctrl_local big_local bool_local body return add new_slot slot use eos",
    )]
    budgets = [4, 128]
    expected = []
    for budget, row in zip(budgets, rows, strict=True):
        grammar = _native.GrammarBatch([budget])
        assert grammar.minimums() == [4]
        for token in row:
            grammar.step([token])
        assert grammar.minimums() == [0]
        expected.extend(grammar.finish())
    assert _native.render_batch(budgets, rows) == expected
    for incomplete in (rows[1][:-1], rows[1] + [0], [len(vocabulary)], [1]):
        with pytest.raises(ValueError, match="row 1"):
            _native.render_batch(budgets, [rows[0], incomplete])
    with pytest.raises(ValueError, match="batch size"):
        _native.render_batch(budgets, rows[:1])


def test_resume_preserves_mixed_width_updates():
    import json
    import random
    from copy import deepcopy

    from fixtures.learner import same_checkpoint_value
    from oeis_learn import _native
    from oeis_learn.learning import Learner

    class Examples:
        revision = "fixture"
        examples = 32

        def __init__(self):
            self.labels = []

        def sample_examples(self, rng, size):
            for i in range(size):
                n = rng.randrange(20)
                target = json.loads(
                    _native.tokens(
                        "(program (return $index))"
                        if i % 2
                        else "(program (return (add (int 1) $index)))"
                    )
                )
                terms = [(str(x - 3), str((-123456789) ** x)) for x in range(n + 1)]
                yield str(n), (terms, target, i / (i + 4))

        def sample_batch(self, rng, sizes, version):
            draws = [draw for size in sizes for draw in self.sample_examples(rng, size)]
            self.labels.extend(row[1] for _, row in draws)
            return [entry for entry, _ in draws], draws

        def apply(self, sampled, version, step):
            assert sampled
            step()
            return True

    with torch.random.fork_rng():
        torch.manual_seed(731)
        learner = Learner(torch.device("cpu"))
        rng = random.Random(731)
        learner.update(Examples(), rng, (8,))
        state = deepcopy(learner.capture())
        draw = rng.getstate()
        saved = torch.random.get_rng_state()

        def continued(model):
            torch.random.set_rng_state(saved)
            rng.setstate(draw)
            steps = []
            for sizes in ((8, 8), (8, 8, 8, 8)):
                examples = Examples()
                model.update(examples, rng, sizes)
                steps.append((examples.labels, rng.getstate(), torch.random.get_rng_state()))
                steps.append([t.grad.detach().clone() for t in model.parameters])
            return steps, model.capture()

        expected = continued(learner)
        other = Learner(torch.device("cpu"))
        other.restore(state, trained=True)
        actual = continued(other)

        assert same_checkpoint_value(expected, actual)
        actual[0][-1][0].view(-1)[0] += 1
        assert not torch.equal(expected[0][-1][0], actual[0][-1][0])


def test_related_raw_mean_includes_eos_excludes_bos_padding_and_rejects_illegal_tokens():
    import json

    from oeis_learn import _native
    from oeis_learn.learning import Learner, related_log_probabilities, targets
    from oeis_learn.writer import EOS, PAD

    with torch.random.fork_rng():
        torch.manual_seed(199)
        learner = Learner("cpu")
    prompt = dict(entry="A000001", revision="fixture", terms=[("0", "7"), ("1", "13")])
    rows = [json.loads(_native.tokens(program)) for program in (
        "(program (return $index))", "(program (return (add $index (param.get p0))))")]
    with torch.no_grad():
        memory, mask = learner.encode([prompt])
        scores = related_log_probabilities(learner, prompt, rows)
        expected = []
        for row in rows:
            inputs = targets([row], "cpu")[0]
            assert inputs[0, 0] == BOS and row[-1] == EOS
            logits = learner.writer(inputs, memory, mask)[0].log_softmax(-1)
            expected.append(sum(logits[t, tok].item() for t, tok in enumerate(row)) / len(row))
        assert scores == pytest.approx(expected, abs=2e-5)
        for impossible in ([PAD], [BOS, EOS], rows[0][:-1], rows[0] + [EOS], [EOS]):
            with pytest.raises(ValueError):
                related_log_probabilities(learner, prompt, [impossible])


def test_related_scores_pin_one_version_and_mask_prompt_padding():
    from oeis_learn.learning import Learner
    from oeis_learn.related import LearnedScores

    with torch.random.fork_rng():
        torch.manual_seed(196)
        learner = Learner("cpu")
    a = dict(entry="A000001", revision="fixture", terms=[("0", "-7")])
    b = dict(entry="A000002", revision="fixture", terms=[("0", "3"), ("1", "9")])
    current = LearnedScores(learner)
    scores = current.cosine(a, [a, b])
    assert scores[0] == pytest.approx(1, abs=1e-6)
    x, y = [learner.encode([p])[0][0].mean(0) for p in (a, b)]
    assert scores[1] == pytest.approx(torch.cosine_similarity(x, y, dim=0).item(), abs=2e-5)
    with torch.no_grad():
        learner.parameters[0].add_(0.01)
    with pytest.raises(ValueError, match="stale"):
        current.cosine(a, [b])
    refreshed = LearnedScores(learner)
    assert current.version < refreshed.version
    assert refreshed.cosine(a, [a])[0] == pytest.approx(1, abs=1e-6)
    learner.invalidate()
    with pytest.raises(ValueError, match="stale"):
        refreshed.writer(a, ["(program (return $index))"])
