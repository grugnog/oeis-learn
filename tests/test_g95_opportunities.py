from pathlib import Path
import runpy

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_counter_smoke_selects_observed_one_row_tail():
    select = runpy.run_path(str(ROOT / "scripts/profile-roofline.py"))["select_shapes"]
    tail = dict(phase="decoder_tail", shape=[1, 1, 64], weight=[64, 64], flops=8192, calls=3)
    prefill = dict(tail, shape=[64, 20, 64], calls=1, flops=2_000_000)
    assert select([prefill, tail]) == [tail, prefill]
    with pytest.raises(ValueError, match="one-row"):
        select([prefill])


def test_training_screen_requires_matching_rng_and_records_drift():
    script = runpy.run_path(str(ROOT / "scripts/trial-g95-opportunities.py"))
    a = dict(loss=1.0, rng="r", draws="d", draw_rng="d2")
    b = dict(a, differences={k: dict(close=True, exact=False) for k in ("weights", "gradients")})
    assert script["training_check"]([a], [b])
    with pytest.raises(ValueError, match="RNG"):
        script["training_check"]([a], [dict(b, draw_rng="changed")])
    assert script["comparison"]([101, 95, 96, 100])["advance"]
    assert not script["comparison"]([101, 99, 101, 100])["advance"]


def test_projected_targets_match_weighted_objective_and_derivatives():
    from copy import deepcopy
    import torch
    from oeis_learn.learning import targets, training_loss
    from oeis_learn.writer import Writer, PAD, EOS

    torch.manual_seed(23)
    writer = Writer()
    other = deepcopy(writer)
    rows = [[EOS], [4, PAD, 5, EOS], [5, EOS]]
    inputs, labels = targets(rows, "cpu")
    memory = torch.randn(3, 5, 64)
    padding = torch.zeros(3, 5, dtype=torch.bool)
    weights = torch.tensor([1.0, 0.1, 0.7])
    actual = []
    for module, compact in ((writer, False), (other, True)):
        x = memory.detach().requires_grad_()
        loss = training_loss(module, inputs, x, padding, labels, rows, weights, real_targets=compact)
        loss.backward()
        actual.append((loss, x.grad, *(p.grad for p in module.parameters())))
    for a, b in zip(*actual, strict=True):
        torch.testing.assert_close(a, b, rtol=1e-4, atol=2e-5)


def test_private_lifecycle_and_checkpoint_round_trip(catalog, tmp_path, monkeypatch):
    from assessment import g95_opportunities as trial
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(8)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", fast_workers=1, solver_workers=1, check_workers=1, seed=35,
             discovery_policy="trial", cross_target_matching=True) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    for key, path in (("STATE", state), ("CATALOG", root), ("OUT", tmp_path)):
        monkeypatch.setattr(trial, key, path)
    result = trial.lifecycle(0, device="cpu")
    assert result["resumed_draw"] and result["next_draw"] and result["membership"]
    assert result["ending"] != result["opening"]
    assert result["field_costs"]["pending_search.parents"]["bytes"] > 0
    assert result["serialization"]["shared"]["bytes"] > 0
