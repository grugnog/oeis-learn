"""Offline writer evaluation on CPU. No Run, optimizer steps or live archive."""
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import time

import torch

from oeis_learn import DEFAULT_SOLVER_FIT_SECONDS, _native, encoder, qualification
from oeis_learn.learning import compact_weights_digest
from oeis_learn.workers import Workers, native_stage
from . import encoder_panel, study
from .collector import fixed_score, load_publication
from .rewrite_study import guest_bytes
from .workstation_retention import freeze_panel, prompt_digest, saved_pin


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


EXPOSURES = ("retention", "acquisition", "unseen", "exposed-relative", "unknown")


def summary(rows):
    if not rows:
        return None
    draws = [d for row in rows for d in row["trials"]]
    qualified = [d for d in draws if d["credited"]]
    solved = len({d["entry"] for d in qualified})
    tokens = sum(r["teacher"]["tokens"] for r in rows if r["teacher"])
    correct = sum(r["teacher"]["correct"] for r in rows if r["teacher"])
    return dict(ids=len(rows), families=len({r["family"] for r in rows}), attempts=len(draws),
                completions=sum(d["completed"] for d in draws),
                completed_ids=sum(all(d["completed"] for d in row["trials"]) for row in rows),
                checked=sum(d["matched"] is not None for d in draws), solutions=len(qualified),
                solved_ids=solved, programs=len({(d["entry"], d["program"]) for d in qualified}),
                solution_rate=solved/len(rows), per_draw=len(qualified)/len(draws),
                prefix_accuracy=sum(d["prefix"] or 0 for d in draws)/len(draws),
                full_prefix=sum(d["prefix"] == 1 for d in draws),
                teacher_ids=sum(bool(r["teacher"]) for r in rows),
                tokens=tokens, correct=correct, token_accuracy=correct/tokens if tokens else None,
                seconds=sum(r["seconds"] for r in rows),
                outcomes=Counter(d["outcome"] for d in draws))


def cohorts(rows):
    return dict(all=summary(rows),
                exposure={k: summary([r for r in rows if r["exposure"] == k]) for k in EXPOSURES},
                matched={k: summary([r for r in rows if r["pair"] and r["change"] == k])
                         for k in ("shortened", "unchanged")})


def evaluate(models, receipts, cases, reader, catalog, guest, seeds, out):
    arms = [("ending", mask) for mask in MASKS]
    if "opening" in models:
        arms.append(("opening", "intact"))
    observed = {f"{endpoint}/{mask}": [] for endpoint, mask in arms}
    with closing(Workers(str(catalog), fast_workers=1, solver_workers=1, check_workers=1)) as workers, (
            out / "observations.jsonl").open("x") as stream:
        for repeat, seed in enumerate(seeds):
            for endpoint, mask in (reversed(arms) if repeat % 2 else arms):
                learner = models[endpoint]
                receipt = receipts[endpoint]
                rows = []
                for case in cases:
                    row = evaluate_case(learner, receipt["model_sha256"], case, mask,
                                        seed, reader, guest, workers)
                    # The immutable panel retains the fitted inputs once per ID.
                    for trial in row["trials"]:
                        del trial["fitter_input"]
                    stream.write(json.dumps(dict(endpoint=endpoint, **row), allow_nan=False)+"\n")
                    rows.append(row)
                stream.flush()
                observed[f"{endpoint}/{mask}"].append(rows)
    for endpoint, learner in models.items():
        if compact_weights_digest(learner.capture()) != receipts[endpoint]["pin"]["compact_weights_sha256"]:
            raise ValueError("model changed during study")
    return observed


def run(args, out, evidence, models):
    pin, root = evidence["publication"], args.evidence
    guest = guest_bytes(args.guest)
    if "ending" not in models:
        return dict(decision="open", reason="Missing verified G52 model", questions=[9, 11])
    receipts = dict(ending=dict(pin=pin, model_sha256=evidence["model_sha256"]))
    if args.baseline_model and args.baseline_model.exists():
        opening = saved_pin(root, pin, args.from_generation)
        models["opening"], digest = load_publication(args.baseline_model, opening)
        receipts["opening"] = dict(pin=opening, model_sha256=digest)
    seeds = [args.seed, args.seed+1]
    with TemporaryDirectory() as tmp:
        catalog = args.catalog or Path(tmp)
        if args.panel:
            rows = study.panel(args.panel)
            trained = encoder_panel.observed_membership(root, rows)
            missing = []
        else:
            rows, trained, missing = encoder_panel.sample(root, pin["catalog_revision"],
                                                          None if args.catalog else catalog)
        reader = _native.CatalogReader(str(catalog))
        cases = freeze_panel(rows, reader, pin, args.from_generation, trained)
        panel = out / "panel.jsonl"
        with panel.open("x") as stream:
            for row in cases:
                stream.write(qualification.encode(row)+"\n")
        panel_sha = study.digest(panel)
        observed = evaluate(models, receipts, cases, reader, catalog, guest, seeds, out)
        if cases != study.panel(panel) or panel_sha != study.digest(panel):
            raise ValueError("frozen panel changed during evaluation")
    return dict(questions=[9, 11], endpoints=receipts, panel_sha256=panel_sha, seeds=seeds,
                input_panel_sha256=study.digest(args.panel) if args.panel else None,
                exposure_cut=args.from_generation, masks={k: sorted(v) for k, v in MASKS.items()},
                coverage=dict(ids=len(cases), missing_sources=missing, families=Counter(c["family"] for c in cases),
                              change=Counter(c["change"] for c in cases),
                              matched_pairs=sum(c["pair"] is not None for c in cases)//2),
                limits=dict(solver_seconds=DEFAULT_SOLVER_FIT_SECONDS, solver_work=_native.solver_work_limit(),
                            guest_sha256=study.GUEST, qualification=qualification.POLICY),
                arms={k: [cohorts(rows) for rows in repeats] for k, repeats in observed.items()},
                adaptation=dict(decision="open", reason="Earlier model unavailable" if "opening" not in models
                                else "Paired endpoint analysis required"),
                decision="open", reason="Descriptive CPU measurements. No training changes.")
