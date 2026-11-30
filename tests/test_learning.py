import json

import pytest
import torch

from oeis_learn import _native
from oeis_learn.learning import targets, token_loss
from oeis_learn.run import Run
from oeis_learn.writer import BOS, EOS, PAD


def test_only_verified_identity_updates_both_halves(catalog, tmp_path, monkeypatch):
    pairs = [(i, i) for i in range(-3, 97)]
    root = catalog({"A000001": pairs})
    state = tmp_path / "learner"
    with Run(root, state, "cpu", seed=22) as r:
        prompt = json.loads(r.reader.page("", 1))[0]["prompt"]
        with torch.no_grad():
            memory, pad = r.encode([prompt])
            _, cache = r.writer.prefill(torch.tensor([[BOS]]), memory, pad)
        before = [
            [p.clone().detach() for p in m.parameters()] for m in (r.encoder, r.writer)
        ]
        r.submit(prompt, "(program (return $index))")
        r.drain()
        assert len(r.archive.examples["A000001"]) == 1
        assert r.writer.version >= 1
        for initial, model in zip(before, (r.encoder, r.writer)):
            assert any(
                not torch.equal(p, q) for p, q in zip(initial, model.parameters())
            )
        with pytest.raises(ValueError, match="earlier"):
            r.writer.decode_step(torch.tensor([BOS]), cache)
        assert json.loads(_native.tokens("(program (return $index))")) in [
            v[1] for v in r.archive.examples["A000001"].values()
        ]
        proposed_at = []
        sample = r.writer.sample

        def observe(*args, **kw):
            proposed_at.append(r.writer.version)
            return sample(*args, **kw)

        monkeypatch.setattr(r.writer, "sample", observe)
        r.batch()
        assert proposed_at == [r.writer.version] or proposed_at[0] >= 1
        assert r.archive.generation == 0
        assert not list(state.glob("*.pt"))


def test_weight_padding_and_shared_structure():
    a = json.loads(_native.tokens("(program (return $index))"))
    b = json.loads(
        _native.tokens("(program (return (add (param.get p33) (param.get p33))))")
    )
    inputs, labels = targets([a, b], "cpu")
    assert inputs[0, 0] == BOS and labels[0, len(a) - 1] == EOS
    assert torch.all(labels[0, len(a) :] == PAD)
    logits = torch.randn(1, len(a), 40)
    full = token_loss(logits, labels[:1, : len(a)], torch.tensor([1.0]))
    short = token_loss(logits, labels[:1, : len(a)], torch.tensor([6 / 80]))
    torch.testing.assert_close(short, full * 0.075)
    assert b.count(_native.vocabulary().index("new_slot")) == 1
    assert b.count(_native.vocabulary().index("slot")) == 1


def test_encoder_only_update_expires_learned_memory(catalog, tmp_path):
    root = catalog({"A000001": [(i, 2 * i) for i in range(12)]})
    with Run(root, tmp_path / "state", "cpu", seed=2) as r, torch.no_grad():
        p = json.loads(r.reader.page("", 1))[0]["prompt"]
        first, pad = r.encode([p])
        _, cache = r.writer.prefill(torch.tensor([[BOS]]), first, pad)
        next(r.encoder.parameters()).add_(0.75)
        second, _ = r.encode([p])
        assert not torch.allclose(first, second)
        with pytest.raises(ValueError, match="earlier"):
            r.writer.decode_step(torch.tensor([BOS]), cache)

def test_preparation_survives_regrouping_and_model_updates(monkeypatch):
    from oeis_learn.learning import Learner

    learner = Learner(torch.device("cpu"))
    original = _native.features
    prepared = []

    def track(rows):
        prepared.extend(rows)
        return original(rows)

    monkeypatch.setattr(_native, "features", track)
    prompts = [dict(revision="r", entry=f"A{i:06d}", terms=[("0", str(i))]) for i in range(264)]
    for _ in range(2):
        for i in range(0, 264, 8):
            learner.encode(prompts[i:i+8])
    assert len(prepared) == len(learner.prepared) == 264
    assert len(learner.memories) <= 32
    learner.invalidate()
    assert not learner.memories
    learner.encoder(learner.inputs(prompts[::33]))[0].sum().backward()
    assert len(prepared) == 264
    learner.encode([dict(prompts[0], revision="new")])
    assert len(prepared) == 265

