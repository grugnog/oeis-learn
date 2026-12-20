"""Reconstruction must agree after the next step, beyond identical forward logits."""

import json
import random
from copy import deepcopy

import torch

from assessment.trial_records import digest
from oeis_learn import _native
from oeis_learn.learning import Learner


def test_multiple_exact_mixed_width_updates():
    class Examples:
        revision = "fixture"
        examples = 32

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
                yield str(n), (terms, target, i * 20)

    with torch.random.fork_rng():
        torch.manual_seed(731)
        l = Learner(torch.device("cpu"))
        rng = random.Random(731)
        l.update(Examples(), rng, (8,))
        state = deepcopy(l.capture())
        draw = rng.getstate()
        saved = torch.random.get_rng_state()

        def continued(model):
            torch.random.set_rng_state(saved)
            rng.setstate(draw)
            steps = []
            for sizes in ((8, 8), (8, 8, 8, 8)):
                labels = []
                model.update(Examples(), rng, sizes, observe=labels.append)
                steps.append(digest([labels, rng.getstate(), torch.random.get_rng_state()]))
                steps.append([t.grad.detach().clone() for t in model.parameters])
            return steps, model.capture()

        expected = continued(l)
        other = Learner(torch.device("cpu"))
        other.restore(state, trained=True)
        actual = continued(other)
        from conftest import same_checkpoint_value

        assert same_checkpoint_value(expected, actual)
        actual[0][-1][0].view(-1)[0] += 1
        assert not torch.equal(expected[0][-1][0], actual[0][-1][0])


def test_update_evidence_binds_all_fields_and_portable_copy():
    from assessment.trial_checks import update_evidence
    from assessment.trial_metrics import PARITY

    model = Learner(torch.device("cpu"))
    initial = deepcopy(model.capture())
    a = update_evidence(initial, torch.device("cpu"))
    b = update_evidence(initial, torch.device("cpu"))
    assert a == b and set(a) == set(PARITY)
    for k in a:
        assert a != dict(b, **{k: "a" * 64})
