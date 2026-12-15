import pytest
import torch

from assessment.replay_sampler import ReplayDifference, check_grammar, replay_difference
from oeis_learn import _native
from oeis_learn.device_grammar import DeviceGrammar
from oeis_learn.writer import VOCAB


def test_all_budgets_and_families_match_the_native_writer():
    report = check_grammar("cpu")
    assert report["budgets"] == list(range(4, 129))
    assert report["tokens"] == VOCAB[2:]
    assert report["advanced"] == VOCAB[2:]
    assert report["exact_four"] and report["exact_128"]
    assert report["probabilities_checked"] == 37 * report["prefixes"]


@pytest.mark.parametrize("budget,prefix,forbidden", [
    (4, [], "pad"),
    (4, [], "bos"),
    (4, [], -1),
    (4, [], 37),
    (4, ["body", "return"], "add"),
    (8, ["big_local", "body", "return", "get"], "next"),
    (128, ["ctrl_local", "body", "loop", "use", "ctrl0"], "set_ctrl"),
    (128, ["ctrl_local", "body", "loop", "use", "ctrl0"], "loop"),
])
def test_illegal_choice_flags_without_advancing(budget, prefix, forbidden):
    token = VOCAB.index(forbidden) if isinstance(forbidden, str) else forbidden
    native = _native.GrammarBatch([budget])
    grammar = DeviceGrammar([budget], "cpu")
    original = torch.arange(1)
    for step, word in enumerate(prefix):
        choice = VOCAB.index(word)
        native.step([choice])
        grammar.advance(original, grammar.options(original), torch.tensor([choice]), step)
    minimum = native.minimums()
    state = grammar.options(original)
    history = grammar.history.clone()
    with pytest.raises((ValueError, OverflowError)):
        native.step([token])
    grammar.advance(original, state, torch.tensor([token]), len(prefix))
    assert torch.equal(grammar.options(original).state, state.state)
    assert torch.equal(grammar.history, history)
    assert grammar.status(original).tolist() == [[minimum[0], 1]]


def test_reproduces_a_missing_option_even_when_the_selected_token_agrees():
    with pytest.raises(ReplayDifference) as result:
        check_grammar("cpu", omit_choice=True)
    receipt = result.value.receipt
    assert receipt["budget"] == 4
    assert receipt["prefix"] == [VOCAB.index("body"), VOCAB.index("return")]
    assert receipt["selected"] == VOCAB.index("index")
    assert receipt["expected"][VOCAB.index("one")] and not receipt["actual"][VOCAB.index("one")]
    assert replay_difference(receipt, "cpu") == receipt
