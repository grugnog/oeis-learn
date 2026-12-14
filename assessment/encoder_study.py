"""Offline writer evaluation on CPU. No Run, optimizer steps or live archive."""
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import random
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
    binding = qualification.encode([fit["structure"], fit["assignment"], json.loads(package)["rules"]])
    trial.update(outcome=q["stop_reason"], assignment=fit["assignment"], matched=q["matched"],
                 program=hashlib.sha256(binding.encode()).hexdigest(), held_out=q["held_out"],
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


def check_pair(left, right, seed, *, same_model=False):
    fields = ("entry", "family", "exposure", "change", "pair", "panel_seed")
    draws = ("entry", "draw", "budget", "seed", "catalog", "prompt_digest")
    if len(left) != len(right) or len({r["entry"] for r in left}) != len(left):
        raise ValueError("unpaired IDs")
    for a, b in zip(left, right):
        if (a["panel_seed"] != seed or any(a[k] != b[k] for k in fields)
                or len(a["trials"]) != len(b["trials"]) or not a["trials"]):
            raise ValueError("unpaired cases")
        for i, (x, y) in enumerate(zip(a["trials"], b["trials"])):
            if (same_model and x["model"] != y["model"]
                    or x["draw"] != i or x["entry"] != a["entry"] or x["seed"] != draw_seed(seed, a["entry"], i)
                    or any(x[k] != y[k] for k in draws)):
                raise ValueError("unpaired draw schedule")
            for d in (x, y):
                if d["origin"] != "model" or d["credited"] != d["independent_qualification"]:
                    raise ValueError("invalid model solution credit")


def family_interval(pairs, seed):
    """Resample paired family differences, never individual draws or relatives."""
    deltas = [a-b for a, b in pairs]
    n = len(deltas)
    result = dict(families=n, left=sum(a for a, _ in pairs)/n, right=sum(b for _, b in pairs)/n,
                  delta=sum(deltas)/n, interval95=None, sufficient=n >= 6)
    if n > 1:
        rng = random.Random(seed)
        samples = sorted(sum(rng.choices(deltas, k=n))/n for _ in range(2000))
        result["interval95"] = [samples[49], samples[1949]]
    return result


def grouped(rows):
    groups = defaultdict(list)
    for r in rows:
        groups["all", r["family"]].append(r)
        groups[r["exposure"], r["family"]].append(r)
        if r["pair"]:
            groups[r["change"], r["family"]].append(r)
    return {key: summary(group) for key, group in groups.items()}


def schedule(rows):
    return [(r["entry"], r["family"], r["exposure"], r["change"], r["pair"],
             [(d["prompt_digest"], d["model"], d["budget"], d["catalog"]) for d in r["trials"]])
            for r in rows]


def contrast(left, right, seeds, *, same_model=False):
    if len(seeds) != 2 or len(set(seeds)) != 2 or len(left) != 2 or len(right) != 2:
        raise ValueError("expected two independent paired seed panels")
    if any(schedule(arm[0]) != schedule(arm[1]) for arm in (left, right)):
        raise ValueError("unpaired confirmatory panel")
    repeats = []
    for a, b, seed in zip(left, right, seeds):
        check_pair(a, b, seed, same_model=same_model)
        repeats.append((grouped(a), grouped(b)))

    def effects(group):
        keys = sorted(k for k in repeats[0][0] if k[0] == group)
        if not keys:
            return None
        result = {}
        for metric in ("solution_rate", "prefix_accuracy", "token_accuracy"):
            estimates = []
            for seed, (a, b) in zip(seeds, repeats):
                pairs = [(a[k][metric], b[k][metric]) for k in keys
                         if a[k][metric] is not None and b[k][metric] is not None]
                if pairs:
                    estimates.append(family_interval(pairs, seed))
            if len(estimates) != 2:
                result[metric] = None
                continue
            supported = all(e["sufficient"] for e in estimates)
            repeatable = supported and (all(e["interval95"][0] > 0 for e in estimates)
                                        or all(e["interval95"][1] < 0 for e in estimates))
            result[metric] = dict(repeats=estimates, repeatable=repeatable)
        return result

    return dict(all=effects("all"), exposure={k: effects(k) for k in EXPOSURES},
                matched={k: effects(k) for k in ("shortened", "unchanged")})


def comparisons(observed, seeds, out):
    """Keep the family cells local. Include empty cohorts explicitly in the report."""
    with (out / "families.jsonl").open("x") as stream:
        for arm, repeats in observed.items():
            for seed, rows in zip(seeds, repeats, strict=True):
                for (group, family), totals in sorted(grouped(rows).items()):
                    stream.write(json.dumps(dict(arm=arm, seed=seed, cohort=group,
                                                 family=family, **totals), allow_nan=False)+"\n")

    intact = observed["ending/intact"]
    masks = {mask: contrast(intact, observed["ending/"+mask], seeds, same_model=True) for mask in MASKS if mask != "intact"}
    sufficient = len({r["family"] for r in intact[0]}) >= 6
    reliance = dict(decision="defer" if sufficient else "open", effects=masks,
                    contrast="ending intact minus masked",
                    reason="Exploratory masks only" if sufficient else "Insufficient independent families")
    adaptation = dict(decision="open", reason="Earlier verified model unavailable", effects=None)
    if "opening/intact" in observed:
        effects = contrast(intact, observed["opening/intact"], seeds)
        adaptation.update(effects=effects, contrast="ending intact minus opening intact",
                          decision="defer" if sufficient else "open",
                          reason="Checkpoint differences cannot establish cause" if sufficient
                          else "Insufficient independent families")
    return dict(reliance=reliance, adaptation=adaptation, family_resamples=2000,
                minimum_families=6, decision="open" if "open" in (reliance["decision"], adaptation["decision"])
                else "defer", reason="Controlled CPU comparisons only. No training changes.")


def run(args, out, evidence, models):
    pin, root = evidence["publication"], args.evidence
    guest = guest_bytes(args.guest)
    if "ending" not in models:
        unavailable = dict(decision="open", reason="Missing verified G52 model", effects=None)
        return dict(decision="open", reason=unavailable["reason"], questions=[9, 11],
                    reliance=unavailable, adaptation=unavailable)
    receipts = dict(ending=dict(pin=pin, model_sha256=evidence["model_sha256"]))
    if args.baseline_model and args.baseline_model.exists():
        opening = saved_pin(root, pin, args.from_generation)
        models["opening"], digest = load_publication(args.baseline_model, opening)
        receipts["opening"] = dict(pin=opening, model_sha256=digest)
    panel_input = study.digest(args.panel) if args.panel else None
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
        if args.panel and study.digest(args.panel) != panel_input:
            raise ValueError("input panel changed")
        panel = out / "panel.jsonl"
        with panel.open("x") as stream:
            for row in cases:
                stream.write(qualification.encode(row)+"\n")
        panel_sha = study.digest(panel)
        observed = evaluate(models, receipts, cases, reader, catalog, guest, seeds, out)
        if cases != study.panel(panel) or panel_sha != study.digest(panel):
            raise ValueError("frozen panel changed during evaluation")
    return dict(questions=[9, 11], endpoints=receipts, panel_sha256=panel_sha, seeds=seeds,
                input_panel_sha256=panel_input,
                scope="custom" if args.panel else "sampled training representatives",
                sources="pinned catalog" if args.catalog else "SHA-256 recovered b-files",
                primary="fraction of IDs with at least one independently qualified model draw",
                prefix="mean fraction of consecutive visible matches per draw, zero for unsuccessful fits",
                exposure_cut=args.from_generation, masks={k: sorted(v) for k, v in MASKS.items()},
                coverage=dict(ids=len(cases), missing_sources=missing, families=Counter(c["family"] for c in cases),
                              change=Counter(c["change"] for c in cases),
                              matched_pairs=sum(c["pair"] is not None for c in cases)//2),
                limits=dict(solver_seconds=DEFAULT_SOLVER_FIT_SECONDS, solver_work=_native.solver_work_limit(),
                            guest_sha256=study.GUEST, qualification=qualification.POLICY,
                            runtime=json.loads(_native.frozen_package("(program (return $index))", []))["rules"]),
                arms={k: [cohorts(rows) for rows in repeats] for k, repeats in observed.items()},
                **comparisons(observed, seeds, out))
