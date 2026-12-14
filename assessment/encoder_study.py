"""Offline writer evaluation on CPU. No Run, optimizer steps or live archive."""
import hashlib
import json
import time

import torch

from oeis_learn import _native, encoder, qualification
from oeis_learn.workers import native_stage
from .collector import fixed_score
from .workstation_retention import prompt_digest


CHUNKS = {"index", "value", "delta"}
MASKS = {
    "intact": set(),
    **{name: {name} for name in ("index", "value", "delta", "signs", "sizes",
                                 "magnitude", "differences", "residues", "valuations", "position")},
    "chunks": CHUNKS,
    "signs_sizes": {"signs", "sizes"},
    "exact": CHUNKS | {"signs", "sizes"},
    "scale": {"magnitude", "signs", "sizes"},
    "changes": {"delta", "differences"},
    "modular": {"residues", "valuations"},
    "order": {"index", "position"},
}


def masked_forward(model, batch, disabled):
    """Mirror Encoder.forward on the frozen layers, before each feature's fusion.

    Never substitute raw zero integers. Zero has its own learned byte and
    valuation representations and a nonzero cosine phase.
    """
    groups, padding, s = batch
    magnitude = model.magnitude(s[..., 6:7])
    if "magnitude" in disabled:
        magnitude = torch.zeros_like(magnitude)
    angles = s[..., 9:25] * model.phase_scale
    phases = torch.stack((angles.sin(), angles.cos()), -1).flatten(-2)
    if "residues" in disabled:
        phases.zero_()
    modulo = model.modulo(phases)
    buckets = model.valuations(s[..., 25:].long() + model.valuation_offsets).flatten(-2)
    if "valuations" in disabled:
        buckets.zero_()
    differences = s[..., 7:9]
    if "differences" in disabled:
        differences = torch.zeros_like(differences)
    change = model.difference(torch.cat((differences, buckets), -1))
    gamma, beta = model.film_modulo(modulo).chunk(2, -1)
    fused = (1 + gamma) * magnitude + beta
    gamma, beta = model.film_difference(change).chunk(2, -1)
    fused = model.fusion_norm((1 + gamma) * fused + beta)

    pooled = model.chunks.pool(groups, s.shape[:2])
    for i, name in enumerate(("index", "value", "delta")):
        if name in disabled:
            pooled[..., i, :].zero_()
    signs_sizes = s[..., :6].clone()
    if "signs" in disabled:
        signs_sizes[..., ::2] = 0
    if "sizes" in disabled:
        signs_sizes[..., 1::2] = 0
    inputs = torch.cat((pooled.flatten(-2), signs_sizes), -1)
    x = fused + model.chunk_gate.sigmoid() * model.chunk_projection(inputs)
    if "position" not in disabled:
        x = x + encoder.positions(x.size(1), x.size(2), x.device)
    x = model.sequence(x, src_key_padding_mask=padding)
    return model.final_norm(x).masked_fill(padding[..., None], 0), padding


@torch.no_grad()
def memory(learner, prompts, mask):
    if mask not in MASKS:
        raise ValueError(f"unknown encoder mask {mask}")
    # Live prepared rows and memories are keyed only by revision and ID.
    learner.prepared.clear()
    learner.memories.clear()
    batch = encoder.features(prompts, "cpu")
    if mask == "intact":
        return learner.encoder(batch)
    return masked_forward(learner.encoder, batch, MASKS[mask])


def draw_seed(seed, entry, draw):
    key = f"encoder/v1/{seed}/{entry}/{draw}".encode()
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "big") >> 1


def fit_visible(job, workers):
    fit, = native_stage(None, "fast", [job])
    if fit["outcome"] != "needs_solver":
        return fit
    # The training worker enforces the per-fit wall deadline in addition
    # to the solver's native work limit. No retries or proposal edits.
    workers.submit("solver", job)
    while not (results := workers.poll(.1)):
        pass
    (stage, returned, fit, error), = results
    if stage != "solver" or returned["cursor"] != job["cursor"]:
        raise ValueError("mismatched fit reply")
    if error:
        if isinstance(error, dict) and error["cause"] == "solver_wall_timeout":
            return dict(outcome="solver_wall_timeout")
        raise RuntimeError(f"solver worker failed: {error}")
    return fit


def check_draw(trial, case, reader, guest, workers):
    prompt = trial["fitter_input"]
    job = dict(cursor=trial["seed"], structure=trial["structure"], prompt=prompt,
               subset=list(range(len(prompt["terms"]))))
    fit = fit_visible(job, workers)
    if prompt_digest(prompt) != case["prompt_digest"]:
        raise ValueError("fitter prompt changed")
    outcome = fit["outcome"]
    trial.update(outcome=outcome, completed=outcome not in ("solver_wall_timeout", "indeterminate"),
                 independent_qualification=False, credited=False, matched=None, prefix=None)
    if outcome != "fitted":
        return
    if (fit["structure"] != trial["structure"]
            or _native.validate_assignment(fit["structure"], fit["assignment"]) != fit["ground"]):
        raise ValueError("fitter returned a different program")
    # Lower only the writer's fitted structure. Never use the reference
    # target, a simplification, a cross-recipient or an archived verdict.
    package = _native.frozen_package(fit["structure"], fit["assignment"])
    q = json.loads(reader.qualify(case["entry"], prompt["revision"], package, guest,
                                  policy=qualification.POLICY, prompt=prompt["terms"]))
    qualification.validate(q, case["entry"], prompt["revision"], prompt["terms"])
    if (qualification.unresolved(q) or q["source_id"] != case["source_id"]
            or q["policy"] != qualification.POLICY
            or qualification.full_match(q) and q["matched"] != case["window"]):
        raise ValueError("qualification source or window changed")
    qualified = qualification.active_eligible(q)
    trial.update(outcome=q["stop_reason"], assignment=fit["assignment"], matched=q["matched"],
                 program=hashlib.sha256(package.encode()).hexdigest(), held_out=q["held_out"],
                 independent_qualification=qualified, credited=qualified,
                 prefix=min(case["visible"], q["matched"])/case["visible"])


@torch.no_grad()
def evaluate_case(learner, model_id, case, mask, seed, reader, guest, workers):
    start = time.monotonic()
    prompt = case["prompt"]
    if (prompt_digest(prompt) != case["prompt_digest"] or prompt["entry"] != case["entry"]
            or reader.revision != prompt["revision"]):
        raise ValueError("changed panel prompt")
    encoded = memory(learner, [prompt], mask)
    teacher = None
    if case["tokens"]:
        row = dict(entry=case["entry"], visible=prompt["terms"], tokens=case["tokens"])
        teacher = fixed_score(learner, prompt["revision"], row, encoded=encoded)
    trials = []
    for draw, budget in enumerate(case["budgets"]):
        draw_start = time.monotonic()
        key = draw_seed(seed, case["entry"], draw)
        with torch.random.fork_rng(devices=[]):
            torch.random.default_generator.manual_seed(key)
            structure, = learner.writer.sample(*encoded, [budget])
        trial = dict(entry=case["entry"], draw=draw, budget=budget, seed=key, model=model_id,
                     catalog=prompt["revision"], prompt_digest=case["prompt_digest"],
                     fitter_input=prompt, structure=structure, origin="model")
        check_draw(trial, case, reader, guest, workers)
        trial["seconds"] = time.monotonic() - draw_start
        trials.append(trial)
    return dict(entry=case["entry"], mask=mask, panel_seed=seed, family=case["family"],
                exposure=case["exposure"], change=case["change"], pair=case["pair"],
                teacher=teacher, trials=trials, seconds=time.monotonic() - start)
