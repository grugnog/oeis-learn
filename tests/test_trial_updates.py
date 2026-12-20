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


def test_update_evidence_binds_all_fields_and_portable_copy(tmp_path):
    from assessment.trial_checks import update_evidence
    from assessment.trial_metrics import PARITY

    model = Learner(torch.device("cpu"))
    initial = deepcopy(model.capture())
    a = update_evidence(initial, torch.device("cpu"), private=tmp_path)
    b = update_evidence(initial, torch.device("cpu"))
    assert a == b and set(a) == set(PARITY)
    assert digest(json.loads((tmp_path / f"{a['draws']}.json").read_bytes())) == a["draws"]
    for k in a:
        assert a != dict(b, **{k: "a" * 64})


def test_writer_drift_with_identical_programs_is_located_privately(tmp_path, monkeypatch):
    from assessment.trial_checks import update_evidence
    from assessment.trial_review import writer_case
    from assessment.trial_workstation import attempt_path
    from oeis_learn.writer import Writer

    device = torch.device("cpu")
    model = Learner(device)
    initial = deepcopy(model.capture())
    before = digest(initial)
    prompts = [dict(entry=f"private-{i}", revision="private", terms=[["-2", str(i)]]) for i in range(64)]
    sample = Writer.sample
    draw = Writer.draw_token
    saved = torch.get_rng_state()
    python_state = random.getstate()

    def run(fault):
        calls = []
        restore = None
        injected = False

        def perturb(writer, probabilities, trace):
            nonlocal restore, injected
            if restore is not None:
                torch.set_rng_state(restore)
                restore = None
            change = fault and writer.version == initial["version"] + 2 and not injected
            if change and fault == "probabilities":
                # Change a legal weight by one representable step before sampling.
                p = probabilities[0, probabilities[0].argmax()]
                p.copy_(torch.nextafter(p, torch.zeros_like(p)))
            selected = draw(writer, probabilities, trace)
            if change:
                injected = True
                if fault == "post_rng":
                    # Consume an extra draw, then undo it before the next choice.
                    # Even the end-of-program generator state will still match.
                    restore = torch.get_rng_state()
                    torch.rand(1)
            return selected

        def record(writer, memory, padding, budgets):
            start = torch.get_rng_state()
            result = sample(writer, memory, padding, budgets)
            calls.append(
                (writer.version, len(budgets), digest(start), result, digest(torch.get_rng_state()))
            )
            return result

        row = dict(name=fault or "control", attempt=1)
        private = attempt_path(tmp_path, row) / "result"
        with monkeypatch.context() as patch:
            patch.setattr(Writer, "sample", record)
            patch.setattr(Writer, "draw_token", perturb)
            parity = update_evidence(initial, device, prompts=prompts, private=private)
        assert injected == bool(fault)
        assert torch.equal(saved, torch.get_rng_state()) and python_state == random.getstate()
        assert before == digest(initial)
        row["metrics"] = dict(parity=parity)
        assert "private" not in json.dumps(row)
        return calls, row

    calls, control = run(None)
    assert [version - initial["version"] for version, *_ in calls] == [0, 1, 1, 1, 2, 3]
    assert {n for _, n, *_ in calls} >= {1, 7, 64}
    assert calls[2] == calls[3]  # Uninterrupted and restored next draw.
    assert all(calls[a][-1] == calls[b][2] for a, b in ((0, 1), (1, 2), (3, 4), (4, 5)))
    assert writer_case([control, control]) is None
    for fault in ("probabilities", "post_rng"):
        changed, candidate = run(fault)
        assert calls == changed
        a, b = [r["metrics"]["parity"] for r in (control, candidate)]
        assert {k for k in a if a[k] != b[k]} == {"draws"}
        case = writer_case([control, candidate], tmp_path)
        assert case == writer_case([control, candidate]) == digest([a["draws"], b["draws"]])
        detail = json.loads((tmp_path / "writer" / f"{case}.json").read_text())
        assert fault in detail["field"]
