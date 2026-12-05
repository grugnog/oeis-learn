"""Compare matched expression and accumulator edits of visible-only loop parents on CPU."""

import argparse
import json
import random
from fractions import Fraction
from pathlib import Path

import torch

from assessment.collector import candidate_worker, load_weights, ranked, read
from oeis_learn import _native


def fit(check, structure, prompt, cursor):
    fitted, error = check("fit", dict(structure=structure, prompt=prompt, cursor=cursor))
    if error and error != "solver_wall_timeout":
        raise RuntimeError(f"could not score {prompt['entry']}: {error}")
    return fitted or dict(outcome=error, ground=None)


def select_parent(check, sources, prompt):
    best = None
    for i, source in enumerate(sources):
        if "(loop " not in source:
            continue
        candidate = fit(check, source, prompt, i)
        if not candidate["ground"]:
            continue
        job = dict(prompt=prompt, cursor=i, fit=candidate)
        witness, error = check("witness", job)
        if error:
            raise RuntimeError(f"incomplete parent witness for {prompt['entry']}: {error}")
        if witness:
            score, error = check("rank", job)
            if error:
                raise RuntimeError(f"incomplete visible score for {prompt['entry']}: {error}")
            rank = (score["exact"], -Fraction(*(int(n, 16) for n in score["error_ratio"])))
            if 0 < rank[0] < len(prompt["terms"]) and (best is None or rank > best[0]):
                best = rank, source, score["match_mask"]
    return best


def compare(check, prompt, parent, mask, seed, attempts, retry):
    terms = prompt["terms"]
    rows = []
    for i in range(attempts):
        edit_seed = int(ranked(seed, f"edit/{i}", prompt["entry"])[:16], 16)
        rng = random.Random(edit_seed)
        subset = sorted(rng.sample(range(len(terms)), rng.randrange(1, len(terms)))) if len(terms) > 1 else []
        if retry == "missed":
            missed = [j for j, matched in enumerate(mask) if not matched]
            subset = [missed[edit_seed % len(missed)]] if missed else subset
        job = [(parent, len(terms), edit_seed, False)]
        for arm, selected in (("ordinary", []), ("insertion", [0]), ("refinement", [0])):
            change, = _native.edits(job, selected, [0] if arm == "refinement" else [])
            row = dict(arm=arm, draw=i, seed=edit_seed, visible_exact=None, verified=False)
            if change is None:
                rows.append(dict(row, outcome="invalid_edit"))
                continue
            source, _ = change
            fitted = fit(check, source, prompt, i)
            if fitted["outcome"] in ("inconsistent", "invalid_operation", "resource_exhausted") and subset:
                fitted = fit(check, source, dict(prompt, terms=[terms[j] for j in subset]), i)
                row["retry_subset"] = subset
            row.update(structure=source, outcome=fitted["outcome"])
            if fitted["ground"]:
                audit, error = check("audit", dict(prompt=prompt, cursor=i, fit=fitted))
                if error:
                    raise RuntimeError(f"incomplete independent check for {prompt['entry']}: {error}")
                row.update(audit)
            rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core", type=Path)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("panel", type=Path)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--retry", choices=("missed", "uniform"), default="missed")
    args = parser.parse_args()
    if args.attempts < 1:
        parser.error("attempts must be positive")
    original = read(args.core / "panel.json")
    fixed = read(args.panel)
    receipt = read(args.core / "trial-model.json")
    if (fixed["generation"] != receipt["generation"] or fixed["revision"] != receipt["catalog_revision"]
            or len(set(fixed["ids"])) != len(fixed["ids"])):
        raise ValueError("panel and endpoint disagree")
    model = args.core / "evidence/models" / f"model-{fixed['generation']:08d}.pt"
    learner, weights, digest = load_weights(model)
    reader = _native.CatalogReader(str(args.catalog))
    if (digest != receipt["snapshot_sha256"] or reader.revision != fixed["revision"]
            or weights["publication"]["checkpoint_digest"] != receipt["checkpoint_digest"]):
        raise ValueError("model, catalog or checkpoint mismatch")
    observed = read(args.core / "frozen.json")["arms"]["trial"]["fresh"]["rows"]
    reviewed = {r["entry"]: r for r in original["fresh"]}
    all_ids = [*reviewed, *fixed["ids"], *fixed["confirmation_ids"]]
    if len(set(all_ids)) != len(all_ids):
        raise ValueError("panels overlap")
    draws = {len(r["draw_seeds"]) for r in reviewed.values()}
    budgets = {r["token_budget"] for r in reviewed.values()}
    if len(draws) != 1 or len(budgets) != 1:
        raise ValueError("expected fixed draws and token budget")
    with torch.no_grad(), candidate_worker(args.catalog, original["fit_seconds"]) as check:
        for cohort, entries, seed in (("reviewed", reviewed, fixed["seed"]), ("heldout", fixed["ids"], fixed["seed"]),
                                      ("confirmation", fixed["confirmation_ids"], fixed["confirmation_seed"])):
            for entry in entries:
                prompt = json.loads(reader.prompt(entry))
                if cohort == "reviewed":
                    if prompt["terms"] != reviewed[entry]["visible"]:
                        raise ValueError(f"changed visible prompt for {entry}")
                    sources = [r["structure"] for r in sorted(observed, key=lambda r: r["draw"])
                               if r["entry"] == entry and r["complete"]]
                else:
                    memory, padding = learner.encode([prompt])
                    sources = []
                    for i in range(next(iter(draws))):
                        torch.manual_seed(int(ranked(seed, f"draw/{i}", entry)[:16], 16))
                        source, = learner.writer.sample(memory, padding, [next(iter(budgets))])
                        sources.append(source)
                if len(sources) != next(iter(draws)):
                    raise ValueError(f"incomplete draws for {entry}")
                best = select_parent(check, sources, prompt)
                rows = compare(check, prompt, best[1], best[2], seed, args.attempts, args.retry) if best else []
                print(json.dumps(dict(cohort=cohort, entry=entry, visible=len(prompt["terms"]), draws=len(sources),
                    parent=best[1] if best else None, parent_exact=best[0][0] if best else None,
                    snapshot_sha256=digest, retry=args.retry, edits=rows)), flush=True)


if __name__ == "__main__":
    main()
