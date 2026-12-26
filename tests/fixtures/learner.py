"""Helpers for exercising the learner and comparing saved state."""

import subprocess

from .drivers import open_groups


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
    """Forecast through normal versioned samples on a private image."""
    import copy
    from contextlib import closing

    from oeis_learn import _native
    from oeis_learn.training_snapshot import CurrentTraining

    rng = copy.deepcopy(run.learning_rng)
    live = run.archive.view
    with closing(_native.Store(":memory:")) as db:
        db.restore_from(run.archive.db)
        view = CurrentTraining(db, live._snapshot, live._epoch, live.generation)
        assert view.support == live.support and view.entry_ids == live.entry_ids
        assert view.examples == live.examples
        draws = [view.sample_batch(rng, (2,), run.writer.version)[1] for _ in range(6)] if view.entry_ids else []
    return (list(live.entry_ids), copy.deepcopy(live.examples), live.support.copy(), draws, rng.getstate())


def admit_identity(run, aid):
    """Publish one fixture receipt without touching another entry's training rows."""
    from contextlib import closing
    from oeis_learn import attribution, matching, publication, qualification
    from oeis_learn.tested import TestedStore
    from .publication import IDENTITY

    archive = run.archive
    batch = matching.FittedBatch(archive.index, archive.snapshot, rules=[])
    batch.register(run="fixture/" + aid, cursor=1, entry=aid, origin=attribution.origin("model"),
                   model_version=run.writer.version, solver="fast", policy="fixed", rng_ref="fixture",
                   structure=IDENTITY, assignment=[])
    group, = open_groups(batch)
    assert group.advance(256)["complete"]
    assert aid in group.recipients
    group.recipients = (aid,)
    with closing(TestedStore(archive.root / "fixture.sqlite")) as cache:
        verifier = qualification.OriginalVerifier(archive.catalog, archive.snapshot, cache)
        check = verifier.start(group)
        delta = check.advance(256)
        assert not delta["pending"]
    assert delta["checks"][aid]["eligible"]
    archive.publisher.publish(publication.prepare(group, delta["checks"], epoch=archive.publisher.epoch))
    archive.refresh()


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
