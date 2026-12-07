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


def test_one_command_passes_selected_options_and_keeps_every_arm_on_a_private_copy(tmp_path, monkeypatch):
    from argparse import Namespace
    from types import SimpleNamespace
    import json
    import subprocess
    import sys
    from assessment.collector import file_digest, read, save

    script = runpy.run_path(str(ROOT / "scripts/trial-g95-opportunities.py"))
    data, state, catalog, out = (tmp_path / s for s in ("inputs", "state", "catalog", "out"))
    for path in (data / "db", state, catalog, out):
        path.mkdir(parents=True)
    (state / "writer.lock").touch()
    pub = dict(run_id="fixture", checkpoint_digest="saved")
    save(data / "publication.json", dict(publication=pub))
    for s in ("model.pt", "training.json", "inputs-hip.pt", "inputs-cpu.pt", "db/archive.sqlite"):
        (data / s).touch()
    save(tmp_path / "input-digests.json", {str(p.relative_to(data)): file_digest(p)
                                          for p in data.rglob("*") if p.is_file()})
    monkeypatch.setenv("OEIS_RENDER_NODE", str(tmp_path))
    copies, observed = [], []
    def snapshot(source, dest):
        assert source == state and dest != state and not dest.is_relative_to(state)
        copies.append(dest)
    def roofline(*args):
        assert args[0] == sys.executable
        save(out / "oeis-roofline-test/manifest.json", dict(complete=True))
    profile = SimpleNamespace(output=lambda *args: "new", run=roofline, snapshot=snapshot,
                              mount=lambda *args: [], status=lambda *args: pub,
                              verify_ending_bundle=lambda *args: dict(sha256="saved"))
    driver = script["workstation"]
    monkeypatch.setattr(runpy, "run_path", lambda path: {"profile": profile, "images_for": lambda *a: dict(A="old", B="new")})
    def podman(cmd, **kwargs):
        action, opts, dest = cmd[-3], json.loads(cmd[-2]), out / Path(cmd[-1]).name
        if action in ("training", "decoder"):
            arm = opts["model_arm"]
            if not opts["verify"]:
                row = dict(primary=8 if arm == "B" else 10, totals=dict(ordinary_tokens=1))
            elif action == "decoder":
                row = dict(receipts={"hip": "same"})
            else:
                item = dict(loss=1, draws="d", draw_rng="g", rng="g")
                row = [dict(item, differences={"weights": dict(close=True, exact=False),
                                               "gradients": dict(close=True, exact=True)})]
        elif action == "archive":
            row = [100, {}, {"draws": "d"}]
        elif action == "lifecycle":
            save(out / "probes.json", {"checker": list(range(40))})
            row = dict(ending="saved")
        elif action == "matching":
            row = dict(primary={"terms": 10, "none": 14, "indices": 8}[opts["mode"]],
                       audits=1, verdicts="v", answers="a")
        else:
            assert action == "ordinary" and "OMP_NUM_THREADS=1" not in cmd
            observed.append((cmd[cmd.index("--entrypoint") + 2], opts["options"]))
            row = dict(opening="saved", settings={}, delta=dict(failures=0),
                       submissions_per_second=100 if not opts["options"] else 104)
        save(dest, row)
    monkeypatch.setattr(subprocess, "run", podman)
    args = Namespace(inputs=data, state=state, catalog=catalog, capture_seconds=1, live_seconds=1, focused_only=False)
    assert driver(args, out)
    assert len(set(copies)) == 3
    assert observed == [("new", {}), ("new", {"decoder": True, "cache": "indices"})]
    assert read(out / "results.json")["ordinary"]["clears_two_percent"]


def test_matching_replay_separates_checker_caches_and_verifies_live_results(catalog, tmp_path, monkeypatch):
    import json
    from assessment import g95_opportunities as trial
    from assessment.collector import fingerprint, save
    from oeis_learn import _native
    from oeis_learn.matching import prepare_index

    root = catalog({"A000001": [(i, i) for i in range(8)], "A000002": [(i, 0) for i in range(8)]})
    reader = _native.CatalogReader(str(root))
    path, _ = prepare_index(str(root), tmp_path, reader.revision, lambda: False)
    program = "(program (return $index))"
    fit = dict(structure=program, assignment=[], ground=program)
    rows = []
    for i in range(36):
        entry = "A000001" if i % 2 else "A000002"
        terms = json.loads(reader.prompt(entry))["terms"]
        live = json.loads(reader.indexed_visible(path, entry, program, terms, i, i+1))
        rows.append(dict(entry=entry, terms=terms, cursor=i, serial=i+1, fit=fit, result=fingerprint(live)))
    save(tmp_path / "probes.json", dict(first=rows, second=list(reversed(rows))))
    for key, value in (("STATE", tmp_path), ("OUT", tmp_path), ("CATALOG", root)):
        monkeypatch.setattr(trial, key, value)
    checks = []
    for mode, count in (("terms", 4), ("none", 72), ("indices", 2)):
        r = trial.replay_matching(mode, True)
        assert r["evaluations"] == count and r["steady_probes"] == 8 and r["audits"] > 0
        checks.append((r["answers"], r["verdicts"]))
    assert checks[0] == checks[1] == checks[2]
