"""Frozen writer contracts for T083–T087. Run entirely on CPU."""
from copy import deepcopy
import hashlib
import json

import pytest
import torch

from assessment import collector, study
from oeis_learn import _native, encoder, learning


@pytest.fixture
def frozen(tmp_path):
    source = tmp_path / "live"
    source.mkdir()
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(41)
        learner = learning.Learner(torch.device("cpu"))
    saved = learner.capture()
    publication = dict(model_version=saved["version"], generation=52, run_id="r", catalog_revision="c")
    model = learning.compact_model(saved, publication)
    pin = dict(publication, compact_weights_sha256=learning.compact_weights_digest(model))
    path = source / "model-00000052.pt"
    torch.save(model, path)
    return path, pin


@pytest.fixture
def prompts():
    return [dict(entry="A000001", revision="c", terms=[("-1", "-5"), ("1", "7"), ("4", "12")]),
            dict(entry="A000002", revision="c", terms=[("0", "0")])]


def test_check_frozen_publication_and_tensor_identity(frozen):
    path, pin = frozen
    _, model, digest = collector.load_weights(path)
    assert digest == study.digest(path)
    study.check_model(model, pin)
    for key, value in (("generation", 51), ("catalog_revision", "other"), ("model_version", -1)):
        with pytest.raises(ValueError, match="publication"):
            study.check_model(model, dict(pin, **{key: value}))
    next(iter(model["encoder"].values())).add_(1)
    with pytest.raises(ValueError, match="tensor digest"):
        study.check_model(model, pin)


@torch.no_grad()
def test_fresh_feature_oracle_preserves_padding_and_fitter_prompts(frozen, prompts, monkeypatch):
    path, pin = frozen
    before = study.digest(path)
    learner, model, _ = collector.load_weights(path)
    original = deepcopy(prompts)
    calls = []
    features = _native.features

    def track(rows):
        calls.append(deepcopy(rows))
        return features(rows)

    monkeypatch.setattr(_native, "features", track)
    memory, padding = learner.encode(prompts)
    assert padding.tolist() == [[False, False, False], [False, True, True]]
    assert not memory[padding].count_nonzero()
    changed = deepcopy(prompts)
    changed[0]["terms"][0] = ("-1", "500")
    # Live caches key only on revision and entry. The study needs a fresh
    # encoding even when those keys are identical across prefix variants.
    fresh, pad2 = learner.encoder(encoder.features(changed, "cpu"))
    assert torch.equal(padding, pad2) and not fresh[pad2].count_nonzero()
    assert not torch.allclose(memory[0], fresh[0])
    torch.testing.assert_close(memory[1], fresh[1])
    assert calls == [[p["terms"] for p in batch] for batch in (prompts, changed)]
    assert prompts == original
    study.check_model(model, pin)
    assert study.digest(path) == before and list(path.parent.iterdir()) == [path]
    with pytest.raises(ValueError, match="overlaps"):
        study.output_root(path.parent / "report", [path.parent])


def prompt_digest(prompt):
    return hashlib.sha256(json.dumps(prompt, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def check_pair(reference, arm):
    """Independent oracle for per-draw traces from the offline evaluator."""
    def schedule(rows):
        return [(r["entry"], r["draw"], r["seed"], r["budget"], r["model"], r["catalog"],
                 r["prompt_digest"]) for r in rows]
    assert schedule(reference) == schedule(arm)
    assert len({r["seed"] for r in arm}) == len(arm)
    for row in arm:
        assert prompt_digest(row["fitter_input"]) == row["prompt_digest"]
        assert row["credited"] == (row["origin"] == "model" and row["independent_qualification"])


def test_paired_budget_and_seeds_ignore_decode_length(prompts):
    p = prompts[0]
    intact = [dict(entry=p["entry"], draw=i, seed=4052+i, budget=24, model="sha", catalog="c",
                   prompt_digest=prompt_digest(p), fitter_input=p, origin="model", tokens_correct=True,
                   decoded=4, independent_qualification=False, credited=False) for i in range(3)]
    masked = [dict(r, decoded=n) for r, n in zip(intact, [14, 6, 23])]
    check_pair(intact, masked)
    for change in (dict(seed=99), dict(budget=25), dict(model="other"), dict(catalog="other"),
                   dict(fitter_input=dict(p, terms=[])), dict(credited=True),
                   dict(origin="rewrite", independent_qualification=True, credited=True)):
        with pytest.raises(AssertionError):
            check_pair(intact, [dict(masked[0], **change), *masked[1:]])
    with pytest.raises(AssertionError):
        check_pair(intact, masked[:-1])


def test_perfect_teacher_forcing_is_not_a_solution(frozen, prompts, monkeypatch):
    path, _ = frozen
    learner, _, _ = collector.load_weights(path)
    tokens = json.loads(_native.tokens("(program (return $index))"))

    def perfect(*args):
        return torch.nn.functional.one_hot(torch.tensor([tokens]), len(learning.VOCAB)).float()*100

    monkeypatch.setattr(learner.writer, "forward", perfect)
    score = collector.fixed_score(learner, "c", dict(entry=prompts[0]["entry"],
                                                     visible=prompts[0]["terms"], tokens=tokens))
    assert score["correct"] == score["tokens"]
    assert not score.get("solutions") and not score.get("qualified")


@torch.no_grad()
def test_draw_replay_after_a_masked_draw_leaves_live_state_untouched(frozen, prompts, monkeypatch):
    """Use a projection hook as an independent all-chunks-zero reference."""
    path, pin = frozen
    learner, _, _ = collector.load_weights(path)
    original = deepcopy(prompts)
    digest = study.digest(path)
    calls = []
    features = _native.features

    def tracked(terms):
        calls.append(deepcopy(terms))
        return features(terms)

    def hide_chunks(module, args):
        projected = args[0].clone()
        projected[..., :-6] = 0  # preserve signs and sizes
        return (projected,)

    def arm(mask, burn):
        handle = learner.encoder.chunk_projection.register_forward_pre_hook(hide_chunks) if mask else None
        try:
            memory, padding = learner.encoder(encoder.features(prompts, "cpu"))
            proposals = []
            for draw in range(2):
                # Include an extra random consumption in the first trial. The
                # second must start on its own stream regardless of the mask.
                torch.manual_seed(4052 + draw)
                proposals.append(learner.writer.sample(memory, padding, [24, 24]))
                if draw == 0:
                    torch.rand(burn)
            return memory, padding, proposals
        finally:
            if handle:
                handle.remove()

    monkeypatch.setattr(_native, "features", tracked)
    with torch.random.fork_rng(devices=[]):
        intact, pad, first = arm(False, 0)
        hidden, masked_pad, _ = arm(True, 97)
        again, _, repeat = arm(False, 93)
    assert first == repeat and torch.equal(intact, again)
    assert torch.equal(pad, masked_pad) and not hidden[pad].count_nonzero()
    assert not torch.allclose(intact, hidden)
    assert calls == [[p["terms"] for p in original]]*3
    assert prompts == original and not learner.prepared and not learner.memories
    assert learning.compact_weights_digest(learner.capture()) == pin["compact_weights_sha256"]
    assert study.digest(path) == digest and list(path.parent.iterdir()) == [path]
