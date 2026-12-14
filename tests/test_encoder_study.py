"""Frozen writer contracts for T083–T088. Run entirely on CPU."""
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


def panel_row(reader, entry, **extra):
    prompt = json.loads(reader.prompt(entry))
    source = json.loads(reader.qualification_window(entry, reader.revision, False))[0]
    return dict(entry=entry, family="linear", prompt_digest=prompt_digest(prompt),
                source_id=source, budgets=[16, 24], structure="(program (return $index))", **extra)


@pytest.fixture
def linear(catalog):
    path = catalog({f"A{i:06}": [(n, n) for n in range(-2, 28)] for i in range(1, 4)}, revision="c")
    return path, _native.CatalogReader(str(path))


def test_freeze_checks_identity_and_matches_on_pre_rewrite_difficulty(linear):
    from assessment.workstation_retention import freeze_panel

    _, reader = linear
    plain = "(program (return $index))"
    long = "(program (return (add $index (int 0))))"
    rows = [panel_row(reader, "A000001", original_structure=long),
            panel_row(reader, "A000002", original_structure=plain),
            panel_row(reader, "A000003")]
    pin = dict(run_id="r", generation=52, catalog_revision="c")
    cases = freeze_panel(rows, reader, pin, 34)
    assert [c["change"] for c in cases] == ["shortened", "unchanged", "unknown"]
    assert cases[0]["pair"] == cases[1]["pair"] and cases[0]["pair"] is not None
    assert cases[2]["pair"] is None
    assert cases[0]["difficulty"] == len(json.loads(_native.tokens(long)))
    assert cases[0]["prompt"]["terms"][0] == ["-2", "-2"]
    assert cases[0]["exposure"] == "unknown"
    for bad in (dict(prompt_digest="false"), dict(source_id="false"), dict(budgets=[3]),
                dict(budgets=[]), dict(family=""), dict(exposure="unseen")):
        with pytest.raises(ValueError):
            freeze_panel([dict(rows[0], **bad)], reader, pin, 34)
    with pytest.raises(ValueError):
        freeze_panel(rows+rows, reader, pin, 34)
    with pytest.raises(ValueError):
        freeze_panel(rows, reader, dict(pin, catalog_revision="bad"), 34)


def test_publication_verified_against_saved_generation(frozen):
    from assessment.collector import load_publication

    path, pin = frozen
    learner, digest = load_publication(path, pin)
    assert digest == study.digest(path)
    assert not learner.encoder.training and not learner.writer.training
    for changed in (dict(generation=1), dict(compact_weights_sha256="0"*64)):
        with pytest.raises(ValueError):
            load_publication(path, dict(pin, **changed))


def test_freeze_accounts_for_relatives_outside_panel(linear):
    from assessment.workstation_retention import freeze_panel

    _, reader = linear
    pin = dict(run_id="r", generation=52, catalog_revision="c")
    history = dict(members=["A000001", "A000002"], trained=[], run_id="r", through=52,
                   reference="membership ledger", preconversion_complete=True)
    row = panel_row(reader, "A000001", history=history)
    assert freeze_panel([row], reader, pin, 34)[0]["exposure"] == "unseen"
    assert freeze_panel([row], reader, pin, 34, [(52, "A000002")])[0]["exposure"] == "exposed-relative"
    history["trained"] = [[0, "A000001"]]
    assert freeze_panel([row], reader, pin, 34)[0]["exposure"] == "retention"
    history["run_id"] = "different"
    with pytest.raises(ValueError, match="history"):
        freeze_panel([row], reader, pin, 34)


@torch.no_grad()
def test_masks_zero_each_representation_and_preserve_intact_memory(frozen, prompts):
    from assessment import encoder_study as es

    learner, _ = collector.load_publication(*frozen)
    model = learner.encoder
    normal, padding = model(encoder.features(prompts, "cpu"))
    unmasked, _ = es.masked_forward(model, encoder.features(prompts, "cpu"), set())
    assert torch.equal(normal, unmasked)
    seen = {}
    def capture(name):
        def hook(_, args):
            seen[name] = args[0].clone()
        return hook

    layers = ("chunk_projection", "difference", "modulo", "film_modulo", "sequence")
    handles = [getattr(model, k).register_forward_pre_hook(capture(k)) for k in layers]
    try:
        # The sequence hook disables PyTorch's fused transformer fast path.
        # Compare masked runs to the same instrumented control.
        instrumented, _ = es.memory(learner, prompts, "intact")
        torch.testing.assert_close(instrumented, normal)
        reference = dict(seen)
        width = normal.size(-1)
        for mask, components in es.MASKS.items():
            hidden, pad = es.memory(learner, prompts, mask)
            assert torch.equal(padding, pad) and not hidden[pad].count_nonzero()
            assert torch.equal(instrumented, hidden) == (mask == "intact")
            expected = reference["chunk_projection"].clone()
            for i, key in enumerate(("index", "value", "delta")):
                if key in components:
                    expected[..., i*width:(i+1)*width] = 0
            if "signs" in components:
                expected[..., 3*width::2] = 0
            if "sizes" in components:
                expected[..., 3*width+1::2] = 0
            assert torch.equal(expected, seen["chunk_projection"])
            for key, layer, part in [("differences", "difference", slice(0, 2)),
                                      ("valuations", "difference", slice(2, None)),
                                      ("residues", "modulo", slice(None))]:
                actual = seen[layer][..., part]
                if key in components:
                    assert not actual.count_nonzero()
                else:
                    assert torch.equal(reference[layer][..., part], actual)
            if mask == "position":
                torch.testing.assert_close(seen["sequence"]+encoder.positions(normal.size(1), width, "cpu"),
                                           reference["sequence"])
        assert torch.equal(es.memory(learner, prompts, "intact")[0], instrumented)
        with pytest.raises(ValueError, match="mask"):
            es.memory(learner, prompts, "typo")
    finally:
        for h in handles:
            h.remove()


def test_trial_draws_pair_by_id_and_number_and_credit_only_qualified(frozen, catalog, monkeypatch):
    from assessment import encoder_study as es
    from assessment.workstation_retention import freeze_panel

    path, pin = frozen
    learner, digest = collector.load_publication(path, pin)
    root = catalog({f"A{i:06}": [(n, n+int(n == 26 and i == 2)) for n in range(40)]
                    for i in (1, 2)}, revision="c")
    reader = _native.CatalogReader(str(root))
    rows = [panel_row(reader, f"A{i:06}") for i in (1, 2)]
    left, right = freeze_panel(rows, reader, pin, 34)
    seen = []
    def sample(memory, padding, budgets):
        seen.append((torch.initial_seed(), budgets))
        torch.rand(1+len(seen))
        return ["(program (return $index))"]
    monkeypatch.setattr(learner.writer, "sample", sample)
    calls = []
    fit = _native.fit_batch
    def capture(jobs, solver):
        calls.extend(jobs)
        return fit(jobs, solver)
    monkeypatch.setattr(_native, "fit_batch", capture)
    def run(case, mask, seed=4052):
        return es.evaluate_case(learner, digest, case, mask, seed, reader, _native.guest_bytes(), None)
    state = torch.get_rng_state()
    a, b = run(left, "intact"), run(left, "chunks")
    miss = run(right, "intact")
    assert torch.equal(state, torch.get_rng_state())
    check_pair(a["trials"], b["trials"])
    assert seen[:2] == seen[2:4] and seen[:2] != seen[4:]
    assert all(t["credited"] for t in a["trials"])
    assert all(not t["credited"] and t["matched"] == 26 and t["prefix"] == 1 for t in miss["trials"])
    assert all(job[1] == job[2] == left["prompt"]["terms"] for job in calls)
    assert not learner.memories and not learner.prepared
    assert a["teacher"]["tokens"] == len(left["tokens"])
    run(left, "intact", 4053)
    assert seen[-2:] != seen[:2]
    with pytest.raises(ValueError, match="prompt"):
        run(dict(left, prompt=right["prompt"]), "intact")


def test_memory_bypasses_stale_prompt_and_model_caches(frozen, prompts, monkeypatch):
    from assessment import encoder_study as es

    learner, _ = collector.load_publication(*frozen)
    before, _ = learner.encode(prompts)
    calls = []
    features = _native.features
    def track(terms):
        calls.append(terms)
        return features(terms)
    monkeypatch.setattr(_native, "features", track)
    altered = deepcopy(prompts)
    altered[0]["terms"][1] = ("1", "-897")
    after, _ = es.memory(learner, altered, "intact")
    assert not torch.equal(before, after)
    masked, _ = es.memory(learner, altered, "value")
    assert not torch.equal(after, masked)
    learner.encoder.final_norm.bias.add_(2)
    changed, _ = es.memory(learner, altered, "value")
    assert not torch.equal(masked, changed)
    assert len(calls) == 3 and not learner.prepared and not learner.memories


def test_recover_only_if_bfile_matches_audit_byte_for_byte():
    from assessment.encoder_panel import recover_bfile
    from oeis_learn.listing import index_hash

    raw = b"".join(f"{n} {n*n}\n".encode() for n in range(-3, 100)) + b"\n"
    indices = list(map(str, range(-3, 100)))
    rec = dict(offset=-3, matched_target=103, available_terms=103, matched_index_hash=index_hash(indices),
               indices=indices[:40], values=[str(n*n) for n in range(-3, 37)])
    source = "sha256:" + hashlib.sha256(raw).hexdigest()
    assert recover_bfile(rec, source) == raw
    assert recover_bfile(rec, "sha256:" + "0"*64) is None
    assert recover_bfile(dict(rec, matched_index_hash="bad"), source) is None
    rec["values"][0] = "8"
    assert recover_bfile(rec, source) is None


def test_encoder_cli_preserves_reliance_when_baseline_missing(frozen, linear, tmp_path, monkeypatch):
    from assessment import encoder_study as es
    import runpy
    import sys
    from pathlib import Path

    model, pin = frozen
    catalog_path, reader = linear
    root = tmp_path / "inputs"
    root.mkdir()
    path = tmp_path / "case.jsonl"
    path.write_text(json.dumps(panel_row(reader, "A000001"))+"\n")
    def inventory(root, *, models=None):
        models["ending"], digest = collector.load_publication(model, pin)
        return dict(publication=pin, model_sha256=digest, missing=[])
    monkeypatch.setattr(study, "inventory", inventory)
    monkeypatch.setattr(study, "GUEST", hashlib.sha256(_native.guest_bytes()).hexdigest())
    guest = tmp_path / "guest.wasm"
    guest.write_bytes(_native.guest_bytes())
    (root/"00-summary.json").write_text('{"files":[]}')
    output = tmp_path / "results"
    script = Path(__file__).resolve().parents[1] / "scripts/discovery-study.py"
    monkeypatch.setattr(sys, "argv", [str(script), "encoder", "--evidence", str(root),
                        "--guest", str(guest), "--catalog", str(catalog_path), "--panel", str(path),
                        "--baseline-model", str(tmp_path/"absent.pt"), "--output", str(output)])
    before = study.digest(catalog_path / "inventory.sqlite")
    runpy.run_path(str(script))["main"]()
    data = json.loads((output / "result.json").read_text())
    assert data["adaptation"]["decision"] == "open"
    assert data["panel_sha256"] == study.digest(output / "panel.jsonl")
    assert data["adaptation"]["effects"] is None
    assert set(data["arms"]) == {"ending/"+mask for mask in es.MASKS}
    assert len(data["arms"]) == 18
    assert set(data["reliance"]["effects"]) == set(es.MASKS) - {"intact"}
    rows = [json.loads(line) for line in (output/"observations.jsonl").read_text().splitlines()]
    assert len(rows) == 36
    for i, seed in enumerate(data["seeds"]):
        repeat = {r["mask"]: r for r in rows if r["panel_seed"] == seed}
        assert repeat.keys() == es.MASKS.keys()
        reference = repeat["intact"]["trials"]
        assert [d["budget"] for d in reference] == [16, 24]
        for mask, row in repeat.items():
            cell = data["arms"]["ending/"+mask][i]
            assert cell["all"]["attempts"] == 2
            assert cell["exposure"] == {k: cell["all"] if k == "unknown" else None for k in es.EXPOSURES}
            assert cell["matched"] == {"shortened": None, "unchanged": None}
            for draw, ref in zip(row["trials"], reference, strict=True):
                assert (draw["seed"], draw["budget"]) == (ref["seed"], ref["budget"])
    assert study.digest(catalog_path / "inventory.sqlite") == before


def paired_rows(seed, endpoint, solved, n=6):
    from assessment.encoder_study import draw_seed

    rows = []
    for i in range(n):
        entry = f"A{i:06}"
        trial = dict(draw=0, seed=draw_seed(seed, entry, 0), entry=entry, model=endpoint, origin="model",
                     catalog="c", prompt_digest=entry, budget=16, program="program", credited=solved,
                     independent_qualification=solved, completed=True, matched=40 if solved else 2,
                     prefix=1 if solved else .1, outcome="source_end" if solved else "mismatch")
        rows.append(dict(entry=entry, panel_seed=seed, family=f"f{i}", exposure="unseen", pair=None,
                         change="unknown", teacher=None, seconds=.02, trials=[trial]))
    return rows


def test_bootstrap_pairs_families_with_confirmation():
    from assessment import encoder_study as es

    seeds = [5, 6]
    a = [paired_rows(s, "ending", True) for s in seeds]
    b = [paired_rows(s, "opening", False) for s in seeds]
    results = es.contrast(a, b, seeds)
    metric = results["exposure"]["unseen"]["solution_rate"]
    assert metric["repeatable"] and metric["repeats"][0]["interval95"] == [1, 1]
    assert results["exposure"]["retention"] is None
    assert results["all"]["token_accuracy"] is None
    b[1] = paired_rows(6, "opening", True)
    assert not es.contrast(a, b, seeds)["all"]["solution_rate"]["repeatable"]
    b[1] = paired_rows(6, "opening", False)
    for rows in (a, b):
        for repeat in rows:
            for row in repeat[1:]:
                row["family"] = "related"
    metric = es.contrast(a, b, seeds)["all"]["solution_rate"]
    assert not metric["repeatable"] and metric["repeats"][0]["families"] == 2
    for repeat in b:
        repeat[0]["trials"][0]["credited"] = True
        repeat[0]["trials"][0]["independent_qualification"] = True
    metric = es.contrast(a, b, seeds)["all"]["solution_rate"]
    assert metric["repeats"][0]["delta"] == .5  # One family has five IDs.
    with pytest.raises(ValueError, match="unpaired"):
        es.contrast(a, b, seeds, same_model=True)
    b[1][1]["trials"][0]["seed"] += 1
    with pytest.raises(ValueError, match="unpaired"):
        es.contrast(a, b, seeds)


def test_earlier_publication_verified_and_intact_only(frozen, linear, tmp_path, monkeypatch):
    from assessment import encoder_study as es
    from types import SimpleNamespace

    model_path, pin = frozen
    catalog_path, reader = linear
    learner, model, digest = collector.load_weights(model_path)
    earlier = tmp_path / "opening.pt"
    model["publication"].update(generation=34, checkpoint_digest="d"*64, source_revision="s")
    next(iter(model["encoder"].values())).add_(.02)
    torch.save(model, earlier)
    metrics = dict(pin, save_generation=34, source_revision="s",
                   compact_weights_sha256=learning.compact_weights_digest(model))
    receipt = dict(kind="saved_generation", data=dict(generation=34, metrics=metrics, location="state",
                                                       digest="d"*64))
    monkeypatch.setattr(study, "records", lambda _: iter([receipt]))
    monkeypatch.setattr(es, "MASKS", {"intact": set(), "chunks": es.CHUNKS})
    root = tmp_path / "evidence"
    root.mkdir()
    (root/"00-summary.json").write_text('{"files":[]}')
    panel = tmp_path / "cases.jsonl"
    history = dict(run_id="r", reference="fixtures", preconversion_complete=True, through=52,
                   members=["A000001"], trained=[[48, "A000001"]])
    panel.write_text(json.dumps(panel_row(reader, "A000001", history=history))+"\n")
    guest = tmp_path / "guest.wasm"
    guest.write_bytes(_native.guest_bytes())
    monkeypatch.setattr(study, "GUEST", study.digest(guest))
    args = SimpleNamespace(panel=panel, guest=guest, evidence=root, catalog=catalog_path, seed=3,
                           baseline_model=earlier, from_generation=34)
    evidence = dict(publication=pin, model_sha256=digest)
    out = tmp_path / "report"
    out.mkdir()
    r = es.run(args, out, evidence, {"ending": learner})
    assert set(r["arms"]) == {"opening/intact", "ending/intact", "ending/chunks"}
    assert r["adaptation"]["effects"]["exposure"]["acquisition"]["solution_rate"]["repeats"][0]["families"] == 1
    assert not r["adaptation"]["effects"]["exposure"]["unseen"]
    assert r["adaptation"]["decision"] == "open"
    assert r["endpoints"]["opening"]["model_sha256"] == study.digest(earlier)
    # Removing only the opening weights must preserve the paired closing effects.
    missing = tmp_path / "no-opening"
    missing.mkdir()
    args.baseline_model = None
    closing = es.run(args, missing, evidence, {"ending": learner})
    assert closing["adaptation"]["effects"] is None
    assert closing["reliance"] == r["reliance"]
    assert closing["panel_sha256"] == r["panel_sha256"]
    args.baseline_model = earlier
    metrics["compact_weights_sha256"] = "0"*64
    with pytest.raises(ValueError, match="tensor digest"):
        es.run(args, out, evidence, {"ending": learner})
