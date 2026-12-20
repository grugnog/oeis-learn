"""Helpers for exercising the learner and comparing saved state."""

import json
import subprocess


def command(*args, ok=True):
    proc = subprocess.run(
        ["oeis-learn", *map(str, args)], text=True, capture_output=True
    )
    if ok:
        assert proc.returncode == 0, proc.stderr
    return proc


def sample_tokens(sample, memory, padding, budgets, labels):
    """Force legal draws through the ordinary decoder, including rows that finish early."""
    from unittest.mock import patch
    import torch

    step = 0
    def draw(probabilities, count):
        nonlocal step
        ids = [row[step] for row in labels if step < len(row)]
        step += 1
        tokens = torch.tensor(ids, device=probabilities.device).view(-1, 1)
        assert count == 1 and probabilities.gather(1, tokens).gt(0).all()
        return tokens

    with patch.object(torch, "multinomial", draw):
        return sample(memory, padding, budgets)


def training_signature(run):
    """Observe actual upcoming draws without advancing the persisted stream."""
    import copy
    rng = copy.deepcopy(run.learning_rng)
    archive = run.archive
    return (list(archive.entry_ids), copy.deepcopy(archive.training_rows),
            {key: rank[:-1] for key, rank in archive.representatives.items()},
            [list(archive.sample_examples(rng, 2)) for _ in range(6)], rng.getstate())


def admit_identity(run, aid):
    from oeis_learn import _native
    from oeis_learn.rewrite import review
    prompt = json.loads(run.reader.prompt(aid))
    source = "(program (return $index))"
    package = json.loads(_native.frozen_package(source, []))
    run.verified(review(run.reader, prompt, source, [], package, _native.guest_bytes()))


def same_checkpoint_value(left, right):
    """Compare optimizer and RNG tensors as well as nested search state."""
    import torch
    if type(left) is not type(right):
        return False
    if isinstance(left, torch.Tensor):
        return left.dtype == right.dtype and torch.equal(left, right)
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_checkpoint_value(left[k], right[k]) for k in left)
    if isinstance(left, (tuple, list)):
        return len(left) == len(right) and all(same_checkpoint_value(a, b) for a, b in zip(left, right))
    return left == right
