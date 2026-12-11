"""Offline proposal calibration. No checkpoint, OEIS data or GPU is required."""
import gzip
import json
import multiprocessing as mp
import random
from collections import Counter
from functools import lru_cache
from pathlib import Path

from oeis_learn import _native

VISITS = 96  # per target. Each consecutive block of 24 balances all mixture slots.
ARMS = ("fresh16", "extra16", "extra32", "edit16", "edit32", "stateful", "refit")
RETRY = {"inconsistent", "invalid_operation", "resource_exhausted"}
LOOP = ("(program (local $b0 bigint) (local $c0 control) "
        "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (param.get p0)))) "
        "(return (get $b0)))")


def targets(panel):
    k = 2 if panel == "development" else 5
    # Each tuple carries the truth function, a near-miss template, and its existing binding.
    parents = [
        ("affine", lambda n: k*n+1, "(add (mul $index (param.get p0)) (int 1))", [k+1], -12),
        ("square", lambda n: n*n+k, "(add (mul $index $index) (param.get p0))", [k-1], -15),
        ("step", lambda n: int(n >= k), "(select (lt $index (param.get p0)) (int 0) (int 1))", [k+3], -8),
        ("hinge", lambda n: max(0, n-k), "(select (lt $index (param.get p0)) (int 0) (sub $index (param.get p0)))", [k+2], -6),
        ("absolute", lambda n: abs(n-k), "(sub $index (param.get p0))", [k], -10),
        ("line", lambda n: k*n, LOOP, [k-1], 0),
        ("sum", lambda n: n*(n-1)//2+k*n, LOOP, [k], 0),
        ("shift", lambda n: n+k, "$index", [], -7),
    ]
    for name, fn, body, binding, start in parents:
        start += (panel == "confirmation")  # distinct signed offsets and forward tails
        visible = list(range(start, start+40, 2))
        hidden = list(range(start+1, start+40, 2)) + list(range(start+40, start+48))
        yield (name, body if body.startswith("(program") else f"(program (return {body}))",
               list(map(str, binding)), visible, hidden, fn)


def one_fit(source, terms, solver):
    return json.loads(_native.fit_batch([(source, terms)], solver))[0]


def solver_loop(pipe):
    while True:
        source, terms = pipe.recv()
        pipe.send(one_fit(source, terms, True))


class Solver:
    def __init__(self):
        self.proc = None

    def fit(self, source, terms):
        if self.proc is None:
            self.pipe, child = mp.Pipe()
            self.proc = mp.get_context("spawn").Process(target=solver_loop, args=(child,), daemon=True)
            self.proc.start()
            child.close()
        self.pipe.send((source, terms))
        if self.pipe.poll(30):
            return self.pipe.recv()
        self.close()
        return {"outcome": "wall_timeout", "ground": None}

    def close(self):
        if self.proc is not None:
            self.proc.kill()
            self.proc.join()
            self.pipe.close()
            self.proc = None


@lru_cache(maxsize=8192)
def execute(ground, indices):
    data = json.loads(_native.execute(ground, list(map(str, indices))))
    return tuple((v["outcome"], v.get("value")) for v in data)


@lru_cache(maxsize=4096)
def tokens(source):
    return len(json.loads(_native.tokens(source)))


def best_simple(visible, expected, indices):
    mode = Counter(expected).most_common(1)[0][0]
    choices = [[str(i) for i in indices]] + [[c]*len(indices) for c in ("0", "1", mode)]
    best = max(choices, key=lambda xs: sum(a == b for a,b in zip(xs[:len(visible)], expected)))
    return tuple(("value", v) for v in best)


def measure(source, subset, retry, solver, terms, indices, truth, parent, reference):
    row = {"status": "no_proposal", "fit_trace": []}
    if source is None:
        return row
    row["raw_tokens"] = tokens(source)
    def fit(positions, lane):
        selected = [terms[i] for i in positions]
        result = solver.fit(source, selected) if lane == "solver" else one_fit(source, selected, False)
        row["fit_trace"].append([lane, result["outcome"], positions])
        return result
    lane = "fast"
    result = fit(subset, lane)
    if result["outcome"] == "needs_solver":
        lane = "solver"
        result = fit(subset, lane)
    if result["outcome"] in RETRY and len(subset) == len(terms):
        result = fit(retry, lane)
        if result["outcome"] == "needs_solver":
            result = fit(retry, "solver")
    row["status"] = result["outcome"]
    if result["ground"] is None:
        return row
    row["fitted"] = True
    raw = execute(result["ground"], indices)
    original = result["assignment"]
    row["assignment"] = original
    chosen = raw
    kept, selected_binding, selected_ground = source, original, result["ground"]
    try:
        norm = json.loads(_native.normalize(source, None, original))
        proposed = norm["structure"]
        mapped = norm["assignment"]
        ground = _native.validate_assignment(proposed, mapped)
        rewritten = execute(ground, indices)
        row["proposed_tokens"] = tokens(proposed)
        # Use the native decision on this synthetic domain, also for shadow reviews
        # of partially matching candidates that would never reach live admission.
        if ground == result["ground"]:
            disposition = "identical"
        else:
            a = _native.frozen_package(source, original)
            b = _native.frozen_package(proposed, mapped)
            disposition = json.loads(_native.compare_frozen(a,b,_native.guest_bytes(),list(map(str,indices))))["disposition"]
        row["rewrite"] = disposition
        if disposition in {"agreement", "improvement", "identical"}:
            kept, selected_binding, selected_ground, chosen = proposed, mapped, ground, rewritten
    except (ValueError, OverflowError) as error:
        row["rewrite"] = "inconclusive"
        row["rewrite_error"] = str(error)
    row["selected_source"], row["selected_binding"] = kept, selected_binding
    row["raw_selected_disagreement"] = raw != chosen
    row["selected_tokens"] = tokens(kept)
    if min(indices) >= 0:
        stress = execute(selected_ground, (-5,-1))
        row["negative_stress_error"] = any(o != "value" for o,_ in stress)
    row["collapsed_to_leaf"] = row["raw_tokens"] > 4 and row["selected_tokens"] == 4
    row["working"] = all(o == "value" for o,_ in chosen)
    row["no_integer"] = all(o != "value" for o,_ in chosen)
    row["errors"] = dict(Counter(o for o,_ in chosen if o != "value"))
    row["status"] = "working" if row["working"] else "all_errors" if row["no_integer"] else "partial_errors"
    row["varying"] = row["working"] and len(set(chosen)) > 1
    row["same_probe"] = chosen == reference
    row["numeric_change"] = any(a == b == "value" and x != y for (a,x),(b,y) in zip(chosen,reference))
    row["introduced_error"] = any(a != "value" and b == "value" for (a,_),(b,_) in zip(chosen,reference))
    row["working_nontrivial"] = row["working"] and (row["numeric_change"] if parent else row["varying"])
    cut = len(terms)
    correct = [o == "value" and v == t for (o,v),t in zip(chosen,truth)]
    prior = [o == "value" and v == t for (o,v),t in zip(reference,truth)]
    row["fixed"] = sum(c and not p for c,p in zip(correct[cut:],prior[cut:]))
    row["lost"] = sum(p and not c for c,p in zip(correct[cut:],prior[cut:]))
    row["gain"] = row["working"] and row["fixed"] > 0 and row["lost"] == 0
    row["exact"] = all(correct)
    row["visible_exact"] = all(correct[:cut])
    return row


def sample(panel, solver, stream):
    rows = []
    for t,(name,parent,binding,visible,hidden,fn) in enumerate(targets(panel)):
        rng = random.Random(f"calibrate-v1/{panel}/{name}")
        indices = tuple(visible+hidden)
        truth = list(map(str, map(fn, indices)))
        terms = list(zip(map(str,visible),truth))
        parent_sig = execute(_native.validate_assignment(parent,binding),indices)
        simple = best_simple(visible,truth[:len(visible)],indices)
        missed = [i for i,(_,v) in enumerate(parent_sig[:len(terms)]) if v != truth[i]]
        refine = "(loop " in parent and 0 < len(missed) < len(terms)
        for visit in range(VISITS):
            # Randomized balanced slot assignments are independent of all outcomes.
            if visit % 24 == 0:
                schedule = list(range(24))
                rng.shuffle(schedule)
            slot = schedule[visit%24]
            base, extra, edit = (rng.getrandbits(64) for _ in range(3))
            e, extra_e = rng.expovariate(1/16), rng.expovariate(1/16)
            fresh = _native.draws([(min(128,4+int(e)),base),(min(128,4+int(extra_e)),extra),
                                   (min(128,4+int(2*extra_e)),extra)])
            all_pos = list(range(len(terms)))
            retry = sorted(rng.sample(all_pos,rng.randrange(1,len(terms))))
            job = [(parent,len(terms),edit,False)]
            changes = [_native.edits(job, expression_budget=n)[0] for n in (16,32)]
            changes.append(_native.edits(job,[0],[0] if refine else [])[0])
            if binding:
                changes.append(_native.edits([(parent,len(terms),edit,True)])[0])
            inputs = [(s,all_pos) for s in fresh] + changes
            for arm, candidate in zip(ARMS, inputs):
                fresh_arm = arm.startswith(("fresh","extra"))
                source, subset = candidate or (None, [])
                chosen_retry = [missed[edit % len(missed)]] if arm == "stateful" and refine else retry
                row = measure(source, subset, chosen_retry, solver, terms, indices, truth,
                              not fresh_arm, simple if fresh_arm else parent_sig)
                row.update(panel=panel, target=name, visit=visit, slot=slot, arm=arm)
                stream.write(json.dumps(dict(row, source=source), separators=(",",":"))+"\n")
                rows.append(row)
    return rows


def metrics(rows):
    counts = Counter({k: sum(bool(r.get(k)) for r in rows) for k in
                      ("fitted","working","working_nontrivial","collapsed_to_leaf","numeric_change","same_probe",
                       "introduced_error","negative_stress_error","raw_selected_disagreement","gain","exact","visible_exact")})
    counts.update({"attempts": len(rows), "selected_leaf": sum(r.get("selected_tokens") == 4 for r in rows),
                   "working_leaf": sum(r.get("working",False) and r["selected_tokens"] == 4 for r in rows)})
    counts["working_leaf_gain"] = sum(bool(r.get("gain")) and r["selected_tokens"] == 4 for r in rows)
    counts["working_collapsed"] = sum(bool(r.get("working")) and r["collapsed_to_leaf"] for r in rows)
    counts["solver_attempts"] = sum(any(lane == "solver" for lane,_,_ in r["fit_trace"]) for r in rows)
    counts["retried"] = sum(len({tuple(pos) for _,_,pos in r["fit_trace"]}) > 1 for r in rows)
    return dict(counts, status=dict(Counter(r["status"] for r in rows)),
                gain_targets=sorted({r["target"] for r in rows if r.get("gain")}),
                exact_targets=sorted({r["target"] for r in rows if r.get("exact")}))


def summarize(rows):
    arms = {a: [r for r in rows if r["arm"] == a] for a in ARMS}
    mixes = {"fresh_baseline": arms["fresh16"]}
    for label in ("extra16","extra32"):
        mixes["fresh_plus_"+label] = arms["fresh16"]+[r for r in arms[label] if r["slot"] < 8]
    for n in (0,3,6):
        mixes[f"edit_{n}/24_long"] = [r for r in rows if r["arm"] ==
            ("stateful" if r["slot"] < 3 else "edit32" if r["slot"] < 3+n else "edit16")]
    return {label: metrics(group) for label,group in (arms | mixes).items()}


if __name__ == "__main__":
    solver = Solver()
    summary = {}
    try:
        with gzip.open("calibration.jsonl.gz","wt") as output:
            for panel in ("development","confirmation"):
                summary[panel] = summarize(sample(panel,solver,output))
                print(panel, json.dumps(summary[panel],separators=(",",":")), flush=True)
    finally:
        solver.close()
    Path("calibration-summary.json").write_text(json.dumps(summary,indent=2)+"\n")
