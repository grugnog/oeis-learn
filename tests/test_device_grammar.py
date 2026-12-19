import json

import pytest
import torch

from assessment.replay_sampler import FORBIDDEN, ReplayDifference, check_forbidden, check_grammar, replay_difference
from oeis_learn.device_grammar import DeviceGrammar
from oeis_learn.writer import VOCAB


def test_all_budgets_and_families_match_the_native_writer():
    report = check_grammar("cpu")
    assert report["budgets"] == list(range(4, 129))
    assert report["tokens"] == VOCAB[2:]
    assert report["advanced"] == VOCAB[2:]
    assert report["exact_four"] and report["exact_128"]
    assert report["probabilities_checked"] == 37 * report["prefixes"]
    assert report["rejections"] == {name: 1 for name, *_ in FORBIDDEN}


def test_illegal_transition_probe_detects_a_modified_stack():
    class WritesStack(DeviceGrammar):
        def advance(self, rows, options, tokens, step):
            super().advance(rows, options, tokens, step)
            self.stack[rows, 0] ^= self.fault[rows]

    with pytest.raises(ValueError, match="forbidden case pad"):
        check_forbidden("cpu", WritesStack)


def test_round_trips_a_transition_failure_before_prefix_mutation():
    class RejectsFirst(DeviceGrammar):
        def advance(self, rows, options, tokens, step):
            super().advance(rows, options, torch.zeros_like(tokens) if step == 0 else tokens, step)

    with pytest.raises(ReplayDifference) as result:
        check_grammar("cpu", factory=RejectsFirst, model_identity={"id": "frozen"})
    receipt = json.loads(json.dumps(result.value.receipt))
    assert receipt["phase"] == "transition"
    assert receipt["prefix"] == []
    assert receipt["remaining"] == 4
    assert receipt["expected_status"] == [3, 0] and receipt["actual_status"] == [4, 1]
    assert receipt["rng_state"] and receipt["scores"] and receipt["selected"] == VOCAB.index("body")
    assert replay_difference(receipt, "cpu", factory=RejectsFirst) == receipt


def test_reproduces_a_missing_option_even_when_the_selected_token_agrees():
    with pytest.raises(ReplayDifference) as result:
        check_grammar("cpu", omit_choice=True)
    receipt = result.value.receipt
    assert receipt["budget"] == 4
    assert receipt["prefix"] == [VOCAB.index("body"), VOCAB.index("return")]
    assert receipt["selected"] == VOCAB.index("index")
    assert receipt["expected"][VOCAB.index("one")] and not receipt["actual"][VOCAB.index("one")]
    assert replay_difference(receipt, "cpu") == receipt


def test_replays_a_nonzero_row_fault_only_present_after_compaction():
    class CompactionFault(DeviceGrammar):
        def advance(self, rows, options, tokens, step):
            if 1 < rows.numel() < self.history.size(0):
                tokens = tokens.clone()
                tokens[1] = 0
            super().advance(rows, options, tokens, step)

    with pytest.raises(ReplayDifference) as result:
        check_grammar("cpu", factory=CompactionFault)
    receipt = json.loads(json.dumps(result.value.receipt))
    assert receipt["phase"] == "transition" and receipt["row"] != 0
    assert 1 < len(receipt["live_rows"]) < 64
    assert replay_difference(receipt, "cpu", factory=CompactionFault) == receipt
    with pytest.raises(ValueError, match="no longer reproduces"):
        replay_difference(receipt, "cpu")


def test_tensor_compilation_is_optional_and_shares_the_same_operations(monkeypatch):
    seen = []

    def compile_op(fn, *, backend, fullgraph, dynamic):
        assert backend == "test" and fullgraph and dynamic
        seen.append(fn)
        return fn

    monkeypatch.setattr(torch, "compile", compile_op)
    plain = DeviceGrammar([4, 5], "cpu")
    assert not seen
    compiled = DeviceGrammar([4, 5], "cpu", compiler="test")
    assert seen == [plain.mask_fn, plain.step_fn]
    rows = torch.arange(2)
    for grammar in (plain, compiled):
        grammar.advance(rows, grammar.options(rows), torch.full((2,), VOCAB.index("body")), 0)
        assert grammar.boundary(rows).tolist() == [[3, 0], [3, 0]]
        with pytest.raises(ValueError, match="different active rows"):
            grammar.boundary(rows.flip(0))
    assert torch.equal(plain.state, compiled.state)
